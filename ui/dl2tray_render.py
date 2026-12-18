# -*- coding: utf-8 -*-
"""Apple 风下载器面板渲染（纯 Pillow，供 dl2tray 调用，也用于离线预览/测试）。

红色的连接位置线（IDM 式 thread marks）沿用原逻辑：只有下载中且上报了 ranges 才画。
"""
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from dl2tray import KEY_RGB, eta_text, human

FONT_DIR = Path(r"C:\Windows\Fonts")
NOTO_FONT = FONT_DIR / "NotoSansSC-VF.ttf"
UI_FONT = FONT_DIR / "SegUIVar.ttf"

W = 356
COLORS = {
    "ink": "#1D1D1F",
    "dim": "#6E6E73",
    "mute": "#86868B",
    "panel": "#FFFFFF",
    "border": "#E2E4EA",
    "card": "#F5F5F7",
    "track": "#E4E4EA",
    "accent": "#0A84FF",
    "accent_ink": "#0066CC",
    "accent_soft": "#E8F2FF",
    "ok": "#248A3D",
    "ok_dot": "#34C759",
    "ok_soft": "#E9F8ED",
    "warn": "#FF9F0A",
    "warn_ink": "#A85B00",
    "warn_soft": "#FFF3E0",
    "bad": "#C42720",
    "bad_dot": "#FF3B30",
    "bad_soft": "#FFECEB",
    "neutral_soft": "#F2F2F7",
    "neutral_ink": "#6E6E73",
    "neutral_dot": "#8E8E93",
    "redline": "#e5486b",
}
TONES = {
    "info": (COLORS["accent_soft"], COLORS["accent_ink"], COLORS["accent"]),
    "warn": (COLORS["warn_soft"], COLORS["warn_ink"], COLORS["warn"]),
    "bad": (COLORS["bad_soft"], COLORS["bad"], COLORS["bad_dot"]),
    "ok": (COLORS["ok_soft"], COLORS["ok"], COLORS["ok_dot"]),
    "neutral": (COLORS["neutral_soft"], COLORS["neutral_ink"], COLORS["neutral_dot"]),
}
BTN = {
    "primary": (COLORS["accent_soft"], COLORS["accent_ink"]),
    "danger": (COLORS["bad_soft"], COLORS["bad"]),
    "neutral": (COLORS["neutral_soft"], "#48484A"),
}


@lru_cache(maxsize=4096)
def _font(kind, px, weight):
    px = max(1, int(px))
    if kind == "zh":
        path = NOTO_FONT
        weight_name = "Regular" if weight <= 400 else ("Medium" if weight <= 600 else "Bold")
    else:
        path = UI_FONT
        weight_name = "Regular" if weight < 600 else ("Semibold" if weight <= 700 else "Bold")
    try:
        f = ImageFont.truetype(str(path), px)
        try:
            f.set_variation_by_name(weight_name)
        except Exception:
            pass
        return f
    except OSError:
        try:
            return ImageFont.truetype(str(FONT_DIR / ("msyhbd.ttc" if weight >= 600 else "msyh.ttc")), px)
        except OSError:
            return ImageFont.load_default()


def _has_cjk(text):
    return any(ord(ch) >= 0x2E80 for ch in str(text))


def _fit_px(text, font, max_width):
    text = str(text)
    if max_width <= 0:
        return ""
    if font.getlength(text) <= max_width:
        return text
    ell = "…"
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if font.getlength(text[:mid] + ell) <= max_width:
            lo = mid
        else:
            hi = mid - 1
    return text[:lo] + ell


def _pair(done, total):
    if not total:
        return human(done)
    a, b = human(done), human(total)
    ua, ub = a.rsplit(" ", 1), b.rsplit(" ", 1)
    if len(ua) == 2 and len(ub) == 2 and ua[1] == ub[1]:
        return f"{ua[0]} / {b}"
    return f"{a} / {b}"


def _task_actions(task):
    state = task.get("state") or "running"
    if state == "running":
        return [("暂停", "pause", "primary"), ("取消", "cancel", "danger")]
    if state == "queued":
        return [("取消", "cancel", "danger")]
    if state == "paused":
        return [("继续", "resume", "primary"), ("取消", "cancel", "danger")]
    if state == "failed":
        return [("重试", "resume", "primary"), ("取消", "cancel", "danger")]
    if state == "duplicate":
        return [("保留", "keep", "primary"), ("删除", "cancel", "danger")]
    return [("打开文件", "openfile", "primary")]


def _pick_items(snap, max_cards=7):
    items = snap.get("items", []) or []
    order = {"running": 0, "queued": 1, "paused": 2}
    active = [x for x in items if x.get("state") in order]
    if active:
        active.sort(key=lambda x: (order[x["state"]], x.get("created", 0)))
        return active[:max_cards], max(0, len(active) - max_cards), "active"
    recent = [x for x in items if x.get("state") == "done"]
    recent.sort(key=lambda x: x.get("ended", 0), reverse=True)
    if recent:
        return recent[:max_cards], max(0, len(recent) - max_cards), "recent"
    failed = [x for x in items if x.get("state") in ("failed", "duplicate")]
    failed.sort(key=lambda x: x.get("created", 0), reverse=True)
    if failed:
        return failed[:max_cards], max(0, len(failed) - max_cards), "failed"
    return [], 0, "empty"


def _clear_outer_corners(img, radius):
    """透明色键窗口不做 alpha：把圆角外的混色像素清成 KEY，避免深色毛边。"""
    if radius <= 0:
        return
    w, h = img.size
    r = min(radius, w // 2, h // 2)
    if r <= 0:
        return
    px = img.load()
    r2 = r * r
    for y in range(r):
        for x in range(r):
            if (x + 0.5 - r) ** 2 + (y + 0.5 - r) ** 2 > r2:
                for ty in (y, h - 1 - y):
                    for tx in (x, w - 1 - x):
                        px[tx, ty] = KEY_RGB


def render_tray_image(snap, hovered_id=None, logical_scale=1.0, max_cards=7):
    """返回 (PIL RGB image, hit dict, regions list, logical_height)。

    hit/regions 使用窗口物理像素坐标，直接给 Tk Canvas 用。
    """
    scale = max(0.5, float(logical_scale or 1.0))
    items, more, mode = _pick_items(snap, max_cards=max_cards)
    n = len(items)
    if mode == "empty" or n == 0:
        H = 214
    elif n == 1:
        H = 238
    else:
        H = 104 + 100 * n

    sup = 2
    q = scale * sup
    out_w, out_h = max(1, round(W * scale)), max(1, round(H * scale))
    img = Image.new("RGB", (max(1, round(W * q)), max(1, round(H * q))), KEY_RGB)
    d = ImageDraw.Draw(img)
    hit = {}
    regions = []

    def qn(v):
        return int(round(v * q))

    def phys(v):
        return int(round(v * scale))

    def f(kind, size, weight):
        return _font(kind, max(1, int(round(size * q))), weight)

    def rr(x, y, w, h, r, fill, outline=None, width=1):
        x0, y0, x1, y1 = qn(x), qn(y), qn(x + w) - 1, qn(y + h) - 1
        if x1 <= x0 or y1 <= y0:
            return
        d.rounded_rectangle((x0, y0, x1, y1), radius=qn(r), fill=fill,
                            outline=outline, width=max(1, qn(width)) if outline else 1)

    def box_phys(x0, y0, x1, y1):
        return (int(round(x0 / sup)), int(round(y0 / sup)),
                int(round(x1 / sup)), int(round(y1 / sup)))

    def text(x, y, s, kind, size, weight, color, anchor="lm"):
        d.text((qn(x), qn(y)), s, font=f(kind, size, weight), fill=color, anchor=anchor)

    def badge(label, bg, fg, dot, right_x):
        ff = f("zh", 11, 600)
        pad, gap, ds = qn(9), qn(5), qn(5)
        tw = int(round(ff.getlength(label)))
        pw = pad + ds + gap + tw + pad
        x1 = qn(right_x)
        x0 = x1 - pw
        y0 = qn(16)
        hh = qn(24)
        d.rounded_rectangle((x0, y0, x1 - 1, y0 + hh - 1), radius=hh // 2, fill=bg)
        cy = y0 + hh // 2
        d.ellipse((x0 + pad, cy - ds // 2, x0 + pad + ds - 1, cy + ds // 2), fill=dot)
        d.text((x0 + pad + ds + gap, cy), label, font=ff, fill=fg, anchor="lm")

    rr(0, 0, W, H, 22, COLORS["panel"], COLORS["border"], 1)

    # 头部：按小鱼改过的 01 空闲，左边只留“下载”两个字。
    text(16, 28, "下载", "zh", 14, 600, COLORS["ink"])

    # 底部：路径在左，右下角只剩蓝色文件夹图标（仍可点，打开下载目录）。
    def draw_footer():
        fy = H - 16 - 30
        ff = f("zh", 11, 500)
        label = _fit_px(str(snap.get("default_dir") or "下载目录"), ff, qn(W - 16 - 37 - 16 - 12))
        d.text((qn(16), qn(fy + 15)), label, font=ff, fill=COLORS["mute"], anchor="lm")
        bx = W - 16 - 37
        ix, iy = bx + 12, fy + 9.5
        lw = max(1, qn(1.3))
        pts = [(1, 2.75), (1.5, 1.8), (2.25, 1.5), (4.95, 1.5), (6.25, 2.9),
               (10.75, 2.9), (11.5, 3.4), (12, 4.25), (12, 9.0), (11.5, 9.85),
               (10.75, 10.25), (2.25, 10.25), (1.5, 9.8), (1, 9.0), (1, 2.75)]
        d.line([(qn(ix + x), qn(iy + y)) for x, y in pts], fill=COLORS["accent_ink"],
               width=lw, joint="curve")
        hit[("open_dir", "")] = box_phys(qn(bx), qn(fy), qn(bx + 37), qn(fy + 30))

    def draw_actions(tid, actions, right_x, center_y, hh, padx, gap):
        x_right = qn(right_x)
        start = x_right
        ff = f("zh", 12, 600)
        for label, action, kind in reversed(actions):
            tw = int(round(ff.getlength(label)))
            bw = tw + qn(padx) * 2
            x0, x1 = x_right - bw, x_right
            y0 = qn(center_y - hh / 2)
            y1 = y0 + qn(hh)
            bg, fg = BTN[kind]
            d.rounded_rectangle((x0, y0, x1 - 1, y1 - 1), radius=qn(hh / 2), fill=bg)
            d.text(((x0 + x1) // 2, (y0 + y1) // 2), label, font=ff, fill=fg, anchor="mm")
            hit[(action, tid)] = box_phys(x0, y0, x1, y1)
            x_right = x0 - qn(gap)
        return start - x_right

    def draw_progress(x, y, w, h, task, state, fill_color):
        rr(x, y, w, h, h / 2, COLORS["track"])
        try:
            total = float(task.get("total") or 0)
            done = float(task.get("done") or 0)
            frac = max(0.0, min(1.0, float(task.get("pct") or 0) / 100.0))
        except (TypeError, ValueError):
            total = done = 0.0
            frac = 0.0
        used_ranges = False
        if state in ("running", "paused") and total > 0:
            for r in task.get("done_ranges") or []:
                try:
                    lo, hi = float(r[0]), float(r[1])
                except (TypeError, ValueError, IndexError):
                    continue
                if hi < lo:
                    continue
                x0 = x + w * max(0.0, min(1.0, lo / total))
                x1 = x + w * max(0.0, min(1.0, (hi + 1) / total))
                if x1 - x0 < 0.25:
                    continue
                fw = max(x1 - x0, min(h, x + w - x0))
                rr(x0, y, fw, h, min(h / 2, fw / 2), fill_color)
                used_ranges = True
        if not used_ranges:
            fill_frac = 1.0 if state in ("done", "duplicate") else frac
            if fill_frac > 0:
                fw = max(w * fill_frac, min(h, w))
                rr(x, y, fw, h, min(h / 2, fw / 2), fill_color)
        # 红线：每个仍在下载的连接的位置。丢了它 IDM 式线程反馈就没了。
        if state == "running" and total > 0:
            lw = max(1, qn(2))
            pad = max(1, qn(2))
            for r in task.get("ranges") or []:
                try:
                    pos = float(r[0])
                except (TypeError, ValueError, IndexError):
                    continue
                if not (0 <= pos < total):
                    continue
                mx = qn(x + w * pos / total)
                top = max(0, qn(y) - pad)
                bottom = min(img.height - 1, qn(y + h) + pad)
                if mx + lw > qn(W):
                    mx = qn(W) - lw - 1
                d.rectangle((mx, top, mx + lw - 1, bottom), fill=COLORS["redline"])

    def state_style(state):
        return {
            "running": (COLORS["accent_soft"], COLORS["accent_ink"], COLORS["accent"], COLORS["accent"]),
            "queued": (COLORS["accent_soft"], COLORS["accent_ink"], COLORS["accent"], COLORS["accent"]),
            "paused": (COLORS["warn_soft"], COLORS["warn_ink"], COLORS["warn"], COLORS["warn"]),
            "failed": (COLORS["bad_soft"], COLORS["bad"], COLORS["bad_dot"], COLORS["bad_dot"]),
            "duplicate": (COLORS["warn_soft"], COLORS["warn_ink"], COLORS["warn"], COLORS["warn"]),
            "done": (COLORS["ok_soft"], COLORS["ok"], COLORS["ok_dot"], COLORS["ok_dot"]),
        }.get(state, (COLORS["accent_soft"], COLORS["accent_ink"], COLORS["accent"], COLORS["accent"]))

    def draw_empty():
        cx = W / 2
        rr(cx - 22, 56, 44, 44, 22, COLORS["neutral_soft"])
        lw = max(1, qn(1.6))
        cy = 78
        ink = COLORS["neutral_dot"]
        d.line([(qn(cx), qn(cy - 5.8)), (qn(cx), qn(cy + 2.2))], fill=ink, width=lw)
        d.line([(qn(cx - 3.2), qn(cy - 1.0)), (qn(cx), qn(cy + 2.2)), (qn(cx + 3.2), qn(cy - 1.0))],
               fill=ink, width=lw, joint="curve")
        d.line([(qn(cx - 5.6), qn(cy + 5.8)), (qn(cx + 5.6), qn(cy + 5.8))], fill=ink, width=lw)
        text(cx, 107, "没有下载任务", "zh", 15, 600, COLORS["ink"], anchor="ma")
        text(cx, 135, "新任务会自动出现在这里", "zh", 12, 400, COLORS["mute"], anchor="ma")

    def draw_single(task):
        tid = task.get("id", "")
        state = task.get("state") or "running"
        name = str(task.get("name") or task.get("id") or "download")
        try:
            pct = float(task.get("pct") or 0)
            total = float(task.get("total") or 0)
            done = float(task.get("done") or 0)
            speed = float(task.get("speed") or 0)
        except (TypeError, ValueError):
            pct = total = done = speed = 0.0
        _, ink_col, _, bar_col = state_style(state)
        pct_col, meta_right_col, status_col = ink_col, COLORS["dim"], ink_col
        if state == "running":
            pct_txt = f"{pct:.0f}%"
            meta_left = _pair(done, total)
            parts = []
            if speed > 0.005:
                parts.append(f"{speed:.2f} MB/s")
            if task.get("eta") is not None:
                parts.append("剩 " + eta_text(task.get("eta")))
            meta_right = " · ".join(parts)
            sources = len(task.get("sources") or [])
            status = "正在下载" + (f" · {sources} 个源" if sources > 1 else "")
        elif state == "queued":
            pct_txt = "排队"
            pct_col, meta_right_col, status_col = COLORS["neutral_ink"], COLORS["dim"], COLORS["neutral_ink"]
            meta_left = _pair(done, total)
            meta_right = "等待空闲连接"
            status = "排队中"
        elif state == "paused":
            pct_txt = f"{pct:.0f}%"
            meta_left = _pair(done, total)
            meta_right = "断点已保存"
            status = "已暂停 · 断点已保存"
        elif state in ("failed", "duplicate"):
            pct_txt = "失败" if state == "failed" else "重复"
            meta_left = _pair(done, total)
            meta_right = str(task.get("error") or task.get("warning") or "下载失败")
            meta_right_col = COLORS["bad"]
            status = "下载中断，可重试" if state == "failed" else "发现重复文件"
            status_col = COLORS["bad"]
        elif state == "done":
            pct_txt = "100%" if pct >= 99.95 else f"{pct:.0f}%"
            try:
                secs = max(0.1, float(task.get("ended") or 0) - float(task.get("started") or 0))
            except (TypeError, ValueError):
                secs = 0.1
            meta_left = f"{human(total or done)} · {secs:.1f} 秒"
            meta_right = "校验通过" if task.get("sha256") else "文件已保存"
            meta_right_col = COLORS["ok"]
            status = "已完成"
        else:
            pct_txt = f"{pct:.0f}%"
            meta_left = _pair(done, total)
            meta_right = ""
            status = state

        card_x, card_y, card_w, card_h = 16, 54, 324, 124
        rr(card_x, card_y, card_w, card_h, 16, COLORS["card"])
        lx, rx, iw = 30, 326, 296

        fname = f("zh" if _has_cjk(name) else "ui", 14, 600)
        fpct = f("ui" if pct_txt.endswith("%") else "zh", 14, 600)
        pct_w = int(round(fpct.getlength(pct_txt)))
        d.text((qn(lx), qn(79)), _fit_px(name, fname, qn(iw) - pct_w - qn(10)),
               font=fname, fill=COLORS["ink"], anchor="lm")
        d.text((qn(rx), qn(79)), pct_txt, font=fpct, fill=pct_col, anchor="rm")

        fml, fmr = f("zh" if _has_cjk(meta_left) else "ui", 11, 500), f("zh", 11, 500)
        d.text((qn(lx), qn(106)), _fit_px(meta_left, fml, qn(iw) - qn(90)),
               font=fml, fill=COLORS["dim"], anchor="lm")
        avail = qn(iw) - int(round(fml.getlength(_fit_px(meta_left, fml, qn(iw) - qn(90))))) - qn(10)
        if meta_right:
            d.text((qn(rx), qn(106)), _fit_px(meta_right, fmr, max(0, avail)),
                   font=fmr, fill=meta_right_col, anchor="rm")

        draw_progress(lx, 122, iw, 6, task, state, bar_col)
        used = draw_actions(tid, _task_actions(task), rx, 150, 28, 12, 6)
        fst = f("zh", 11.5, 500)
        d.text((qn(lx), qn(150)), _fit_px(status, fst, max(0, qn(iw) - used - qn(8))),
               font=fst, fill=status_col, anchor="lm")
        regions.append(box_phys(qn(16), qn(54), qn(340), qn(178)))

    def draw_compact(task, top):
        tid = task.get("id", "")
        state = task.get("state") or "running"
        name = str(task.get("name") or task.get("id") or "download")
        try:
            pct = float(task.get("pct") or 0)
            total = float(task.get("total") or 0)
            done = float(task.get("done") or 0)
            speed = float(task.get("speed") or 0)
        except (TypeError, ValueError):
            pct = total = done = speed = 0.0
        _, ink_col, _, bar_col = state_style(state)
        pct_col, info_col = ink_col, COLORS["dim"]
        pct_txt = f"{pct:.0f}%"
        if state == "running":
            info = _pair(done, total)
            if speed > 0.005:
                info += f" · {speed:.2f} MB/s"
        elif state == "queued":
            pct_txt = "排队"
            pct_col, info_col = COLORS["neutral_ink"], COLORS["mute"]
            info = "等待空闲连接"
        elif state == "paused":
            pct_col, info_col = COLORS["warn_ink"], COLORS["warn_ink"]
            info = "已暂停 · " + human(done)
        elif state == "failed":
            pct_txt = "失败"
            info_col = COLORS["bad"]
            info = str(task.get("error") or task.get("warning") or "下载失败")
        elif state == "duplicate":
            pct_txt = "重复"
            pct_col, info_col = COLORS["warn_ink"], COLORS["warn_ink"]
            info = str(task.get("warning") or "内容相同的文件已存在")
        elif state == "done":
            try:
                secs = max(0.1, float(task.get("ended") or 0) - float(task.get("started") or 0))
            except (TypeError, ValueError):
                secs = 0.1
            info_col = COLORS["ok"]
            info = f"{human(total or done)} · {secs:.1f} 秒"
        else:
            info = state

        rr(16, top, 324, 90, 16, COLORS["card"])
        lx, rx, iw = 28, 328, 300
        cy1 = top + 22
        bar_y = top + 39
        cy2 = top + 64
        fname = f("zh" if _has_cjk(name) else "ui", 13.5, 600)
        fpct = f("ui" if pct_txt.endswith("%") else "zh", 12, 600)
        pct_w = int(round(fpct.getlength(pct_txt)))
        d.text((qn(lx), qn(cy1)), _fit_px(name, fname, qn(iw) - pct_w - qn(10)),
               font=fname, fill=COLORS["ink"], anchor="lm")
        d.text((qn(rx), qn(cy1)), pct_txt, font=fpct, fill=pct_col, anchor="rm")
        draw_progress(lx, bar_y, iw, 5, task, state, bar_col)
        used = draw_actions(tid, _task_actions(task), rx, cy2, 26, 11, 6)
        f_info = f("zh" if _has_cjk(info) else "ui", 11, 500)
        d.text((qn(lx), qn(cy2)), _fit_px(info, f_info, max(0, qn(iw) - used - qn(8))),
               font=f_info, fill=info_col, anchor="lm")
        regions.append(box_phys(qn(16), qn(top), qn(340), qn(top + 90)))

    # 头部标签 + 状态胶囊
    if mode == "empty" or n == 0:
        label, tone = "空闲", "neutral"
    else:
        states = [x.get("state") for x in items]
        total_count = n + more
        if n == 1:
            s = states[0]
            if s == "running":
                label, tone = "1 个进行中", "info"
            elif s == "queued":
                label, tone = "排队中", "info"
            elif s == "paused":
                label, tone = "已暂停", "warn"
            elif s in ("failed", "duplicate"):
                label, tone = ("1 个失败" if s == "failed" else "待确认"), "bad"
            elif s == "done":
                label, tone = "已完成", "ok"
            else:
                label, tone = "进行中", "info"
        elif all(s == "done" for s in states) and more == 0:
            label, tone = f"{total_count} 个已完成", "ok"
        elif all(s in ("failed", "duplicate") for s in states) and more == 0:
            label = f"{total_count} 个失败" if any(s == "failed" for s in states) else "待确认"
            tone = "bad"
        else:
            label = f"{total_count} 个任务"
            tone = "info" if any(s in ("running", "queued") for s in states) else ("warn" if any(s == "paused" for s in states) else "neutral")
    bg, fg, dot = TONES[tone]
    badge(label, bg, fg, dot, W - 16)

    if mode == "empty" or n == 0:
        draw_empty()
    elif n == 1:
        draw_single(items[0])
    else:
        y = 54
        for task in items:
            draw_compact(task, y)
            y += 100
    draw_footer()

    final = img.resize((out_w, out_h), Image.Resampling.LANCZOS)
    _clear_outer_corners(final, round(22 * scale))
    return final, hit, regions, H
