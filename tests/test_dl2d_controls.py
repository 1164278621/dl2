"""dl2d 控制测试：慢速 Range 源上暂停→落盘→重启助手→继续下单，取消清理半成品。"""
import hashlib
import http.client
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import sys
import tempfile
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import dl2d  # noqa: E402

BODY = bytes(range(256)) * (8 * 1024 * 1024 // 256)
SENT = {"bytes": 0, "ranges": [], "lock": threading.Lock()}


class SlowHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_GET(self):
        if self.path.split("?")[0] != "/slow.bin":
            self.send_error(404)
            return
        rng = self.headers.get("Range")
        start, end = 0, len(BODY) - 1
        if rng and rng.startswith("bytes="):
            a, _, b = rng[6:].partition("-")
            start = int(a)
            end = min(int(b), len(BODY) - 1) if b else len(BODY) - 1
        data = BODY[start:end + 1]
        self.send_response(206 if rng else 200)
        if rng:
            self.send_header("Content-Range", f"bytes {start}-{end}/{len(BODY)}")
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        with SENT["lock"]:
            SENT["ranges"].append((time.time(), start, end))
        try:
            for i in range(0, len(data), 16384):
                chunk = data[i:i + 16384]
                self.wfile.write(chunk)
                self.wfile.flush()
                with SENT["lock"]:
                    SENT["bytes"] += len(chunk)
                time.sleep(0.08)       # 约 200KB/s/连接，8 条约 1.6MB/s
        except (BrokenPipeError, ConnectionResetError):
            pass

    def log_message(self, *args):
        pass


class QuietServer(ThreadingHTTPServer):
    def handle_error(self, request, client_address):
        pass      # 主动终止下载会留下 Windows 10054 的套接字日志，不是测试失败


def call(port, method, path, obj=None, token=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    headers = {"Content-Type": "application/json"}
    if token is not None:
        headers["X-DL2-Token"] = token
    c.request(method, path, json.dumps(obj).encode() if obj is not None else None, headers)
    r = c.getresponse()
    data = r.read()
    c.close()
    return r.status, json.loads(data.decode("utf-8"))


def wait_task(port, token, tid, states, timeout=30):
    end = time.time() + timeout
    last = None
    while time.time() < end:
        code, s = call(port, "GET", "/api/status", token=token)
        last = next((x for x in s["items"] if x["id"] == tid), None)
        if last and last["state"] in states:
            return last
        time.sleep(0.1)
    raise AssertionError(f"task {tid} did not reach {states}: {last}")


def main():
    files = QuietServer(("127.0.0.1", 0), SlowHandler)
    files.daemon_threads = True
    threading.Thread(target=files.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{files.server_address[1]}/slow.bin"
    token = "control-secret"
    with tempfile.TemporaryDirectory(prefix="dl2d-ctrl-") as td:
        td = Path(td)
        statefile = td / "tasks.json"
        mgr = dl2d.Manager(max_parallel=1, state_path=statefile)
        api = ThreadingHTTPServer(("127.0.0.1", 0), dl2d.make_handler(mgr, token))
        mgr.port = api.server_address[1]
        port = mgr.port
        threading.Thread(target=api.serve_forever, daemon=True).start()
        code, res = call(port, "POST", "/api/download",
                         {"url": url, "filename": "pause-resume.bin", "dir": str(td)}, token)
        assert code == 202, res
        tid = res["task"]["id"]
        running = wait_task(port, token, tid, {"running"})
        # 等真的写出一些数据再暂停，防止暂停在探测阶段（没东西可续）
        end = time.time() + 10
        while time.time() < end:
            s = call(port, "GET", "/api/status", token=token)[1]
            t = next(x for x in s["items"] if x["id"] == tid)
            if t["state"] == "running" and t["done"] >= 1024 * 1024:
                break
            if t["state"] in ("done", "failed"):
                raise AssertionError(f"too fast: {t}")
            time.sleep(0.1)
        else:
            raise AssertionError("no progress before pause")
        code, res = call(port, "POST", "/api/action", {"id": tid, "action": "pause"}, token)
        assert code == 200, res
        paused = wait_task(port, token, tid, {"paused"})
        assert 0 < paused["done"] < len(BODY), paused
        part = Path(paused["dest"] + ".part")
        assert part.exists() and (Path(paused["dest"] + ".part.dl2state")).exists(), "resume state missing"
        assert not Path(paused["dest"]).exists(), "final file must not exist while paused"
        saved = json.loads(statefile.read_text(encoding="utf-8"))
        assert any(x["id"] == tid and x["state"] == "paused" for x in saved), "paused state not persisted"
        sent_at_pause = SENT["bytes"]
        print("PASS pause saved progress", paused["done"], "bytes", "wire", sent_at_pause)

        # 模拟助手退出 + 重启：另一个 Manager 从同一 tasks.json 恢复
        assert mgr.request_exit(), "paused task must not block daemon exit"
        mgr._scheduler_thread.join(timeout=3)
        api.shutdown(); api.server_close()
        mgr2 = dl2d.Manager(max_parallel=1, state_path=statefile)
        api2 = ThreadingHTTPServer(("127.0.0.1", 0), dl2d.make_handler(mgr2, token))
        mgr2.port = api2.server_address[1]
        port2 = mgr2.port
        threading.Thread(target=api2.serve_forever, daemon=True).start()
        try:
            _, s = call(port2, "GET", "/api/status", token=token)
            recovered = next(x for x in s["items"] if x["id"] == tid)
            assert recovered["state"] == "paused" and recovered["done"] == paused["done"], recovered
            code, res = call(port2, "POST", "/api/action",
                             {"id": tid, "action": "resume"}, token)
            assert code == 200 and res["task"]["state"] == "queued", res
            done = wait_task(port2, token, tid, {"done", "failed"}, timeout=40)
            assert done["state"] == "done", done
            dest = Path(done["dest"])
            assert dest.exists() and hashlib.sha256(dest.read_bytes()).hexdigest() == hashlib.sha256(BODY).hexdigest()
            wire = SENT["bytes"]
            # 若从头重下，wire 会多出暂停前已经发过的那部分；续传只允许少量在途丢字节
            assert wire < len(BODY) + sent_at_pause * 0.75, (wire, len(BODY), sent_at_pause)
            print("PASS paused task survived manager restart and resumed", {"done": done["done"],
                                                                           "wire": wire, "sent_before_pause": sent_at_pause})

            # 取消：再下一个慢任务，跑到一半取消，成品/半成品/状态都应清掉
            code, res = call(port2, "POST", "/api/download",
                             {"url": url, "filename": "cancel-me.bin", "dir": str(td)}, token)
            tid2 = res["task"]["id"]
            end = time.time() + 10
            while time.time() < end:
                s = call(port2, "GET", "/api/status", token=token)[1]
                t2 = next(x for x in s["items"] if x["id"] == tid2)
                if t2["state"] == "running" and t2["done"] > 0:
                    break
                if t2["state"] in ("done", "failed"):
                    raise AssertionError(f"too fast to cancel: {t2}")
                time.sleep(0.1)
            code, res = call(port2, "POST", "/api/action",
                             {"id": tid2, "action": "cancel"}, token)
            assert code == 200, res
            canceled = wait_task(port2, token, tid2, {"canceled", "done", "failed"}, timeout=10)
            assert canceled["state"] == "canceled", canceled
            for leftover in (canceled["dest"], canceled["dest"] + ".part",
                             canceled["dest"] + ".part.dl2state"):
                assert not Path(leftover).exists(), f"leftover: {leftover}"
            print("PASS cancel removed partial, state and final path")
        finally:
            api2.shutdown(); api2.server_close()
            files.shutdown(); files.server_close()


if __name__ == "__main__":
    main()
