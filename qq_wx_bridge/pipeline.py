"""原图导出和后台注册任务。"""

import json
import threading
from pathlib import Path

from . import media, qq_source, sticker_api


class Pipeline:
    """通过工作目录保存任务状态和注册记录。"""

    def __init__(self, work_dir=".bridge"):
        self.work_dir = Path(work_dir)
        self.state_path = self.work_dir / "state.json"
        self.cancel_path = self.work_dir / "cancel.flag"
        self._cancel = threading.Event()

    def _write_state(self, **updates):
        """原子更新任务状态。"""
        self.work_dir.mkdir(parents=True, exist_ok=True)
        state = {**self.load_state(), **updates}
        temp = self.state_path.with_suffix(".json.tmp")
        temp.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
        temp.replace(self.state_path)

    def load_state(self):
        """读取任务状态。"""
        try:
            return json.loads(self.state_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {"version": 1, "status": "idle", "stage": ""}

    def cancel(self):
        """请求停止当前阶段。"""
        self._cancel.set()
        self.work_dir.mkdir(parents=True, exist_ok=True)
        self.cancel_path.touch()

    def clear_cancel(self):
        """新任务开始前清除取消请求。"""
        self._cancel.clear()
        self.cancel_path.unlink(missing_ok=True)

    def should_stop(self):
        """检查本进程和其他进程发出的取消。"""
        return self._cancel.is_set() or self.cancel_path.exists()

    def prepare(self, qq_number, *, ini_path=None, userdata_path=None, output_dir=None):
        """导出 QQ 原图并保存注册清单。"""
        journal = self.work_dir / "sticker-api"
        journal.mkdir(parents=True, exist_ok=True)
        with sticker_api.registration_lock(journal / "register.lock"):
            self.clear_cancel()
            self._write_state(status="running", stage="extract", qq=str(qq_number))
            folder = Path(output_dir) if output_dir else self.work_dir / "run" / "batch"
            extract = qq_source.extract_files(
                qq_number,
                folder,
                ini_path=ini_path or qq_source.DEFAULT_INI_PATH,
                userdata_path=userdata_path,
                should_stop=self.should_stop,
            )
            if extract["cancelled"]:
                self._write_state(status="cancelled")
                return {"ok": False, "status": "cancelled", "extract": extract}
            batch = media.write_batch(extract["paths"], folder)
            self._write_state(
                status="prepared", stage="prepared", total=len(batch["entries"])
            )
            return {
                "ok": True,
                "status": "prepared",
                "batch": batch,
                "extract": extract,
            }

    def register_api(
        self,
        client,
        *,
        batch_dir=None,
        entries=None,
        count=None,
        on_progress=None,
        should_stop=None,
    ):
        """按清单或桌面选择注册原图。"""
        if count is not None and count < 1:
            return {"ok": False, "status": "invalid_count"}
        if entries is None:
            folder = Path(batch_dir) if batch_dir else self.work_dir / "run" / "batch"
            try:
                manifest = json.loads(
                    (folder / "manifest.json").read_text(encoding="utf-8")
                )
                entries = manifest["entries"]
                if manifest.get("cancelled") or not isinstance(entries, list):
                    raise ValueError
            except (OSError, ValueError, KeyError, TypeError):
                return {"ok": False, "status": "invalid_batch"}
        entries = entries[:count]
        if not entries:
            return {"ok": False, "status": "empty_batch"}
        journal = self.work_dir / "sticker-api"
        try:
            journal.mkdir(parents=True, exist_ok=True)
            with sticker_api.registration_lock(journal / "register.lock"):
                return self._register_entries(
                    client, journal, entries, on_progress, should_stop
                )
        except sticker_api.StickerApiError as exc:
            return {"ok": False, "status": str(exc)}
        except OSError:
            return {"ok": False, "status": "work_dir_error"}

    def _register_entries(self, client, journal, entries, on_progress, external_stop):
        """跳过确定不支持的原图，遇到无法确认的任务时暂停。"""
        self.clear_cancel()

        def should_stop():
            return self.should_stop() or (external_stop is not None and external_stop())

        self._write_state(
            status="running", stage="register_api", total=len(entries), done=0
        )
        results = []
        status = "done"
        done = 0
        for index, entry in enumerate(entries, 1):
            if should_stop():
                status = "cancelled"
                break
            item = {"index": index, "ok": False}
            try:
                item["name"] = Path(entry["path"]).name
                record = client.register_image(
                    entry["path"], entry["sha256"], journal, should_stop
                )
                item.update(record, ok=True)
                done += 1
            except sticker_api.StickerApiError as exc:
                reason = str(exc)
                item["error"] = reason
                if reason == "cancelled":
                    status = "cancelled"
                elif reason in (
                    "image_source_too_large",
                    "image_format_unsupported",
                    "batch_file_changed",
                ) or reason.startswith("preparation_rejected:"):
                    status = "partial"
                else:
                    status = "paused"
            except (OSError, ValueError, KeyError, TypeError):
                status = "paused"
                item["error"] = "batch_or_journal_error"
            results.append(item)
            self._write_state(done=done, processed=index)
            if on_progress:
                on_progress(index, done, item)
            if status in ("paused", "cancelled"):
                break
        result = {
            "ok": status == "done",
            "status": status,
            "total": len(entries),
            "done": done,
            "results": results,
        }
        self._write_state(status=status, register_api=result)
        return result
