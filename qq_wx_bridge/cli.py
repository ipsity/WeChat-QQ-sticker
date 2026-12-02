"""桌面和命令行入口。"""

import argparse
import json
import os
import sys
from pathlib import Path

from . import pipeline, qq_source, wechat_source
from .sticker_api import StickerApiError, make_client

_ROOT = Path(__file__).resolve().parent.parent
_PROJECT = _ROOT if (_ROOT / "pyproject.toml").is_file() else Path.cwd()
_USER_DATA = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "QQ-WX-Bridge"
_DESKTOP_DATA = _USER_DATA if getattr(sys, "frozen", False) else _PROJECT


def build_parser():
    """构造桌面启动和批处理参数。"""
    parser = argparse.ArgumentParser(description="QQNT 与微信表情迁移")
    sub = parser.add_subparsers(dest="command")

    desktop = sub.add_parser("desktop", help="打开桌面应用（默认命令）")
    _wechat_options(desktop, account="qq-wx-test")
    _qq_options(desktop)
    desktop.add_argument("--work-dir", default=str(_DESKTOP_DATA / ".bridge-local"))
    desktop.add_argument("--exports", default=str(_DESKTOP_DATA / "exports"))
    desktop.add_argument("--qq-runtime-dir", help="QQ 后台组件目录")

    accounts = sub.add_parser("qq-accounts", help="列出 QQNT 本地账号")
    _qq_options(accounts)
    prepare = sub.add_parser("prepare", help="导出 QQ 原图并生成清单")
    _qq_options(prepare)
    prepare.add_argument("--qq", required=True)
    prepare.add_argument("--work-dir", default=".bridge")
    prepare.add_argument("--output", help="导出目录，缺省为工作目录下的 run/batch")

    register = sub.add_parser("register-api", help="注册原图到微信「我的表情」")
    _wechat_options(register)
    register.add_argument("--batch", help="含 manifest.json 的目录")
    register.add_argument("--work-dir", default=".bridge")
    register.add_argument("--count", type=int, help="只注册清单的前 N 张")
    register.add_argument("--wait", type=float, default=120, help="每个任务的等待秒数")

    wx_saved = sub.add_parser(
        "wx-saved-export", help="从已登录微信账号导出「我的表情」"
    )
    _wechat_options(wx_saved)
    wx_saved.add_argument("output_dir")

    for command, help_text in (("status", "查看任务状态"), ("cancel", "请求取消任务")):
        sub.add_parser(command, help=help_text).add_argument(
            "--work-dir", default=".bridge"
        )
    return parser


def _qq_options(parser):
    """配置 QQNT 本地资料位置。"""
    parser.add_argument("--ini", default=str(qq_source.DEFAULT_INI_PATH))
    parser.add_argument("--userdata", help="覆盖自动发现的 QQ 用户数据目录")


def _wechat_options(parser, account=None):
    """配置微信账号和资料位置。"""
    parser.add_argument("--account", default=account, required=account is None)
    parser.add_argument("--wechat-data-dir", help="内嵌微信核心的独立资料目录")


def main(argv=None):
    """无参数时启动桌面窗口，其他命令输出 JSON。"""
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command is None:
        args = parser.parse_args(["desktop"])
    if args.command == "desktop":
        from .desktop import launch

        return launch(args)
    try:
        result = _run_command(args)
    except (OSError, StickerApiError, ValueError) as error:
        result = {"ok": False, "error": str(error)}
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return int(
        isinstance(result, dict) and not result.get("ok", not result.get("cancelled"))
    )


def _run_command(args):
    """执行不依赖桌面窗口的命令。"""
    if args.command == "qq-accounts":
        return qq_source.list_accounts(args.ini, args.userdata)
    if args.command == "wx-saved-export":
        return wechat_source.export_saved(make_client(args), args.output_dir)
    task = pipeline.Pipeline(args.work_dir)
    if args.command == "prepare":
        return task.prepare(
            args.qq,
            ini_path=args.ini,
            userdata_path=args.userdata,
            output_dir=args.output,
        )
    if args.command == "register-api":
        return task.register_api(
            make_client(args),
            batch_dir=args.batch,
            count=args.count,
        )
    if args.command == "status":
        return task.load_state()
    task.cancel()
    return {"ok": True, "status": "cancelling"}
