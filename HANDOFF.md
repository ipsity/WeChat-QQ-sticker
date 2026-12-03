# QQ & WX 项目交接

项目位于 `D:\project-of-python\QQ&WX`，当前版本为 `0.2.1`。这是 Windows 上的 QQ 与微信表情互传应用。安装、运行与来源见 [README.md](README.md)。

## 实现

| 文件 | 职责 |
| --- | --- |
| `qq_wx_bridge/desktop.html`、`desktop.py` | 双向工作区、扫码、选图、预览、目录和任务队列 |
| `qq_wx_bridge/qq_source.py` | 从 QQNT 本地收藏复制原文件 |
| `qq_wx_bridge/wechat_source.py` | 从内嵌微信账号导出收藏原始文件 |
| `qq_wx_bridge/pipeline.py`、`sticker_api.py` | 微信原图准备、注册和进度恢复 |
| `qq_wx_bridge/qq_bridge.py` | QQ 后台子进程通信、顺序提交、回读确认 |
| `qq_worker/worker.cjs`、`host.cjs`、`build-runtime.ps1` | 准备并启动 Napuketto 宿主，转发 QQ 扫码状态和收藏读写 |
| `native/` | PyO3 微信扩展，固定 agent-wechat v3.8.0 |

应用按迁移方向显示来源和目标，共用用户手动添加的本地图目录。微信收藏的原图按微信资料分目录。QQ 端在返回收藏列表中看到发出的内容后确认成功。微信端继续以服务确认和资料写回完成为准。

微信和 QQ 分别保存独立账号资料。请勿在源码或发行件中包含账号资料、令牌、缓存及导出图片。

## 验收

- 当前内嵌微信组件曾在 Windows 成功扫码并注册单张 PNG。微信账号收藏导出及反向迁移仍需用测试账号在真实网络上确认。
- 构建后用带 Internet 下载标记的 ZIP 解压并启动，确认可以打开主窗口；旧版的外置 `Python.Runtime.dll` 带该标记时会导致启动失败。
- 发布验收需要在干净 Windows x64 环境覆盖官方 QQ 运行文件下载、QQ 扫码确认、透明 PNG 和动图 GIF 的收藏回读及手机同步。也需要确认微信导出与 QQ 到微信流程。
- 公开发布前准备 GPL 和第三方依赖声明与对应源码，核对 Napuketto 发布包的 Windows 原生兼容组件条款。
