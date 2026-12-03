"""Talk to the local QQ protocol process and confirm favorites by rereading the list."""

import hashlib
import json
import os
import queue
import re
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from PIL import Image

from .sticker_api import MAX_SOURCE_BYTES, StickerApiError


class QQBridge:
    def __init__(self, runtime, state):
        self.runtime = Path(runtime).resolve()
        self.state = Path(state).resolve()
        self._lock = threading.Lock()
        self._process = None
        self._replies = None
        self._number = 0
        self._closed = False

    @staticmethod
    def _read(process, replies):
        try:
            while line := process.stdout.readline(4 * 1024 * 1024 + 1):
                if len(line) > 4 * 1024 * 1024 or not line.endswith(b"\n"):
                    break
                replies.put(json.loads(line))
        except (OSError, ValueError):
            pass
        finally:
            replies.put(None)

    def _start(self):
        node = self.runtime / ("node.exe" if os.name == "nt" else "node")
        worker = self.runtime / "worker.cjs"
        if not node.is_file() or not worker.is_file():
            raise StickerApiError("qq_runtime_missing")
        env = os.environ.copy()
        env.pop("AUTH_TOKEN", None)
        env.pop("NODE_OPTIONS", None)
        env.pop("NODE_PATH", None)
        env["QQWX_QQ_STATE_DIR"] = str(self.state)
        self._process = subprocess.Popen(
            [str(node), str(worker)],
            cwd=self.runtime,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        self._replies = queue.SimpleQueue()
        threading.Thread(
            target=self._read, args=(self._process, self._replies), daemon=True
        ).start()

    def _shutdown(self):
        process, self._process = self._process, None
        if process is None:
            return
        try:
            process.stdin.close()
            try:
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=1)
        except (OSError, subprocess.TimeoutExpired):
            pass
        finally:
            process.stdout.close()

    def close(self):
        self._closed = True
        # Closing the input also stops the worker while a reply is pending.
        process = self._process
        if process is not None:
            try:
                process.stdin.close()
            except OSError:
                pass
        with self._lock:
            self._shutdown()

    def request(self, method, params=None, timeout=25):
        with self._lock:
            if self._closed:
                raise StickerApiError("qq_disconnected")
            if self._process is None or self._process.poll() is not None:
                self._shutdown()
                self._start()
            self._number += 1
            request = {"id": self._number, "method": method, "params": params or {}}
            try:
                self._process.stdin.write(json.dumps(request).encode("ascii") + b"\n")
                self._process.stdin.flush()
                reply = self._replies.get(timeout=timeout)
            except (OSError, ValueError, queue.Empty) as error:
                self._shutdown()
                code = (
                    "qq_timeout"
                    if isinstance(error, queue.Empty)
                    else "qq_disconnected"
                )
                raise StickerApiError(code) from None
            if not isinstance(reply, dict) or reply.get("id") != self._number:
                self._shutdown()
                raise StickerApiError("qq_disconnected")
            result = reply.get("result")
            if isinstance(result, dict):
                return result
            error = reply.get("error")
            code = error.get("code") if isinstance(error, dict) else None
            raise StickerApiError(
                code if isinstance(code, str) else "qq_invalid_response"
            )

    def login(self, start=False, known_qr=None):
        if not start and self._process is None:
            return {"state": "idle"}
        return self.request("login", {"start": bool(start), "knownQr": known_qr})

    def connection(self):
        if self._process is None:
            return {"state": "idle"}
        status = self.request("login", {"statusOnly": True})
        return {key: status[key] for key in ("state", "code", "account") if key in status}


def _collection(client):
    items = client.request("list").get("items")
    if not isinstance(items, list) or not all(isinstance(item, dict) for item in items):
        raise StickerApiError("qq_invalid_response")
    digests = {
        item["md5"].lower()
        for item in items
        if isinstance(item.get("md5"), str)
        and re.fullmatch(r"[0-9a-fA-F]{32}", item["md5"])
    }
    ids = {
        item["emojiId"]
        for item in items
        if isinstance(item.get("emojiId"), str) and item["emojiId"]
    }
    return digests, ids


def _stage(path, directory):
    if path.resolve(strict=True) != path or not path.is_file():
        raise StickerApiError("batch_file_changed")
    with path.open("rb") as file:
        data = file.read(MAX_SOURCE_BYTES + 1)
    if len(data) > MAX_SOURCE_BYTES:
        raise StickerApiError("image_source_too_large")
    if data.startswith(b"wxgf"):
        raise StickerApiError("qq_image_unsupported")
    staged = Path(directory) / "source"
    staged.write_bytes(data)
    extension = {"PNG": ".png", "GIF": ".gif", "JPEG": ".jpg", "WEBP": ".webp"}
    try:
        with Image.open(staged) as image:
            suffix = extension.get(image.format)
            if not suffix:
                raise StickerApiError("qq_image_unsupported")
            image.verify()
    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError):
        raise StickerApiError("qq_image_unsupported") from None
    return (
        staged.rename(staged.with_suffix(suffix)),
        hashlib.md5(data).hexdigest(),
        hashlib.sha256(data).hexdigest(),
    )


def import_images(
    client, paths, *, should_stop, on_progress, history=None, delays=(0, 0.8, 1.6)
):
    """Submit original bytes in sequence and pause when a write cannot be confirmed."""
    if should_stop():
        return {
            "ok": False,
            "status": "cancelled",
            "total": len(paths),
            "done": 0,
            "results": [],
        }
    try:
        digests, known_ids = _collection(client)
    except StickerApiError as error:
        return {
            "ok": False,
            "status": "paused",
            "error": str(error),
            "total": len(paths),
            "done": 0,
            "results": [],
        }
    done = 0
    results = []
    status = "done"
    with tempfile.TemporaryDirectory(prefix="qqwx-favorites-") as directory:
        for index, path in enumerate(paths, 1):
            if should_stop():
                status = "cancelled"
                break
            item = {"index": index, "name": path.name, "ok": False}
            staged = None
            receipt = None
            submitted = False
            try:
                staged, digest, content_hash = _stage(path, directory)
                receipt = history / content_hash if history is not None else None
                if digest in digests or (receipt is not None and receipt.is_file()):
                    item.update(ok=True, status="already_exists")
                elif should_stop():
                    status = "cancelled"
                    break
                else:
                    submitted = True
                    reply = client.request("add", {"path": str(staged)}, timeout=90)
                    if reply.get("ok") is not True:
                        raise StickerApiError("qq_add_unconfirmed")
                    for delay in delays:
                        time.sleep(delay)
                        observed, ids = _collection(client)
                        emoji_id = reply.get("emojiId")
                        if digest in observed or (
                            isinstance(emoji_id, str) and emoji_id in ids
                        ):
                            status_code = (
                                "already_exists" if emoji_id in known_ids else "added"
                            )
                            known_ids.update(ids)
                            digests.update(observed)
                            digests.add(digest)
                            item.update(ok=True, status=status_code)
                            break
                    if not item["ok"]:
                        raise StickerApiError("qq_add_unconfirmed")
            except (OSError, StickerApiError) as error:
                code = (
                    str(error)
                    if isinstance(error, StickerApiError)
                    else "qq_file_error"
                )
                if submitted and code != "qq_add_rejected":
                    code = "qq_add_unconfirmed"
                    status = "paused"
                item["error"] = code
            finally:
                if staged is not None:
                    staged.unlink(missing_ok=True)
            if item["ok"] and receipt is not None:
                try:
                    if not receipt.is_file():
                        receipt.parent.mkdir(parents=True, exist_ok=True)
                        receipt.touch(exist_ok=True)
                except OSError:
                    item.update(ok=False, error="import_history_error")
                    status = "paused"
            done += item["ok"]
            results.append(item)
            on_progress(index, done, item)
            if status == "paused":
                break
    if status == "done" and done != len(paths):
        status = "partial"
    return {
        "ok": status == "done",
        "status": status,
        "total": len(paths),
        "done": done,
        "results": results,
    }
