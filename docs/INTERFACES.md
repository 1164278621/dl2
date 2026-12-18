# dl2 接口说明（v1.0.0）

本文件写清楚本项目对外暴露的入口、参数、HTTP API、状态文件和扩展接口，方便脚本调用和后续版本兼容。代码里若与本文冲突，以 `tools/dl2.py` / `tools/dl2d.py` 为准并升级版本号修正本文。

## 1. 命令行入口

### 1.1 日常入口 `tools\dl2.cmd` / `python tools\dl2send.py`

```bat
tools\dl2.cmd <url> [outdir] [filename] [--conns=8] [--max-conns=16] [--seg=2] ...
```

- 作用：解析位置参数和 `--key=value` 选项，POST 给本地 `dl2d` 的 `/api/download`（或 `/api/video`），随后轮询 `/api/status`、在终端打印进度，任务结束返回。
- 默认 `DL2D_PORT=8765`；可用环境变量 `DL2D_PORT`、`DL2D_TOKEN` 覆盖；否则读/生成本地 token 文件。
- 返回码：`0` 任务成功（done/duplicate → 保留），`1` 失败/取消/入队失败/助手失联。
- **直连兜底**：`--probe`、`--list`、`--help` 等只读选项，或包含尚未接入队列白名单的参数（如 `--overwrite`），或助手没启动/令牌不匹配时，转调 `python tools\dl2.py` 同参数直接执行，这时托盘不显示该任务（终端会打印提示）。
- 可入队的普通下载参数白名单：`--conns --max-conns --seg --stall --retries --read --sha256 --cleanup-days --no-resume --no-checksum --direct --mirror --source`。
- 可入队的视频参数：`--video --fmt --audio --playlist`。
- 请求头参数 `--header="Name: value"`（可重复）/ `--headers-file=headers.json` 由客户端收集进 `headers` 对象，写临时 JSON，任务账本只存临时路径，不存 Cookie 明文。

### 1.2 引擎直接入口 `tools\dl2.py`

```bat
python tools\dl2.py <url> [outdir] [filename] [options]
```

不传 `outdir` 时默认用户 Downloads 目录；不传 `filename` 时从 URL 猜并做 `safe_name` 清洗。**选项必须写 `--key=value` 形式**（代码按单个 argv 切 `=`，空格分隔的值不会被识别）。

| 选项 | 默认 | 说明 |
|---|---|---|
| `--conns=N` | 8 | 起始连接数，1~32；单源大文件会按实测速度自动升档 |
| `--max-conns=N` | 16 | 自动升档上限，1~32；不能低于起始值；`--conns=16 --max-conns=16` 固定 16，其他同理 |
| `--seg=MB` | 自动或 2 | 每段 MB；单源无显式 `--seg` 时按 `size/(conns*4)` 取 0.25~2.0MB；多源路径用 0.5MB |
| `--stall=SEC` | 20 | 连续无新字节多久判假死并停 |
| `--retries=N` | 3 | 单段重试次数 |
| `--read=KB` | 512 | 单次 socket 读缓冲；最小 64KB |
| `--sha256=HEX` | 无 | 下完强制 SHA-256 校验，不匹配退出码 2 且不发布正式文件 |
| `--no-checksum` | 关 | 不自动查找/校验哈希（显式 `--sha256` 仍生效） |
| `--no-resume` | 关 | 丢掉旧 `.part/.dl2state` 从头下 |
| `--overwrite` | 关 | 目标已存在也下载（默认无未完成记录时跳过已存在文件返回 0） |
| `--direct` | 关 | GitHub URL 不走自动镜像候选 |
| `--mirror=URL` / `--source=URL` | 无 | 追加候选镜像/源（可重复），需大小一致且支持 Range |
| `--header="Name: value"` | 无 | 附加请求头，可重复；Cookie/Referer/UA 等会随探测、Range、单连接/盲下请求发送 |
| `--headers-file=FILE` | 无 | JSON 对象文件的请求头，例 `{"Cookie":"sid=abc","Referer":"https://..."}` |
| `--cleanup-days=N` | 7 | 清理输出目录中超过 N 天的旧 `.part/.dl2state` 残留（检查同前缀） |
| `--probe` | 关 | 只探测，打印 JSON（size/ranges/final/etag 等），不下载 |
| `--video` | 关 | 走 yt-dlp 视频模式（HLS/DASH/直链），需要 `tools\bin\yt-dlp.exe` 和 `tools\ffmpeg\` |
| `--fmt=FMT` | 无 | 透传 yt-dlp `-f` |
| `--audio` | 关 | 只提取音频（m4a） |
| `--playlist` | 关 | 允许下载整个播放列表/合集（默认 `--no-playlist`） |
| `--video-stage=DIR` | 自动临时 | 视频分片暂存目录，供暂停/重试续传；`dl2d` 按任务传入 |
| `--result-file=FILE` | 无 | 视频模式把真实产物列表写 JSON 给 `dl2d` 读取 |
| `--add-header="Name: value"` | 无 | 视频模式透传给 yt-dlp；`dl2d` 把浏览器请求头转成这种形式传给子进程 |

退出码：`0` 成功/已存在跳过；`1` 下载或参数失败；`2` 大小或哈希不对（同命令可续传，错误文件不会留正式名）。

### 1.3 引擎状态文件（给托盘/管理台看）

每个直跑或 daemon 子进程的 `STATUS["file"]` 指向 `tools\tmp\dl2-status\<pid>.json`，每次 UI 刷新用原子 `os.replace` 写：

```json
{
  "pid": 1234, "url": "...", "dest": "D:\\Downloads\\a.zip",
  "total": 104857600, "done": 52428800, "speed": 10.5,
  "conns": 8, "conns_total": 8, "sources": ["example.com"], "state": "running",
  "ranges": [[pos, end], ...], "done_ranges": [[lo, hi], ...],
  "t0": 0, "ts": 0
}
```

- `state`: `running` / `done` / `fail`。
- `ranges`：当前活跃连接的 `[pos,end]`（字节，0-based inclusive），真实位置；`dl2tray` 用它在进度条上画红色连接线。
- `done_ranges`：已落盘完成区间，已排序合并；托盘画蓝段用它。
- 注意：`conns` 是当前活跃 worker 数；`conns_total` 是当前允许连接上限，会随自动升/降档变。
- 每条连接速度目前在引擎 `active` 内存结构里做 EWMA 采样（调度用），**尚未**加入该 JSON。

持久化状态 `<dest>.dl2state`（实际半成品是 `<dest>.part` 时路径是 `<dest>.part.dl2state`）：

```json
{"size": 104857600, "done": [0, 1, 2, "..."], "partial": {"7": 3145728}, "etag": "..."}
```

`done` 是完整段 id；`partial` 是某段已写到字节位置（断点续传用）；`etag` 不一致会判定服务器文件变化、作废旧进度。这个格式属于内部实现，后续可升版本调整。

### 1.4 其他 CLI

- `python tools\dl2d.py [--port=8765] [--no-tray] [--max-parallel=2] [--show] [--quit] [--status]`
  - 无参：前台起本地 HTTP + 托盘；`--no-tray`：只起接口（无桌面/测试）；`--status` 打印 status JSON；`--show` 让已运行实例弹出面板；`--quit` 无活动任务时请求退出（有任务返回 409，不杀下载）。
- `python tools\dl2setup.py [--startup]`：生成随机 daemon token、`tools\dl2ext\config.js`（`self.DL2_CONFIG = {"api":"http://127.0.0.1:8765","token":"..."}`）和扩展图标；`--startup` 写当前用户 Startup 快捷方式到 `pythonw tools\dl2d.py`。
- `python tools\dl2ui.py`：确保 daemon 在跑后用 Edge `--app` 打开本地管理台；`tools\下载面板.cmd` 是同等双击入口。
- `python tools\dl2q.py <清单.txt> [--parallel=N] [--dir=...]`：批量队列，直接循环调引擎；清单每行 `url | 目录 | 文件名`（目录/文件名可省）。不是 daemon 的队列。
- `tools\dl2tray.py` 由 `dl2d --no-tray` 以外的模式启动，不单独作为公共 CLI。

## 2. 本地 HTTP API（dl2d）

- Base：`http://127.0.0.1:<port>`，默认 `8765`；只绑定 loopback。
- 鉴权：除 `/api/health` 和静态 UI 外，所有 `/api/*` 要请求头 `X-DL2-Token: <token>`（`hmac.compare_digest` 比较）。Token 在 `tools\tmp\dl2d\token.txt` 首次启动自动生成；`DL2D_TOKEN` 环境变量可供 `dl2send` 使用。
- 请求/响应 JSON、UTF-8；最大请求体 512KB；`OPTIONS` 返回 204。响应含 `Access-Control-Allow-Origin: *`，但敏感接口仍需 token；不要把它暴露到公网/路由器端口转发。
- 错误体：`{"ok": false, "error": "..."}`；`/api/download`/`/api/video` 重复 URL 返回 `409 {"ok":false,"code":"duplicate","task":{...}}`。

| Method | Path | 鉴权 | 请求 | 成功响应 |
|---|---|---|---|---|
| GET | `/api/health` | 否 | — | `200 {"ok":true,"service":"dl2d","version":1,"pid":...,"port":...}` |
| GET | `/api/status` | 是 | 可带 `X-DL2-Client: dl2-extension` 表示浏览器心跳 | `200` 快照（见下） |
| POST | `/api/download` | 是 | `{"url":"https://...","dir":"D:\\Downloads","filename":"a.zip","headers":{"Cookie":"...","Referer":"..."},"engine_args":["--conns=8","--max-conns=16"]}`；`url` 必须 http/https，`dir/filename/headers/engine_args` 可省 | `202 {"ok":true,"task":{...}}` |
| POST | `/api/video` | 是 | 同上，用 `title` 替代 `filename`；`engine_args` 走视频白名单 `--fmt/--audio/--playlist` | `202 {"ok":true,"task":{...}}` |
| POST | `/api/action` | 是 | `{"id":"<task id>","action":"<动词>"}`，动词见下 | `200 {"ok":true,"task":{...}}` |
| POST | `/api/show` | 是 | `{}` | `200 {"ok":true}` 让托盘弹面板 |
| POST | `/api/open-folder` | 是 | `{}` | `200 {"ok":true}` 打开默认下载目录 |
| POST | `/api/reveal` | 是 | `{"id":"<task id>"}` | `200 {"ok":true}` 在资源管理器定位文件/目录 |
| POST | `/api/open-file` | 是 | `{"id":"<task id>"}` | `200 {"ok":true}` 打开产物；不存在返回404 |
| POST | `/api/shutdown` | 是 | `{}` | 无活动任务时 `200 {"ok":true}`；有 queued/running 返回 `409` |
| GET | `/` `/ui` `/ui/` | 否 | — | 管理台 index.html（从 `tools\dl2ui` 读） |
| GET | `/ui/config.js` | 否（同源） | — | `window.DL2_TOKEN = "...";`（运行时注入，不落仓库） |
| GET | `/assets/*` `/favicon.svg` | 否 | — | 静态资源（路径穿越防护用 `.resolve()+relative_to`） |

`/api/action` 实际动作：

- `pause`：queued → paused；running → 请求终止子进程，由回收逻辑标 paused（保留 `.part/.dl2state`）。
- `resume`：只接受 paused/failed → queued，接着从断点/重试。
- `cancel`：queued/paused/failed/duplicate → canceled 并清理产物/临时头；running 杀进程树后清理。
- `keep`：只对 duplicate → done（保留新副本）。
- `delete`：只对终态 done/failed/canceled/duplicate 删除产物及记录。

### 2.1 `/api/status` 响应

```json
{
  "ok": true, "service": "dl2d", "pid": 1234, "port": 8765, "now": 0.0,
  "items": [ /* 最近最多 60 条任务，字段见下 */ ],
  "active": 1, "queued": 0, "paused": 0, "failed": 0, "max_parallel": 2,
  "default_dir": "C:\\Users\\<user>\\Downloads",
  "total_speed": 10.5,
  "browser_connected": true,
  "overall": {"done": 0, "total": 0, "pct": 0.0}
}
```

`items[]` 每条任务字段：`id, kind(file|video), url, name, dir, dest, state, created, started, ended, total, done, speed, conns, conns_total, sources, ranges, done_ranges, exit_code, error, files, sha256, duplicate_of, warning, pct, exists, eta`。

- `state`：`queued | running | paused | failed | done | canceled | duplicate`。
- `eta` = 剩余 MB / 当前 speed（秒），未知为 null。
- `browser_connected`：最近 90 秒内有扩展以 `X-DL2-Client: dl2-extension` 访问 `/api/status`。
- 默认同时最多 2 个任务（`--max-parallel`）；队列/暂停/失败任务持久化在 `tools\tmp\dl2d\tasks.json`，重启恢复；失败/取消的过期任务留 10 分钟自动清理（`FAILED_TTL=600s`）。

## 3. 文件/运行时契约

```text
tools\tmp\dl2d\token.txt      daemon 随机 token（首次生成，权限本机）
tools\tmp\dl2d\tasks.json     任务队列账本（原子写）
tools\tmp\dl2d\daemon.log     daemon 日志
tools\tmp\dl2d\headers\<id>.json  本任务临时请求头（完成后删）
tools\tmp\dl2d\video\<id>\   视频暂存目录（暂停/重试保留）
tools\tmp\dl2-status\<pid>.json   每个引擎进程实时状态（见1.3）
tools\dl2ext\config.js        扩展配置：{api, token}（生成，本机，忽略提交）
tools\downloads?              不固定：传给 --dir 或默认用户 Downloads
```

引擎下载记录写在 `tools\下载记录.jsonl`（每行一条 JSON：ts/ok/url/path/bytes/seconds/mbps/sources/sha256）；属于本地运行数据，不提交，字段后续可能增加。

## 4. 扩展/托盘接口

- **Edge 扩展**（MV3，`tools\dl2ext\manifest.json`）：`chrome.downloads.onCreated` 接管默认下载（先取消原生项、HEAD 取 Content-Disposition，把 url + Cookie/Referer/UA/engine_args POST `/api/download`）；popup 轮询 `/api/status` 并调 `/api/action`、`/api/show`；工具栏菜单「用 dl2 下载此链接」；`webRequest` 被动嗅探视频请求 → `POST /api/video`。扩展配置是全局 `self.DL2_CONFIG = {api, token}`，由 `dl2setup.py` 写 `config.js`（不要提交）。在 `edge://extensions` 以「加载解压缩的扩展」安装，固定到工具栏。
- **托盘**：`dl2tray.py` 的 `run_tray(manager, token, port)`；图标状态包括 idle/running/queued/paused/failed/done；左键点击按 `manager` 快照画 Tk 浮窗（不随下载自动弹），右键菜单打开管理台/退出。`dl2tray_render.py:render_tray_image(task, ...)` 是纯 Pillow 离屏渲染（测试入口 `tests/test_tray_apple.py`）。
- **管理台**：由 dl2d 同端口 `/` 提供；API 同第2节；改前端需要源码/构建工具，本仓库只收录构建后的静态资源。`dl2ui.py` 仅负责起 daemon/打开应用窗。

## 5. 版本兼容规则

- `tools/dl2.py` 的 `__version__` 与根 `VERSION` 同步；Git tag `v1.0.0` 等。
- 新功能升 minor、修复升 patch、不兼容改动升 major（见 [ARCHITECTURE.md](ARCHITECTURE.md#版本号约定)）。
- 对外接口在这三处：CLI 参数、`dl2d` HTTP API/任务字段、运行时状态文件字段。改它们的含义/删字段必须升 major 并在 `CHANGELOG.md` 标注；只加可选字段/参数可升 minor。
