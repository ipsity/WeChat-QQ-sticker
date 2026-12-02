"""原图清单与文件夹扫描。"""

import json
import os
from pathlib import Path

from .qq_source import detect_extension, sha256_file


def scan_images(folder, *, include_wxgf=False):
    """递归扫描注册目录，目录链接不参与遍历。"""
    root = Path(folder).resolve()
    for current, directories, files in os.walk(root):
        current_path = Path(current)
        directories[:] = sorted(
            (
                name
                for name in directories
                if (current_path / name).resolve() == current_path / name
            ),
            key=str.casefold,
        )
        for name in sorted(files, key=str.casefold):
            path = current_path / name
            if (
                path.suffix != ".tmp"
                and not path.is_symlink()
                and path.is_file()
                and (
                    detect_extension(path) or (include_wxgf and path.suffix == ".wxgf")
                )
            ):
                yield path


def make_entry(path):
    """为原图生成可验证的注册记录。"""
    path = Path(path).resolve()
    return {
        "path": str(path),
        "sha256": sha256_file(path),
        "bytes": path.stat().st_size,
    }


def write_batch(paths, output_dir):
    """原子保存批次清单，兼容原有 manifest 的条目格式。"""
    output = Path(output_dir).resolve()
    output.mkdir(parents=True, exist_ok=True)
    entries = [make_entry(path) for path in paths]
    data = {"version": 2, "output_dir": str(output), "entries": entries}
    temp = output / "manifest.json.tmp"
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    temp.replace(output / "manifest.json")
    return data
