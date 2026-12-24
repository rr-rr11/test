"""
ربات بازی «Hamster Climber»: همستر دور یک نقطه می‌چرخد؛ وقتی به حلقه‌ی سفید می‌رسد، حلقه سبز می‌شود و باید همان لحظه با ماوس
کلیک کرد تا همستر به حلقه‌ی بعدی برود. (توضیح شما + دو اسکرین‌شات: حلقه‌ی سبز = لحظه‌ی کلیک.)

ربات از کل canvas (که بلند است و پایینش ممکن است بیرون از صفحه‌ی دید باشد) مدام عکس می‌گیرد، دایره‌ی سبز بزرگ را
(حدود ۱۳۴ پیکسل قطر) پیدا می‌کند و بلافاصله کلیک می‌کند.
"""
import base64
import io
import time

import numpy as np
from PIL import Image

import cryptonoid as cn      # فقط برای اسکرول و پنهان کردن نوارهای ثابت

MIN_GREEN_PX = 2200          # دایره‌ی سبز روی عکس شما ≈ ۵۰۰۰ پیکسل بود؛ چمن‌های کوچک بسیار کمتر
CLICK_GAP = 0.55             # حداقل فاصله‌ی دو کلیک (ثانیه)

JS_GEOM_FULL = ("const e=document.querySelector('canvas');if(!e)return null;const c=e.getBoundingClientRect();"
                "return [c.left,c.top,c.width,c.height,window.scrollX,window.scrollY,window.innerWidth,window.innerHeight];")


def grab(d, visible_only=False):
    """(تصویر canvas، هندسه) یا (None, None). visible_only: فقط بخشی که در صفحه‌ی دید است (برای canvasهای خیلی بلند، سریع‌تر)."""
    g = d.execute_script(JS_GEOM_FULL)
    if g is None:
        return None, None
    left, top, w, h, sx, sy, vw, vh = g
    ch = min(h, max(50, vh - max(top, 0))) if visible_only else h
    params = {"format": "jpeg", "quality": 75, "fromSurface": True, "captureBeyondViewport": True,
              "clip": {"x": left + sx, "y": top + sy, "width": w, "height": ch, "scale": 1}}
    try:
        data = d.execute_cdp_cmd("Page.captureScreenshot", dict(params, optimizeForSpeed=True))
    except Exception:
        data = d.execute_cdp_cmd("Page.captureScreenshot", params)
    return Image.open(io.BytesIO(base64.b64decode(data["data"]))).convert("RGB"), g


def green_circle(img):
    """(تعداد پیکسل سبز، x مرکز، y مرکز) در مختصات تصویر؛ مرکز None اگر دایره‌ای نبود."""
    a = np.asarray(img, dtype=np.int16)
    R, G, B = a[..., 0], a[..., 1], a[..., 2]
    m = (G > 150) & (R < 120) & (B < 130) & ((G - R) > 60)
    n = int(m.sum())
    if n < MIN_GREEN_PX:
        return n, None, None
    ys, xs = np.nonzero(m)
    return n, float(np.median(xs)), float(np.median(ys))


def click_visible(d, g):
    """کلیک CDP در وسطِ بخشِ دیده‌شده‌ی canvas (بازی روی هر جای canvas کلیک را می‌پذیرد)."""
    left, top, w, h, sx, sy, vw, vh = g
    y0, y1 = max(top, 0), min(top + h, vh)
    x, y = left + w / 2, (y0 + y1) / 2
    for kind in ("mouseMoved", "mousePressed", "mouseReleased"):
        d.execute_cdp_cmd("Input.dispatchMouseEvent", dict(
            type=kind, x=x, y=y, button="none" if kind == "mouseMoved" else "left", clickCount=1))


def play(d, seconds=70, log=print):
    """True اگر بازی تمام شد (canvas ناپدید شد)."""
    d.execute_script("const c=document.querySelector('canvas');window.scrollBy(0,c.getBoundingClientRect().top-20);")
    try:
        d.execute_script(cn.JS_HIDE_FIXED)
    except Exception:
        pass
    time.sleep(3.5)                                  # انیمیشن GO!
    t0 = time.time()
    frames = clicks = 0
    last_click, last_log = 0.0, 0.0
    saved = set()
    while time.time() - t0 < seconds:
        img, g = grab(d)
        if img is None:
            log(f"[climber] canvas gone after {time.time()-t0:.0f}s: frames={frames} clicks={clicks}")
            return True
        frames += 1
        now = time.time() - t0
        n, cx, cy = green_circle(img)
        for t in (10, 25, 40):
            if now >= t and t not in saved:
                saved.add(t)
                try:
                    from game2048 import _dump
                    _dump(img, f"climber_t{t}")
                except Exception:
                    pass
        if cx is not None and now - last_click > CLICK_GAP:
            click_visible(d, g)
            clicks += 1; last_click = now
            log(f"[climber] t={now:.1f}s green circle at ({cx:.0f},{cy:.0f}) px={n} -> click #{clicks}")
        elif now - last_log > 3.0:
            last_log = now
            log(f"[climber] t={now:.0f}s fps={frames/max(now,1e-3):.1f} green_px={n} clicks={clicks} canvas={img.size}")
    log(f"[climber] time up: frames={frames} clicks={clicks}")
    img, _ = grab(d)
    return img is None


def find_start_button(img):
    """دکمه‌ی فیروزه‌ای START (مثل Hamster Climber) را پیدا می‌کند: (x, y) در مختصات تصویر یا None."""
    a = np.asarray(img, dtype=np.int16)
    R, G, B = a[..., 0], a[..., 1], a[..., 2]
    m = (R < 70) & (G > 190) & (B > 200)
    ys, xs = np.nonzero(m)
    if len(ys) < 1500:
        return None
    # بزرگ‌ترین مستطیل پُر: با هیستوگرام ردیف‌ها
    rows = np.bincount(ys, minlength=a.shape[0])
    y0 = int(np.argmax(np.convolve(rows, np.ones(25), mode="same")))
    sel = (ys > y0 - 30) & (ys < y0 + 30)
    if sel.sum() < 1200:
        return None
    return float(xs[sel].mean()), float(ys[sel].mean())


def auto_start(d, log=print):
    """START داخل بازی را با تشخیص تصویری می‌زند (برای canvasهای بلند که محلش را نمی‌دانیم). True اگر دکمه پیدا و زده شد."""
    d.execute_script("const c=document.querySelector('canvas');window.scrollBy(0,c.getBoundingClientRect().top-20);")
    time.sleep(0.6)
    img, g = grab(d, visible_only=True)
    if img is None:
        return False
    p = find_start_button(img)
    if p is None:
        log("[start] cyan START button not found")
        return False
    left, top, w, h, sx, sy, vw, vh = g
    x, y = left + p[0], top + p[1]
    for kind in ("mouseMoved", "mousePressed", "mouseReleased"):
        d.execute_cdp_cmd("Input.dispatchMouseEvent", dict(
            type=kind, x=x, y=y, button="none" if kind == "mouseMoved" else "left", clickCount=1))
        time.sleep(0.05)
    log(f"[start] clicked cyan START at ({p[0]:.0f},{p[1]:.0f})")
    return True
