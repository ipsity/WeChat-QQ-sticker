"""Download the signed-in WeChat account's favorite stickers as original files."""

import uuid
from pathlib import Path
from tempfile import TemporaryDirectory

from .qq_source import copy_original
from .sticker_api import MAX_SOURCE_BYTES, StickerApiError


def _detect_image_ext(data):
    # Adapted from OhMyMeme src/wechat_probe.py (GPL-3.0).
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if data.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return ".gif"
    if data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        return ".webp"
    if data.startswith(b"BM"):
        return ".bmp"
    if data.startswith(b"wxgf"):
        return ".wxgf"
    return ""


def export_saved(client, output_dir, *, should_stop=None, on_progress=None):
    """Save original media without transcoding and retain downloaded files on cancellation."""
    should_stop = should_stop or (lambda: False)
    if client._request("GET", "").get("authenticated") is not True:
        raise StickerApiError("login_required")
    items = client._request("GET", "/custom-stickers").get("items")
    if not isinstance(items, list):
        raise StickerApiError("invalid_wechat_response")
    output = Path(output_dir).resolve()
    output.mkdir(parents=True, exist_ok=True)
    files, skipped = [], []
    cancelled = False
    with TemporaryDirectory() as temporary:
        source = Path(temporary) / "sticker"
        for index, item in enumerate(items, 1):
            if should_stop():
                cancelled = True
                break
            sticker_id = None
            try:
                if not isinstance(item, dict):
                    raise StickerApiError("invalid_wechat_response")
                sticker_id = client._id(item)
                asset = item.get("original")
                if not isinstance(asset, dict) or not asset.get("id"):
                    job = client._request(
                        "POST",
                        "/sticker-downloads",
                        payload={"stickerId": sticker_id},
                        key=f"qqwx-download-{uuid.uuid4()}",
                    )
                    client._wait_job(f"/jobs/{client._id(job)}", should_stop)
                    sticker = client._request("GET", f"/custom-stickers/{sticker_id}")
                    asset = sticker.get("original")
                if should_stop():
                    cancelled = True
                    break
                asset_id = client._id(asset if isinstance(asset, dict) else {})
                data = client._request(
                    "GET", f"/media/{asset_id}/content", max_bytes=MAX_SOURCE_BYTES
                )
                extension = _detect_image_ext(data)
                if not extension:
                    raise StickerApiError("image_format_unsupported")
                source.write_bytes(data)
                path, _ = copy_original(source, output / f"{sticker_id}{extension}")
                files.append(str(path))
            except StickerApiError as error:
                if should_stop():
                    cancelled = True
                    break
                skipped.append({"id": sticker_id, "index": index, "reason": str(error)})
            if on_progress:
                on_progress(index, len(files), {"total": len(items)})
    return {
        "ok": not skipped and not cancelled,
        "cancelled": cancelled,
        "total": len(items),
        "exported": len(files),
        "files": files,
        "skipped": skipped,
    }
