"""
ربات بازی «Token Blaster» (شبیه Space Invaders): کشتی با کلیدهای جهتی چپ/راست حرکت می‌کند (حدود ۳۷۵ px/s؛ با probe
اندازه‌گیری شد؛ ماوس اثری ندارد) و خودش تیراندازی می‌کند. دشمن‌ها در ردیف‌های بالا هستند و گلوله‌ی نارنجی/آبی می‌اندازند.

سیاست: ۱) از گلوله‌ها و دشمن‌های شیرجه‌زن جا خالی بده؛ ۲) وگرنه زیر نزدیک‌ترین ستونِ دشمن‌ها برو و آن‌جا بمان تا خالی شود.
"""
import time

import numpy as np

import cryptonoid as cn      # فقط برای _blobs و اسکرول/پنهان کردن نوارهای ثابت صفحه
import game2048

SHIP_SPEED = 375.0
KEYS = {"left": (37, "ArrowLeft"), "right": (39, "ArrowRight")}
BIN = 24                     # پهنای باکس ستون‌ها برای شمارش دشمن (px)
DEADBAND = 14                # فاصله‌ی افقی که زیرش «زیر هدف هستیم»
DODGE_X = 34                 # گلوله‌ای که نزدیک‌تر از این به x کشتی باشد خطرناک است
DODGE_Y = 260                # و بالاتر از کشتی تا این فاصله


def ship_x(a):
    """x کشتی از روی بدنه‌ی خاکستری روشن و شعله‌ی سفید/آبی در ناحیه‌ی پایین. None اگر دیده نشد."""
    H, W = a.shape[:2]
    R, G, B = a[..., 0], a[..., 1], a[..., 2]
    mn = np.minimum(np.minimum(R, G), B)
    z0, z1 = int(H * 0.68), H - 8
    m = (mn[z0:z1] > 120) | ((B[z0:z1] > 200) & (G[z0:z1] > 120))
    ys, xs = np.nonzero(m)
    if len(xs) < 30:
        return None
    hist = np.bincount(xs, minlength=W)
    k = np.convolve(hist, np.ones(31), mode="same")
    x = int(k.argmax())
    sel = np.abs(xs - x) < 40
    return float(xs[sel].mean()), float(ys[sel].mean() + z0)


def enemy_columns(a):
    """تعداد پیکسل دشمن (قرمز یا سبز) در هر ستون ۲۴ پیکسلی، فقط در نوار بالایی (۵٪ تا ۶۲٪ ارتفاع)."""
    H, W = a.shape[:2]
    R, G, B = a[..., 0], a[..., 1], a[..., 2]
    red = (R > 150) & (G < 95) & (B < 95)
    green = (G > 130) & (R < 110) & (B < 120)
    m = (red | green)
    m[:int(H * 0.05)] = False
    m[int(H * 0.62):] = False
    cols = m.sum(axis=0)
    nb = W // BIN
    return cols[:nb * BIN].reshape(nb, BIN).sum(axis=1), m


def _grid_bottom(blobs):
    """پایین‌ترین ردیفِ شبکه‌ی دشمن‌ها: پایین‌ترین y که دست‌کم ۳ دشمن دیگر هم‌ردیفش باشند (شیرجه‌زن‌ها تک‌افتاده‌اند)."""
    ys = sorted((b[2] for b in blobs), reverse=True)
    for y in ys:
        if sum(1 for v in ys if abs(v - y) < 14) >= 3:
            return y
    return None


def threats_and_bullets(a):
    """
    خروجی: لیست نقطه‌های خطرناک (x, y): گلوله‌های کوچک (نارنجی/بنفش) که پایین‌تر از شبکه‌ی دشمن‌ها هستند
    + دشمن‌های شیرجه‌زنِ جداشده از شبکه. بخش‌های نارنجیِ خود دشمن‌ها گلوله حساب نمی‌شوند.
    """
    H, W = a.shape[:2]
    R, G, B = a[..., 0], a[..., 1], a[..., 2]
    en = ((R > 150) & (G < 95) & (B < 95)) | ((G > 130) & (R < 110) & (B < 120))
    en[:int(H * 0.05)] = False
    en[int(H * 0.93):] = False
    eb = cn._blobs(en, 60, 900, 10, 42)
    gb = _grid_bottom(eb)
    divers = [(c[1], c[2]) for c in eb if gb is not None and c[2] > gb + 30]
    orange = (R > 215) & (G > 90) & (G < 185) & (B < 90)
    violet = (B > 190) & (R > 70) & (R < 190) & (G < 150)
    m = orange | violet
    m[:int(H * 0.10)] = False
    m[int(H * 0.93):] = False
    bl = [(c[1], c[2]) for c in cn._blobs(m, 6, 120, 3, 18)]
    if gb is not None:
        bl = [b for b in bl if b[1] > gb + 12]
    return bl + divers


class Keys:
    """نگه داشتن/رها کردن کلید با CDP؛ فقط وقتی وضعیت عوض شود رویداد می‌فرستد."""

    def __init__(self, d):
        self.d, self.cur = d, None

    def set(self, which):
        if which == self.cur:
            return
        if self.cur:
            self._send("keyUp", self.cur)
        if which:
            self._send("keyDown", which)
        self.cur = which

    def _send(self, kind, which):
        code, k = KEYS[which]
        self.d.execute_cdp_cmd("Input.dispatchKeyEvent", dict(
            type=kind, windowsVirtualKeyCode=code, nativeVirtualKeyCode=code, key=k, code=k))


def decide(sx, sy, ecols, bl, dodging):
    """('left' | 'right' | None، پرچم dodging، dx تا هدف یا None هنگام جاخالی)."""
    W = len(ecols) * BIN
    # ۱) جاخالی دادن
    threats = [b for b in bl if abs(b[0] - sx) < DODGE_X and sy - DODGE_Y < b[1] < sy + 12]
    if threats:
        b = min(threats, key=lambda t: sy - t[1])
        if b[0] >= sx:
            go = "left" if sx > 70 else "right"
        else:
            go = "right" if sx < W - 70 else "left"
        return go, True, None
    if dodging:                                    # هنوز از ستون گلوله دور نشده‌ایم: کمی دیگر ادامه بده
        near = [b for b in bl if abs(b[0] - sx) < DODGE_X + 22 and sy - DODGE_Y < b[1] < sy + 12]
        if near:
            b = near[0]
            return ("left" if b[0] >= sx else "right"), True, None
    # ۲) رفتن زیر نزدیک‌ترین ستونِ پر از دشمن
    occ = [(i, int(c)) for i, c in enumerate(ecols) if c > 40]
    if not occ:
        return None, False, None
    cx = lambda i: i * BIN + BIN / 2
    i, _ = min(occ, key=lambda t: abs(cx(t[0]) - sx))
    dx = cx(i) - sx
    if abs(dx) <= DEADBAND:
        return None, False, 0.0
    return ("right" if dx > 0 else "left"), False, dx


def play(d, seconds=48, log=print):
    """True اگر بازی تمام شد (canvas ناپدید شد)."""
    d.execute_script(cn.JS_FIX_SCROLL)
    try:
        d.execute_script(cn.JS_HIDE_FIXED)
    except Exception:
        pass
    time.sleep(3.5)                                # انیمیشن GO!
    keys = Keys(d)
    t0 = time.time()
    frames = changes = 0
    dodging = False
    last_log = t0
    dumped = set()
    try:
        while time.time() - t0 < seconds:
            img = game2048._canvas_image(d)
            if img is None:
                log(f"[blaster] canvas gone after {time.time()-t0:.0f}s: frames={frames} key_changes={changes}")
                return True
            frames += 1
            a = np.asarray(img, dtype=np.int16)
            s = ship_x(a)
            now = time.time() - t0
            for t in (12, 25, 38):
                if now >= t and t not in dumped:
                    dumped.add(t); game2048._dump(img, f"blaster_t{t}")
            if s is None:
                continue
            ecols, _ = enemy_columns(a)
            bl = threats_and_bullets(a)
            go, dodging, dx = decide(s[0], s[1], ecols, bl, dodging)
            if go != keys.cur:
                changes += 1
            if go and dx is not None and abs(dx) < 38:      # نزدیک هدف: فقط به‌اندازه‌ی فاصله حرکت کن (جلوگیری از رفت‌وبرگشت)
                keys.set(go)
                time.sleep(max(0.0, abs(dx) - 6) / SHIP_SPEED)
                keys.set(None)
            else:
                keys.set(go)
            if now - last_log > 2.0:
                last_log = now
                log(f"[blaster] t={now:.0f}s fps={frames/max(now,1e-3):.1f} ship={s[0]:.0f} enemies_px={int(ecols.sum())} bullets={len(bl)} key={keys.cur} dodging={dodging}")
        log(f"[blaster] time up: frames={frames} key_changes={changes}")
        return game2048._canvas_image(d) is None
    finally:
        try:
            keys.set(None)
        except Exception:
            pass
