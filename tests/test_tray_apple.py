# -*- coding: utf-8 -*-
"""离屏验 Apple 风托盘面板：尺寸、动作命中区、红线只在下载中且有 ranges 时出现。"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "core"))
sys.path.insert(0, str(ROOT / "ui"))
from dl2tray import KEY_RGB  # noqa: E402
from dl2tray_render import COLORS, render_tray_image  # noqa: E402

OUT = ROOT / "tests" / "_out"
OUT.mkdir(parents=True, exist_ok=True)
MB = 1048576


def task(state="running", name="OpenPencil_0.18.0_x64-setup.exe", **kw):
    d = {"id": kw.pop("id", "t1"), "kind": "file", "name": name, "state": state,
         "pct": 64.0, "done": int(12.0 * MB), "total": int(18.6 * MB),
         "speed": 2.4, "eta": 3, "conns": 2, "conns_total": 2,
         "sources": ["gh-proxy.com", "release-assets.githubusercontent.com（主）"],
         "created": 1, "started": 1, "ended": 10.6, "sha256": "abc"}
    d.update(kw)
    return d


def snap(items):
    active = sum(1 for x in items if x["state"] == "running")
    queued = sum(1 for x in items if x["state"] == "queued")
    paused = sum(1 for x in items if x["state"] == "paused")
    failed = sum(1 for x in items if x["state"] == "failed")
    return {"items": items, "active": active, "queued": queued, "paused": paused,
            "failed": failed, "default_dir": str(ROOT / "tests" / "_out"), "total_speed": 2.4,
            "browser_connected": True, "max_parallel": 2}


def red_count(img, y0=None, y1=None):
    n = 0
    px = img.load()
    for y in range(img.height if y0 is None else y0, img.height if y1 is None else y1):
        for x in range(img.width):
            r, g, b = px[x, y]
            # #e5486b 及其抗锯齿混合：明显偏红、不是失败态色 #c42720/#ff3b30
            # 只认红线的粉红/玫红色；排除橙色暂停条与纯红按钮字
            if r > 190 and r - g > 60 and g < 125 and b > 55:
                n += 1
    return n


def main():
    results = []
    cases = {}
    cases["empty"] = (snap([]), "tray-apple-empty.png")
    rng = [int(18.6 * MB * f) for f in (0.08, 0.22, 0.39, 0.58, 0.72, 0.88)]
    ranges = [[p, p + int(0.5 * MB) - 1] for p in rng]
    cases["running"] = (snap([task(ranges=ranges, done_ranges=ranges)]), "tray-apple-running.png")
    cases["paused"] = (snap([task("paused", pct=46.0, done=int(8.6 * MB), speed=0, eta=None)]), "tray-apple-paused.png")
    cases["failed"] = (snap([task("failed", name="Illustrious-XL-v2.0.safetensors", pct=18.0,
                                  done=int(2.1 * MB), total=int(11.4 * MB), speed=0, eta=None,
                                  error="连接超时 · 已试 3 次")]), "tray-apple-failed.png")
    cases["done"] = (snap([task("done", pct=100.0, done=int(18.6 * MB), speed=0, eta=None)]), "tray-apple-done.png")
    cases["multi"] = (snap([
        task(id="a", ranges=ranges, done_ranges=ranges),
        task("queued", id="b", name="illustrious-xl-v2.safetensors", pct=0.0, done=0, speed=0, eta=None),
        task("paused", id="c", name="voicebox-demo.mp4", pct=42.0, done=int(8.4 * MB), speed=0, eta=None),
    ]), "tray-apple-multi.png")

    for name, (s, fn) in cases.items():
        img, hit, regions, h = render_tray_image(s, 1.0)
        img.save(OUT / fn)
        results.append((name, img.size, h, sorted(k[0] for k in hit)))
        if name == "empty":
            assert img.size == (356, 214) and h == 214
            assert set(hit) == {("open_dir", "")}
        elif name == "running":
            assert img.size == (356, 238) and h == 238
            assert {("pause", "t1"), ("cancel", "t1"), ("open_dir", "")}.issubset(hit)
            for box in hit.values():
                assert 0 <= box[0] < box[2] <= img.width and 0 <= box[1] < box[3] <= img.height
            # 只看进度条附近（取消按钮也是红色，不能算进来）
            assert red_count(img, 120, 132) > 15, f"红线缺失 running red={red_count(img, 120, 132)}"
        elif name == "paused":
            assert {("resume", "t1"), ("cancel", "t1")}.issubset(hit) and ("pause", "t1") not in hit
            assert red_count(img, 120, 132) == 0, "paused 不应有红线"
        elif name == "failed":
            assert {("resume", "t1"), ("cancel", "t1")}.issubset(hit)
        elif name == "done":
            assert ("openfile", "t1") in hit and ("cancel", "t1") not in hit
        elif name == "multi":
            assert img.size == (356, 404) and h == 404
            for tid, acts in {"a": {"pause", "cancel"}, "b": {"cancel"}, "c": {"resume", "cancel"}}.items():
                assert {(a, tid) for a in acts}.issubset(hit), (tid, sorted(hit))
            assert ("open_dir", "") in hit
            assert red_count(img, 91, 103) > 15
    # 1280 逻辑宽（125% 缩放）下仍保持同样的命中区与尺寸比例
    img, hit, regions, h = render_tray_image(cases["running"][0], None, 1.25)
    assert img.size == (445, 298) and h == 238
    assert ("pause", "t1") in hit and hit[("open_dir", "")][2] <= img.width
    for name, size, h, keys in results:
        print(f"{name:8s} img={size} logicalH={h} hits={len(keys)}")
    print("PASS test_tray_apple")


if __name__ == "__main__":
    main()
