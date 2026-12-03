"""Prepare Windows prerequisites before importing the desktop renderer."""

import ctypes
import subprocess
import sys
from pathlib import Path

WEBVIEW2_INSTALLER = "MicrosoftEdgeWebview2Setup.exe"
_WEBVIEW2_KEY = r"Software\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"


def webview2_installed():
    import winreg

    locations = (
        (winreg.HKEY_CURRENT_USER, winreg.KEY_READ),
        (winreg.HKEY_LOCAL_MACHINE, winreg.KEY_READ | winreg.KEY_WOW64_32KEY),
    )
    for hive, access in locations:
        try:
            with winreg.OpenKey(hive, _WEBVIEW2_KEY, 0, access) as key:
                value, kind = winreg.QueryValueEx(key, "pv")
            if kind == winreg.REG_SZ:
                parts = value.split(".")
                if len(parts) == 4 and all(part.isdecimal() for part in parts):
                    if any(int(part) for part in parts):
                        return True
        except OSError:
            continue
    return False


def _install_webview2(installer):
    # Windows child processes inherit PyInstaller's DLL search directory.
    set_dll_directory = ctypes.windll.kernel32.SetDllDirectoryW
    set_dll_directory(None)
    try:
        result = subprocess.run([str(installer), "/install"], timeout=600, check=False)
        return f"0x{result.returncode & 0xFFFFFFFF:08X}"
    except subprocess.TimeoutExpired:
        return "setup_timeout"
    except OSError as exc:
        return str(exc)
    finally:
        set_dll_directory(str(installer.parent))


def _setup_error(message):
    ctypes.windll.user32.MessageBoxW(None, message, "QQ & WX", 0x10)


def ensure_webview2():
    if webview2_installed():
        return True
    bundle = getattr(sys, "_MEIPASS", None)
    installer = Path(bundle) / WEBVIEW2_INSTALLER if bundle else None
    if not installer or not installer.is_file():
        _setup_error("未找到 Microsoft Edge WebView2 运行时或安装组件。请重新解压完整的 Windows 发布包。")
        return False
    result = _install_webview2(installer)
    if webview2_installed():
        return True
    _setup_error(
        "未能完成 Microsoft Edge WebView2 安装。请检查网络或系统安装策略，再重新打开应用。"
        f"\n\n安装结果：{result}"
    )
    return False
