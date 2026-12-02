"""Build the Windows x64 portable ZIP from a Windows Python with the native wheel installed."""

import argparse
import hashlib
import importlib.metadata
from pathlib import Path
import shutil
import subprocess
import sys
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
NODE_VERSION = "24.16.0"
NODE_SHA256 = "edaca9bd58ec8e92037dac4e877d52f6b8f430b81c18b57e264b4e2fb111cd56"
APP_NAME = "WeChat-QQ-Sticker"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "node_zip", type=Path, help="Official Node.js 24.16.0 Windows x64 ZIP"
    )
    node_zip = parser.parse_args().node_zip
    with node_zip.open("rb") as source:
        if hashlib.file_digest(source, "sha256").hexdigest() != NODE_SHA256:
            parser.error("Node.js ZIP checksum mismatch")
    version = importlib.metadata.version("qq-wx-bridge")
    dist = ROOT / "dist"
    work = ROOT / "build"
    subprocess.run(
        [
            sys.executable,
            "-m",
            "PyInstaller",
            "--noconfirm",
            "--onedir",
            "--windowed",
            "--name",
            APP_NAME,
            "--distpath",
            str(dist),
            "--workpath",
            str(work),
            "--specpath",
            str(work),
            "--paths",
            str(ROOT),
            "--add-data",
            f"{ROOT / 'qq_wx_bridge' / 'desktop.html'};qq_wx_bridge",
            "--add-binary",
            f"{Path(sys.base_prefix) / 'python3.dll'};.",
            "--collect-all",
            "webview",
            "--collect-all",
            "_qqwx_native",
            "--hidden-import",
            "webview.platforms.winforms",
            "--hidden-import",
            "webview.platforms.edgechromium",
            "--copy-metadata",
            "Pillow",
            "--recursive-copy-metadata",
            "pywebview",
            "--copy-metadata",
            "qqwx_native",
            str(ROOT / "qq_wx_bridge" / "__main__.py"),
        ],
        cwd=ROOT,
        check=True,
    )
    app = dist / APP_NAME
    runtime = app / "runtime" / "qq"
    runtime.mkdir(parents=True, exist_ok=True)
    for name in ("worker.cjs", "host.cjs", "package.json", "package-lock.json"):
        shutil.copy2(ROOT / "qq_worker" / name, runtime / name)
    prefix = f"node-v{NODE_VERSION}-win-x64/"
    with ZipFile(node_zip) as source:
        for item in source.infolist():
            if not item.filename.startswith(prefix) or item.is_dir():
                continue
            name = item.filename.removeprefix(prefix)
            if name not in {"node.exe", "LICENSE"} and not name.startswith(
                "node_modules/npm/"
            ):
                continue
            dest = runtime / ("LICENSE.node" if name == "LICENSE" else name)
            dest.parent.mkdir(parents=True, exist_ok=True)
            with source.open(item) as data, dest.open("wb") as output:
                shutil.copyfileobj(data, output)
    for name in ("README.md", "LICENSE", "THIRD_PARTY_NOTICES.md"):
        shutil.copy2(ROOT / name, app / name)
    for name in ("LICENSE_PYTHON.txt", "LICENSE.txt", "LICENSE"):
        source = Path(sys.base_prefix) / name
        if source.is_file():
            shutil.copy2(source, app / "LICENSE.Python.txt")
            break
    zip_name = f"{APP_NAME}-v{version}-win-x64"
    archive = Path(shutil.make_archive(str(dist / zip_name), "zip", dist, APP_NAME))
    with archive.open("rb") as source:
        digest = hashlib.file_digest(source, "sha256").hexdigest()
    archive.with_suffix(".zip.sha256").write_text(
        f"{digest}  {archive.name}\n", encoding="ascii"
    )
    print(archive)


if __name__ == "__main__":
    main()
