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
KEYS = {"left": (37, "ArrowLeft"), "right": (39, "ArrowRight"), "space": (32, " ")}
BIN = 24                     # پهنای باکس ستون‌ها برای شمارش دشمن (px)
DEADBAND = 14                # فاصله‌ی افقی که زیرش «زیر هدف هستیم»
DODGE_X = 44                 # گلوله‌ای که نزدیک‌تر از این به x کشتی باشد خطرناک است
DODGE_Y = 340                # و بالاتر از کشتی تا این فاصله
LOOKAHEAD = 94               # جابه‌جایی کشتی در ~۰٫۲۵ ثانیه (px)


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

    def _send(self, kind, which, repeat=False):
        code, k = KEYS[which]
        extra = {"code": "Space", "text": " "} if which == "space" and kind == "keyDown" else (
            {"code": "Space"} if which == "space" else {"code": k})
        self.d.execute_cdp_cmd("Input.dispatchKeyEvent", dict(
            type=kind, windowsVirtualKeyCode=code, nativeVirtualKeyCode=code, key=k,
            autoRepeat=bool(repeat), **extra))

    def fire(self, repeat=True):
        """Space را پایین نگه می‌دارد و هر فریم رویداد تکراری می‌فرستد (مثل نگه‌داشتن کلید واقعی). تیراندازی با Space است
        (probe: با Space انفجار دیده شد؛ بدون آن در ۳۸ ثانیه فقط ۲ دشمن کشته شد)."""
        self._send("keyDown", "space", repeat=repeat)

    def release_fire(self):
        self._send("keyUp", "space")


def _lane_blocked(x, sy, bl):
    """آیا در ستونِ x گلوله‌ای در راه است؟"""
    return any(abs(b[0] - x) < DODGE_X and sy - DODGE_Y < b[1] < sy + 12 for b in bl)


def decide(sx, sy, ecols, bl, dodging):
    """('left' | 'right' | None، پرچم dodging، dx تا هدف یا None هنگام جاخالی)."""
    W = len(ecols) * BIN
    # ۱) جاخالی دادن: به سمتی برو که بعد از ~۰٫۲۵ ثانیه ستونش خالی باشد (دورتر از گلوله‌ی نزدیک‌تر ترجیح دارد)
    if _lane_blocked(sx, sy, bl):
        near = min((b for b in bl if abs(b[0] - sx) < DODGE_X and sy - DODGE_Y < b[1] < sy + 12), key=lambda t: sy - t[1])
        opts = []
        for go, sign in (("left", -1), ("right", 1)):
            nx = sx + sign * LOOKAHEAD
            if nx < 50 or nx > W - 50:
                continue
            opts.append((go, nx, _lane_blocked(nx, sy, bl)))
        free = [o for o in opts if not o[2]]
        pick = free or opts
        if pick:
            away = "left" if near[0] >= sx else "right"
            go = next((o[0] for o in pick if o[0] == away), pick[0][0])
            return go, True, None
        return ("left" if near[0] >= sx else "right"), True, None
    if dodging:                                    # هنوز از ستون گلوله دور نشده‌ایم: کمی دیگر ادامه بده
        close = [b for b in bl if abs(b[0] - sx) < DODGE_X + 26 and sy - DODGE_Y < b[1] < sy + 12]
        if close:
            b = close[0]
            return ("left" if b[0] >= sx else "right"), True, None
    # ۲) رفتن زیر نزدیک‌ترین ستونِ پر از دشمن (اگر مسیرِ نزدیکِ پیشِ رو خالی باشد)
    occ = [(i, int(c)) for i, c in enumerate(ecols) if c > 40]
    if not occ:
        return None, False, None
    cx = lambda i: i * BIN + BIN / 2
    i, _ = min(occ, key=lambda t: abs(cx(t[0]) - sx))
    dx = cx(i) - sx
    if abs(dx) <= DEADBAND:
        return None, False, 0.0
    sign = 1 if dx > 0 else -1
    step_to = sx + sign * min(abs(dx), LOOKAHEAD)
    if _lane_blocked(step_to, sy, bl):             # راه گلوله دارد؛ فعلاً همان‌جا بمان
        return None, False, 0.0
    return ("right" if sign > 0 else "left"), False, dx


def play(d, seconds=48, log=print):
    """True اگر بازی تمام شد (canvas ناپدید شد)."""
    d.execute_script(cn.JS_FIX_SCROLL)
    try:
        d.execute_script(cn.JS_HIDE_FIXED)
    except Exception:
        pass
    time.sleep(3.5)                                # انیمیشن GO!
    keys = Keys(d)
    keys.fire(repeat=False)                        # شروع تیراندازی
    t0 = time.time()
    frames = changes = 0
    dodging = False
    last_log = 0.0
    dumped = set()
    trace = []
    try:
        while time.time() - t0 < seconds:
            img = game2048._canvas_image(d)
            if img is None:
                log(f"[blaster] canvas gone after {time.time()-t0:.0f}s: frames={frames} key_changes={changes}")
                return True
            frames += 1
            keys.fire(repeat=True)                    # تکرار رویداد کلید Space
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
            near_b = min(bl, key=lambda b: abs(b[0] - s[0]) + 0.3 * abs(s[1] - b[1])) if bl else None
            trace.append((now, s[0], keys.cur or "-", len(bl), "" if near_b is None else round(near_b[0] - s[0]), "" if near_b is None else round(s[1] - near_b[1]), int(ecols.sum()), int(dodging)))
            if now - last_log > 2.0:
                last_log = now
                log(f"[blaster] t={now:.0f}s fps={frames/max(now,1e-3):.1f} ship={s[0]:.0f} enemies_px={int(ecols.sum())} threats={len(bl)} key={keys.cur} dodging={dodging}")
        log(f"[blaster] time up: frames={frames} key_changes={changes}")
        return game2048._canvas_image(d) is None
    finally:
        try:
            keys.set(None)
            keys.release_fire()
        except Exception:
            pass
        try:
            from pathlib import Path
            Path("debug").mkdir(exist_ok=True)
            with open("debug/blaster_trace.csv", "w") as f:
                f.write("t,ship_x,key,threats,near_dx,near_dy,enemy_px,dodging\n")
                for r in trace:
                    f.write(",".join(f"{v:.2f}" if isinstance(v, float) else str(v) for v in r) + "\n")
        except Exception:
            pass
