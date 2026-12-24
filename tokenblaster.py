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
DODGE_X = 40                 # گلوله‌ای که نزدیک‌تر از این به x کشتی باشد خطرناک است
TTI_MAX = 0.65               # فقط گلوله‌هایی که ظرف این مدت (ثانیه) به خط کشتی می‌رسند مهم‌اند
BULLET_V = 260.0             # سرعت پیش‌فرض گلوله (px/s)؛ از فریم‌ها تخمین زده و به‌روز می‌شود
LOOKAHEAD = 94               # جابه‌جایی کشتی در ~۰٫۲۵ ثانیه (px)


def ship_x(a, last=None):
    """
    (x, y) کشتی. بدنه‌ی خاکستریِ روشن + شعله‌ی سفید/آبی-روشن در نوار پایین. گلوله‌های بنفش/نارنجی و جعبه‌های جایزه قبلاً با کشتی
    اشتباه می‌شدند (در ردیابی، «کشتی» ناگهان از x=338 به 79 می‌پرید و روی خودِ گلوله می‌نشست)؛ حالا فقط نزدیک موقعیت قبلی
    (±۱۰۰ px) جست‌وجو می‌شود و رنگ بنفش/نارنجی کنار گذاشته می‌شود.
    """
    H, W = a.shape[:2]
    R, G, B = a[..., 0], a[..., 1], a[..., 2]
    mn = np.minimum(np.minimum(R, G), B)
    mx = np.maximum(np.maximum(R, G), B)
    z0, z1 = int(H * 0.80), H - 4
    body = (mn > 105) & ((mx - mn) < 40)
    flame = (B > 190) & (G > 150) & (R > 90)
    m = (body | flame)[z0:z1]
    if last is not None:
        lo, hi = int(max(0, last - 100)), int(min(W, last + 100))
        win = np.zeros_like(m); win[:, lo:hi] = True
        m = m & win
    ys, xs = np.nonzero(m)
    if len(xs) < 60:
        return None
    hist = np.bincount(xs, minlength=W)
    k = np.convolve(hist, np.ones(41), mode="same")
    x = int(k.argmax())
    sel = np.abs(xs - x) < 40
    return float(xs[sel].mean()), float(H * 0.89)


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


def _lane_blocked(x, thr):
    """آیا در ستونِ x گلوله‌ای ظرف TTI_MAX به کشتی می‌رسد؟ thr = [(x, y, tti)]."""
    return any(abs(b[0] - x) < DODGE_X and -0.15 < b[2] < TTI_MAX for b in thr)


def decide(sx, sy, ecols, thr, dodging):
    """('left' | 'right' | None، پرچم dodging، dx تا هدف یا None هنگام جاخالی)."""
    W = len(ecols) * BIN
    # ۱) جاخالی دادن فقط وقتی گلوله‌ای واقعاً نزدیک است (قبلاً ۶۹٪ فریم‌ها جاخالی بود و کشتی هیچ‌وقت زیر دشمن‌ها نمی‌ماند)
    if _lane_blocked(sx, thr):
        near = min((b for b in thr if abs(b[0] - sx) < DODGE_X and -0.15 < b[2] < TTI_MAX), key=lambda t: t[2])
        opts = []
        for go, sign in (("left", -1), ("right", 1)):
            nx = sx + sign * LOOKAHEAD
            if nx < 50 or nx > W - 50:
                continue
            opts.append((go, nx, _lane_blocked(nx, thr)))
        free = [o for o in opts if not o[2]]
        pick = free or opts
        if pick:
            away = "left" if near[0] >= sx else "right"
            go = next((o[0] for o in pick if o[0] == away), pick[0][0])
            return go, True, None
        return ("left" if near[0] >= sx else "right"), True, None
    if dodging:                                    # هنوز از ستون گلوله دور نشده‌ایم: کمی دیگر ادامه بده
        close = [b for b in thr if abs(b[0] - sx) < DODGE_X + 22 and -0.15 < b[2] < TTI_MAX + 0.2]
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
    if _lane_blocked(step_to, thr):                # راه گلوله دارد؛ فعلاً همان‌جا بمان
        return None, False, 0.0
    return ("right" if sign > 0 else "left"), False, dx


def with_tti(bl, prev, sy, dt, v_est):
    """به هر تهدید (x, y) زمان رسیدن به خط کشتی را اضافه می‌کند و سرعت تخمینی را به‌روز می‌کند. خروجی: (لیست، سرعت جدید)."""
    vs = []
    if prev and dt > 0:
        for b in bl:
            cands = [p for p in prev if abs(p[0] - b[0]) < 14 and 0 < b[1] - p[1] < 90]
            if cands:
                p = min(cands, key=lambda q: abs(q[0] - b[0]) + abs(b[1] - q[1] - v_est * dt))
                vs.append((b[1] - p[1]) / dt)
    if len(vs) >= 2:
        v_est = 0.7 * v_est + 0.3 * float(np.median(vs))
    v_est = float(min(900.0, max(120.0, v_est)))
    return [(x, y, (sy - y) / v_est) for x, y in bl], v_est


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
    last_ship = None
    prev_threats, prev_t, v_est = [], 0.0, BULLET_V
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
            now = time.time() - t0
            s = ship_x(a, last_ship)
            if s is None and last_ship is not None:
                s = ship_x(a, None)
            if s is not None:
                last_ship = s[0]
            for t in (12, 25, 38):
                if now >= t and t not in dumped:
                    dumped.add(t); game2048._dump(img, f"blaster_t{t}")
            if s is None:
                continue
            ecols, _ = enemy_columns(a)
            bl_raw = threats_and_bullets(a)
            bl, v_est = with_tti(bl_raw, prev_threats, s[1], now - prev_t, v_est)
            prev_threats, prev_t = [(b[0], b[1]) for b in bl_raw], now
            go, dodging, dx = decide(s[0], s[1], ecols, bl, dodging)
            if go != keys.cur:
                changes += 1
            if go and dx is not None and abs(dx) < 38:      # نزدیک هدف: فقط به‌اندازه‌ی فاصله حرکت کن (جلوگیری از رفت‌وبرگشت)
                keys.set(go)
                time.sleep(max(0.0, abs(dx) - 6) / SHIP_SPEED)
                keys.set(None)
            else:
                keys.set(go)
            near_b = min(bl, key=lambda b: abs(b[0] - s[0]) + 0.3 * abs(s[1] - b[1])) if bl else None   # (x, y, tti)
            trace.append((now, s[0], keys.cur or "-", len(bl), "" if near_b is None else round(near_b[0] - s[0]), "" if near_b is None else round(s[1] - near_b[1]), int(ecols.sum()), int(dodging)))
            if now - last_log > 2.0:
                last_log = now
                log(f"[blaster] t={now:.0f}s fps={frames/max(now,1e-3):.1f} ship={s[0]:.0f} enemies_px={int(ecols.sum())} threats={len(bl)} urgent={sum(1 for b in bl if -0.15 < b[2] < TTI_MAX and abs(b[0]-s[0]) < DODGE_X)} v_bullet={v_est:.0f} key={keys.cur} dodging={dodging}")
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
