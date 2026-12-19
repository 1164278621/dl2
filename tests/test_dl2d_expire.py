"""dl2d 过期清理：失败/取消清半成品；完成记录过期只清记录，不删文件。"""
import os
from pathlib import Path
import shutil
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "core"))
import dl2d  # noqa: E402


def make_task(tid, state, ended, dest, **extra):
    t = {"id": tid, "kind": "file", "url": "http://example.invalid/" + tid,
         "name": os.path.basename(dest), "dir": os.path.dirname(dest), "dest": dest,
         "state": state, "created": ended - 1, "started": ended - 1, "ended": ended,
         "total": 0, "done": 0, "speed": 0, "conns": 0, "conns_total": 0,
         "sources": [], "ranges": [], "done_ranges": [], "exit_code": None,
         "error": "", "header_file": ""}
    t.update(extra)
    return t


def main():
    td = ROOT / "tests" / "_out" / f"dl2d-expire-test-{os.getpid()}"
    td.mkdir(parents=True, exist_ok=True)
    try:
        statefile = td / "tasks.json"
        mgr = dl2d.Manager(max_parallel=1, state_path=statefile, auto_start=False)
        now = time.time()
        old = now - dl2d.FAILED_TTL - 1
        old_done = now - dl2d.DONE_TTL - 1
        fresh_done = now - dl2d.DONE_TTL + 30

        def add(t):
            mgr.tasks[t["id"]] = t
            mgr.order.append(t["id"])
            return t

        old_dest = str(td / "old.bin")
        Path(old_dest + ".part").write_bytes(b"partial")
        Path(old_dest + ".part.dl2state").write_text("{}", encoding="utf-8")
        hdr = td / "old.header.json"
        hdr.write_text("{}", encoding="utf-8")
        add(make_task("old-failed", "failed", old, old_dest, header_file=str(hdr)))
        add(make_task("old-canceled", "canceled", old, str(td / "old-canceled.bin")))
        add(make_task("fresh-failed", "failed", now - 5, str(td / "fresh.bin")))
        old_done_dest = td / "old-done.bin"
        old_done_dest.write_bytes(b"finished file")
        done_hdr = td / "done.header.json"
        done_hdr.write_text("{}", encoding="utf-8")
        add(make_task("old-done", "done", old_done, str(old_done_dest), header_file=str(done_hdr)))
        fresh_done_dest = td / "fresh-done.bin"
        fresh_done_dest.write_bytes(b"still visible")
        add(make_task("fresh-done", "done", fresh_done, str(fresh_done_dest), total=13, done=13))
        add(make_task("old-paused", "paused", old, str(td / "paused.bin")))
        add(make_task("old-duplicate", "duplicate", old, str(td / "dup.bin")))

        # 失败的旧任务和后来成功写入同名路径的新任务：只删旧记录，不能删新文件
        reused = str(td / "reused.bin")
        Path(reused).write_bytes(b"new file")
        add(make_task("old-reused", "failed", old, reused))
        add(make_task("new-done", "done", now - 1, reused, total=8, done=8))

        # 旧失败记录的同名路径正被另一个任务续传：只删记录，不能碰新的 .part
        active = str(td / "active.bin")
        Path(active + ".part").write_bytes(b"still downloading")
        add(make_task("old-active", "failed", old, active))
        add(make_task("new-queued", "queued", 0, active))

        gone = mgr._expire_locked(now)
        assert set(gone) == {"old-failed", "old-canceled", "old-reused", "old-active", "old-done"}, gone
        assert "old-failed" not in mgr.tasks and "old-canceled" not in mgr.tasks
        assert not Path(old_dest + ".part").exists() and not Path(old_dest + ".part.dl2state").exists()
        assert not hdr.exists()
        assert "old-done" not in mgr.tasks and not done_hdr.exists()
        assert old_done_dest.read_bytes() == b"finished file", "completed file was deleted"
        assert Path(reused).read_bytes() == b"new file", "new completed file was deleted"
        assert Path(active + ".part").read_bytes() == b"still downloading", "new partial was deleted"
        for keep in ("fresh-failed", "fresh-done", "old-paused", "old-duplicate", "new-done", "new-queued"):
            assert keep in mgr.tasks, keep

        mgr._save_locked()
        mgr2 = dl2d.Manager(max_parallel=1, state_path=statefile, auto_start=False)
        assert "old-failed" not in mgr2.tasks and "fresh-failed" in mgr2.tasks
        assert "old-done" not in mgr2.tasks and "fresh-done" in mgr2.tasks
        assert "fresh-done" not in mgr2._expire_locked(fresh_done + dl2d.DONE_TTL - 1)
        gone2 = mgr2._expire_locked(fresh_done + dl2d.DONE_TTL)
        assert "fresh-done" in gone2
        assert fresh_done_dest.read_bytes() == b"still visible", "fresh completed file was deleted on expiry"
        gone3 = mgr2._expire_locked(now + dl2d.FAILED_TTL)
        assert "fresh-failed" in gone3 and "old-paused" not in gone3 and "old-duplicate" not in gone3

        # 调度线程运行中也会自动清，不靠重启或打开面板
        auto = dl2d.Manager(max_parallel=1, state_path=td / "auto.json", auto_start=False)
        auto_dest = td / "auto-done.bin"
        auto_dest.write_bytes(b"auto")
        auto.tasks["auto-done"] = make_task(
            "auto-done", "done", time.time() - dl2d.DONE_TTL - 1, str(auto_dest), total=4, done=4)
        auto.order.append("auto-done")
        auto._save_locked()
        auto.start()
        try:
            deadline = time.time() + 3
            while "auto-done" in auto.tasks and time.time() < deadline:
                time.sleep(0.05)
            assert "auto-done" not in auto.tasks, "scheduler did not expire done task"
            assert auto_dest.read_bytes() == b"auto"
            reloaded = dl2d.Manager(max_parallel=1, state_path=td / "auto.json", auto_start=False)
            assert "auto-done" not in reloaded.tasks
        finally:
            auto.exit_event.set()
            with auto.lock:
                auto.wake.notify_all()
            auto._scheduler_thread.join(timeout=2)
        print("PASS done records auto-expire without deleting files; failed/canceled cleanup and reload stay")
    finally:
        shutil.rmtree(td, ignore_errors=True)


if __name__ == "__main__":
    main()
