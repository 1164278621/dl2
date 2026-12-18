"""dl2 自动升档/降档 + 按 ETA 选慢连接 的本地回归测试。

用本机限速 HTTP 源模拟：
1) 每条连接独立限速（连接越多总速越快）→ 2→3→4 都应保留；
2) 全站共享限速（加连接不涨速）→ 升到 3 后应退回 2；
3) 首次请求 429（Retry-After: 0）→ 应降档且随后仍能下完。
"""
import contextlib
import hashlib
import importlib.util
import io
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DL2 = ROOT / "tools" / "dl2.py"

MODE = "per_conn"
DATA = b""
RATE = 400 * 1024          # bytes/s
CHUNK = 16 * 1024
RATE_LOCK = threading.Lock()
RATE_STATE = {"next": 0.0, "rejects": 0}
REJECT_LIMIT = 2
SLOW_SERVED = {"done": False}


class Handler(BaseHTTPRequestHandler):
    # HTTP/1.0：每个 Range 请求独立连接，和现有 test_dl2.py 的测试源一致，也避免测速时服务端 keep-alive 收尾噪音。
    protocol_version = "HTTP/1.0"

    def do_GET(self):
        global DATA
        rng = self.headers.get("Range", "")
        if not rng.startswith("bytes="):
            self.send_error(400)
            return
        a, b = rng[6:].split("-", 1)
        start, end = int(a), int(b)
        end = min(end, len(DATA) - 1)
        if MODE == "reject_first":
            with RATE_LOCK:
                reject = RATE_STATE["rejects"] < REJECT_LIMIT
                if reject:
                    RATE_STATE["rejects"] += 1
            if reject:
                self.send_response(429)
                self.send_header("Retry-After", "0")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
        part = DATA[start:end + 1]
        slow = False
        if MODE == "steal_slow_first":
            with RATE_LOCK:
                slow = start == 0 and not SLOW_SERVED["done"]
                if slow:
                    SLOW_SERVED["done"] = True
        self.send_response(206)
        self.send_header("Content-Range", f"bytes {start}-{end}/{len(DATA)}")
        self.send_header("Content-Length", str(len(part)))
        self.end_headers()
        try:
            step = 4096 if slow else CHUNK
            for off in range(0, len(part), step):
                piece = part[off:off + step]
                if slow:
                    time.sleep(len(piece) / (16 * 1024))   # 一条 16KB/s 的慢连接，0.25s 后就会被判为慢
                    self.wfile.write(piece)
                    self.wfile.flush()
                    continue
                if MODE == "shared":
                    with RATE_LOCK:
                        now = time.time()
                        if RATE_STATE["next"] < now:
                            RATE_STATE["next"] = now
                        slot = RATE_STATE["next"]
                        RATE_STATE["next"] = slot + len(piece) / RATE
                    wait = slot - time.time()
                    if wait > 0:
                        time.sleep(wait)
                elif MODE in ("per_conn", "reject_first"):
                    time.sleep(len(piece) / RATE)
                self.wfile.write(piece)
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass

    def log_message(self, *args):
        pass


def load_module():
    spec = importlib.util.spec_from_file_location("dl2_adaptive_test", DL2)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    # 测试把测速窗口缩短；生产默认是 1.5s/1.5s/1.0s。
    m.SCALE_WARMUP = 0.2
    m.SCALE_WINDOW = 0.5
    m.SCALE_SETTLE = 0.2
    m.SCALE_MIN_SPEED = 0.02
    m.STEAL_THRESHOLD_SEC = 3.0
    return m


def run_round(m, url, dest, **kw):
    info = {"size": len(DATA), "final": url, "etag": "test"}
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        ok = m.download_ranged(url, info, str(dest), kw.pop("conns", 2), 0.25,
                               2, 15, etag="test", **kw)
    return ok, buf.getvalue()


def test_victim_picker(m):
    MB = 1024 * 1024
    active = {
        1: {"pos": 0, "end": 2 * MB - 1, "speed": 1 * MB, "yield": False},
        2: {"pos": 0, "end": 5 * MB - 1, "speed": 1 * MB, "yield": False},
        3: {"pos": 0, "end": 20 * MB - 1, "speed": 1 * MB, "yield": True},
        4: {"pos": 0, "end": 400 * 1024 - 1, "speed": 1024.0, "yield": False},
    }
    victim, eta = m._pick_steal_victim(active, time.time())
    assert victim == 2 and 4.9 < eta < 5.1, (victim, eta)
    print("PASS ETA victim picker")


def main():
    global MODE, DATA
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}/file.bin"
    try:
        m = load_module()
        test_victim_picker(m)
        with tempfile.TemporaryDirectory(prefix="dl2adapt-") as td:
            td = Path(td)
            # 1) 每连接限速：加连接真的涨速 → 全部保留到 4
            MODE, DATA = "per_conn", bytes(range(256)) * (16 * 1024)   # 4MB
            dest = td / "grow.part"
            ok, out = run_round(m, base, dest, conns=2, max_conns=4)
            assert ok and dest.read_bytes() == DATA, out[-2000:]
            assert "自动升档 2→3" in out and "自动升档 3→4" in out, out[-4000:]
            print("PASS per-connection limit grows 2→3→4")

            # 2) 全站共享限速：加连接不涨速 → 退回 2，不再升
            MODE, DATA = "shared", bytes(range(256)) * (6 * 1024)      # 1.5MB
            RATE_STATE.update({"next": 0.0, "rejects": 0})
            dest = td / "rollback.part"
            ok, out = run_round(m, base, dest, conns=2, max_conns=4)
            assert ok and dest.read_bytes() == DATA, out[-2000:]
            assert "自动升档没涨速" in out and "退回 2 连接" in out, out[-4000:]
            assert "自动升档 2→3" not in out, out[-4000:]   # 3 没保住，不算升档
            print("PASS shared cap rolls back to 2")

            # 3) 429：起始 2 条，前两个请求回 429 → 降到 1，重试后下完
            MODE, DATA = "reject_first", bytes(range(256)) * (4 * 1024)  # 1MB
            RATE_STATE.update({"next": 0.0, "rejects": 0})
            m.SCALE_WARMUP = 3.0        # 本用例只验降档，不让自动升档插手
            dest = td / "reject.part"
            ok, out = run_round(m, base, dest, conns=2, max_conns=4)
            assert ok and dest.read_bytes() == DATA, out[-2000:]
            assert "HTTP 429" in out and "连接降到 1" in out, out[-4000:]
            print("PASS 429 lowers connections and completes")

            # 4) 按 ETA 接手：第一条 Range 很慢，空闲连接把它的剩余段接走，总耗时应远小于慢速跑完整段
            MODE, DATA = "steal_slow_first", bytes(range(256)) * (24 * 1024)   # 6MB = 6 个 1MB 段
            SLOW_SERVED["done"] = False
            m.SCALE_WARMUP = 99.0      # 本用例只验慢连接接手，不触发升档
            dest2 = td / "steal.part"
            info = {"size": len(DATA), "final": base, "etag": "test"}
            buf = io.StringIO()
            t0 = time.time()
            with contextlib.redirect_stdout(buf):
                ok = m.download_ranged(base, info, str(dest2), 2, 1.0, 2, 15, etag="test", max_conns=2)
            out = buf.getvalue()
            assert ok and dest2.read_bytes() == DATA, out[-2000:]
            assert "空闲连接接走慢段" in out, out[-4000:]
            assert time.time() - t0 < 10, f"steal took too long: {time.time() - t0:.1f}s"
            print("PASS idle connection steals slow chunk by ETA")
    finally:
        server.shutdown()


if __name__ == "__main__":
    main()
