# QQ & WX · 表情互传

在 Windows 上把 QQ 收藏表情搬到微信「我的表情」，也可以把微信收藏或本地图片导入 QQ。先预览，再选几张试试，或者一次导入选中的一批。

[下载 Windows 版](https://github.com/lyj00422/WeChat-QQ-sticker/releases/latest)

## 下载后怎么用

1. 下载 `WeChat-QQ-Sticker-v0.2.2-win-x64.zip`，解压整个文件夹，双击 `WeChat-QQ-Sticker.exe`。保留同目录下的 `runtime` 文件夹。
2. 在首页选择「QQ → 微信」或「微信 → QQ」。点击「读取收藏」，也可以直接添加一个本地图片文件夹。
3. 选中喜欢的表情，点击「导入选中」。按窗口提示用手机微信或 QQ 扫码确认，之后在窗口里查看进度和失败原因。

导入页左下角显示 QQ 和 WX 的连接状态，点击对应一行可进入连接流程。已有微信授权正在恢复时，应用会等待连接恢复。目标确认收到的表情会标为「已导入」，同一目标账号或资料下，即使原图换了文件名也会跳过。QQ 导入记录会在连接对应账号后显示。

支持 Windows 10 / 11 64 位。下载包自带 Python、Node.js 和微信组件，不用手动安装或配置 PATH。首次启动如检测不到 WebView2，会打开包内的微软安装程序，联网安装完成后继续启动。

## 当前版本的使用范围

- **QQ → 微信**读取本机 QQ 已下载的收藏原图。如果少了几张，可以在电脑 QQ 打开收藏表情面板，等它们加载后再读取。
- **微信 → QQ**用手机 QQ 扫描应用内的二维码。QQ 登录依赖已随包提供；首次使用时如果没有兼容的本机 QQ 或缓存，程序会自动向腾讯下载约 300 MB 的 QQ 运行文件。下载失败时，可以先检查网络再重试，或安装、更新 [电脑版 QQ](https://im.qq.com/pcqq/) 后再试。Windows 已验证能显示 QQ 登录二维码，扫码完成后的批量收藏和手机同步仍待实测。
- QQ 导入时保留 PNG、GIF、JPEG、WebP 的原文件。微信的 WXGF 文件会保留原件，当前版本无法将它导入 QQ。

## 登录与隐私

QQ 和微信都在你自己的电脑上发起登录，用手机扫码确认，不用在这个工具里输入账号密码。**登录状态保存在本机**，默认在 `%LOCALAPPDATA%\QQ-WX-Bridge` 下。这个项目没有自建服务器来中转登录或保存你的登录状态。

扫码和同步表情仍需要连接腾讯的服务。点「导入」后，你选中的图片会提交给目标平台，存入你的收藏。这个工具不是腾讯官方客户端；如果担心账号风险，建议先用测试账号。不要把登录二维码或本地账号资料目录发给别人。

如果遇到问题，可以在 Issues 里说明 Windows 版本、迁移方向和界面上的错误提示。如果提示 HTTP 503，请附上显示的操作阶段和微信组件错误码。`media_queue_full` 表示媒体任务队列已满，可稍后重试。截图前请遮住二维码和账号信息。 [反馈问题](https://github.com/lyj00422/WeChat-QQ-sticker/issues)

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

`python -m qq_wx_bridge --help` 可以查看导出及批处理命令。要打包 Windows ZIP，可安装 `pyinstaller==6.22.3`，下载官方 Node.js 24.16.0 Windows x64 ZIP，然后运行 `python scripts/build-release.py <Node.js ZIP 路径>`。构建脚本校验 Node.js ZIP、下载并验证微软 WebView2 安装程序签名，并按锁文件安装 QQ 登录依赖。成品输出到 `dist/`。 [Node.js 下载目录](https://nodejs.org/dist/v24.16.0/)

</details>

项目使用 GPL-3.0。感谢 OhMyMeme、QQFavoriteExtract、agent-wechat 和 Napuketto。 [项目许可](LICENSE) · [第三方声明](THIRD_PARTY_NOTICES.md)
