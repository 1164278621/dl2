# 更新记录

版本规则见 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md#版本号约定)：新功能升 minor，修复升 patch，不兼容改动升 major；Git tag 用 `v<版本>`，与 GitHub Release 同名。每次更新写清日期、改动、接口影响、测试结果。

## v1.1.2 — 2026-12-19

### 改动
- `dl2d` 已完成的任务记录默认保留 10 分钟后自动清理（`DONE_TTL=600s`）：启动加载和调度线程循环都检查，不靠重启或打开面板。过期只删任务记录/临时头信息，**不删已下载的文件**。
- 失败/取消的任务仍按 `FAILED_TTL=600s` 清记录并清半成品；暂停、排队、下载中、等待确认的 `duplicate` 任务不自动清。
- `VERSION` 与 `__version__` = `1.1.2`；本机 `tools\dl2d.py` 同步，运行中的助手已重启。

### 接口影响
- HTTP API、CLI 参数、状态 JSON 字段不变；`/api/status` 的 `items` 里过期 `done` 记录不再返回，托盘随后自动只剩空闲面板。下载好的文件仍在原处。

### 测试
- `tests/test_dl2d_expire.py` 更新并 PASS（过期 done 清记录且文件保留；未过期 done、paused、duplicate 保留；failed/canceled 原清理逻辑不变；重载不复活；调度线程自动过期）；其余回归见 `docs/TESTS.md`。

## v1.1.1 — 2026-12-18

### 改动
- 删除没人用的下载管理台：删 `ui/dl2ui/`（SoybeanAdmin 静态构建）、`ui/dl2ui.py`、`ui/下载面板.cmd`。
- `core/dl2d.py` 删除 `UI_DIR` 与 `/`、`/ui`、`/ui/`、`/ui/config.js`、`/favicon.svg`、`/assets/*` 静态页面路由及 `_send_raw`；`ui/dl2tray.py` 删除未使用的 `_open_details`/details 动作和 `subprocess` 导入。
- README、`docs/ARCHITECTURE.md`、`docs/INTERFACES.md`、`docs/TESTS.md` 同步去掉管理台描述；`VERSION` 与 `__version__` = `1.1.1`。

### 接口影响
- 删除 `dl2d` 的静态页面路由与 `dl2ui` 启动入口；JSON API、CLI、托盘、Edge 扩展接口不变。`GET /` 现在返回 404。

### 测试
- 删除/改路由后重跑全部 7 个测试文件，全 PASS（见 docs/TESTS.md）。

## v1.1.0 — 2026-12-18

### 改动
- 独立仓库目录重排：核心（`core/`）和 UI（`ui/`）分开。
  - `core/`：`dl2.py` 引擎、`dl2d.py` daemon、`dl2send.py`、`dl2.cmd`、`dl2助手.cmd`、`dl2setup.py`；运行数据在 `core/tmp/`。
  - `ui/`：`dl2tray.py`、`dl2tray_render.py`、`dl2round.py`、`dl2ui.py`、`dl2ui/` 管理台、`dl2ext/` Edge 扩展、`下载面板.cmd`。
- 路径引用适配：`dl2d.py` 从 `ui/` 加载托盘/圆角辅助并从 `ui/dl2ui` 提供管理台；`dl2ui.py` 启动 `core/dl2d.py`；`dl2setup.py` 写 `ui/dl2ext/config.js`；测试导入 `core/`、托盘测试加 `ui/`。
- README、`docs/INTERFACES.md`、`docs/ARCHITECTURE.md` 的路径同步更新。

### 接口影响
- 命令行/HTTP API/状态 JSON 字段和行为不变；仓库内路径改变：`tools/dl2.py` → `core/dl2.py`、`tools/dl2.cmd` → `core/dl2.cmd`、`tools/dl2ext` → `ui/dl2ext`、`tools/dl2ui` → `ui/dl2ui`。
- 运行时状态/token/账本从 `tools/tmp` 改为 `core/tmp`；升级时旧 `tools/tmp` 不会自动搬，新目录会重新生成 token 和任务账本（下载记录 `core/下载记录.jsonl` 也从新开始）。

### 测试
- 拆目录后重跑全部 7 个测试文件：`test_dl2.py` 8 PASS、`test_dl2_adaptive.py` 5 PASS、`test_dl2d.py` 3 PASS、`test_dl2d_controls.py` 3 PASS、`test_dl2d_expire.py` 1 PASS、`test_dl2_queue_cli.py` 1 PASS、`test_tray_apple.py` PASS。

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
