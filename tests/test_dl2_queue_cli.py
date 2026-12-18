r"""dl2send 队列入口回归：tools\dl2.cmd 的 argv 进 dl2d、托盘可见、带校验和 Cookie 落盘。"""
import contextlib
import hashlib
import io
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import shutil
import sys
import threading
import time
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import dl2d  # noqa: E402
import dl2send  # noqa: E402

BODY = (b"dl2d cli queue regression\n" * 20000)
EXPECTED = hashlib.sha256(BODY).hexdigest()
GATE = threading.Event()
SEEN = []


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path != "/queued.bin":
            self.send_error(404)
            return
        if self.headers.get("Cookie") != "sid=test":
            self.send_error(403)
            return
        SEEN.append(dict(self.headers))
        self.send_response(200)
        self.send_header("Content-Length", str(len(BODY)))
        self.send_header("Content-Type", "application/octet-stream")
        self.end_headers()
        if not GATE.wait(10):
            return
        try:
            self.wfile.write(BODY)
            self.wfile.flush()
        except OSError:
            pass

    def log_message(self, *args):
        pass


def main():
    files = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=files.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{files.server_address[1]}/queued.bin"
    td = ROOT / "tests" / "_out" / ("test-cli-" + uuid.uuid4().hex[:8])
    td.mkdir()
    try:
        out = Path(td) / "out"
        state_path = Path(td) / "tasks.json"
        token = "test-secret"
        mgr = dl2d.Manager(max_parallel=1, state_path=state_path)
        api = ThreadingHTTPServer(("127.0.0.1", 0), dl2d.make_handler(mgr, token))
        mgr.port = api.server_address[1]
        threading.Thread(target=api.serve_forever, daemon=True).start()
        result, buf = {}, io.StringIO()

        def worker():
            with contextlib.redirect_stdout(buf):
                result["rc"] = dl2send.run(
                    [url, str(out), "queued.bin", "--sha256=" + EXPECTED,
                     "--conns=2", "--stall=15", "--header=Cookie: sid=test"],
                    port=mgr.port, token=token)

        th = threading.Thread(target=worker)
        th.start()
        try:
            deadline = time.time() + 8
            seen = []
            while time.time() < deadline:
                code, st = dl2d.local_get(mgr.port, "/api/status", token)
                assert code == 200 and st["ok"]
                if st["items"]:
                    seen.append(st["items"][0]["state"])
                    if st["items"][0]["state"] == "running":
                        break
                time.sleep(0.02)
            assert "running" in seen, f"任务没进队列: {seen}, out={buf.getvalue()}"
            assert len(mgr.tasks) == 1
            task = next(iter(mgr.tasks.values()))
            assert "--sha256=" + EXPECTED in task["engine_args"]
            assert "--conns=2" in task["engine_args"] and "--stall=15" in task["engine_args"]
            GATE.set()
            th.join(25)
            assert not th.is_alive() and result.get("rc") == 0, (result, buf.getvalue())
            final = mgr.public(task)
            assert final["state"] == "done" and final["sha256"] == EXPECTED, final
            dest = Path(task["dest"])
            assert dest.parent == out and dest.read_bytes() == BODY
            assert "sid=test" not in state_path.read_text(encoding="utf-8")
            assert SEEN and SEEN[0].get("Cookie") == "sid=test"
            assert "已入队" in buf.getvalue() and '"via": "dl2d"' in buf.getvalue()
            print("PASS tools/dl2.cmd argv -> dl2d queue -> tray snapshot -> done with sha256 + Cookie")
        finally:
            GATE.set()
            th.join(5)
            mgr.exit_event.set()
            api.shutdown()
            api.server_close()
            files.shutdown()
            files.server_close()
    finally:
        shutil.rmtree(td, ignore_errors=True)


if __name__ == "__main__":
    main()
