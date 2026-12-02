"""
ربات بازی «Cryptonoid» (آجرشکن / Breakout): پدل با ماوس حرکت می‌کند و کلیک توپ را رها می‌کند.
"""
import base64
import io
import time
from collections import deque
from pathlib import Path

import numpy as np
from PIL import Image

STD = (831, 717)
PLAY_L, PLAY_R = 52, 779
HIT_Y = 668
POINTER_Y = 530
MAX_BALL_Y = 684
CAP_Y = 660
HUD_BOTTOM = 68

JS_GEOM = (
    "const e=document.querySelector('canvas');"
    "if(!e)return null;"
    "const c=e.getBoundingClientRect();"
    "return [c.left,c.top,c.width,c.height,window.scrollX,window.scrollY];"
)
JS_FIX_SCROLL = (
    "const c=document.querySelector('canvas');"
    "if(!c)return false;"
    "const t=c.getBoundingClientRect().top;"
    "if(Math.abs(t-60)>4){window.scrollBy(0,t-60);}"
    "return true;"
)
JS_DISMISS_POPUPS = """
  document.querySelectorAll('button, a, div[role=button]').forEach(b => {
    const t = (b.innerText || '').trim().toUpperCase();
    if (["DON'T ALLOW", 'ALLOW SELECTION', '×', 'CLOSE'].includes(t)) {
      try { b.click(); } catch (e) {}
    }
  });
"""


def _frame(d):
    g = d.execute_script(JS_GEOM)
    if g is None:
        return None, None
    left, top, w, h, sx, sy = g
    if w <= 10 or h <= 10:
        return None, None
    params = {
        "format": "jpeg",
        "quality": 75,
        "fromSurface": True,
        "clip": {"x": left + sx, "y": top + sy, "width": w, "height": h, "scale": 1},
    }
    try:
        data = d.execute_cdp_cmd("Page.captureScreenshot", dict(params, optimizeForSpeed=True))
    except Exception:
        data = d.execute_cdp_cmd("Page.captureScreenshot", params)
    img = Image.open(io.BytesIO(base64.b64decode(data["data"]))).convert("RGB")
    if img.size != STD:
        img = img.resize(STD, Image.BILINEAR)
    return img, (left, top, w, h)


def _mouse(d, geom, x, y, kind="mouseMoved", **kw):
    left, top, w, h = geom
    cx = float(np.clip(x, PLAY_L, PLAY_R))
    cy = float(np.clip(y, HUD_BOTTOM + 10.0, 660.0))
    d.execute_cdp_cmd(
        "Input.dispatchMouseEvent",
        dict(
            type=kind,
            x=left + cx * w / STD[0],
            y=top + cy * h / STD[1],
            button="left" if kind != "mouseMoved" else "none",
            **kw,
        ),
    )


def _click(d, geom, x, y):
    _mouse(d, geom, x, y, "mouseMoved")
    _mouse(d, geom, x, y, "mousePressed", clickCount=1)
    _mouse(d, geom, x, y, "mouseReleased", clickCount=1)


def _blobs(mask, min_px, max_px, lo, hi):
    H, W = mask.shape
    gh, gw = H // 6, W // 6
    m = mask[: gh * 6, : gw * 6]
    cnt = m.reshape(gh, 6, gw, 6).sum(axis=(1, 3))
    if cnt.sum() < min_px:
        return []
    X = np.arange(gw * 6, dtype=np.int32)[None, :]
    Y = np.arange(gh * 6, dtype=np.int32)[:, None]
    sx = (m * X).reshape(gh, 6, gw, 6).sum(axis=(1, 3))
    sy = (m * Y).reshape(gh, 6, gw, 6).sum(axis=(1, 3))
    nz = set(zip(*[a.tolist() for a in np.nonzero(cnt)]))
    if len(nz) > 900:
        return []
    seen, out = set(), []
    for k in nz:
        if k in seen:
            continue
        st, comp = [k], []
        seen.add(k)
        while st:
            c = st.pop()
            comp.append(c)
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    n = (c[0] + dy, c[1] + dx)
                    if n in nz and n not in seen:
                        seen.add(n)
                        st.append(n)
        n_px = int(sum(cnt[c] for c in comp))
        gy = [c[0] for c in comp]
        gx = [c[1] for c in comp]
        h = (max(gy) - min(gy) + 1) * 6
        w = (max(gx) - min(gx) + 1) * 6
        if min_px <= n_px <= max_px and lo - 6 <= h <= hi + 12 and lo - 6 <= w <= hi + 12:
            out.append((n_px, float(sum(sx[c] for c in comp)) / n_px, float(sum(sy[c] for c in comp)) / n_px))
    return out


def _detect_paddle(R, G, B, prev_paddle=None):
    band = slice(664, 704)
    cy = (R[band] < 160) & (G[band] > 150) & (B[band] > 190)
    if cy.sum() > 70:
        xs = np.nonzero(cy.any(axis=0))[0]
        xs = xs[(xs >= 25) & (xs <= STD[0] - 25)]
        if len(xs) > 0 and (xs.max() - xs.min()) > 40:
            return float((np.percentile(xs, 3) + np.percentile(xs, 97)) / 2)
    return prev_paddle


def detect(img, near=None, ignore=(), prev_paddle=None):
    a = img if isinstance(img, np.ndarray) else np.asarray(img, dtype=np.int16)
    R, G, B = a[..., 0], a[..., 1], a[..., 2]
    paddle = _detect_paddle(R, G, B, prev_paddle)

    def pick(cands):
        cands = [
            c
            for c in cands
            if c[2] <= MAX_BALL_Y
            and all((c[1] - ix) ** 2 + (c[2] - iy) ** 2 > 28 ** 2 for ix, iy in ignore)
        ]
        if not cands:
            return None
        if near is not None:
            return min(cands, key=lambda c: (c[1] - near[0]) ** 2 + (c[2] - near[1]) ** 2)
        return max(cands, key=lambda c: c[0])

    def drop_caps(cands):
        return [c for c in cands if not (c[2] >= CAP_Y and (paddle is None or abs(c[1] - paddle) < 115))]

    mn = np.minimum(np.minimum(R, G), B)
    mx = np.maximum(np.maximum(R, G), B)
    lowsat = (mx - mn) < 52
    for thr in (185, 165, 145):
        gr = lowsat & (mn > thr)
        gr[:HUD_BOTTOM, :] = False
        gr[:, :22] = False
        gr[:, STD[0] - 22 :] = False
        c = pick(drop_caps(_blobs(gr, 10, 240, 6, 28)))
        if c:
            return paddle, (c[1], c[2])
    return paddle, None


BX = [117 + 83.9 * c for c in range(8)]
BY = [156, 233, 311]
AIM_MAX = 24.0
REBOUND_COEF = 4.6
V_UP = 430.0


def bricks_present(a):
    R, G, B = a[..., 0], a[..., 1], a[..., 2]
    mask = (G > 115) & (R < 80) & (B < 130)
    out = set()
    for r in range(3):
        y0, y1 = int(BY[r] - 24), int(BY[r] + 24)
        for c in range(8):
            x0, x1 = int(BX[c] - 24), int(BX[c] + 24)
            if mask[y0:y1, x0:x1].sum() > 350:
                out.add((r, c))
    return out


def _reflect(x):
    width = PLAY_R - PLAY_L
    u = (x - PLAY_L) % (2 * width)
    return PLAY_L + (u if u <= width else 2 * width - u)


def aim_offset(x_land, vx_in, bricks):
    if not bricks:
        return 0.0
    best = None
    for (r, c) in bricks:
        dx = BX[c] - x_land
        t_up = max(0.08, (HIT_Y - BY[r]) / V_UP)
        need = dx / t_up
        if abs(need) > 290:
            continue
        score = r * 1000 - abs(dx)
        if best is None or score > best[0]:
            best = (score, need)
    if best is None:
        return 0.0
    off = (best[1] - 0.93 * vx_in) / REBOUND_COEF
    return float(max(-AIM_MAX, min(AIM_MAX, off)))


def kinematics(hist, now):
    pts = list(hist)
    if len(pts) < 2:
        return None
    (t1, x1, y1), (t2, x2, y2) = pts[-2], pts[-1]
    dt = max(1e-3, t2 - t1)
    if dt > 0.35:
        return None
    vx = float(np.clip((x2 - x1) / dt, -950.0, 950.0))
    vy = (y2 - y1) / dt
    if vy < 60:
        return vx, vy, None
    t_to_hit = max(0.0, (HIT_Y - y2) / vy)
    t_rem = max(0.0, t_to_hit - (now - t2))
    x_land = float(np.clip(_reflect(x2 + vx * (t_rem + (now - t2))), PLAY_L, PLAY_R))
    return vx, vy, x_land


def predict(hist, now):
    pts = list(hist)
    if len(pts) < 2:
        return None
    (t1, x1, y1), (t2, x2, y2) = pts[-2], pts[-1]
    dt = max(1e-3, t2 - t1)
    if dt > 0.35:
        return None
    vx = float(np.clip((x2 - x1) / dt, -950.0, 950.0))
    vy = (y2 - y1) / dt
    lead = 0.075 if vy > 0 else 0.045
    if vy > 40:
        lead = min(lead, max(0.0, (HIT_Y - y2) / vy))
    x = x2 + vx * (lead + (now - t2))
    return float(np.clip(_reflect(x), PLAY_L, PLAY_R))


def play(d, seconds=95, log=print):
    deadline = time.time() + seconds
    try:
        d.execute_script(JS_DISMISS_POPUPS)
    except Exception:
        pass
    d.execute_script(JS_FIX_SCROLL)
    time.sleep(3.2)
    img0, geom0 = _frame(d)
    if img0 is None:
        return True
    _mouse(d, geom0, 415, POINTER_Y)
    last_paddle = 415.0
    hist = deque(maxlen=6)
    ignore = []
    t0 = time.time()
    frames = launches = moves = lost = aimed = 0
    target, errs, trace = None, [], []
    last_log = last_popup_check = t0
    still = 0
    last_click = 0.0
    below = False

    def save_trace():
        try:
            Path("debug").mkdir(exist_ok=True)
            with open("debug/crypto_trace.csv", "w") as f:
                f.write("t,ball_x,ball_y,paddle_x,target,event\n")
                for r in trace:
                    f.write(
                        ",".join(
                            "" if v is None else (f"{v:.1f}" if isinstance(v, float) else str(v))
                            for v in r
                        )
                        + "\n"
                    )
        except Exception as e:
            log(f"[crypto] trace save failed: {e}")

    try:
        while time.time() < deadline:
            img, geom = _frame(d)
            if img is None:
                log(f"[crypto] canvas gone after {time.time()-t0:.0f}s: frames={frames} launches={launches} lost={lost}")
                return True
            now = time.time()
            frames += 1
            if now - last_popup_check > 6.0:
                last_popup_check = now
                try:
                    d.execute_script(JS_DISMISS_POPUPS)
                except Exception:
                    pass

            near = (hist[-1][1], hist[-1][2]) if hist and now - hist[-1][0] < 0.35 else None
            a_now = np.asarray(img, dtype=np.int16)
            bricks = bricks_present(a_now)
            paddle, ball = detect(a_now, near, ignore, last_paddle)
            if paddle is not None:
                last_paddle = paddle
            if paddle is not None and target is not None:
                errs.append(abs(paddle - target))

            if ball is None:
                fb = predict(list(hist), now)
                if fb is not None and hist and now - hist[-1][0] < 0.3:
                    target = float(np.clip(fb, PLAY_L, PLAY_R))
                    _mouse(d, geom, target, POINTER_Y)
                trace.append((now - t0, None, None, paddle, target, "noball"))
                if hist and now - hist[-1][0] > 0.45:
                    hist.clear()
                continue

            speed = None
            if hist and now - hist[-1][0] < 0.45:
                dt = max(1e-3, now - hist[-1][0])
                speed = ((ball[0] - hist[-1][1]) ** 2 + (ball[1] - hist[-1][2]) ** 2) ** 0.5 / dt
            slow = speed is not None and speed < 140 and (HIT_Y - 22) <= ball[1] <= (HIT_Y - 3)
            still = still + 1 if slow else 0
            hist.append((now, ball[0], ball[1]))
            event = ""

            if ball[1] > HIT_Y + 20:
                if not below:
                    lost += 1
                    below = True
                    event = "LOST"
            else:
                below = False

            on_paddle = ball[1] > HIT_Y - 40 and (paddle is None or abs(ball[0] - paddle) < 95)
            if still >= 25 and not on_paddle:
                ignore.append((ball[0], ball[1]))
                hist.clear()
                still = 0
                continue

            if on_paddle and slow and still >= 2 and now - last_click > 0.8:
                launch_x = float(np.clip(ball[0], PLAY_L, PLAY_R))
                _click(d, geom, launch_x, POINTER_Y)
                launches += 1
                last_click = now
                hist.clear()
                still = 0
                target = launch_x
                trace.append((now - t0, ball[0], ball[1], paddle, target, "LAUNCH"))
                continue

            if on_paddle and slow:
                pred = float(np.clip(ball[0], PLAY_L, PLAY_R))
            else:
                pred = predict(list(hist), now)
                if pred is None:
                    pred = float(np.clip(ball[0], PLAY_L, PLAY_R))
                kin = kinematics(hist, now)
                if kin and kin[2] is not None and kin[1] > 140 and 390 <= ball[1] <= HIT_Y and bricks:
                    off = aim_offset(kin[2], kin[0], bricks)
                    pred = float(np.clip(kin[2] - off, PLAY_L, PLAY_R))
                    aimed += 1

            target = float(np.clip(pred, PLAY_L, PLAY_R))
            _mouse(d, geom, target, POINTER_Y)
            moves += 1
            trace.append((now - t0, ball[0], ball[1], paddle, target, event))

            if now - last_log > 2.0:
                last_log = now
                med = float(np.median(errs[-30:])) if errs else -1.0
                log(
                    f"[crypto] t={now-t0:.0f}s fps={frames/max(0.1, now-t0):.1f} "
                    f"ball=({ball[0]:.0f},{ball[1]:.0f}) paddle={round(last_paddle)} "
                    f"target={target:.0f} err={med:.0f}px bricks={len(bricks)} aimed={aimed}"
                )

        log(f"[crypto] time up: frames={frames} launches={launches} moves={moves} lost={lost}")
        img, _ = _frame(d)
        return img is None
    finally:
        save_trace()
