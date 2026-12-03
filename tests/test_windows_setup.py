import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from qq_wx_bridge import windows_setup


class WindowsSetupTests(unittest.TestCase):
    def test_existing_runtime_skips_installer(self):
        with patch.object(windows_setup, "webview2_installed", return_value=True):
            with patch.object(windows_setup, "_install_webview2") as install:
                self.assertTrue(windows_setup.ensure_webview2())
                install.assert_not_called()

    def test_missing_runtime_installs_and_rechecks(self):
        with tempfile.TemporaryDirectory() as bundle:
            installer = Path(bundle) / windows_setup.WEBVIEW2_INSTALLER
            installer.touch()
            with (
                patch.object(sys, "_MEIPASS", bundle, create=True),
                patch.object(windows_setup, "webview2_installed", side_effect=[False, True]),
                patch.object(windows_setup, "_install_webview2", return_value="0x00000000") as install,
            ):
                self.assertTrue(windows_setup.ensure_webview2())
                install.assert_called_once_with(installer)

    def test_install_error_is_reported_when_runtime_still_missing(self):
        with tempfile.TemporaryDirectory() as bundle:
            (Path(bundle) / windows_setup.WEBVIEW2_INSTALLER).touch()
            with (
                patch.object(sys, "_MEIPASS", bundle, create=True),
                patch.object(windows_setup, "webview2_installed", return_value=False),
                patch.object(windows_setup, "_install_webview2", return_value="0x80004005"),
                patch.object(windows_setup, "_setup_error") as error,
            ):
                self.assertFalse(windows_setup.ensure_webview2())
                self.assertIn("0x80004005", error.call_args.args[0])

    def test_registry_skips_zero_version_and_checks_machine_install(self):
        registry = MagicMock(KEY_READ=0x20019, KEY_WOW64_32KEY=0x200, REG_SZ=1)
        registry.QueryValueEx.side_effect = [("0.0.0.0", 1), ("130.0.2849.80", 1)]
        with patch.dict(sys.modules, {"winreg": registry}):
            self.assertTrue(windows_setup.webview2_installed())
        self.assertEqual(
            registry.OpenKey.call_args.args,
            (registry.HKEY_LOCAL_MACHINE, windows_setup._WEBVIEW2_KEY, 0, 0x20219),
        )

    def test_no_registry_keys_means_no_runtime(self):
        registry = MagicMock(KEY_READ=0x20019, KEY_WOW64_32KEY=0x200)
        registry.OpenKey.side_effect = FileNotFoundError
        with patch.dict(sys.modules, {"winreg": registry}):
            self.assertFalse(windows_setup.webview2_installed())
