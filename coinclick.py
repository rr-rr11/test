"""
ربات «Coinclick»: سکه‌ها از بالا روی دیوار می‌افتند؛ باید روی هر سکه کلیک کرد (نابود می‌شود). اگر سکه‌ای به پایین دیوار برسد
یا روی بمب کلیک شود، می‌بازیم. بمب = دایره‌ی سیاه با فتیله و جمجمه. با بالا رفتن سطح سرعت زیاد می‌شود.

تشخیص: هر سکه و بمب یک حلقه‌ی کرم‌رنگ (min-channel > 222) دور خودش دارد؛ دیوار چنین پیکسل‌هایی ندارد. رنگ میانه‌ی داخل حلقه
تعیین می‌کند بمب (خاکستریِ تیره و بی‌رنگ) است یا سکه. فقط بخش دیده‌شده‌ی canvas (بالای دیوار) را می‌گیریم؛ هر سکه همان اول
که پیدا شد کلیک می‌شود، پس نیازی به بخش پایین نیست.
"""
import time

import numpy as np

import cryptonoid as cn
import hamsterclimber as hc

RING_MIN_PX, RING_MAX_PX = 300, 1000
SIZE_MIN, SIZE_MAX = 48, 82
HUD_H = 70                      # نوار امتیاز/تایمر بالا
DUP_R = 62                      # دو کلیک نزدیک‌تر از این، هم‌زمان = تکراری
RETRY_AFTER = 0.30              # اگر بعد از کلیک سکه هنوز همان‌جاست، دوباره بزن
BOMB_SAFE_R = 78                # سکه‌ی نزدیک‌تر از این به بمب کلیک نمی‌شود


def _comps(mask, cell=3, minpx=60):
    h, w = mask.shape
    gh, gw = h // cell, w // cell
    cnt = mask[:gh * cell, :gw * cell].reshape(gh, cell, gw, cell).sum(axis=(1, 3))
    cells = set(zip(*[v.tolist() for v in np.nonzero(cnt > 0)]))
    if len(cells) > 6000:
        return []
    seen, out = set(), []
    for k in cells:
        if k in seen:
            continue
        st, comp = [k], []
        seen.add(k)
        while st:
            c = st.pop(); comp.append(c)
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    n = (c[0] + dy, c[1] + dx)
                    if n in cells and n not in seen:
                        seen.add(n); st.append(n)
        ys = [c[0] for c in comp]; xs = [c[1] for c in comp]
        px = int(sum(cnt[c] for c in comp))
        if px >= minpx:
            out.append((px, min(xs) * cell, min(ys) * cell, (max(xs) + 1 - min(xs)) * cell, (max(ys) + 1 - min(ys)) * cell))
    return out


def classify(a, cx, cy):
    """'bomb' یا 'coin' از روی رنگ میانه‌ی حلقه‌ی داخلی (شعاع ~۲۰ از مرکز؛ نماد سفید وسط حساب نمی‌شود)."""
    H, W = a.shape[:2]
    pts = []
    for k in range(10):
        ang = 2 * np.pi * k / 10
        x, y = int(cx + 20 * np.cos(ang)), int(cy + 20 * np.sin(ang))
        if 0 <= x < W and 0 <= y < H:
            pts.append(a[y, x])
    if not pts:
        return "coin"
    med = np.median(np.array(pts), axis=0)
    spread = med.max() - med.min()
    if med.max() < 125 and spread < 22:
        return "bomb"
    return "coin"


def find_items(a):
    """[(kind, cx, cy)] برای همه‌ی سکه‌ها و بمب‌های دیده‌شده."""
    R, G, B = a[..., 0], a[..., 1], a[..., 2]
    mn = np.minimum(np.minimum(R, G), B)
    mx = np.maximum(np.maximum(R, G), B)
    ring = (mn > 222) & ((mx - mn) < 26)
    ring[:HUD_H, :] = False
    items = []
    for px, x, y, w, h in _comps(ring):
        if not (RING_MIN_PX <= px <= RING_MAX_PX and SIZE_MIN <= w <= SIZE_MAX and SIZE_MIN <= h <= SIZE_MAX + 14):
            continue
        # بمب فتیله‌ی بالایش را هم در جعبه دارد؛ مرکز بدنه را از پایین جعبه حساب کن
        cx = x + w / 2.0
        cy = y + h - (w / 2.0) if h > w + 6 else y + h / 2.0
        items.append((classify(a, cx, cy), cx, cy))
    return items


def play(d, seconds=70, log=print):
    """True اگر بازی تمام شد (canvas ناپدید شد)."""
    d.execute_script("const c=document.querySelector('canvas');window.scrollBy(0,c.getBoundingClientRect().top-20);")
    try:
        d.execute_script(cn.JS_HIDE_FIXED)
    except Exception:
        pass
    time.sleep(3.0)
    t0 = time.time()
    frames = clicks = bomb_skips = 0
    recent = []                                   # (x, y, t) کلیک‌های اخیر
    last_log = 0.0
    saved = set()
    while time.time() - t0 < seconds:
        img, g = hc.grab(d, visible_only=True)
        if img is None:
            log(f"[coinclick] canvas gone after {time.time()-t0:.0f}s: frames={frames} clicks={clicks} bomb_skips={bomb_skips}")
            return True
        frames += 1
        now = time.time() - t0
        a = np.asarray(img, dtype=np.int16)
        items = find_items(a)
        bombs = [(x, y) for k, x, y in items if k == "bomb"]
        coins = [(x, y) for k, x, y in items if k == "coin"]
        recent = [r for r in recent if now - r[2] < 1.2]
        left, top = g[0], g[1]
        todo = []
        for (x, y) in sorted(coins, key=lambda p: -p[1]):          # پایین‌ترین سکه‌ها اول (به کف نزدیک‌ترند)
            if any((x - bx) ** 2 + (y - by) ** 2 < BOMB_SAFE_R ** 2 for bx, by in bombs):
                bomb_skips += 1
                continue
            if any(((x - rx) ** 2 + (y - ry) ** 2 < DUP_R ** 2) and (now - rt < RETRY_AFTER) for rx, ry, rt in recent):
                continue
            todo.append((x, y))
        for (x, y) in todo[:4]:
            for kind in ("mouseMoved", "mousePressed", "mouseReleased"):
                d.execute_cdp_cmd("Input.dispatchMouseEvent", dict(
                    type=kind, x=left + x, y=top + y, button="none" if kind == "mouseMoved" else "left", clickCount=1))
            clicks += 1
            recent.append((x, y, now))
        for t in (8, 20, 35):
            if now >= t and t not in saved:
                saved.add(t)
                try:
                    from game2048 import _dump
                    _dump(img, f"coinclick_t{t}")
                except Exception:
                    pass
        if now - last_log > 3.0:
            last_log = now
            log(f"[coinclick] t={now:.0f}s fps={frames/max(now,1e-3):.1f} coins={len(coins)} bombs={len(bombs)} clicks={clicks} bomb_skips={bomb_skips}")
    log(f"[coinclick] time up: frames={frames} clicks={clicks}")
    img, _ = hc.grab(d, visible_only=True)
    return img is None
