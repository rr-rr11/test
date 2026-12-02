"""
RollerCoin bot - آموزشی.

متغیرهای محیطی:
  RC_SESSION   : توکن‌های ورود (JSON) — برای حساب‌هایی که با گوگل وارد می‌شوند
  GAMES        : اسم بازی‌ها با کاما
  ROUNDS       : تعداد دفعات بازی کردن هر بازی در یک اجرا (پیش‌فرض ۱)
  HEADLESS     : "1" (پیش‌فرض) یا "0"
"""
import logging
import os
import sys
import time
from pathlib import Path

from selenium import webdriver
from selenium.webdriver import ActionChains
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.by import By
from webdriver_manager.chrome import ChromeDriverManager

import coinflip
import coinmatch
import crypto_hamster
import cryptonoid
import game2048
import games_simple
import token_blaster
from session_utils import finish_session, load_session, save_progress

SESSION = os.environ.get("RC_SESSION", "")
GAMES = [
    g.strip()
    for g in os.environ.get(
        "GAMES", "2048 Coins,Coin-Flip,Coin-match,Cryptonoid,Crypto Hamster,Token Blaster"
    ).split(",")
    if g.strip()
]
ROUNDS = int(os.environ.get("ROUNDS", "1") or "1")
HEADLESS = os.environ.get("HEADLESS", "1") == "1"
RUN_BUDGET = int(os.environ.get("RUN_BUDGET_MIN", "50")) * 60
COOLDOWN_WIN = 620
COOLDOWN_LOSS = 310
JITTER = os.environ.get("JITTER", "0") == "1"

DEBUG = Path("debug"); DEBUG.mkdir(exist_ok=True)
T0 = time.time()
cool = {}
START_XP = "//button[contains(translate(normalize-space(.),'start','START'),'START')]"

BOTS = {
    "2048 Coins": game2048.play,
    "Coin-Flip": coinflip.play,
    "Coin-match": coinmatch.play,
    "Cryptonoid": cryptonoid.play,
    "Crypto Hamster": crypto_hamster.play,
    "Token Blaster": token_blaster.play,
    "Coin Fisher": games_simple.make_idle("Coin Fisher"),
    "Hamster Climber": games_simple.make_idle("Hamster Climber"),
    "Flappy Rocket": games_simple.make_idle("Flappy Rocket"),
    "Lambo Rider": games_simple.make_idle("Lambo Rider"),
}

START_POS = {"Coinclick": (0.5, 0.80), "Hamster Climber": (0.5, 0.88)}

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


def dismiss_overlays(d):
    d.execute_script("""
      const want = ['ALLOW SELECTION', "DON'T ALLOW", 'ALLOW ALL', '×', 'CLOSE'];
      document.querySelectorAll('button, a, div[role=button]').forEach(b => {
        const t = (b.innerText || '').trim().toUpperCase();
        if (want.includes(t)) { try { b.click(); } catch (e) {} }
      });
    """)
    time.sleep(1.5)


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
    lines = [x.strip() for x in text.splitlines() if x.strip()]
    return next((x for x in lines if x.upper() not in ("NEW", "HOT", "COMMUNITY")), "")


def click_card(d, name):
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
    try:
        keys = ("pc ", "power holding", "level reset", "next pc level")
        lines = [ln.strip() for ln in page_text(d).splitlines() if any(k in ln.lower() for k in keys)]
        log(f"[pc:{tag}] " + " | ".join(lines[:5]))
    except Exception as e:
        log(f"[pc:{tag}] unavailable: {e}")


def collect_bonus(d, wait=8):
    JS = """
      const body = document.body.innerText || '';
      if (!body.toUpperCase().includes('CONGRATULATIONS')) return null;
      const lines = body.split(/\r?\n/);
      let txt = '';
      for (const ln of lines) {
        if (ln.toLowerCase().includes('free power')) { txt = ln.trim(); break; }
      }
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
    JS_HAS_CLAIM = """
      for (const b of document.querySelectorAll('button, a, div[role=button]')) {
        const t = (b.innerText || '').trim().toUpperCase();
        if (t === 'CLAIM REWARD') return true;
      }
      return false;"""
    JS_CLICK_CLAIM = """
      for (const b of document.querySelectorAll('button, a, div[role=button]')) {
        const t = (b.innerText || '').trim().toUpperCase();
        if (t === 'CLAIM REWARD') { b.click(); return 'CLAIM'; }
      }
      return null;"""
    JS_CLICK_MODAL_TO_GAMES = """
      const body = (document.body.innerText || '').toUpperCase();
      const inGameOver = body.includes('GAME OVER') || body.includes('0 POINTS') || body.includes('SCORE:');
      if (!inGameOver) return null;
      for (const b of document.querySelectorAll('button, a, div[role=button]')) {
        const t = (b.innerText || '').trim().toUpperCase();
        if (t === 'TO GAMES' || t === 'CHOOSE GAME') { b.click(); return 'TO_GAMES'; }
      }
      return null;"""

    wait_end = time.time() + 12
    while time.time() < wait_end:
        if d.execute_script(JS_HAS_CLAIM):
            break
        if d.execute_script(JS_CLICK_MODAL_TO_GAMES) == 'TO_GAMES':
            snap(d, "result_before_claim")
            txt = page_text(d)
            score = [ln for ln in txt.splitlines() if "point" in ln.lower() or "score" in ln.lower()][:3]
            log(f"claim clicked=False (game over -> to_games clicked) score_lines={score}")
            return False
        time.sleep(0.6)

    end = time.time() + 8
    clicked = False
    while time.time() < end:
        if d.execute_script(JS_CLICK_CLAIM) == 'CLAIM':
            clicked = True
            break
        time.sleep(0.5)

    snap(d, "result_before_claim")
    txt = page_text(d)
    score = [ln for ln in txt.splitlines() if "point" in ln.lower() or "score" in ln.lower()][:3]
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
    out = [ln for ln in page_text(d).splitlines() if "power" in ln.lower() or "hashrate" in ln.lower()][:4]
    log(f"after claim: {out}")
    collect_bonus(d, 8)
    save_progress(d, "after_claim")
    return True


def time_left():
    return RUN_BUDGET - (time.time() - T0)


def wait_cooldown(name):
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
    time.sleep(6)
    dismiss_overlays(d)
    snap(d, f"{tag}_menu")
    click_rel(d, *START_POS.get(name, (0.5, 0.42)))
    time.sleep(3)
    snap(d, f"{tag}_started")
    duration = 95 if name == "Cryptonoid" else 72
    finished = BOTS[name](d, duration, log)
    snap(d, f"{tag}_end")
    log(f"{name}: finished={finished}")
    won = claim_reward(d)
    save_progress(d, f"after_{tag}")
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
        if open_games(d):
            log_pc_status(d, "start")
        games = []
        for name in GAMES:
            if name in BOTS:
                games.append(name)
            else:
                log(f"برای «{name}» هنوز ربات نوشته نشده؛ رد شد.")
        for n in range(1, ROUNDS + 1):
            for name in games:
                if time_left() < 240:
                    log(f"run budget almost used up ({(time.time() - T0) / 60:.0f} min); stopping"); break
                log(f"=== round {n}/{ROUNDS}: {name} ===")
                try:
                    ok += 1 if play_one(d, name, n) else 0
                except Exception:
                    logging.exception("game failed"); snap(d, f"fatal_{name.replace(' ', '_')}_{n}")
        if open_games(d):
            log_pc_status(d, "end")
        log(f"done: {ok} reward(s) claimed")
        return 0
    finally:
        finish_session(d)
        d.quit()


if __name__ == "__main__":
    sys.exit(main())
