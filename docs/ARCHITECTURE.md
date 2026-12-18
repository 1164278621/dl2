# dl2 设计与想法

版本：v1.1.0（2026-12-18）

## 一句话

`dl2.py` 是能独立运行的纯标准库下载引擎；`dl2d.py` 负责把它变成日常可用的本地下载服务；`dl2ext`、`dl2tray`、`dl2ui` 只是三种入口，共用同一个本地队列。核心目标是**替代 IDM 的日常入口体验**（浏览器接管、队列、托盘、暂停续传），同时把调度做得比固定均分更聪明。

## 分层

仓库按目录分成两半：**`core/`** 是引擎 + daemon + CLI，不依赖 UI 也能下载；**`ui/`** 是管理台、Edge 扩展和托盘，只通过本地 API/启动 daemon 与核心配合。`tests/`、`docs/` 留在根目录。

```text
浏览器(Edge MV3 dl2ext) ─┐
命令行(core\dl2.cmd → dl2send.py) ─┼─ HTTP 127.0.0.1:8765 (X-DL2-Token)
管理台(ui\dl2ui，GET /) ─────────┘            │
                                               ▼
                                         dl2d.py 队列
                              内存队列 + core\tmp\dl2d\tasks.json
                              最多 2 个任务并行；每个任务启动一个 dl2.py 子进程
                                               │
                                               ▼
                                          dl2.py 引擎
       probe → 分块/续传 → 多连接队列 → 校验 → 原子改名 → 下载记录
                                               │
                        status JSON(core\tmp\dl2-status/<pid>.json) + stdout 日志
                                               │
                                  dl2tray.py（pystray + Tk） / Edge 弹窗轮询 /api/status
```

- 引擎不依赖守护进程；直接 `python core\dl2.py` 也能下。`dl2send.py`/`dl2.cmd` 优先入队，助手不在/选项未接队列时直接调引擎兜底。
- `dl2d` 只监听 `127.0.0.1`。令牌存在 `core\tmp\dl2d\token.txt`（首次自动生成随机值），写 API 必须带 `X-DL2-Token`。管理台由 daemon 注入 `window.DL2_TOKEN = ...` 的 `/ui/config.js`，不把令牌写进仓库。
- `dl2ext` 的 `config.js` 也是本机随机 token，`.gitignore` 排除；`dl2setup.py` 生成。
- 暂存、令牌、任务账本都在被忽略的 `core\tmp\` 下；`ui\dl2ui` 只有静态产物，运行时不需要 Node。

## 调度：读了三家之后的取舍

参考：[IDM 6.43.20.3 静态反编译 + aria2 1.37.0 源码 + Gopeed 源码]。IDM 部分只做了静态证据，不是运行时实测。

### 1. 基本单位：小段队列（不是固定大区间）

文件按 `--seg`（默认会按文件大小/连接数自动选 0.25~2MB）切成 `(index, start, end)` 段存入一个共享 `queue`。每个 worker 循环 `take()`：有队则取一个段发 `Range: bytes=start-end`，完成后写盘并标 finished；状态 `.dl2state` 只记录完整 done 段和每个段的 `partial` 写盘偏移，便于被杀后续传。段小意味着慢源抓一段不会拖住整个文件，切段/多源也更灵活。

取舍：小段请求多，但实测本机线路上 0.5~2MB 段不比大段慢；aria2 默认 `--min-split-size 20M` / `--split 5` 是为了减少大量小块的位图/调度开销，对我们这种单文件 + 最大 16 连接的场景不划算，所以没照抄。

### 2. 自动升档：默认 8 起步，实测提速才加

- 默认 `--conns=8`（起始），`--max-conns=16`（上限，最多 32）。`--max-conns` 设成与 `--conns` 相同即可固定连接数。
- 启动后先跑 8 条（旧版 1→2→4 的冷启动已取消，按小鱼的要求从 8 起）。随后每个测速窗口实测总速度（字节差/时间），达标才按 `min(起始//2, 剩余名额)` 分批加：默认 8→12→16。
- 加完一批后等 `SCALE_SETTLE`，再测一窗**加连接后**的速度：必须相对加档前提升 ≥15% 且绝对增量 ≥0.05MB/s 才保留；否则立刻把连接上限退回上一档（多出来的 worker 在下一个读块检查点退出并把当前段放回队列），本轮不再加。基线低于 0.05MB/s 或剩余量不足以让每条连接再分到一段平均大小时直接不试。
- 目的：不把“多开连接一定快”当真理。本机线路单连接实测就约 10.5MB/s 顶满，往 16 升没收益时要能自己回到 8。

**服务器限制**：收到 HTTP 418/429/503 时立刻停升，把允许连接数减半（1 秒内不重复降），并按 `Retry-After` 冷却（没有就 2s，封顶 30s）；日志打印 `源返回 HTTP 429（限流/过载），连接降到 N，暂停 Ns`。测速窗口内网络错误增量达到 3 也停止继续升档。仍保留旧的整轮失败降档 (起始→2→1)。没有做的：每个站点单独记限流历史/自定义规则、只对某域名持久化连接上限（以后需要可做）。

### 3. 慢连接接手：按 ETA，不按“活了多久”

`active` 里每个正在下载的段记录：`pos`、`end`、`start`、`speed`、`last_t`、`last_pos`、`wid`。每个 worker 每读一块更新 `pos`；约每 0.25s 按 `(pos-last_pos)/dt` 算瞬时速度，再做 `0.7*旧 + 0.3*新` 的 EWMA。空闲 worker 调 `take()` 时：

- 若没有现成队列段，就从 `active` 里挑 `剩余字节 ≥ 512KB` 且 `剩余字节/速度 > 3s` 的**预估耗时最长**者；
- 给它标记 `yield`；它读到下一个检查点会抛 `SegYield`，先把已读字节 `flush_partial` 到磁盘并记 `partials[idx]`，把段放回队列并退出当前请求；空闲 worker 取下这段并从 `partial` 继续下。

这就是 Gopeed `helpOtherConnection` 的 ETA 思路。和 Gopeed 的差别：**我们接手的是当前段剩余整块**（段最大 2MB），不再在 worker 间把段拆成两半；因为拆半段要同时改 `.dl2state` 的段账本/断点续传格式，收益只有 2MB 内的一小段，不值得首版引入。原版只按 `t0 > 3s` 且剩余最大的做法已废弃。

### 4. 多源/校验/续传（已有能力）

- `candidates()`：GitHub 链接自动带 `gh-proxy.com`/`ghfast.top` 候选；探测并行，大小/Range 一致才加入源池；`download_multi` 小段队列跨源共享，速度掉或补源池有可用地址时中途加源。
- `check_download`：校验大小；自动查找常见 `SHA256SUMS`/`*.sha256` 等同目录校验文件；也接受 `--sha256=`。不符合时不会把 `.part` 发布成正式名，退出码 2 可续传。
- 下完用 `os.replace(part, dest)` 发布，`下载记录.jsonl` 记录来源、大小、耗时、哈希。
- 多源路径暂未启用 8→16 自动升档（`download_multi` 仍用固定总并发 plan）；后续可单独给多源做按源上限，不在 v1.0.0 里。

## 守护进程与状态

`dl2d.Manager` 线程维护 `self.tasks`、`self.order`、`self.queue` 和 `self.procs`；`tasks.json` 原子写盘，重启恢复上一次 running 的排队、保留 paused/failed 供恢复。默认 `MAX_PARALLEL=2`。

任务状态：`queued` → `running` → `done`；也可 `paused`（保留 `.part/.dl2state`，可 `resume`）、`failed`（可 `resume` 重试）、`canceled`（清半成品/状态）；下完发现内容与已有文件重复时标 `duplicate`，由 `keep`（保留）或 `cancel`（删除新副本）确认。终态 failed/canceled 有过期清理（默认 10 分钟），下载中的不会清。

`/api/status` 返回的每条任务含 `id, kind, url, name, dir, dest, state, total, done, speed, conns, conns_total, sources, ranges, done_ranges, exit_code, error, files, sha256, duplicate_of, warning, pct, exists, eta`。`ranges` 是各活跃连接的 `[pos, end]`，`done_ranges` 是已完成/已写盘的字节区间（已合并）；托盘/扩展按它们画真实分段进度和红线。每条连接的速度后端已在 `active` 里采样供调度，但还未加入 `ranges`/任务对外字段（按约定排最后）。

## 浏览器扩展/托盘/管理台

- 扩展后台 `chrome.downloads.onCreated` 立即取消浏览器原生下载，取下载 URL 与当前页 Cookie/Referer/UA（含 HEAD 取 Content-Disposition 文件名），POST `/api/download`；后台不在时不拦截，`blob/data` 留给浏览器。扩展每 ~20s 用 `X-DL2-Client: dl2-extension` 心跳 `/api/status`，daemon 据此给出 `browser_connected`。
- 视频嗅探用 `webRequest` 被动观察 main_frame/headers，只收 HLS/DASH/常见视频后缀及对应 MIME，每标签最多 20 条，存 `chrome.storage.session`；点“交给 dl2” POST `/api/video`，由引擎 `--video` 调 yt-dlp（自动加 `--add-header` 带 Cookie/Referer，`--video-stage` 每任务目录支持重试续传，`--result-file` 回传产物），ffmpeg 合并；暂停/取消杀进程树并清分片。
- `dl2tray.py` 用 pystray 托盘图标 + Tk 浮窗；只在点击图标时显示，不自动弹窗（用户明确说自动弹像广告）。渲染在 `dl2tray_render.py`（Pillow 离屏），旧 Win11 绘制已删除。`dl2round.py` 只处理 Edge 弹窗原生窗口圆角。
- `dl2ui/` 是 SoybeanAdmin/Vue 3/Naive UI 的静态构建，`dl2d` 的 `/`、`/ui/config.js`、`/assets/*` 直接提供；改 UI 源码才需要 Node，日常使用不需要。

## 版本号约定

- `VERSION` 文件与 `core/dl2.py` 的 `__version__` 保持同一个值；Git tag 为 `v<版本>`（例如 `v1.0.0`），GitHub Release 标题与 tag 同名。
- 新功能/新接口 → 升 minor（1.0.0 → 1.1.0）；修复/小改 → 升 patch（1.0.0 → 1.0.1）；不兼容改动 → major（1.0.0 → 2.0.0）。每次更新在 `CHANGELOG.md` 写日期、变动、接口影响、测试结果。从 1.0.0 开始，不再用无编号的“第几批”当版本。

## 没做/风险

- 真实高并发服务器限流、封 IP 风控只按 418/429/503 与错误数应对，不保证所有站点友善；默认上限 16，不建议随手改高。
- 自动升档需要至少几秒测速窗口才决定；几秒内就下完的小文件不会升档，也不需要。
- 多源自动升档、按站点持久上限、每条连接速度 UI、代理自动切换等未做。
- 托盘/扩展/管理台是 Windows 桌面环境；非 Windows 只能直接跑 `dl2.py` 核心。
