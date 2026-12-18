"""dl2 回归测试：本地起 HTTP 服务，验证 Range 被忽略、校验失败、盲下回退。"""
import hashlib
import importlib.util
import contextlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = Path(__file__).resolve().parents[1]
DL2 = ROOT / "tools" / "dl2.py"
FILES = {"ignore.bin": b"x" * (2 * 1024 * 1024),
         "ranged.bin": bytes(range(256)) * 8192,
         "auth.bin": bytes(range(256)) * 4096,
         "small.txt": b"hello world\n" * 1000,
         "blind.bin": b"blind data\n" * 1000}


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/auth.bin" and (
                self.headers.get("Cookie") != "sid=abc; theme=dark"
                or self.headers.get("Referer") != "https://example.test/page"):
            self.send_error(403)
            return
        if self.path.startswith("/blind.bin") and self.headers.get("Range"):
            self.send_response(503)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        data = FILES.get(self.path.lstrip("/"))
        if data is None:
            self.send_error(404)
            return
        rng = self.headers.get("Range")
        if rng and self.path.lstrip("/") in ("ranged.bin", "auth.bin"):
            a, b = rng.removeprefix("bytes=").split("-")
            start, end = int(a), int(b) if b else len(data) - 1
            part = data[start:end + 1]
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{end}/{len(data)}")
            self.send_header("Content-Length", str(len(part)))
            self.end_headers()
            self.wfile.write(part)
            return
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        try:
            self.wfile.write(data)
        except OSError:
            pass

    def log_message(self, *args):
        pass


def run_dl2(*args):
    p = subprocess.run([sys.executable, str(DL2), *args], cwd=ROOT, capture_output=True,
                       text=True, encoding="utf-8", errors="replace", timeout=40)
    return p.returncode, p.stdout + p.stderr


def check(name, args, code, dest, data):
    returncode, out = run_dl2(*args)
    assert returncode == code, f"{name}: exit {returncode}, expected {code}\n{out[-1500:]}"
    assert (dest.exists() == (data is not None)), f"{name}: dest existence mismatch"
    if data is not None:
        assert dest.read_bytes() == data, f"{name}: content mismatch"
    print("PASS", name)


def main():
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        with tempfile.TemporaryDirectory(prefix="dl2test-") as td:
            td = Path(td)
            # 1. 服务器忽略 Range：应走单连接下完，不能掉进空多源列表
            d = td / "norange"
            check("Range ignored >1MB", [f"{base}/ignore.bin", str(d), "ignore.bin", "--no-checksum"],
                  0, d / "ignore.bin", FILES["ignore.bin"])
            assert not (d / "ignore.bin.part").exists()
            d = td / "ranged"
            check("Range supported still works", [f"{base}/ranged.bin", str(d), "ranged.bin",
                                                  "--no-checksum"],
                  0, d / "ranged.bin", FILES["ranged.bin"])

            # 2. 哈希失败不得留下正式文件，重跑也不能直接“跳过”报成功
            d = td / "badhash"
            rc, out = run_dl2(f"{base}/small.txt", str(d), "small.txt", "--sha256=" + "0" * 64)
            assert rc == 2 and not (d / "small.txt").exists(), f"bad hash: rc={rc}\n{out[-1500:]}"
            good = hashlib.sha256(FILES["small.txt"]).hexdigest()
            rc, out = run_dl2(f"{base}/small.txt", str(d), "small.txt", "--sha256=" + good)
            assert rc == 0 and (d / "small.txt").read_bytes() == FILES["small.txt"], out[-1500:]
            print("PASS bad hash does not publish")

            # 3. 盲下兜底同样要校验 --sha256
            d = td / "blind"
            rc, out = run_dl2(f"{base}/blind.bin", str(d), "blind.bin", "--sha256=" + "0" * 64)
            assert rc == 2 and not (d / "blind.bin").exists(), f"blind hash: rc={rc}\n{out[-1500:]}"
            print("PASS blind fallback verifies hash")

            # 4. 校验文件只认精确文件名，不能被同名后缀抢走哈希
            spec = importlib.util.spec_from_file_location("dl2", DL2)
            m = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(m)
            h1, h2 = "a" * 64, "b" * 64
            txt = f"{h1}  app.zip\n{h2}  myapp.zip\n"
            assert m._parse_checksum(txt, "myapp.zip") == h2
            assert m._parse_checksum(f"{h1}  app.zip\n", "myapp.zip") is None
            print("PASS checksum exact name")

            # 5. 续传时不能拿整个文件大小去卡空间
            d = td / "resume"
            d.mkdir()
            name = "ranged.bin"
            part = d / (name + ".part")
            part.write_bytes(FILES[name])
            state = d / (name + ".part.dl2state")
            seg = 256 * 1024
            done = list(range((len(FILES[name]) + seg - 1) // seg))
            state.write_text(json.dumps({"size": len(FILES[name]), "done": done}),
                             encoding="utf-8")
            m.free_space = lambda _: 0
            old_argv = sys.argv
            sys.argv = [str(DL2), f"{base}/ranged.bin", str(d), name, "--no-checksum"]
            try:
                with contextlib.redirect_stdout(io.StringIO()) as out:
                    rc = m.main()
            finally:
                sys.argv = old_argv
            assert rc == 0 and (d / name).read_bytes() == FILES[name], out.getvalue()[-1500:]
            print("PASS resume ignores full-size space check")

            # 6. 浏览器登录态：Cookie / Referer 要同时带到探测与分段请求，headers-file 也一样
            d = td / "auth"
            hdr = d / "headers.json"
            d.mkdir()
            hdr.write_text(json.dumps({"Cookie": "sid=abc; theme=dark",
                                       "Referer": "https://example.test/page"}), encoding="utf-8")
            check("headers file reaches probe and ranged worker",
                  [f"{base}/auth.bin", str(d), "auth.bin", "--no-checksum",
                   f"--headers-file={hdr}"], 0, d / "auth.bin", FILES["auth.bin"])
            d2 = td / "auth2"
            check("repeated --header flags work",
                  [f"{base}/auth.bin", str(d2), "auth.bin", "--no-checksum",
                   "--header=Cookie: sid=abc; theme=dark",
                   "--header=Referer: https://example.test/page"],
                  0, d2 / "auth.bin", FILES["auth.bin"])
    finally:
        server.shutdown()


if __name__ == "__main__":
    main()
