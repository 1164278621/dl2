# 测试记录（v1.1.2：完成任务记录自动过期后重跑全部 7 个文件）

测试日期：2026-12-19（Asia/Shanghai），v1.1.2 变更后重跑  
环境：Windows / Python 3（本机 Python 解释器）  
测试位置：**独立仓库 `发布\dl2\tests\`**（现在 `core/`、`ui/` 分目录，测试路径也是仓库相对）

## 本次在独立仓库实际跑的（全部通过）

| 测试文件 | 验什么 | 本次结果 |
|---|---|---|
| `tests/test_dl2.py` | Range 被忽略回退单连接；Range 正常；坏 SHA 不发布正式文件；盲下校验；校验文件名精确匹配；续传空间检查；Cookie/Referer 到探测和分段请求；重复 `--header` | **8 PASS** |
| `tests/test_dl2_adaptive.py` | `_pick_steal_victim` 按 ETA；每连接限速时 2→3→4 升档保留；全站共享限速时加连接不涨退档回 2；首次 429 降到 1 并完成；慢源一段被空闲连接按 ETA 接手 | **5 PASS** |
| `tests/test_dl2d.py` | 鉴权；参数校验；入队；同 URL 活跃任务重复提交返回 409 duplicate（旧测试期望自动改名，已按现有契约更新）；Cookie/Referer 到 dl2；两文件校验；show；shutdown | **3 PASS** |
| `tests/test_dl2d_controls.py` | 8MB/8 连接慢源暂停落盘（3,276,800B）；销毁 Manager 重建后恢复 paused 并续传，SHA256 一致，线上只多约 1.8MB；下载中取消清掉 part/state/final | **3 PASS** |
| `tests/test_dl2d_expire.py` | 旧 failed/canceled 过期并清半成品；旧 done 过期只清记录、文件保留；fresh done、paused、duplicate 不动；重载不复活；调度线程自动清过期 done（v1.1.2 更新） | **1 PASS** |
| `tests/test_dl2_queue_cli.py` | CLI argv → dl2d 队列 running → 托盘快照 → 带 sha256/Cookie → done | **1 PASS** |
| `tests/test_tray_apple.py` | Apple 风托盘渲染各状态尺寸/命中区/红线；Pillow 输出 | **PASS** |

运行方式（在新仓库根目录）：

```powershell
python tests\test_dl2.py
python tests\test_dl2_adaptive.py
python tests\test_dl2d.py
python tests\test_dl2d_controls.py
python tests\test_dl2d_expire.py
python tests\test_dl2_queue_cli.py
python tests\test_tray_apple.py
```

上面的结果来自 v1.1.0/v1.1.1 时的实际逐条运行，日志在 `tests\_out\logs\`（被 `.gitignore` 排除）。v1.1.2 新增 done 过期后，**同一组 7 个测试文件又全部重跑通过**（结果见上表）。原工作区 `test_dl2d.py` 的旧断言（同 URL 第二个任务自动改名）此前失败；原因是 `dl2d` 已改成同 URL 活跃时抛 `DuplicateTask`/API 409，独立仓库测试已改成断言 409 duplicate。

## 本次没有重跑的（历史验证/需要额外环境，不计入上表）

- **Edge 真实默认下载接管**：之前在工作区实测过需要 Cookie 的链接被扩展接管、dl2 下完 SHA256 一致；需真实 Edge 用户配置和 `config.js`，本次未重跑。
- **视频模式/HLS 视频嗅探**：之前工作区有 `test_video_auth.py`/`test_video_sniff.mjs` 的验证，需要 `yt-dlp`、`ffmpeg`、本地 fixture 和无头 Edge；独立仓库不随附这些二进制/fixture，本次未重跑。
- **真实托盘反复暂停/继续**：前一轮工作区已做，本次只跑了 `test_tray_apple.py` 的渲染与命中区单元验证。下载管理台已删除，不再验证/保留。
- **跨机/其他 Windows 版本**：未测；代码默认用户 Downloads，托盘/扩展只在 Windows 桌面环境验证。

## 复现测试的小提示

- 各 Python 测试会临时起本机 HTTP 服务（随机端口）并在临时目录/`tests\_out` 写文件；测试结束自动清。
- `test_dl2_adaptive.py` 为了快把测速窗口缩短为 0.5s，生产默认 `SCALE_WINDOW=1.5`、`SCALE_SETTLE=1.0`；阈值按比例相同（+15%、+0.05MB/s）。它用本地限速/共享限速/429 服务把升档、退档、降档、ETA 接手全部触发了真实分支，不是只测纯函数。
- `test_dl2d_controls.py` 会 kill 子进程（Windows `taskkill /T`），测试目的就是模拟暂停/取消。
