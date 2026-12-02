"""
ربات بازی «Token Blaster»: حرکت افقی و شلیک به سمت اهداف داخل canvas.
"""
import time
from selenium.webdriver import ActionChains
from selenium.webdriver.common.by import By

import game2048


def _send_key(d, key_name, code_name, hold_ms=80):
    d.execute_script(
        """
        const c = document.querySelector('canvas');
        if (c) c.focus();
        const kd = new KeyboardEvent('keydown', {key: arguments[0], code: arguments[1], bubbles: true});
        const ku = new KeyboardEvent('keyup', {key: arguments[0], code: arguments[1], bubbles: true});
        document.dispatchEvent(kd);
        if (c) c.dispatchEvent(kd);
        setTimeout(() => {
          document.dispatchEvent(ku);
          if (c) c.dispatchEvent(ku);
        }, arguments[2]);
        """,
        key_name,
        code_name,
        hold_ms,
    )


def play(d, seconds=75, log=print):
    """True اگر بازی تمام شد (canvas ناپدید شد)."""
    deadline = time.time() + seconds
    d.execute_script(
        "const c=document.querySelector('canvas');"
        "if(c){window.scrollBy(0,c.getBoundingClientRect().top-80);}"
    )
    time.sleep(2.5)
    t0 = time.time()
    ticks = 0
    last_log = t0

    while time.time() < deadline:
        img = game2048._canvas_image(d)
        if img is None:
            log(f"[blaster] canvas gone after {time.time() - t0:.0f}s -> finished")
            return True

        ticks += 1
        phase = (ticks // 6) % 3
        if phase == 0:
            _send_key(d, "ArrowLeft", "ArrowLeft", 90)
        elif phase == 1:
            _send_key(d, "ArrowRight", "ArrowRight", 90)

        _send_key(d, " ", "Space", 50)
        if ticks % 4 == 0:
            try:
                c = d.find_element(By.CSS_SELECTOR, "canvas")
                w, h = c.size["width"], c.size["height"]
                fx = 0.25 + 0.50 * ((ticks % 12) / 11.0)
                ActionChains(d).move_to_element_with_offset(
                    c, int(fx * w - w / 2), int(0.45 * h - h / 2)
                ).click().perform()
            except Exception:
                pass

        if time.time() - last_log > 4.0:
            last_log = time.time()
            log(f"[blaster] t={time.time() - t0:.0f}s ticks={ticks}")
        time.sleep(0.14)

    log(f"[blaster] time up after {ticks} ticks")
    return game2048._canvas_image(d) is None
