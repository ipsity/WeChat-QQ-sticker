"""Fetch the pinned agent-wechat source tree for the native extension build."""

import hashlib
from pathlib import Path
import shutil
import tarfile
from tempfile import TemporaryDirectory
from urllib.request import urlopen

_REVISION = "d407cde70538183df5bae6b0c23381e4570235c3"
_SHA256 = "219c582189cfacaf8524a2c5e7e02dc363c02af851a139fed1b423f8294b07ae"


def main():
    vendor = Path(__file__).resolve().parent / "vendor"
    target = vendor / "agent-wechat"
    marker = target / ".qqwx-source-revision"
    if target.exists():
        if marker.is_file() and marker.read_text().strip() == _REVISION:
            return
        raise SystemExit(
            f"Move the existing source directory before fetching: {target}"
        )
    vendor.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=vendor) as temporary:
        staging = Path(temporary)
        archive = staging / "source.tar.gz"
        url = f"https://codeload.github.com/thisnick/agent-wechat/tar.gz/{_REVISION}"
        with urlopen(url, timeout=90) as response, archive.open("wb") as output:
            shutil.copyfileobj(response, output)
        with archive.open("rb") as source:
            if hashlib.file_digest(source, "sha256").hexdigest() != _SHA256:
                raise SystemExit("Unexpected agent-wechat source archive checksum")
        with tarfile.open(archive) as source:
            source.extractall(staging, filter="data")
        tree = staging / f"agent-wechat-{_REVISION}"
        (tree / marker.name).write_text(f"{_REVISION}\n", encoding="ascii")
        tree.rename(target)


if __name__ == "__main__":
    main()
