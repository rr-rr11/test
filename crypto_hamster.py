"""
ربات بازی «Crypto Hamster»: هدایت همستر فضانورد به سمت سکوها و بالا رفتن تا هدف.
"""
import time
import numpy as np

import game2048

KEY_LEFT = ("ArrowLeft", "ArrowLeft")
KEY_RIGHT = ("ArrowRight", "ArrowRight")
KEY_UP = ("ArrowUp", "ArrowUp")
KEY_SPACE = (" ", "Space")


def _send_key(d, key, hold=0.06):
    d.execute_script(
        """
        const c = document.querySelector('canvas');
        if (c) { c.focus(); }
        const down = new KeyboardEvent('keydown', {key: arguments[0], code: arguments[1], bubbles: true});
        const up = new KeyboardEvent('keyup', {key: arguments[0], code: arguments[1], bubbles: true});
        document.dispatchEvent(down);
        if (c) c.dispatchEvent(down);
        setTimeout(() => {
          document.dispatchEvent(up);
          if (c) c.dispatchEvent(up);
        }, arguments[2]);
        """,
        key[0],
        key[1],
        int(hold * 1000),
    )


def _find_hamster(img):
    """مختصات نسبی (fx, fy) همستر را در ناحیه‌ی اصلی بازی برمی‌گرداند یا None."""
    a = np.asarray(img.convert("RGB"), dtype=np.int16)
    H, W = a.shape[:2]
    sub = a[int(H * 0.14):int(H * 0.90), int(W * 0.12):int(W * 0.86)]
    R, G, B = sub[..., 0], sub[..., 1], sub[..., 2]
    mask = ((R > 180) & (G > 110) & (G < 190) & (B < 100)) | ((R > 210) & (G > 210) & (B > 210))
    ys, xs = np.nonzero(mask)
    if len(xs) < 12:
        return None
    mx = float(np.median(xs)) + W * 0.12
    my = float(np.median(ys)) + H * 0.14
    return mx / W, my / H


def _best_platform_x(img, h_fx, h_fy):
    """نزدیک‌ترین سکوی قابل فرود زیر همستر را پیدا کرده و بهترین x نسبی را برمی‌گرداند."""
    a = np.asarray(img.convert("RGB"), dtype=np.int16)
    H, W = a.shape[:2]
    y_start = max(int(H * 0.16), int(h_fy * H) + 8)
    y_end = min(int(H * 0.92), int(h_fy * H) + int(H * 0.34))
    if y_end <= y_start:
        return 0.5
    sub = a[y_start:y_end, int(W * 0.10):int(W * 0.86)]
    R, G, B = sub[..., 0], sub[..., 1], sub[..., 2]
    plat = (R > 95) & (R < 190) & (G > 65) & (G < 155) & (B > 40) & (B < 120)
    ys, xs = np.nonzero(plat)
    if len(xs) < 15:
        return 0.5
    idx = int(np.argmin(ys))
    target_y = ys[idx]
    near_xs = xs[np.abs(ys - target_y) <= 10]
    if len(near_xs) == 0:
        return 0.5
    return (float(np.median(near_xs)) + W * 0.10) / W


def play(d, seconds=75, log=print):
    """True اگر بازی تمام شد (canvas ناپدید شد)."""
    deadline = time.time() + seconds
    d.execute_script(
        "const c=document.querySelector('canvas');"
        "if(c){window.scrollBy(0,c.getBoundingClientRect().top-80);c.focus();}"
    )
    time.sleep(3.5)
    t_start = time.time()
    steps = 0
    last_log = t_start

    while time.time() < deadline:
        img = game2048._canvas_image(d)
        if img is None:
            log(f"[hamster] canvas gone after {steps} steps -> finished")
            return True

        steps += 1
        # در ۲ ثانیه اول فقط به آرامی مرکز/سکو را حفظ کن تا همستر در سقوط اولیه منحرف نشود
        in_warmup = (time.time() - t_start) < 2.0
        pos = _find_hamster(img)
        if pos is not None:
            fx, fy = pos
            plat_x = _best_platform_x(img, fx, fy)
            dx = plat_x - fx
            if not in_warmup and abs(dx) > 0.04:
                hold = min(0.11, max(0.04, abs(dx) * 0.28))
                _send_key(d, KEY_RIGHT if dx > 0 else KEY_LEFT, hold=hold)
            if not in_warmup and abs(dx) <= 0.09 and steps % 6 == 0:
                _send_key(d, KEY_UP if steps % 12 == 0 else KEY_SPACE, hold=0.05)
        elif not in_warmup and steps % 5 == 0:
            _send_key(d, KEY_LEFT if (steps // 5) % 2 == 0 else KEY_RIGHT, hold=0.06)

        if time.time() - last_log > 4.0:
            last_log = time.time()
            log(f"[hamster] running... steps={steps} pos={None if pos is None else (round(pos[0],2), round(pos[1],2))}")
        time.sleep(0.20)

    log(f"[hamster] time up after {steps} steps")
    return game2048._canvas_image(d) is None
