"""Build the Windows x64 portable ZIP from a Windows Python with the native wheel installed."""

import argparse
import hashlib
import importlib.metadata
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from urllib.request import urlopen
from zipfile import ZipFile

from PyInstaller.utils.hooks import copy_metadata

ROOT = Path(__file__).resolve().parents[1]
NODE_VERSION = "24.16.0"
NODE_SHA256 = "edaca9bd58ec8e92037dac4e877d52f6b8f430b81c18b57e264b4e2fb111cd56"
APP_NAME = "WeChat-QQ-Sticker"
WEBVIEW2_INSTALLER = "MicrosoftEdgeWebview2Setup.exe"
WEBVIEW2_URL = "https://go.microsoft.com/fwlink/p/?LinkId=2124703"
PYTHON_METADATA = {"Pillow": False, "pywebview": True, "qqwx_native": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "node_zip", type=Path, help="Official Node.js 24.16.0 Windows x64 ZIP"
    )
    parser.add_argument(
        "--webview2-installer", type=Path, help="Use a local Microsoft WebView2 bootstrapper"
    )
    args = parser.parse_args()
    node_zip = args.node_zip
    with node_zip.open("rb") as source:
        if hashlib.file_digest(source, "sha256").hexdigest() != NODE_SHA256:
            parser.error("Node.js ZIP checksum mismatch")
    version = importlib.metadata.version("qq-wx-bridge")
    dist = ROOT / "dist"
    work = ROOT / "build"
    work.mkdir(exist_ok=True)
    dist.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="release-", dir=work) as temporary:
        staging = Path(temporary)
        installer = stage_webview2(staging, args.webview2_installer)
        archive = build_release(node_zip, installer, staging, version)
        archive = archive.replace(dist / archive.name)
    with archive.open("rb") as source:
        digest = hashlib.file_digest(source, "sha256").hexdigest()
    archive.with_suffix(".zip.sha256").write_text(
        f"{digest}  {archive.name}\n", encoding="ascii"
    )
    print(archive)


def stage_webview2(staging, local_installer):
    installer = staging / WEBVIEW2_INSTALLER
    if local_installer:
        shutil.copy2(local_installer, installer)
    else:
        with urlopen(WEBVIEW2_URL, timeout=60) as source, installer.open("wb") as dest:
            shutil.copyfileobj(source, dest)
    subprocess.run(
        [
            "powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
            f"$sig = Get-AuthenticodeSignature -LiteralPath ./{installer.name}; "
            "if ($sig.Status -ne 'Valid' -or "
            "$sig.SignerCertificate.GetNameInfo('SimpleName', $false) -ne 'Microsoft Corporation') "
            "{ throw 'Microsoft WebView2 bootstrapper signature check failed' }",
        ],
        cwd=staging,
        check=True,
    )
    return installer


def build_release(node_zip, installer, staging, version):
    app = staging / APP_NAME
    # .NET Framework may reject loose managed DLLs marked as Internet downloads.
    # Onefile extracts these dependencies locally at startup without that mark.
    metadata_args = [
        arg
        for name, recursive in PYTHON_METADATA.items()
        for arg in ("--recursive-copy-metadata" if recursive else "--copy-metadata", name)
    ]
    desktop_assets = [
        arg
        for name in ("desktop.html", "desktop.css", "desktop.js")
        for arg in ("--add-data", f"{ROOT / 'qq_wx_bridge' / name};qq_wx_bridge")
    ]
    subprocess.run(
        [
            sys.executable,
            "-m",
            "PyInstaller",
            "--noconfirm",
            "--onefile",
            "--windowed",
            "--name",
            APP_NAME,
            "--distpath",
            str(app),
            "--workpath",
            str(staging / "work"),
            "--specpath",
            str(staging),
            "--paths",
            str(ROOT),
            *desktop_assets,
            "--add-data",
            f"{installer};.",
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
            *metadata_args,
            str(ROOT / "qq_wx_bridge" / "__main__.py"),
        ],
        cwd=ROOT,
        check=True,
    )
    stage_qq_runtime(node_zip, app / "runtime" / "qq", staging / "node-tools")
    for name in ("README.md", "LICENSE", "THIRD_PARTY_NOTICES.md"):
        shutil.copy2(ROOT / name, app / name)
    for name in ("LICENSE_PYTHON.txt", "LICENSE.txt", "LICENSE"):
        source = Path(sys.base_prefix) / name
        if source.is_file():
            shutil.copy2(source, app / "LICENSE.Python.txt")
            break
    for name, recursive in PYTHON_METADATA.items():
        for source, destination in copy_metadata(name, recursive=recursive):
            shutil.copytree(
                source, app / "licenses" / "python" / destination, dirs_exist_ok=True
            )
    zip_name = f"{APP_NAME}-v{version}-win-x64"
    return Path(shutil.make_archive(str(staging / zip_name), "zip", staging, APP_NAME))


def stage_qq_runtime(node_zip, runtime, tools):
    runtime.mkdir(parents=True)
    for name in ("worker.cjs", "host.cjs", "package.json", "package-lock.json"):
        shutil.copy2(ROOT / "qq_worker" / name, runtime / name)
    prefix = f"node-v{NODE_VERSION}-win-x64/"
    with ZipFile(node_zip) as source:
        for item in source.infolist():
            if not item.filename.startswith(prefix) or item.is_dir():
                continue
            name = item.filename.removeprefix(prefix)
            if name == "node.exe":
                dest = runtime / name
            elif name == "LICENSE":
                dest = runtime / "LICENSE.node"
            elif name.startswith("node_modules/npm/"):
                dest = tools / name
            else:
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            with source.open(item) as data, dest.open("wb") as output:
                shutil.copyfileobj(data, output)
    subprocess.run(
        [
            str(runtime / "node.exe"),
            str(tools / "node_modules" / "npm" / "bin" / "npm-cli.js"),
            "ci", "--omit=dev", "--ignore-scripts", "--no-bin-links", "--no-audit", "--no-fund",
            "--registry=https://registry.npmjs.org", "--fetch-retries=1", "--fetch-timeout=60000",
        ],
        cwd=runtime,
        check=True,
    )


if __name__ == "__main__":
    main()
