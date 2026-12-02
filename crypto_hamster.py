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


def _send_key(d, key, hold=0.08):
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
    sub = a[int(H * 0.12):int(H * 0.92), int(W * 0.12):int(W * 0.86)]
    R, G, B = sub[..., 0], sub[..., 1], sub[..., 2]
    mask = ((R > 185) & (G > 115) & (G < 185) & (B < 95)) | ((R > 205) & (G > 205) & (B > 205))
    ys, xs = np.nonzero(mask)
    if len(xs) < 15:
        return None
    mx = float(np.median(xs)) + W * 0.12
    my = float(np.median(ys)) + H * 0.12
    return mx / W, my / H


def _best_platform_x(img, h_fx, h_fy):
    """سکوهای قهوه‌ای قابل فرود زیر همستر را پیدا کرده و بهترین x نسبی را برمی‌گرداند."""
    a = np.asarray(img.convert("RGB"), dtype=np.int16)
    H, W = a.shape[:2]
    y_start = max(int(H * 0.15), int(h_fy * H) + 12)
    y_end = min(int(H * 0.92), int(h_fy * H) + int(H * 0.35))
    if y_end <= y_start:
        return 0.5
    sub = a[y_start:y_end, int(W * 0.10):int(W * 0.86)]
    R, G, B = sub[..., 0], sub[..., 1], sub[..., 2]
    plat = (R > 105) & (R < 175) & (G > 75) & (G < 140) & (B > 45) & (B < 105)
    ys, xs = np.nonzero(plat)
    if len(xs) < 20:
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
        "if(c){window.scrollBy(0,c.getBoundingClientRect().top-80);}"
    )
    time.sleep(2.5)
    steps = 0
    last_log = time.time()

    while time.time() < deadline:
        img = game2048._canvas_image(d)
        if img is None:
            log(f"[hamster] canvas gone after {steps} steps -> finished")
            return True

        pos = _find_hamster(img)
        steps += 1
        if pos is not None:
            fx, fy = pos
            plat_x = _best_platform_x(img, fx, fy)
            dx = plat_x - fx
            if abs(dx) > 0.035:
                _send_key(d, KEY_RIGHT if dx > 0 else KEY_LEFT, hold=0.09)
            if steps % 3 == 0:
                _send_key(d, KEY_UP if steps % 6 == 0 else KEY_SPACE, hold=0.07)
        else:
            _send_key(d, KEY_SPACE, hold=0.06)

        if time.time() - last_log > 4.0:
            last_log = time.time()
            log(f"[hamster] running... steps={steps} pos={None if pos is None else (round(pos[0],2), round(pos[1],2))}")
        time.sleep(0.18)

    log(f"[hamster] time up after {steps} steps")
    return game2048._canvas_image(d) is None
