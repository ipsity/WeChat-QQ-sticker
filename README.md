# QQ & WX · 表情互传

在 Windows 上把 QQ 收藏表情搬到微信「我的表情」，也可以把微信收藏或本地图片导入 QQ。先预览，再选几张试试，或者一次导入选中的一批。

[下载 Windows 版](https://github.com/lyj00422/WeChat-QQ-sticker/releases/latest)

## 下载后怎么用

1. 下载 `WeChat-QQ-Sticker-v0.2.0-win-x64.zip`，解压整个文件夹，双击 `WeChat-QQ-Sticker.exe`。
2. 在首页选择「QQ → 微信」或「微信 → QQ」。点击「读取收藏」，也可以直接添加一个本地图片文件夹。
3. 选中喜欢的表情，点击「导入选中」。按窗口提示用手机微信或 QQ 扫码确认，之后在窗口里查看进度和失败原因。

支持 Windows 10 / 11 64 位，需要联网和 Microsoft Edge WebView2 Runtime。下载包自带 Python 和 Node.js。如果 Windows 提示缺少 `VCRUNTIME140.dll`，请安装微软的 Visual C++ x64 运行库。 [下载 WebView2](https://developer.microsoft.com/microsoft-edge/webview2/#download) · [下载 Visual C++ x64 运行库](https://aka.ms/vc14/vc_redist.x64.exe)

## 当前版本的使用范围

- **QQ → 微信**读取本机 QQ 已下载的收藏原图。如果少了几张，可以在电脑 QQ 打开收藏表情面板，等它们加载后再读取。微信扫码及单张 PNG 导入已在 Windows 上验证。
- **微信 → QQ**用手机 QQ 扫描应用内的二维码。首次使用可能要从 npm 和腾讯下载运行组件，QQ 运行文件约 300 MB。如果下载失败，可安装或更新 [电脑版 QQ](https://im.qq.com/pcqq/) 后再试。Windows 已验证能显示 QQ 登录二维码，扫码完成后的批量收藏和手机同步仍待实测。
- QQ 导入时保留 PNG、GIF、JPEG、WebP 的原文件。微信的 WXGF 文件会保留原件，当前版本无法将它导入 QQ。
- 便携版的登录资料和导出图片保存在本机 `%LOCALAPPDATA%\QQ-WX-Bridge`。迁移时会把你选中的图片提交给目标平台的收藏服务。

如果遇到问题，可以在 Issues 里说明 Windows 版本、迁移方向和界面上的错误提示。截图前请遮住二维码和账号信息。 [反馈问题](https://github.com/lyj00422/WeChat-QQ-sticker/issues)

## 从源码运行

<details>
<summary>开发环境和构建命令</summary>

使用 Windows x64、Python 3.11+、WebView2、Rust 1.93.1、Visual Studio C++ 构建工具和 Strawberry Perl。将 `perl.exe` 所在目录加入 `PATH`。

```powershell
python native/fetch_source.py
python -m pip install .\native
python -m pip install -e .
powershell -ExecutionPolicy Bypass -File .\qq_worker\build-runtime.ps1
python -m qq_wx_bridge
python -m unittest discover -s tests -v
```

`python -m qq_wx_bridge --help` 可以查看导出及批处理命令。要打包 Windows ZIP，可安装 `pyinstaller==6.21.0`，下载官方 Node.js 24.16.0 Windows x64 ZIP，然后运行 `python scripts/build-release.py <Node.js ZIP 路径>`。脚本会校验 Node.js ZIP，输出到 `dist/`。 [Node.js 下载目录](https://nodejs.org/dist/v24.16.0/)

</details>

项目使用 GPL-3.0。感谢 OhMyMeme、QQFavoriteExtract、agent-wechat 和 Napuketto。 [项目许可](LICENSE) · [第三方声明](THIRD_PARTY_NOTICES.md)
