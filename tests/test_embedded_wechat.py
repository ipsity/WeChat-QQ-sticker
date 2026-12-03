import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from PIL import Image

from qq_wx_bridge.cli import build_parser
from qq_wx_bridge.desktop import Desktop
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

    def test_503_keeps_stage_and_public_error_code(self):
        client = EmbeddedStickerApi.__new__(EmbeddedStickerApi)
        client._prefix = "/v1/accounts/test"
        client._backend = Mock()
        for payload, expected in (
            ({"error": {"code": "media_queue_full"}}, "http_503:jobs:media_queue_full"),
            ({"error": {"code": "private path or data"}}, "http_503:jobs"),
            ([], "http_503:jobs"),
        ):
            with self.subTest(payload=payload):
                client._backend.request.return_value = 503, json.dumps(payload).encode()
                with self.assertRaises(StickerApiError) as error:
                    client._request("GET", "/jobs/private_job_id")
                self.assertEqual(str(error.exception), expected)

    def test_saved_wechat_session_restores_without_starting_qr(self):
        with tempfile.TemporaryDirectory() as temporary:
            args = build_parser().parse_args(["desktop", "--work-dir", temporary])
            desktop = Desktop(args)
            client = Mock()
            desktop._client = client
            desktop._login_path = Path(temporary) / "login.json"

            client._request.return_value = {
                "authenticated": False,
                "connection": "reconnecting",
            }
            self.assertEqual(desktop.connection("wechat"), {"state": "reconnecting"})
            self.assertEqual(desktop.login(start=True), {"state": "reconnecting"})
            client._request.assert_called_with("GET", "")
            self.assertFalse(desktop._login_path.exists())

            client._request.return_value = {"authenticated": True, "connection": "online"}
            self.assertEqual(desktop.connection("wechat"), {"state": "succeeded"})
            self.assertEqual(desktop.login(start=True), {"state": "succeeded"})
            self.assertFalse(desktop._login_path.exists())

    def test_wechat_rechecks_live_session_after_login_finishes(self):
        client = Mock()
        client._request.side_effect = [
            {"authenticated": False},
            {"state": "succeeded"},
            {"authenticated": True},
        ]
        args = build_parser().parse_args(["desktop"])
        self.assertEqual(Desktop(args)._login_state(client, "attempt"), {"state": "succeeded"})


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
            status, body = client._backend.request(
                "GET", "/v1/accounts/embedded-test/login-attempts/missing-attempt",
                b"", None, None, 4096,
            )
            self.assertEqual(status, 404)
            self.assertIn("code", json.loads(body)["error"])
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
