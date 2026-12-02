# 第三方组件

- QQNT 原图读取和微信原图格式识别改编自 OhMyMeme 的 `src/qqnt_extract.py` 和 `src/wechat_probe.py`。QQ 提取逻辑的上游为 QQFavoriteExtract。 [OhMyMeme（GPL-3.0）](https://github.com/OhMyMeme/OhMyMeme) · [QQFavoriteExtract](https://github.com/VanillaNahida/QQFavoriteExtract)
- 微信扩展使用 agent-wechat v3.8.0。对应源码固定在 `d407cde70538183df5bae6b0c23381e4570235c3`，构建脚本 `native/fetch_source.py` 会下载并校验。扩展的许可和第三方声明随 wheel 安装，Windows 包中的 `_internal/qqwx_native-*.dist-info/licenses/` 提供同样的声明。 [agent-wechat 源码（MIT）](https://github.com/thisnick/agent-wechat/tree/d407cde70538183df5bae6b0c23381e4570235c3)
- QQ 登录使用 Napuketto 0.20.0。程序首次使用时按 `qq_worker/package-lock.json` 从 npm 下载依赖，QQ 运行文件来自本机 QQ 或腾讯。 [Napuketto 源码（MIT）](https://github.com/NapukettoDev/Napuketto/tree/02160100825ebfdca03347fa4635641733d3cfe3)
- Windows 包包含 Python、Node.js、npm、Pillow、pywebview 和它们使用的组件。Python 许可放在 `LICENSE.Python.txt`，Node.js 许可放在 `runtime/qq/LICENSE.node`，npm 和 Python 依赖的许可保留在各自目录中。Windows 可执行文件由 PyInstaller 生成，其运行引导程序适用 PyInstaller 的打包例外条款。 [Python](https://www.python.org/downloads/) · [Node.js](https://nodejs.org/dist/v24.16.0/) · [PyInstaller](https://github.com/pyinstaller/pyinstaller/tree/v6.21.0)
