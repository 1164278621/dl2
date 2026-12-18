"""dl2d 本地 API 集成测试：令牌、排队、带登录态下载、完成落盘、重名不覆盖。"""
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

BODY = (b"dl2d browser handoff test\n" * 10000)
SEEN = []


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/file.bin":
            if self.headers.get("Cookie") != "sid=test" or not self.headers.get("Referer"):
                self.send_error(403)
                return
            SEEN.append(dict(self.headers))
            self.send_response(200)
            self.send_header("Content-Length", str(len(BODY)))
            self.end_headers()
            self.wfile.write(BODY)
            return
        self.send_error(404)

    def log_message(self, *args):
        pass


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


def main():
    file_server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=file_server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{file_server.server_address[1]}/file.bin"
    token = "test-secret"
    mgr = dl2d.Manager(max_parallel=1)
    api = ThreadingHTTPServer(("127.0.0.1", 0), dl2d.make_handler(mgr, token))
    mgr.port = api.server_address[1]
    threading.Thread(target=api.serve_forever, daemon=True).start()
    try:
        assert call(mgr.port, "GET", "/api/health")[0] == 200
        assert call(mgr.port, "GET", "/api/status")[0] == 401
        assert call(mgr.port, "POST", "/api/download", {"url": "file:///nope"})[0] == 401
        assert call(mgr.port, "POST", "/api/download", {"url": "file:///nope"}, token)[0] == 400
        with tempfile.TemporaryDirectory(prefix="dl2d-test-") as td:
            payload = {"url": url, "filename": "browser.bin", "dir": td,
                       "headers": {"Cookie": "sid=test", "Referer": "https://example.test/"}}
            code, res = call(mgr.port, "POST", "/api/download", payload, token)
            assert code == 202 and res["ok"], res
            first = res["task"]
            code, res2 = call(mgr.port, "POST", "/api/download", payload, token)
            assert code == 409 and res2.get("code") == "duplicate", res2
            second = res2["task"]
            assert second["id"] == first["id"] and second["name"] == first["name"], (first, second)
            print("PASS API auth, validation, queue and duplicate URL rejected")
            deadline = time.time() + 25
            status = {}
            while time.time() < deadline:
                code, status = call(mgr.port, "GET", "/api/status", token=token)
                states = {x["id"]: x["state"] for x in status["items"]}
                if all(states.get(x["id"]) == "done" for x in (first, second)):
                    break
                time.sleep(0.2)
            else:
                raise AssertionError("tasks did not finish: " + json.dumps(status, ensure_ascii=False))
            a, b = Path(first["dest"]), Path(second["dest"])
            assert a.read_bytes() == BODY and b.read_bytes() == BODY
            assert hashlib.sha256(a.read_bytes()).hexdigest() == hashlib.sha256(BODY).hexdigest()
            assert "header_file" not in status["items"][0] and "headers" not in status["items"][0]
            assert SEEN and SEEN[0].get("Cookie") == "sid=test"
            print("PASS browser cookie/referer reached dl2 and both files verified")
            code, res = call(mgr.port, "POST", "/api/show", {}, token)
            assert code == 200 and mgr.show_requested
            code, _ = call(mgr.port, "POST", "/api/shutdown", {}, token)
            assert code == 200 and mgr.exit_event.is_set()
            print("PASS show + clean shutdown")
    finally:
        api.shutdown()
        api.server_close()
        file_server.shutdown()
        file_server.server_close()


if __name__ == "__main__":
    main()
