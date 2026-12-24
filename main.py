"""
RollerCoin bot - آموزشی.

متغیرهای محیطی:
  RC_SESSION   : توکن‌های ورود (JSON) — برای حساب‌هایی که با گوگل وارد می‌شوند
  GAMES        : اسم بازی‌ها با کاما (فعلاً فقط: 2048 Coins)
  ROUNDS       : تعداد دفعات بازی کردن هر بازی در یک اجرا (پیش‌فرض ۱)
  HEADLESS     : "1" (پیش‌فرض) یا "0"
"""
import base64
import io
import logging
import os
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image
from selenium import webdriver
from selenium.webdriver import ActionChains
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.by import By
from webdriver_manager.chrome import ChromeDriverManager

import coinflip
import coinmatch
import cryptonoid
import game2048
import games_simple
import coinclick
import flappyrocket
import hamsterclimber
import tokenblaster
from session_utils import finish_session, load_session

SESSION = os.environ.get("RC_SESSION", "")
GAMES = [g.strip() for g in os.environ.get("GAMES", "2048 Coins").split(",") if g.strip()]
ROUNDS = int(os.environ.get("ROUNDS", "1") or "1")
HEADLESS = os.environ.get("HEADLESS", "1") == "1"
RUN_BUDGET = int(os.environ.get("RUN_BUDGET_MIN", "50")) * 60   # بیش از این در یک اجرا شروع بازی جدید نکن
COOLDOWN_WIN = 620     # بعد از برد، کارت همان بازی حدود ۱۰ دقیقه غیرفعال می‌ماند (از لاگ‌ها)
COOLDOWN_LOSS = 310    # بعد از باخت حدود ۵ دقیقه
PC_STATUS = os.environ.get("PC_STATUS", "0") == "1"   # لاگ وضعیت سطح PC حدود ۲۵ ثانیه‌ی اجرا (و دقیقه‌ی Actions) می‌خورد؛ پیش‌فرض خاموش
JITTER = os.environ.get("JITTER", "0") == "1"   # در اجرای زمان‌بندی‌شده: تأخیر تصادفی تا ۴ دقیقه

DEBUG = Path("debug"); DEBUG.mkdir(exist_ok=True)
T0 = time.time()
cool = {}              # اسم بازی -> زمانی که کارتش احتمالاً دوباره فعال می‌شود
START_XP = "//button[contains(translate(normalize-space(.),'start','START'),'START')]"

# بازی -> تابع بازی‌کننده (driver, seconds, log)
BOTS = {
    "2048 Coins": game2048.play,
    "Coin-Flip": coinflip.play,
    "Coin-match": coinmatch.play,
    "Cryptonoid": cryptonoid.play,
    # --- بازی‌های آزمایشی: بی‌حرکت + عکس میان‌بازی؛ فقط برای شناسایی (در برنامه‌ی خودکار نیستند) ---
    "Token Blaster": tokenblaster.play,          # جدید: هنوز روی بازی واقعی آزموده نشده
    "Coin Fisher": games_simple.make_idle("Coin Fisher"),
    "Crypto Hamster": games_simple.make_idle("Crypto Hamster"),
    "Hamster Climber": hamsterclimber.play,       # جدید: کلیک وقتی حلقه سبز شد؛ هنوز آزموده نشده
    "Lambo Rider": games_simple.make_idle("Lambo Rider"),
    "Flappy Rocket": flappyrocket.play,           # جدید: آزموده نشده
    "Coinclick": coinclick.play,                  # جدید: آزموده نشده
}

# محل دکمه‌ی START داخل خود بازی (نسبت به canvas)؛ بیشتر بازی‌ها وسط‌اند ولی بعضی پایین
START_POS = {"Coinclick": (0.5, 0.45), "Hamster Climber": (0.5, 0.443)}
FAST_START = {"Coinclick", "Flappy Rocket"}   # در همان ثانیه‌های اول بعد از START باید بازی کرد (سکه‌ها/موشک منتظر نمی‌مانند)
AUTO_START = {"Coinclick"}      # دکمه‌ی فیروزه‌ای START را با تشخیص تصویری پیدا می‌کند (canvas بلند)

logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(message)s", datefmt="%H:%M:%S")
log = logging.getLogger("rc-bot").info


def setup_driver():
    o = Options()
    if HEADLESS:
        o.add_argument("--headless=new")
    for a in ("--no-sandbox", "--disable-dev-shm-usage", "--window-size=1600,1000", "--lang=en-US"):
        o.add_argument(a)
    d = webdriver.Chrome(service=Service(ChromeDriverManager().install()), options=o)
    d.set_page_load_timeout(60)
    return d


def snap(d, name):
    try:
        d.save_screenshot(str(DEBUG / f"{name}.png"))
    except Exception:
        pass


POPUP_JS = """
  const want = ['ALLOW SELECTION', "DON'T ALLOW", 'NOT NOW', 'NO THANKS', 'MAYBE LATER', '×'];
  let n = 0;
  document.querySelectorAll('button, a, div[role=button], span, div').forEach(b => {
    if (b.children.length > 2) return;
    const t = (b.innerText || '').trim().toUpperCase();
    if (want.includes(t)) { try { b.click(); n++; } catch (e) {} }
  });
  return n;
"""


def dismiss_popup_vision(d):
    """
    پنجره‌ی «Turn on notifications» با DOM معمولی بسته نمی‌شد (احتمالاً در iframe یا ساختار ویژه است). راه تصویری: دکمه‌ی زرد
    «ENABLE NOTIFICATIONS» را در عکس صفحه پیدا می‌کند و روی دکمه‌ی خاکستری-بنفشِ «NOT NOW» درست سمت چپش کلیک می‌کند.
    فقط اگر رنگ دکمه‌ی NOT NOW همان‌جا دیده شود کلیک می‌زند (تا روی تبلیغ‌های زرد کلیک نشود).
    """
    try:
        data = d.execute_cdp_cmd("Page.captureScreenshot", {"format": "jpeg", "quality": 60, "fromSurface": True})
        a = np.asarray(Image.open(io.BytesIO(base64.b64decode(data["data"]))).convert("RGB"), dtype=np.int16)
    except Exception:
        return 0
    R, G, B = a[..., 0], a[..., 1], a[..., 2]
    mask = (R > 235) & (G > 195) & (B < 90)
    H, W = mask.shape
    gh, gw = H // 4, W // 4
    cnt = mask[:gh * 4, :gw * 4].reshape(gh, 4, gw, 4).sum(axis=(1, 3))
    cells = set(zip(*[v.tolist() for v in np.nonzero(cnt >= 6)]))
    if not cells or len(cells) > 4000:
        return 0
    seen, best = set(), None
    for k in cells:                                    # خوشه‌های هم‌بند؛ دکمه یک مستطیل زرد و پُر است (نه کل پیکسل‌های زرد صفحه)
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
        x0, x1, y0, y1 = min(xs) * 4, (max(xs) + 1) * 4, min(ys) * 4, (max(ys) + 1) * 4
        w, h = x1 - x0, y1 - y0
        fill = sum(int(cnt[c]) for c in comp) / float(w * h)
        if 150 <= w <= 320 and 24 <= h <= 64 and fill > 0.55:
            if best is None or w * h > best[0]:
                best = (w * h, x0, y0, w, h)
    if best is None:
        return 0
    _, x0, y0, w, h = best
    cx, cy = x0 - 14 - int(w * 0.36), y0 + h // 2
    if cx < 0 or cy >= H:
        return 0
    px = a[cy, cx]
    if not (abs(px[0] - 137) < 40 and abs(px[1] - 132) < 40 and abs(px[2] - 177) < 40):
        return 0                                       # سمت چپ دکمه‌ی NOT NOW نیست
    for kind in ("mouseMoved", "mousePressed", "mouseReleased"):
        d.execute_cdp_cmd("Input.dispatchMouseEvent", dict(
            type=kind, x=cx, y=cy, button="none" if kind == "mouseMoved" else "left", clickCount=1))
        time.sleep(0.04)
    return 1


def dismiss_fast(d):
    """پاپ‌آپ‌های مزاحم (کوکی، اعلان‌ها: «NOT NOW» و ...) را می‌بندد؛ تعداد کلیک‌ها را برمی‌گرداند."""
    n = 0
    try:
        n = d.execute_script(POPUP_JS) or 0
    except Exception:
        pass
    if not n:
        n = dismiss_popup_vision(d)
    return n


def dismiss_overlays(d):
    dismiss_fast(d)
    time.sleep(1.5)


def dismiss_burst(d, seconds=5.0, every=0.8):
    """چند ثانیه پشت‌سرهم: پنجره‌ی اعلان معمولاً با کمی تأخیر بعد از START یا باز شدن بازی می‌آید و canvas را تیره می‌کند."""
    end, closed = time.time() + seconds, 0
    while time.time() < end:
        closed += dismiss_fast(d)
        time.sleep(every)
    if closed:
        log(f"dismissed {closed} popup button(s)")


def open_games(d):
    d.get("https://rollercoin.com/"); time.sleep(8)
    if "sign-in" in d.current_url:
        return False
    try:
        d.execute_script("arguments[0].click();", d.find_element(By.CSS_SELECTOR, "a[href*='choose_game']"))
    except Exception:
        d.get("https://rollercoin.com/game/choose_game")
    end = time.time() + 40
    while time.time() < end and not d.find_elements(By.XPATH, START_XP):
        time.sleep(2)
    # کارت‌ها تنبل بارگذاری می‌شوند؛ صبر کن تا تعدادشان پایدار شود (یا حداقل ۱۲ تا)
    end, prev, stable = time.time() + 25, -1, 0
    while time.time() < end:
        n = len(d.find_elements(By.XPATH, START_XP))
        stable = stable + 1 if n == prev else 0
        if n >= 12 or (n > 0 and stable >= 3):
            break
        prev = n
        time.sleep(1.5)
    return bool(d.find_elements(By.XPATH, START_XP))


def card_name(text):
    lines = [x.strip() for x in text.split("\n") if x.strip()]
    return next((x for x in lines if x.upper() not in ("NEW", "HOT", "COMMUNITY")), "")


def click_card(d, name):
    """کارت بازی را پیدا و کلیک می‌کند؛ اگر هنوز بارگذاری نشده، صفحه را اسکرول می‌کند و دوباره می‌گردد."""
    for attempt in range(8):
        for b in d.find_elements(By.XPATH, START_XP):
            t = d.execute_script(
                "let e=arguments[0];for(let k=0;k<4&&e.parentElement;k++){e=e.parentElement;}return e.innerText;", b)
            if card_name(t).lower() == name.lower():
                d.execute_script("arguments[0].scrollIntoView({block:'center'});", b)
                time.sleep(0.5)
                d.execute_script("arguments[0].click();", b)
                return True
        log(f"card {name!r} not visible yet (attempt {attempt + 1}); scrolling")
        d.execute_script("window.scrollBy(0, 650);")
        time.sleep(1.5)
    return False


JS_GEOM = ("const e=document.querySelector('canvas');if(!e)return null;const c=e.getBoundingClientRect();"
           "return [c.left,c.top,c.width,c.height];")


def click_rel_cdp(d, fx, fy):
    """کلیک با CDP؛ برای canvasهای بلند (مثل Hamster Climber) که نقطه‌ی هدف بیرون از صفحه‌ی دید می‌افتد."""
    d.execute_script("const c=document.querySelector('canvas');const r=c.getBoundingClientRect();"
                     "window.scrollBy(0, r.top + arguments[0]*r.height - window.innerHeight/2);", fy)
    time.sleep(0.5)
    left, top, w, h = d.execute_script(JS_GEOM)
    x, y = left + fx * w, top + fy * h
    for kind in ("mouseMoved", "mousePressed", "mouseReleased"):
        d.execute_cdp_cmd("Input.dispatchMouseEvent", dict(
            type=kind, x=x, y=y, button="none" if kind == "mouseMoved" else "left", clickCount=1))
        time.sleep(0.05)


def click_rel(d, fx, fy):
    try:
        c = d.find_element(By.CSS_SELECTOR, "canvas")
        d.execute_script("arguments[0].scrollIntoView({block:'center'});", c)
        time.sleep(0.5)
        w, h = c.size["width"], c.size["height"]
        ActionChains(d).move_to_element_with_offset(c, int(fx * w - w / 2), int(fy * h - h / 2)).click().perform()
    except Exception as e:
        log(f"click_rel fallback to CDP ({type(e).__name__})")
        click_rel_cdp(d, fx, fy)


def page_text(d):
    return d.execute_script("return document.body.innerText || ''")


def log_pc_status(d, tag):
    """وضعیت سطح PC را از بالای صفحه‌ی بازی‌ها در لاگ می‌نویسد (برای پیگیری بالا رفتن سطح)."""
    try:
        keys = ("pc ", "power holding", "level reset", "next pc level")
        lines = [ln.strip() for ln in page_text(d).split("\n") if any(k in ln.lower() for k in keys)]
        log(f"[pc:{tag}] " + " | ".join(lines[:5]))
    except Exception as e:
        log(f"[pc:{tag}] unavailable: {e}")


def collect_bonus(d, wait=8):
    """پاپ‌آپ «CONGRATULATIONS / Free power ... COLLECT» را (فقط اگر ظاهر شد) می‌بندد و دکمه‌ی COLLECT را می‌زند."""
    JS = """
      if (!(document.body.innerText || '').toUpperCase().includes('CONGRATULATIONS')) return null;
      const txt = ((document.body.innerText.match(/Free power[^\\n]*/i) || [''])[0]);
      for (const b of document.querySelectorAll('button, a, div[role=button]')) {
        if ((b.innerText || '').trim().toUpperCase() === 'COLLECT') { b.click(); return txt || 'collected'; }
      }
      return null;"""
    end, got = time.time() + wait, 0
    while time.time() < end:
        r = d.execute_script(JS)
        if r is not None:
            got += 1
            log(f"bonus collected: {r}")
            snap(d, f"bonus_{int(time.time())}")
            time.sleep(1.5)
        else:
            time.sleep(1)
    return got


def claim_reward(d):
    """دکمه‌ی CLAIM REWARD را می‌زند و نتیجه را چاپ می‌کند."""
    JS_CLICK = """
      for (const b of document.querySelectorAll('button, a, div[role=button]')) {
        if ((b.innerText || '').trim().toUpperCase() === 'CLAIM REWARD') { b.click(); return true; }
      }
      return false;"""
    end = time.time() + 30
    clicked = False
    while time.time() < end:
        if d.execute_script(JS_CLICK):
            clicked = True; break
        time.sleep(1)
    snap(d, "result_before_claim")
    txt = page_text(d)
    score = [ln for ln in txt.split("\n") if "point" in ln.lower() or "score" in ln.lower()][:3]
    log(f"claim clicked={clicked} score_lines={score}")
    if not clicked:
        return False
    end = time.time() + 45
    while time.time() < end:
        t = page_text(d).upper()
        if "POWER WILL REMAIN VALID" in t or "NEW HASHRATE" in t:
            break
        time.sleep(2)
    snap(d, "result_claimed")
    out = [ln for ln in page_text(d).split("\n") if "power" in ln.lower() or "hashrate" in ln.lower()][:4]
    log(f"after claim: {out}")
    collect_bonus(d, 8)
    return True


def time_left():
    return RUN_BUDGET - (time.time() - T0)


def wait_cooldown(name):
    """اگر هنوز زود است، تا فعال شدن دوباره‌ی کارت این بازی صبر می‌کند. False اگر وقت اجرا کافی نیست."""
    wait = cool.get(name, 0) - time.time()
    if wait <= 0:
        return True
    if wait > time_left() - 240:
        log(f"{name}: cooldown {wait:.0f}s is longer than the remaining run budget; skipping")
        return False
    log(f"{name}: cooling down; waiting {wait:.0f}s")
    time.sleep(wait)
    return True


def start_game(d, name, tag):
    """کارت را باز می‌کند و صبر می‌کند تا canvas بازی بیاید. اگر کارت هنوز غیرفعال بود، چند بار تلاش می‌کند."""
    for attempt in range(1, 7):
        if time_left() < 150:
            return False
        if not open_games(d):
            log("games page not available (logged out?)"); snap(d, f"{tag}_nogames"); return False
        collect_bonus(d, 3)
        if click_card(d, name):
            end = time.time() + 30
            while time.time() < end and not d.find_elements(By.CSS_SELECTOR, "canvas"):
                time.sleep(2)
            if d.find_elements(By.CSS_SELECTOR, "canvas"):
                return True
            log(f"{name}: clicked START but the game did not open (attempt {attempt}/6)")
            snap(d, f"{tag}_noopen{attempt}")
        else:
            log(f"{name}: card not available (attempt {attempt}/6); waiting 45s")
            snap(d, f"{tag}_nocard{attempt}")
        time.sleep(45)
    return False


def play_one(d, name, n):
    tag = f"{name.replace(' ', '_')}_{n}"
    if not wait_cooldown(name):
        return False
    if not start_game(d, name, tag):
        log(f"could not start: {name}")
        cool[name] = time.time() + 60
        return False
    time.sleep(4)
    dismiss_burst(d, 3.0)
    snap(d, f"{tag}_menu")
    if name in AUTO_START:
        if not hamsterclimber.auto_start(d, log):
            click_rel(d, *START_POS.get(name, (0.5, 0.42)))
    else:
        click_rel(d, *START_POS.get(name, (0.5, 0.42)))   # دکمه‌ی START داخل خود بازی
    if name in FAST_START:
        dismiss_fast(d)                               # بدون انتظار: ۶ ثانیه تأخیر قبلی باعث باخت در همان ثانیه‌های اول شد
    else:
        dismiss_burst(d, 3.0, 0.6)                    # پنجره‌ی اعلان بعد از START هم ممکن است بیاید
        snap(d, f"{tag}_started")
    finished = BOTS[name](d, 72, log)
    snap(d, f"{tag}_end")
    log(f"{name}: finished={finished}")
    won = claim_reward(d)
    cool[name] = time.time() + (COOLDOWN_WIN if won else COOLDOWN_LOSS)
    return won


def main():
    if not SESSION:
        log("RC_SESSION تنظیم نشده است."); return 1
    if JITTER:
        import random
        delay = random.randint(0, 240)
        log(f"scheduled run: waiting {delay}s before starting")
        time.sleep(delay)
    d = setup_driver()
    try:
        load_session(d, SESSION)
        ok = 0
        if PC_STATUS and open_games(d):
            log_pc_status(d, "start")
        games = []
        for name in GAMES:
            if name in BOTS:
                games.append(name)
            else:
                log(f"برای «{name}» هنوز ربات نوشته نشده؛ رد شد.")
        for n in range(1, ROUNDS + 1):                 # دور به دور؛ هر دور همه‌ی بازی‌ها به ترتیب
            for name in games:
                if time_left() < 240:
                    log(f"run budget almost used up ({(time.time() - T0) / 60:.0f} min); stopping"); break
                log(f"=== round {n}/{ROUNDS}: {name} ===")
                try:
                    ok += 1 if play_one(d, name, n) else 0
                except Exception:
                    logging.exception("game failed"); snap(d, f"fatal_{name.replace(' ', '_')}_{n}")
        if PC_STATUS and open_games(d):
            log_pc_status(d, "end")
        log(f"done: {ok} reward(s) claimed")
        return 0
    finally:
        finish_session(d)
        d.quit()


if __name__ == "__main__":
    sys.exit(main())
