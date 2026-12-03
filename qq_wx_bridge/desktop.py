"""Windows 桌面窗口与 Python 桥接。"""

import base64
import io
import json
import os
import sys
import threading
import uuid
from hashlib import sha256
from pathlib import Path

from PIL import Image, ImageOps

from . import media, qq_source, wechat_source
from .qq_bridge import QQBridge, import_images
from .pipeline import Pipeline
from .sticker_api import (
    MAX_SOURCE_BYTES,
    StickerApiError,
    make_client,
    registration_lock,
)
from .windows_setup import ensure_webview2

_ACTIVE_LOGIN = {
    "starting",
    "queued",
    "resuming",
    "awaiting_scan",
    "awaiting_approval",
    "authenticating",
    "reconnecting",
}


class Desktop:
    def __init__(self, args):
        """读取本机目录和任务配置。"""
        self._args = args
        self._pipeline = Pipeline(Path(args.work_dir).resolve())
        self._settings = self._pipeline.work_dir / "library.json"
        self._default = Path(args.exports).resolve()
        self._output = self._default
        self._folders = [self._default]
        try:
            saved = json.loads(self._settings.read_text(encoding="utf-8"))
            for item in saved.get("folders", []):
                path = Path(item)
                if path.is_absolute():
                    path = path.resolve()
                    if path not in self._folders:
                        self._folders.append(path)
            output = Path(saved.get("output", str(self._default))).resolve()
            if output in self._folders:
                self._output = output
        except (OSError, ValueError, AttributeError, TypeError):
            pass
        self._client = None
        self._login_path = None
        self._client_lock = threading.Lock()
        self._window = None
        root = self._default.parent
        self._wx_output = root / "wechat-exports"
        state = (
            Path(os.environ.get("LOCALAPPDATA", str(Path.home())))
            / "QQ-WX-Bridge"
            / "qq-embedded"
        )
        app_dir = (
            Path(sys.executable).parent
            if getattr(sys, "frozen", False)
            else Path(__file__).resolve().parent.parent
        )
        runtime = args.qq_runtime_dir or app_dir / "runtime" / "qq"
        self._qq_bridge = QQBridge(runtime, state)
        self._files = {"wechat": {}, "qq": {}}
        self._lock = threading.Lock()
        self._login_lock = threading.Lock()
        self._scan_lock = threading.Lock()
        self._active = None
        self._status = {"running": False}
        self._stop = threading.Event()

    def _get_client(self):
        """在桌面会话中复用同一个微信核心。"""
        with self._client_lock:
            if self._client is None:
                client = make_client(self._args)
                namespace = sha256(client.journal_namespace.encode()).hexdigest()
                name = f"login-embedded-{namespace}.json"
                self._login_path = self._pipeline.work_dir / name
                self._client = client
            return self._client

    def _load_login(self, client):
        """读取上次的登录操作，便于窗口重开后继续扫码。"""
        try:
            data = json.loads(self._login_path.read_text(encoding="utf-8"))
            key = client._id({"id": data["key"]})
            attempt = (
                client._id({"id": data["attempt"]}) if data.get("attempt") else None
            )
            return key, attempt
        except (OSError, ValueError, KeyError, TypeError, StickerApiError):
            return None, None

    def _save_login(self, key, attempt=None):
        """只保存操作编号和幂等键。"""
        temporary = self._login_path.with_suffix(".tmp")
        temporary.write_text(
            json.dumps({"key": key, "attempt": attempt}), encoding="utf-8"
        )
        temporary.replace(self._login_path)

    @staticmethod
    def _wechat_connection(client):
        account = client._request("GET", "")
        if account.get("authenticated") is True:
            return {"state": "succeeded"}
        if account.get("connection") == "reconnecting":
            return {"state": "reconnecting"}
        return {"state": "idle"}

    def _login_state(self, client, attempt):
        """返回实时连接状态，或活动登录操作的进度。"""
        session = self._wechat_connection(client)
        if session["state"] != "idle" or not attempt:
            return session
        try:
            operation = client._request("GET", f"/login-attempts/{attempt}")
        except StickerApiError as error:
            if str(error) == "http_404":
                return {"state": "expired"}
            raise
        result = operation.get("result") or {}
        generation = result.get("qrGeneration")
        state = {"state": operation.get("state"), "code": result.get("code")}
        if state["state"] == "succeeded":
            session = self._wechat_connection(client)
            if session["state"] == "idle":
                return {"state": "needs_login"}
            return session
        if result.get("qrAvailable") and type(generation) is int:
            state["qr"] = generation
        return state

    def login(self, start=False, known_qr=None):
        """串行处理微信登录和二维码读取。"""
        with self._login_lock:
            return self._poll_login(start, known_qr)

    def _poll_login(self, start, known_qr):
        """开始新登录操作，或轮询已有登录。"""
        try:
            client = self._get_client()
            key, attempt = self._load_login(client)
            state = self._login_state(client, attempt)
            if start and state["state"] not in _ACTIVE_LOGIN | {"succeeded"}:
                if attempt or not key:
                    key = f"qqwx-desktop-{uuid.uuid4()}"
                    self._save_login(key)
                operation = client._request(
                    "POST",
                    "/login-attempts",
                    payload={"strategy": "qr", "timeoutSeconds": 900},
                    key=key,
                )
                self._save_login(key, client._id(operation))
                return {"state": "starting"}
            generation = state.get("qr")
            if generation is not None and state["state"] in {
                "awaiting_scan",
                "awaiting_approval",
            }:
                version = f"{attempt}/{generation}"
                state["qr"] = version
                if version != known_qr:
                    try:
                        png = client._request(
                            "GET",
                            f"/login-attempts/{attempt}/qr?generation={generation}",
                            max_bytes=1024 * 1024,
                        )
                    except StickerApiError as error:
                        if str(error) == "http_409":
                            return {"state": "starting"}
                        raise
                    if not png.startswith(b"\x89PNG\r\n\x1a\n"):
                        raise StickerApiError("invalid_login_qr")
                    state["image"] = "data:image/png;base64," + base64.b64encode(
                        png
                    ).decode("ascii")
            return state
        except StickerApiError as error:
            return {"state": "error", "code": str(error)}
        except OSError:
            return {"state": "error", "code": "work_dir_error"}

    def _save_folders(self):
        """持久化已添加的目录和最近导出位置。"""
        self._settings.parent.mkdir(parents=True, exist_ok=True)
        data = {
            "folders": [str(path) for path in self._folders],
            "output": str(self._output),
        }
        temp = self._settings.with_suffix(".tmp")
        temp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        temp.replace(self._settings)

    def choose_folder(self, as_output=False):
        """通过原生窗口添加预览路径或选择导出位置。"""
        import webview

        selected = self._window.create_file_dialog(webview.FileDialog.FOLDER)
        if not selected:
            return {"cancelled": True}
        path = Path(selected[0]).resolve()
        with self._lock:
            if path not in self._folders:
                self._folders.append(path)
            if as_output:
                self._output = path
            self._save_folders()
        return {"ok": True}

    def accounts(self):
        """列出 OhMyMeme 提取流程识别的 QQNT 账号。"""
        return qq_source.list_accounts(self._args.ini, self._args.userdata)

    def login_qq(self, start=False, known_qr=None):
        try:
            return self._qq_bridge.login(start, known_qr)
        except (OSError, StickerApiError) as error:
            code = (
                str(error) if isinstance(error, StickerApiError) else "qq_runtime_error"
            )
            return {"state": "error", "code": code}

    def connection(self, platform):
        """读取会话状态，后台轮询不启动扫码也不返回二维码。"""
        if platform not in self._files:
            raise ValueError("invalid_target")
        try:
            if platform == "qq":
                return self._qq_bridge.connection()
            return self._wechat_connection(self._get_client())
        except StickerApiError as error:
            return {"state": "error", "code": str(error)}
        except OSError:
            code = "qq_runtime_error" if platform == "qq" else "work_dir_error"
            return {"state": "error", "code": code}

    def _wechat_export_path(self):
        client = self._get_client()
        namespace = sha256(client.journal_namespace.encode()).hexdigest()[:16]
        return self._wx_output / namespace

    def _qq_history(self):
        session = self._qq_bridge.connection()
        account = session.get("account")
        if (
            session.get("state") != "succeeded"
            or not isinstance(account, str)
            or not account.isascii()
            or not account.isdecimal()
        ):
            raise StickerApiError("qq_login_required")
        return self._pipeline.work_dir / "qq-imports" / account

    def _imported_paths(self, target, files):
        try:
            if target == "qq":
                history = self._qq_history()

                def confirmed(digest):
                    return (history / digest).is_file()
            else:
                history = self._pipeline.work_dir / "sticker-api"
                if not history.is_dir():
                    return set()
                client = self._get_client()

                def confirmed(digest):
                    return client.imported(history, digest)
        except (OSError, StickerApiError):
            return set()

        imported = set()
        if history.is_dir():
            for key, item in files.items():
                path = item["path"]
                try:
                    if path.stat().st_size <= MAX_SOURCE_BYTES and confirmed(
                        qq_source.sha256_file(path)
                    ):
                        imported.add(key)
                except OSError:
                    continue
        return imported

    def export_wechat(self):
        def run():
            client = self._get_client()
            return wechat_source.export_saved(
                client,
                self._wechat_export_path(),
                should_stop=self._stop.is_set,
                on_progress=self._progress,
            )

        return self._start("export_wechat", 0, run)

    def library(self, target="wechat"):
        """汇总所有目录，重叠目录的同一路径只显示一次。"""
        if target not in self._files:
            raise ValueError("invalid_target")
        wx_output = None
        if target == "qq":
            try:
                wx_output = self._wechat_export_path()
            except StickerApiError:
                pass
        with self._scan_lock:
            with self._lock:
                folders = [
                    path
                    for path in self._folders
                    if target == "wechat" or path != self._default
                ]
                output = (
                    str(self._output)
                    if target == "wechat"
                    else str(wx_output or self._wx_output)
                )
            if wx_output is not None and wx_output not in folders:
                folders.insert(0, wx_output)
            files = {}
            sections = []
            for folder in folders:
                count = 0
                for path in media.scan_images(folder, include_wxgf=target == "qq"):
                    item_id = path.as_uri()
                    if item_id not in files:
                        files[item_id] = {"path": path, "folders": []}
                    files[item_id]["folders"].append(str(folder))
                    count += 1
                if count:
                    sections.append(
                        {
                            "path": str(folder),
                            "name": folder.name or str(folder),
                            "count": count,
                        }
                    )
            with self._lock:
                self._files[target] = files
            imported = self._imported_paths(target, files)
            return {
                "output": output,
                "folders": sections,
                "items": [
                    {
                        "id": key,
                        "name": item["path"].name,
                        "folders": item["folders"],
                        "imported": key in imported,
                    }
                    for key, item in files.items()
                ],
            }

    def thumbnail(self, item_id, target="wechat"):
        """只为已列出的图片生成有界缩略图。"""
        with self._lock:
            item = self._files.get(target, {}).get(item_id)
        if not item:
            return None
        try:
            path = item["path"]
            if path.resolve() != path or path.stat().st_size > 16 * 1024 * 1024:
                return None
            with Image.open(path) as image:
                if image.width * image.height > 16 * 1024 * 1024:
                    return None
                image.thumbnail((168, 136))
                preview = ImageOps.exif_transpose(image).convert("RGBA")
                with io.BytesIO() as stream:
                    preview.save(stream, format="WEBP", quality=82)
                    return "data:image/webp;base64," + base64.b64encode(
                        stream.getvalue()
                    ).decode("ascii")
        except (OSError, ValueError, Image.DecompressionBombError):
            return None

    def _start(self, kind, total, action):
        """同步占据任务槽位，在后台执行导出或注册。"""

        def run():
            result = {"ok": False, "status": "error"}
            try:
                result = action()
            except (OSError, StickerApiError, ValueError) as error:
                result["error"] = str(error)
            finally:
                with self._lock:
                    self._status.update(running=False, result=result)
                    self._active = None

        with self._lock:
            if self._active:
                return {"ok": False, "error": "已有任务正在运行"}
            self._stop.clear()
            self._active = kind
            self._status = {
                "running": True,
                "kind": kind,
                "total": total,
                "processed": 0,
                "done": 0,
            }
            threading.Thread(target=run, daemon=True).start()
        return {"ok": True}

    def _progress(self, index, done, _item):
        """更新桌面窗口的任务进度。"""
        with self._lock:
            self._status.update(processed=index, done=done)
            if "total" in _item:
                self._status["total"] = _item["total"]

    def export_qq(self, qq_number):
        """将所选 QQ 收藏原样导出到当前目录。"""
        args = self._args
        with self._lock:
            output = self._output
        return self._start(
            "export",
            0,
            lambda: qq_source.extract_files(
                qq_number,
                output,
                ini_path=args.ini,
                userdata_path=args.userdata,
                should_stop=self._stop.is_set,
            ),
        )

    def register(self, ids, target="wechat"):
        """仅注册当前方向已显示的条目。"""
        with self._lock:
            files = self._files.get(target, {})
            keys = list(files) if ids is None else list(dict.fromkeys(ids))
            if not keys or any(key not in files for key in keys):
                return {"ok": False, "error": "请重新选择表情"}
            paths = [files[key]["path"] for key in keys]

        if target == "qq":
            return self._start(
                "register_qq",
                len(paths),
                lambda: import_images(
                    self._qq_bridge,
                    paths,
                    should_stop=self._stop.is_set,
                    on_progress=self._progress,
                    history=self._qq_history(),
                ),
            )

        def run():
            client = self._get_client()
            if client._request("GET", "").get("authenticated") is not True:
                return {"ok": False, "status": "login_required"}
            entries = []
            for path in paths:
                if self._stop.is_set():
                    return {"ok": False, "status": "cancelled"}
                if path.resolve() != path:
                    return {"ok": False, "status": "batch_file_changed"}
                entries.append(media.make_entry(path))
            return self._pipeline.register_api(
                client,
                entries=entries,
                on_progress=self._progress,
                should_stop=self._stop.is_set,
            )

        return self._start("register", len(paths), run)

    def task(self):
        """返回后台任务状态。"""
        with self._lock:
            return dict(self._status)

    def stop(self):
        """停止提交后续表情。"""
        self._stop.set()


def _desktop_html():
    template = Path(__file__).with_name("desktop.html").read_text(encoding="utf-8")
    # Inline the bundled assets so the WebView can use the same CSP and HTML entry point.
    for name in ("desktop.css", "desktop.js"):
        asset = Path(__file__).with_name(name).read_text(encoding="utf-8")
        template = template.replace(f"/* {name} */", asset, 1)
    return template


def launch(args):
    """使用 WebView2 打开应用，不监听额外 HTTP 端口。"""
    if os.name != "nt":
        print("桌面版需要 Windows 与 Microsoft Edge WebView2 Runtime")
        return 1
    api = Desktop(args)
    api._pipeline.work_dir.mkdir(parents=True, exist_ok=True)
    try:
        with registration_lock(api._pipeline.work_dir / "desktop.lock"):
            if not ensure_webview2():
                return 1
            import webview

            api._window = webview.create_window(
                "QQ & WX · 表情互传",
                html=_desktop_html(),
                js_api=api,
                width=1100,
                height=740,
                min_size=(800, 540),
                background_color="#edf2f1",
            )
            api._window.events.closed += api.stop
            webview.start(gui="edgechromium")
    except StickerApiError:
        print("桌面应用已运行")
        return 1
    finally:
        api._qq_bridge.close()
    return 0
