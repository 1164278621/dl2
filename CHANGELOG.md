# 更新记录

版本规则见 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md#版本号约定)：新功能升 minor，修复升 patch，不兼容改动升 major；Git tag 用 `v<版本>`，与 GitHub Release 同名。每次更新写清日期、改动、接口影响、测试结果。

## v1.0.1 — 2026-12-18

### 改动
- 清理独立仓库：删除无人引用的早期 `tools/dl2gui.py`、`tools/dl2web.py`、`tools/dl2q.py`；README 目录树和接口文档同步移除对应条目。
- `VERSION` 与 `tools/dl2.py` 的 `__version__` 升到 `1.0.1`。

### 接口影响
- 无核心接口变更；只删长期不用的旧面板/实验批量脚本，引擎、daemon、托盘、扩展、管理台接口同 v1.0.0。

### 测试
- 纯删除无引用模块，核心代码未动；`v1.0.0` 的 7 个回归测试文件结果继续适用。本版提交前对 `tools/*.py` 重新跑 `py_compile` 全部通过。

## v1.0.0 — 2026-12-18

**首个独立仓库版本**：下载器从 `dsh-tools` 拆出，仓库 `1164278621/dl2`。本版是当天完成的 dl2 功能总集成，版本号从这里开始。

### 下载引擎
- 多连接分段下载、Range 探测/回退单连接、断点续传、自动选择段大小、假死止损、重试与整轮降档。
- 自动升档：默认 8 起步，按实测总速度 8→12→16（`--max-conns` 默认 16，最多 32）；加连接须实测提速≥15%且≥0.05MB/s才保留，否则退回；418/429/503 立即减半并冷却（`Retry-After` 优先，封顶30s）。
- 每连接 EWMA 速度采样；空闲连接按剩余时间 `剩余/速度 > 3s`、剩余≥512KB 选最慢段接手（按 ≤2MB 段整块，不拆半段）。
- 多源拼接/自动补源（GitHub 镜像等）、自动校验和查找、SHA-256 校验、Cookie/Referer 请求头透传、视频模式经 yt-dlp+ffmpeg。
- 下完记录 `tools\下载记录.jsonl`。

### 守护进程与命令行
- `dl2d` 本地 HTTP API 127.0.0.1:8765，token 鉴权；默认 2 并发；tasks.json 持久化；pause/resume/cancel/keep/delete、失败重试、重复 URL 409。
- `tools\dl2.cmd`/`dl2send.py` 默认入队并跟随进度，助手没开明确提示后直连兜底。

### UI（全部在仓库内）
- **Edge MV3 扩展 `tools\dl2ext`**：默认下载接管、工具栏弹窗、任务操作、视频嗅探（v1.1.0 扩展版本）。
- **托盘 `tools\dl2tray.py` + `dl2tray_render.py`**：Apple 风浮窗，真实 `ranges`/`done_ranges` 分段进度与红线，常显动作按钮。
- **下载管理台 `tools\dl2ui`**：SoybeanAdmin/Vue3/Naive UI 静态构建，由 daemon 直接提供 `/`。
- `dl2setup.py` 生成 token/config/图标与可选开机启动；`dl2ui.py` 启动管理台。

### 接口影响
- 首个版本。见 [docs/INTERFACES.md](docs/INTERFACES.md)：CLI 参数、状态 JSON、`.dl2state`、HTTP API、任务字段、扩展/托盘接口。
- 从 dsh-tools 迁移：下载器不再放 dsh-tools；dsh-tools README 顶部加链接指向本仓库。

### 测试
本次独立仓库实跑 7 个测试文件全过（22 项断言/用例汇总）：`test_dl2.py` 8、`test_dl2_adaptive.py` 5、`test_dl2d.py` 3、`test_dl2d_controls.py` 3、`test_dl2d_expire.py` 1、`test_dl2_queue_cli.py` 1、`test_tray_apple.py` PASS。详细命令和未重跑项见 [docs/TESTS.md](docs/TESTS.md)。

### 已知边界
- 多源自动升档未接；每条连接速度尚未在托盘/扩展显示。
- 视频需要自备 yt-dlp/ffmpeg；Edge 真实接管/视频嗅探历史验证，本次未重跑。
- 托盘/管理台/扩展是 Windows 桌面用法；核心引擎可单独当 Python 脚本用。
