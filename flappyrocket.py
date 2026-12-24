"""
ربات «Flappy Rocket»: هر کلیک موشک را بالا می‌برد، بین کلیک‌ها گرانش پایین می‌کشد. ستون‌های قرمز از بالا و سبز از پایین می‌آیند؛
باید از شکاف بین‌شان رد شد. با بالا رفتن سطح سرعت زیاد می‌شود (توضیح شما).

سیاست: وسط شکافِ ستونِ بعدی را هدف بگیر؛ هر وقت موشک (با پیش‌بینی کوتاه) پایین‌تر از هدف بود کلیک کن.
فیزیک (شتاب گرانش و قدرت هر کلیک) هنوز اندازه‌گیری نشده؛ ربات سرعت عمودی را از فریم‌ها تخمین می‌زند و هر ۲ ثانیه در لاگ می‌نویسد.
"""
import time

import numpy as np

import cryptonoid as cn
import hamsterclimber as hc

HUD_H = 62                     # نوار قلب/امتیاز/تایمر (قلب قرمز است؛ جزو ستون نیست)
ROCKET_X0, ROCKET_X1 = 90, 300 # موشک در سمت چپ ثابت است (در عکس شما مرکزش ≈ x=178 از چپ canvas)
STEM = 26                      # ساقه‌ی نازک مشکی زیر شمع قرمز / بالای شمع سبز
MIN_CLICK_GAP = 0.20
DEADBAND = 18


def _gap_of(occ, H):
    """بزرگ‌ترین بازه‌ی خالی ردیف‌ها (y0, y1) و اینکه دو سرش به آجر/دیوار وصل است یا نه."""
    best, y = None, HUD_H
    while y < H:
        if not occ[y]:
            y0 = y
            while y < H and not occ[y]:
                y += 1
            if best is None or (y - y0) > (best[1] - best[0]):
                best = (y0, y)
        else:
            y += 1
    return best


def analyze(a):
    """
    (y موشک یا None، لیست ستون‌ها [(x0, x1, شکاف_بالا، شکاف_پایین)]).
    رنگ ستون‌ها (قرمز/سبز) ممکن است جای بالا/پایین عوض شود (شمع صعودی/نزولی)، پس شکاف از روی «محل» اشغال‌شده‌ی هر ستون
    حساب می‌شود: بزرگ‌ترین بازه‌ی خالیِ ردیف‌ها بین بالا و پایین.
    """
    H, W = a.shape[:2]
    R, G, B = a[..., 0], a[..., 1], a[..., 2]
    red = (R > 200) & (G < 80) & (B < 80)
    green = (G > 190) & (R > 110) & (R < 215) & (B < 70)
    pipe = red | green
    pipe[:HUD_H, :] = False
    colsum = pipe.sum(axis=0)
    on = colsum > 30
    pipes, x = [], 0
    while x < W:
        if on[x]:
            x0 = x
            while x < W and on[x]:
                x += 1
            x1 = x
            if x1 - x0 >= 40:
                occ = pipe[:, x0:x1].sum(axis=1) > 6
                gap = _gap_of(occ, H)
                if gap is not None:
                    pipes.append((x0, x1, gap[0], gap[1]))
        else:
            x += 1
    mn = np.minimum(np.minimum(R, G), B)
    mx = np.maximum(np.maximum(R, G), B)
    body = ((mn > 150) & ((mx - mn) < 40)) | ((R > 190) & (G > 90) & (G < 180) & (B < 100) & (R - B > 90))
    body[:HUD_H, :] = False
    body[:, :ROCKET_X0] = False
    body[:, ROCKET_X1:] = False
    ys, xs = np.nonzero(body)
    ry = float(np.median(ys)) if len(ys) > 400 else None
    return ry, pipes


def target_y(pipes, H, rocket_front):
    """وسط شکافِ نزدیک‌ترین ستونی که هنوز از موشک رد نشده؛ همیشه داخل صفحه."""
    ahead = [p for p in pipes if p[1] > rocket_front - 40]
    if not ahead:
        return H * 0.45
    x0, x1, g0, g1 = min(ahead, key=lambda p: p[0])
    top = g0 + (STEM if g0 > HUD_H + 4 else 0)         # ساقه‌ی بالای شکاف فقط اگر آجری آن‌جاست
    bot = g1 - (STEM if g1 < H - 4 else 0)
    t = (top + bot) / 2.0 if bot > top else (g0 + g1) / 2.0
    return float(min(max(t, HUD_H + 70), H - 90))


def click(d, g):
    left, top, w, h = g[0], g[1], g[2], g[3]
    x, y = left + w / 2, top + 200
    for kind in ("mouseMoved", "mousePressed", "mouseReleased"):
        d.execute_cdp_cmd("Input.dispatchMouseEvent", dict(
            type=kind, x=x, y=y, button="none" if kind == "mouseMoved" else "left", clickCount=1))


def play(d, seconds=75, log=print):
    """True اگر بازی تمام شد (canvas ناپدید شد)."""
    d.execute_script("const c=document.querySelector('canvas');window.scrollBy(0,c.getBoundingClientRect().top-20);")
    try:
        d.execute_script(cn.JS_HIDE_FIXED)
    except Exception:
        pass
    t0 = time.time()
    frames = clicks = 0
    last_click, last_log = -1.0, 0.0
    prev = None
    saved = set()
    hold_y = None
    trace = []
    while time.time() - t0 < seconds:
        img, g = hc.grab(d, visible_only=True)
        if img is None:
            log(f"[flappy] canvas gone after {time.time()-t0:.0f}s: frames={frames} clicks={clicks}")
            break
        frames += 1
        now = time.time() - t0
        a = np.asarray(img, dtype=np.int16)
        H = a.shape[0]
        ry, pipes = analyze(a)
        tgt = target_y(pipes, H, ROCKET_X1 - 40)
        vy = None
        if ry is not None and prev is not None and now - prev[0] < 0.4:
            vy = (ry - prev[1]) / max(1e-3, now - prev[0])
        if ry is not None:
            prev = (now, ry)
        did = False
        if ry is not None:
            pred = ry + (vy if vy is not None else 0.0) * 0.18          # پیش‌بینی ~۰٫۱۸ ثانیه‌ی بعد
            if pred > tgt + DEADBAND and now - last_click >= MIN_CLICK_GAP and (vy is None or vy > -250):
                click(d, g); clicks += 1; last_click = now; did = True
        trace.append((round(now, 2), "" if ry is None else round(ry), round(tgt), "" if vy is None else round(vy), int(did), len(pipes)))
        for t in (10, 25, 40):
            if now >= t and t not in saved:
                saved.add(t)
                try:
                    from game2048 import _dump
                    _dump(img, f"flappy_t{t}")
                except Exception:
                    pass
        if now - last_log > 2.0:
            last_log = now
            log(f"[flappy] t={now:.0f}s fps={frames/max(now,1e-3):.1f} rocket_y={None if ry is None else round(ry)} target={tgt:.0f} vy={None if vy is None else round(vy)} pipes={len(pipes)} clicks={clicks}")
    try:
        from pathlib import Path
        Path("debug").mkdir(exist_ok=True)
        with open("debug/flappy_trace.csv", "w") as f:
            f.write("t,rocket_y,target,vy,clicked,pipes\n")
            for r in trace:
                f.write(",".join(str(v) for v in r) + "\n")
    except Exception:
        pass
    img, _ = hc.grab(d, visible_only=True)
    return img is None
