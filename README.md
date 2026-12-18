# dl2

一个面向 Windows 的日常下载器：多连接分段 HTTP(S) 下载引擎 + 本地队列守护进程 + Edge 接管扩展 + 右下角托盘面板 + 本地下载管理台。

- 版本：**v1.0.0**（2026-12-18 从 [dsh-tools](https://github.com/1164278621/dsh-tools) 独立出来）
- 更新规则：每次合并一个编号版本；新功能升 minor，修复/小改升 patch，破坏性改动升 major。见 [CHANGELOG.md](CHANGELOG.md)。
- 平台：Windows 10/11 为主；`tools/dl2.py` 核心引擎只依赖 Python 3 标准库。

## 文档

- **[接口](docs/INTERFACES.md)**：命令行参数、HTTP API、状态文件/任务字段、扩展与托盘接口
- **[设计与想法](docs/ARCHITECTURE.md)**：分层结构、调度算法（IDM/Gopeed/aria2 对照后的选择）、取舍和边界
- **[测试记录](docs/TESTS.md)**：测了什么、命令和结果
- **[更新记录](CHANGELOG.md)**

## 能干什么

- 多连接分段下载：默认 8 条连接起步、上限 16（最多 32）；根据实测速度自动尝试 8→12→16，没提速退回；HTTP 418/429/503 自动减半连接并冷却。
- Range 分段、断点续传、自动找同目录校验和、SHA-256 校验、假死止损、多源拼接、GitHub 镜像自动选择。
- 通过 `tools/dl2.cmd` 入队，右下角托盘显示任务/真实分段进度/每条连接的位置线；可暂停、继续、取消、失败重试、保留/删除重复文件、打开文件/目录。
- Edge Manifest V3 扩展：接管浏览器默认下载，带 Cookie/Referer/UA 交给本地下载器；工具栏弹窗看任务；被动视频嗅探（HLS/DASH/直链视频）交给 `yt-dlp`+`ffmpeg`。
- 本地下载管理台（`tools/dl2ui`，Vue/Naive UI 的静态构建产物），由 `dl2d` 同端口 `/` 提供；还保留旧版 Tk 面板和 `dl2web.py` 实验入口。

## 快速开始

```powershell
git clone https://github.com/1164278621/dl2.git
cd dl2

# 只用命令行引擎（纯标准库）
python tools\dl2.py https://example.com/file.zip . file.zip

# 日常使用：托盘 + 队列 + 管理台
python -m pip install Pillow pystray
python tools\dl2setup.py --startup
python tools\dl2d.py           # 开发时前台跑；正式用 tools\dl2助手.cmd

# 通过队列下载（助手没开时会明确提示并直连引擎兜底）
tools\dl2.cmd https://example.com/file.zip D:\Downloads
```

Edge 接管：打开 `edge://extensions` → 打开「开发人员模式」→「加载解压缩的扩展」→ 选 `tools\dl2ext`（先跑过 `dl2setup.py` 生成 `config.js`，该文件含本机随机 token，已被 `.gitignore` 排除）。在扩展菜单里固定「dl2 下载助手」。

管理台：`tools\下载面板.cmd`，或浏览器打开 `http://127.0.0.1:8765/`（若是助手启动会自动带 token）。托盘只在点击图标时弹出，不会随下载自动弹窗。

视频下载需要自备 `tools\bin\yt-dlp.exe` 和 `tools\ffmpeg\`（`.gitignore` 已排除二进制，不随仓库分发）：
```powershell
tools\dl2.cmd "https://example.com/master.m3u8" D:\Downloads --video
```

## 仓库结构

```text
tools/
  dl2.py              核心下载引擎（CLI）
  dl2d.py             本地守护进程/队列/HTTP API，默认 127.0.0.1:8765
  dl2send.py          CLI 入队客户端
  dl2.cmd             命令行入口（入队）
  dl2助手.cmd         启动守护进程（无黑框）
  dl2setup.py         生成随机 token/config.js/图标，可选开机启动
  dl2tray.py          托盘图标 + Tk 浮窗控制
  dl2tray_render.py   Apple 风浮窗的 Pillow 离屏渲染
  dl2ui.py            启动/聚焦管理台
  dl2ui/              管理台静态构建产物
  dl2ext/             Edge MV3 扩展
  dl2q.py             批量清单队列（直接调引擎）
  dl2round.py         浮动弹窗圆角辅助
  dl2gui.py / dl2web.py  早期面板/实验入口
tests/                本地回归测试（Python 3）
docs/                 接口、设计、测试记录
```

## 已知边界（诚实版）

- 多源 `download_multi` 暂未接自动升档（仍按固定总并发），单源 `download_ranged` 已启用。
- 暂停/续传按已写入磁盘的字节/段恢复，未落盘的少量数据会重下；强杀守护进程后上次 running 任务会重新排队。
- 多源拼接要求各源文件大小一致且支持 Range；签名 URL 过期会自动重解析最多 3 次。
- 不支持需要 JS 计算 URL、交互式登录或 DRM 的流；仅转发浏览器的 URL 与请求头。
- 同 URL 已在 queued/running/paused 时重复提交会返回 `409 duplicate`，不会重复排队。
- 每条连接的速度数字还没在托盘/扩展里显示（后台已采样，按约定排最后）。

## 与 dsh-tools 的关系

`1164278621/dsh-tools` 只保留通用脚本工具；下载器代码、UI、测试和文档全部在新仓库 `1164278621/dl2` 维护。dsh-tools 的 README 顶部有指向这里的链接。
