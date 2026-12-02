"""
ربات بازی «Token Blaster»: حرکت افقی کنترل‌شده و شلیک پیوسته به سمت اهداف داخل canvas.
"""
import time

import game2048


def _send_key(d, key_name, code_name, hold_ms=55):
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


def _fire_canvas(d, fx=0.5, fy=0.35):
    """شلیک با Space و کلیک روی canvas (بدون کلیک‌های اضافی در لحظات حساس)."""
    _send_key(d, " ", "Space", 40)
    try:
        d.execute_script(
            """
            const c = document.querySelector('canvas');
            if (!c) return;
            c.focus();
            const r = c.getBoundingClientRect();
            const x = r.left + r.width * arguments[0];
            const y = r.top + r.height * arguments[1];
            for (const ev of ['mousedown', 'mouseup', 'click']) {
              c.dispatchEvent(new MouseEvent(ev, {
                bubbles: true, cancelable: true, view: window,
                clientX: x, clientY: y, button: 0
              }));
            }
            """,
            fx,
            fy,
        )
    except Exception:
        pass


def play(d, seconds=75, log=print):
    """True اگر بازی تمام شد (canvas ناپدید شد)."""
    deadline = time.time() + seconds
    d.execute_script(
        "const c=document.querySelector('canvas');"
        "if(c){window.scrollBy(0,c.getBoundingClientRect().top-80);c.focus();}"
    )
    time.sleep(3.5)
    t0 = time.time()
    ticks = 0
    last_log = t0

    while time.time() < deadline:
        img = game2048._canvas_image(d)
        if img is None:
            log(f"[blaster] canvas gone after {time.time() - t0:.0f}s -> finished")
            return True

        ticks += 1
        # حرکت رفت‌وبرگشتی روان در محدوده امن تا سفینه در گوشه‌ها یا زیر بلوک‌ها قفل نشود
        cycle = (ticks // 5) % 4
        if cycle == 0:
            _send_key(d, "ArrowLeft", "ArrowLeft", 55)
        elif cycle == 2:
            _send_key(d, "ArrowRight", "ArrowRight", 55)

        _send_key(d, " ", "Space", 40)
        if ticks % 4 == 0:
            fx = 0.28 + 0.44 * ((ticks % 16) / 15.0)
            _fire_canvas(d, fx=fx, fy=0.32)

        if time.time() - last_log > 4.0:
            last_log = time.time()
            log(f"[blaster] t={time.time() - t0:.0f}s ticks={ticks}")
        time.sleep(0.18)

    log(f"[blaster] time up after {ticks} ticks")
    return game2048._canvas_image(d) is None
