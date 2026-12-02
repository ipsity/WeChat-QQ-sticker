"""QQNT 本地收藏表情源。

本模块改编自 OhMyMeme 的 src/qqnt_extract.py。QQNT 的缓存文件名不可靠，
所以复制后按文件头修正扩展名；不会修改 QQ 数据目录。
"""

from __future__ import annotations

import configparser
import hashlib
import os
import shutil
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Callable, Iterable

DEFAULT_INI_PATH = Path(r"C:\Users\Public\Documents\Tencent\QQ\UserDataInfo.ini")

_SIGNATURES = {
    ".jpg": (b"\xff\xd8\xff",),
    ".png": (b"\x89PNG\r\n\x1a\n",),
    ".gif": (b"GIF87a", b"GIF89a"),
    ".bmp": (b"BM",),
    ".webp": (b"RIFF",),
    ".tiff": (b"II*\x00", b"MM\x00*"),
    ".ico": (b"\x00\x00\x01\x00", b"\x00\x00\x02\x00"),
}


def _decode_ini(path: Path) -> str | None:
    """找到能读取 QQNT 配置节的编码。"""
    try:
        data = path.read_bytes()
    except OSError:
        return None
    for encoding in ("utf-8-sig", "utf-8", "utf-16", "gb18030", "gbk"):
        try:
            text = data.decode(encoding)
        except (UnicodeDecodeError, LookupError):
            continue
        if "[UserDataSet]" in text:
            return encoding
    return None


def get_userdata_save_path(
    ini_path: str | os.PathLike[str] = DEFAULT_INI_PATH,
) -> Path | None:
    """从 UserDataInfo.ini 读取 QQNT 用户数据目录。"""
    path = Path(ini_path)
    encoding = _decode_ini(path)
    if not encoding:
        return None
    parser = configparser.ConfigParser()
    try:
        parser.read(path, encoding=encoding)
        value = parser.get("UserDataSet", "UserDataSavePath", fallback="").strip()
    except (configparser.Error, OSError):
        return None
    return Path(value) if value else None


def emoji_dir(userdata_path: Path, qq_number: str) -> Path:
    """返回指定 QQ 账号的收藏表情目录。"""
    return (
        userdata_path
        / str(qq_number)
        / "nt_qq"
        / "nt_data"
        / "Emoji"
        / "personal_emoji"
        / "Ori"
    )


def list_accounts(
    ini_path: str | os.PathLike[str] = DEFAULT_INI_PATH,
    userdata_path: str | os.PathLike[str] | None = None,
) -> list[dict]:
    """列出存在收藏表情目录的 QQ 账号。"""
    root = Path(userdata_path) if userdata_path else get_userdata_save_path(ini_path)
    if not root or not root.is_dir():
        return []
    result = []
    try:
        entries = sorted(root.iterdir(), key=lambda item: item.name)
    except OSError:
        return []
    for entry in entries:
        if not entry.is_dir() or not entry.name.isdigit():
            continue
        source = emoji_dir(root, entry.name)
        if not source.is_dir():
            continue
        try:
            count = sum(1 for item in source.iterdir() if item.is_file())
        except OSError:
            count = 0
        result.append({"qq": entry.name, "path": str(source), "count": count})
    return result


def find_account(
    qq_number: str,
    ini_path: str | os.PathLike[str] = DEFAULT_INI_PATH,
    userdata_path: str | os.PathLike[str] | None = None,
) -> Path:
    """定位账号的收藏目录，找不到时抛出明确错误。"""
    if not str(qq_number).isascii() or not str(qq_number).isdigit():
        raise ValueError("QQ 账号必须是数字")
    root = Path(userdata_path) if userdata_path else get_userdata_save_path(ini_path)
    if not root:
        raise FileNotFoundError(f"无法读取 QQNT 用户数据目录: {ini_path}")
    source = emoji_dir(root, str(qq_number))
    if not source.is_dir():
        raise FileNotFoundError(f"未找到 QQ {qq_number} 的收藏表情目录: {source}")
    return source


def image_format(header):
    """按魔数返回真实扩展名。"""
    for extension, signatures in _SIGNATURES.items():
        if not any(header.startswith(signature) for signature in signatures):
            continue
        if extension == ".webp" and header[8:12] != b"WEBP":
            continue
        return extension
    return None


def detect_extension(path: Path) -> str | None:
    """读取文件头，无需载入整张图。"""
    try:
        with path.open("rb") as stream:
            return image_format(stream.read(16))
    except OSError:
        return None


def copy_original(source, target):
    """复用同名同内容文件，遇到冲突时保留双方原图。"""
    index = 1
    candidate = target
    temporary = None
    try:
        while True:
            if candidate.is_file() and not candidate.is_symlink():
                if sha256_file(candidate) == sha256_file(source):
                    return candidate, False
            if not candidate.exists() and not candidate.is_symlink():
                if temporary is None:
                    with NamedTemporaryFile(
                        dir=target.parent, suffix=".tmp", delete=False
                    ) as output:
                        temporary = Path(output.name)
                        with source.open("rb") as stream:
                            shutil.copyfileobj(stream, output)
                try:
                    if os.name == "nt":
                        temporary.rename(candidate)
                    else:
                        os.link(temporary, candidate)
                    return candidate, True
                except FileExistsError:
                    continue
            index += 1
            candidate = target.with_stem(f"{target.stem} ({index})")
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _safe_name(name: str) -> str:
    """清理复制结果文件名中的路径分隔符。"""
    cleaned = name.replace("/", "_").replace("\\", "_").strip()
    return cleaned or "sticker"


def iter_source_files(source: Path) -> Iterable[Path]:
    """按文件名稳定遍历收藏目录中的文件。"""
    try:
        return (
            item
            for item in sorted(source.iterdir(), key=lambda item: item.name)
            if item.is_file()
        )
    except OSError:
        return ()


def sha256_file(path: Path) -> str:
    """计算文件 SHA-256。"""
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def extract_files(
    qq_number: str,
    output_dir: str | os.PathLike[str],
    *,
    ini_path: str | os.PathLike[str] = DEFAULT_INI_PATH,
    userdata_path: str | os.PathLike[str] | None = None,
    should_stop: Callable[[], bool] | None = None,
    on_progress: Callable[[int, int, Path, Path], None] | None = None,
) -> dict:
    """复制 QQ 收藏表情到中转目录并修正扩展名。"""
    source = find_account(qq_number, ini_path, userdata_path)
    target = Path(output_dir).resolve()
    qq_root = source.parents[5].resolve()
    if target.is_relative_to(qq_root) or target.is_relative_to(source.resolve()):
        raise ValueError("请选择 QQ 用户数据目录之外的输出文件夹")
    target.mkdir(parents=True, exist_ok=True)
    files = list(iter_source_files(source))
    copied = 0
    reused = 0
    skipped = 0
    paths = []
    failed = []
    for index, source_file in enumerate(files, 1):
        if should_stop and should_stop():
            break
        extension = detect_extension(source_file)
        if not extension:
            skipped += 1
            continue
        destination = target / (_safe_name(source_file.stem) + extension)
        try:
            destination, created = copy_original(source_file, destination)
        except OSError as error:
            failed.append({"source": str(source_file), "error": str(error)})
            continue
        copied += created
        reused += not created
        paths.append(str(destination))
        if on_progress:
            on_progress(index, len(files), source_file, destination)
    return {
        "source": str(source),
        "output": str(target),
        "total": len(files),
        "copied": copied,
        "reused": reused,
        "paths": paths,
        "skipped": skipped,
        "failed": failed,
        "cancelled": bool(should_stop and should_stop()),
    }
