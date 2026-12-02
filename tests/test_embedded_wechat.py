import hashlib
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from qq_wx_bridge.cli import build_parser
from qq_wx_bridge.pipeline import Pipeline
from qq_wx_bridge.sticker_api import EmbeddedStickerApi, StickerApiError

try:
    import _qqwx_native
except ImportError:
    _qqwx_native = None


class ClientSelectionTests(unittest.TestCase):
    def test_desktop_uses_embedded_backend_by_default(self):
        args = build_parser().parse_args(["desktop"])
        self.assertNotIn("port", vars(args))
        self.assertNotIn("token_file", vars(args))
        self.assertEqual(args.account, "qq-wx-test")


@unittest.skipIf(_qqwx_native is None, "install the native wheel first")
class NativeStickerTests(unittest.TestCase):
    def test_prepare_offline_and_reopen_with_same_operation(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            profile = directory / "wechat"
            client = EmbeddedStickerApi("embedded-test", profile, wait=10)
            self.assertFalse(client._request("GET", "")["authenticated"])
            image = directory / "test.png"
            Image.new("RGBA", (24, 24), (25, 100, 175, 255)).save(image)
            data = image.read_bytes()
            source = client._upload(data, ".png")
            payload = {"sourceId": source, "fit": True}
            job = client._request(
                "POST", "/sticker-preparations", payload=payload, key="test-prepare"
            )
            preparation = f"/sticker-preparations/{job['id']}"
            completed = client._wait_job(preparation, lambda: False)
            self.assertEqual(completed["state"], "available")
            expected_namespace = client.journal_namespace
            del client

            client = EmbeddedStickerApi("embedded-test", profile, wait=10)
            self.assertEqual(client.journal_namespace, expected_namespace)
            self.assertEqual(client._request("GET", preparation)["state"], "available")
            repeated = client._request(
                "POST", "/sticker-preparations", payload=payload, key="test-prepare"
            )
            self.assertEqual(repeated["id"], job["id"])
            with self.assertRaisesRegex(StickerApiError, "http_404"):
                client._request("GET", "/login-attempts/missing-attempt")
            result = Pipeline(directory / "tasks").register_api(
                client,
                entries=[
                    {"path": str(image), "sha256": hashlib.sha256(data).hexdigest()}
                ],
            )
            self.assertEqual(result["done"], 0)
            self.assertEqual(result["status"], "paused")
            del client


if __name__ == "__main__":
    unittest.main()
