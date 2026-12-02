import hashlib
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from qq_wx_bridge.qq_bridge import import_images
from qq_wx_bridge.sticker_api import _StickerOperations
from qq_wx_bridge.wechat_source import export_saved


def sample(path):
    first = Image.new("RGBA", (12, 12), (255, 0, 0, 0))
    if path.suffix == ".gif":
        second = Image.new("RGBA", (12, 12), (0, 0, 255, 255))
        first.save(path, save_all=True, append_images=[second], duration=100, loop=0)
    else:
        first.save(path)
    return path.read_bytes()


class FakeWechat(_StickerOperations):
    def __init__(self, images):
        self.images = images
        self.wait = 1

    def _request(self, method, route, **options):
        if route == "":
            return {"authenticated": True}
        if route == "/custom-stickers":
            return {"items": [{"id": item} for item in self.images]}
        if method == "POST" and route == "/sticker-downloads":
            return {"id": "download"}
        if route == "/jobs/download":
            return {"state": "available"}
        if route.startswith("/custom-stickers/"):
            return {"original": {"id": route.rsplit("/", 1)[-1]}}
        if route.startswith("/media/"):
            return self.images[route.split("/")[2]]
        raise AssertionError(route)


class FakeQQ:
    def __init__(self, *, confirm=True, initial=()):
        self.confirm = confirm
        self.items = [{"md5": digest} for digest in initial]
        self.writes = []

    def request(self, method, params=None, **kwargs):
        if method == "list":
            return {"items": self.items}
        image = Path(params["path"]).read_bytes()
        self.writes.append(image)
        if self.confirm:
            self.items.append({"emojiId": "confirmed-id"})
        return {"ok": True, "emojiId": "confirmed-id"}


class TransferTests(unittest.TestCase):
    def test_wechat_originals_keep_png_alpha_and_gif_frames(self):
        with tempfile.TemporaryDirectory() as root:
            directory = Path(root)
            images = {
                "still": sample(directory / "input.png"),
                "motion": sample(directory / "input.gif"),
            }
            result = export_saved(FakeWechat(images), directory / "exported")
            self.assertTrue(result["ok"])
            paths = [Path(value) for value in result["files"]]
            self.assertEqual(
                [path.read_bytes() for path in paths], list(images.values())
            )
            with Image.open(paths[0]) as png, Image.open(paths[1]) as gif:
                self.assertEqual(png.getpixel((0, 0))[3], 0)
                self.assertEqual(gif.n_frames, 2)

    def test_cancelled_export_keeps_the_first_original(self):
        with tempfile.TemporaryDirectory() as root:
            directory = Path(root)
            data = sample(directory / "input.png")
            progress = []
            result = export_saved(
                FakeWechat({"first": data, "second": data}),
                directory / "exported",
                should_stop=lambda: bool(progress),
                on_progress=lambda *event: progress.append(event),
            )
            self.assertTrue(result["cancelled"])
            self.assertEqual(result["exported"], 1)
            self.assertEqual(Path(result["files"][0]).read_bytes(), data)

    def test_import_checks_duplicates_and_confirms_an_opaque_emoji_id(self):
        with tempfile.TemporaryDirectory() as root:
            paths = [(Path(root) / name).resolve() for name in ("a.png", "b.gif")]
            data = [sample(path) for path in paths]
            client = FakeQQ(initial=[hashlib.md5(data[0]).hexdigest()])
            result = import_images(
                client,
                paths,
                should_stop=lambda: False,
                on_progress=lambda *_: None,
                delays=(0,),
            )
            self.assertEqual(
                [item["status"] for item in result["results"]],
                ["already_exists", "added"],
            )
            self.assertEqual(client.writes, [data[1]])

    def test_upload_reply_without_readback_pauses_the_batch(self):
        with tempfile.TemporaryDirectory() as root:
            path = (Path(root) / "a.png").resolve()
            sample(path)
            client = FakeQQ(confirm=False)
            result = import_images(
                client,
                [path, path],
                should_stop=lambda: False,
                on_progress=lambda *_: None,
                delays=(0,),
            )
            self.assertEqual(result["status"], "paused")
            self.assertEqual(result["done"], 0)
            self.assertEqual(len(client.writes), 1)
            self.assertEqual(result["results"][0]["error"], "qq_add_unconfirmed")
