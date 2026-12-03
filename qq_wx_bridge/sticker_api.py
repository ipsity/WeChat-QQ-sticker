"""准备和注册微信表情，保留逐图任务记录。"""

import hashlib
import json
import os
import re
import struct
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

from .qq_source import image_format

_IMAGE_TYPES = {
    ".jpg": "image/jpeg",
    ".png": "image/png",
    ".gif": "image/gif",
    ".webp": "image/webp",
}
MAX_SOURCE_BYTES = 16 * 1024 * 1024
_MAX_STICKER_BYTES = 1024 * 1024
_ACCEPTED = ("accepted", "reconciled_noop")
_PREPARATION_REJECTIONS = {
    "sticker_input_unsupported",
    "sticker_adjustment_required",
    "sticker_output_size_limit",
    "sticker_decoded_size_limit",
    "sticker_frame_limit",
    "image_format_unsupported",
    "sticker_source_size_limit",
}


class StickerApiError(RuntimeError):
    """表情任务无法继续。"""


@contextmanager
def registration_lock(path):
    """同一工作目录内只允许一个注册进程写入进度。"""
    with path.open("a+b") as lock:
        try:
            if os.name == "nt":
                import msvcrt

                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise StickerApiError("registration_busy") from exc
        yield


def _validate_account(account):
    if not account or not re.fullmatch(r"[A-Za-z0-9_-]+", account):
        raise StickerApiError("invalid_account_id")


def _validate_wait(wait):
    if not 0 < wait <= 3600:
        raise StickerApiError("invalid_wait")


class _StickerOperations:
    def _journal_key(self, digest):
        return hashlib.sha256(f"{self.journal_namespace}:{digest}".encode()).hexdigest()

    def imported(self, journal_dir, digest):
        path = journal_dir / f"{self._journal_key(digest)}.json"
        try:
            saved = json.loads(path.read_text(encoding="utf-8"))
            return isinstance(saved, dict) and self._confirmed(saved)
        except (OSError, ValueError):
            return False

    @staticmethod
    def _confirmed(saved):
        # Older journals only released the upload after both confirmation checks.
        return isinstance(saved.get("job_id"), str) and (
            saved.get("server_acceptance") in _ACCEPTED
            or saved.get("upload_released") is True
        )

    def _upload(self, data, extension):
        """上传单张原图，返回上传编号。"""
        boundary = uuid.uuid4().hex
        head = (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="file"; filename="sticker{extension}"\r\n'
            f"Content-Type: {_IMAGE_TYPES[extension]}\r\n\r\n"
        ).encode()
        body = head + data + f"\r\n--{boundary}--\r\n".encode()
        response = self._request(
            "POST",
            "/uploads",
            body=body,
            mime=f"multipart/form-data; boundary={boundary}",
        )
        return self._id(response)

    @staticmethod
    def _id(response):
        """校验将用于 URL 路径的服务端编号。"""
        value = response.get("id")
        if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", value):
            raise StickerApiError("invalid_daemon_id")
        return value

    def _wait_job(self, endpoint, should_stop):
        """轮询任务到达可用状态或明确停止。"""
        deadline = time.monotonic() + self.wait
        while True:
            if should_stop():
                raise StickerApiError("cancelled")
            job = self._request("GET", endpoint)
            state = job.get("state")
            if state == "available":
                return job
            if state not in ("queued", "running"):
                if state in (
                    "failed",
                    "cancelled",
                    "unsupported",
                    "needs_review",
                    "unavailable",
                ):
                    detail = job.get("reason")
                    if isinstance(detail, str) and re.fullmatch(
                        r"[a-z0-9_]{1,100}", detail
                    ):
                        raise StickerApiError(f"job_{state}:{detail}")
                    raise StickerApiError(f"job_{state}")
                raise StickerApiError("invalid_job_state")
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise StickerApiError("job_wait_timeout")
            time.sleep(min(0.5, remaining))

    def register_image(self, path, sha256, journal_dir, should_stop):
        """上传原图并复用已提交的注册任务。"""
        with Path(path).open("rb") as source:
            data = source.read(MAX_SOURCE_BYTES + 1)
        if len(data) > MAX_SOURCE_BYTES:
            raise StickerApiError("image_source_too_large")
        extension = image_format(data[:16])
        if extension not in _IMAGE_TYPES:
            raise StickerApiError("image_format_unsupported")
        if hashlib.sha256(data).hexdigest() != sha256:
            raise StickerApiError("batch_file_changed")

        key = self._journal_key(sha256)
        path = journal_dir / f"{key}.json"
        try:
            saved = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            saved = {}
        if not isinstance(saved, dict):
            raise StickerApiError("invalid_registration_journal")

        def checkpoint(**updates):
            """原子保存每个接口返回的编号。"""
            saved.update(updates)
            temp = path.with_suffix(".tmp")
            temp.write_text(json.dumps(saved), encoding="utf-8")
            temp.replace(path)

        if should_stop():
            raise StickerApiError("cancelled")
        if self._confirmed(saved):
            return {"job_id": saved["job_id"], "status": "already_exists"}
        if "source_id" not in saved:
            if (
                extension == ".gif"
                and len(data) > _MAX_STICKER_BYTES
                and max(struct.unpack_from("<HH", data, 6)) <= 1024
            ):
                # fit 不会重编码尺寸合规的原始 GIF。
                raise StickerApiError("preparation_rejected:sticker_output_size_limit")
            checkpoint(source_id=self._upload(data, extension), fit=True)
        source_id = self._id({"id": saved["source_id"]})
        if "preparation_id" not in saved:
            options = {"fit": True} if saved.get("fit") else {}
            job = self._request(
                "POST",
                "/sticker-preparations",
                payload={"sourceId": source_id, **options},
                key=f"qqwx-prepare-{key}",
            )
            checkpoint(preparation_id=self._id(job))
        preparation_id = self._id({"id": saved["preparation_id"]})
        if "job_id" not in saved:
            if not saved.get("registration_submitted"):
                try:
                    self._wait_job(
                        f"/sticker-preparations/{preparation_id}", should_stop
                    )
                except StickerApiError as exc:
                    reason = str(exc).partition(":")[2]
                    if reason in _PREPARATION_REJECTIONS:
                        raise StickerApiError(
                            f"preparation_rejected:{reason}"
                        ) from None
                    raise
                if should_stop():
                    raise StickerApiError("cancelled")
                checkpoint(registration_submitted=True)
            job = self._request(
                "POST",
                "/custom-stickers",
                payload={
                    "source": {"kind": "prepared", "preparationId": preparation_id}
                },
                key=f"qqwx-register-{key}",
            )
            checkpoint(job_id=self._id(job))
        job_id = self._id({"id": saved["job_id"]})
        job = self._wait_job(f"/jobs/{job_id}", should_stop)
        result = job.get("result")
        if not isinstance(result, dict) or result.get("profileWriteback") != "complete":
            raise StickerApiError("registration_unconfirmed")
        acceptance = result.get("serverAcceptance")
        if acceptance not in _ACCEPTED:
            raise StickerApiError("registration_unconfirmed")
        checkpoint(server_acceptance=acceptance)
        record = {"job_id": job_id, "server_acceptance": acceptance}
        if not saved.get("upload_released"):
            try:
                self._request("DELETE", f"/uploads/{source_id}")
                checkpoint(upload_released=True)
            except StickerApiError as exc:
                record["cleanup_error"] = str(exc)
        return record


class EmbeddedStickerApi(_StickerOperations):
    def __init__(self, account, data_dir, wait=120):
        """加载随应用安装的核心，使用独立账号资料。"""
        _validate_account(account)
        _validate_wait(wait)
        try:
            from _qqwx_native import Backend
        except ImportError:
            raise StickerApiError("native_backend_unavailable") from None
        data_dir = Path(data_dir).resolve()
        self.wait = wait
        self._prefix = f"/v1/accounts/{account}"
        self.journal_namespace = f"embedded:{data_dir}:{account}"
        try:
            self._backend = Backend(str(data_dir), account)
        except RuntimeError as exc:
            raise StickerApiError(str(exc)) from None

    def _request(
        self,
        method,
        route,
        *,
        payload=None,
        body=None,
        mime=None,
        key=None,
        max_bytes=None,
    ):
        """在进程内分发请求并复用上游接口的状态和错误语义。"""
        if payload is not None:
            body = json.dumps(payload).encode()
            mime = "application/json"
        try:
            status, data = self._backend.request(
                method,
                self._prefix + route,
                body or b"",
                mime,
                key,
                16 * 1024 * 1024 if max_bytes is None else max_bytes,
            )
        except RuntimeError as exc:
            raise StickerApiError(str(exc)) from None
        if status == 503:
            # Keep stable server codes while leaving request IDs and raw bodies out of the UI.
            stage = route.lstrip("/").split("/", 1)[0].partition("?")[0] or "account"
            try:
                reason = json.loads(data)["error"]["code"]
            except (ValueError, KeyError, TypeError):
                reason = None
            if isinstance(reason, str) and re.fullmatch(r"[a-z0-9_]{1,100}", reason):
                raise StickerApiError(f"http_503:{stage}:{reason}")
            raise StickerApiError(f"http_503:{stage}")
        if not 200 <= status < 300:
            raise StickerApiError(f"http_{status}")
        if max_bytes is not None:
            return data
        try:
            result = json.loads(data)
        except ValueError:
            raise StickerApiError("invalid_daemon_response") from None
        if not isinstance(result, dict):
            raise StickerApiError("invalid_daemon_response")
        return result


def make_client(args):
    """加载微信扩展，使用独立账号资料。"""
    wait = getattr(args, "wait", 120)
    default_dir = (
        Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "share")
        / "QQ-WX-Bridge"
        / "wechat-embedded"
    )
    return EmbeddedStickerApi(args.account, args.wechat_data_dir or default_dir, wait)
