"""ذخیره و بازیابی نشست لاگین (کوکی + localStorage) برای حساب‌های ورود با گوگل."""
import base64, hashlib, json, os, time
from pathlib import Path

STATE_FILE = Path('session_state/state.json')
_SECRET_FP = ''

BASE_URL = "https://rollercoin.com"


def export_session(driver) -> str:
    data = {
        "cookies": driver.get_cookies(),
        "local": driver.execute_script(
            "var o={};for(var i=0;i<localStorage.length;i++){var k=localStorage.key(i);o[k]=localStorage.getItem(k)}return o;"
        ),
    }
    return base64.b64encode(json.dumps(data).encode()).decode()


def _jwt_exp(tok):
    try:
        p = tok.split(".")[1]
        p += "=" * (-len(p) % 4)
        return json.loads(base64.urlsafe_b64decode(p)).get("exp")
    except Exception:
        return None


def describe_tokens(driver, tag: str) -> None:
    """اثر انگشت کوتاه و زمان انقضای توکن‌ها را چاپ می‌کند (خود توکن هرگز چاپ نمی‌شود)."""
    t, r = driver.execute_script(
        "return [localStorage.getItem('token'), localStorage.getItem('refreshToken')]")
    now = time.time()

    def d(tok):
        if not tok:
            return "missing"
        exp = _jwt_exp(tok)
        fp = hashlib.sha256(tok.encode()).hexdigest()[:6]
        return f"fp={fp} " + (f"expires_in={int(exp - now)}s" if exp else "exp=n/a")

    print(f"[tokens:{tag}] token: {d(t)} | refresh: {d(r)}")


def _wait_for_refresh(driver, old_t: str | None, max_wait: float = 15.0) -> bool:
    """منتظر می‌ماند تا اپلیکیشن توکن جدیدی در localStorage قرار دهد یا به صفحه لاگین منتقل شود."""
    deadline = time.time() + max_wait
    while time.time() < deadline:
        url = driver.current_url or ""
        if "sign-in" in url:
            return False
        cur_t = driver.execute_script("return localStorage.getItem('token')")
        if cur_t and cur_t != old_t:
            return True
        time.sleep(0.5)
    return bool(driver.execute_script("return localStorage.getItem('token')"))


def _force_refresh_if_needed(driver, min_ttl: float = 180.0) -> None:
    """اگر توکن منقضی شده یا TTL آن کمتر از min_ttl است، تلاش می‌کند آن را رفرش کند."""
    t, r = driver.execute_script(
        "return [localStorage.getItem('token'), localStorage.getItem('refreshToken')]")
    now = time.time()
    exp = _jwt_exp(t or "")
    needs_refresh = (not t) or (exp is not None and (exp - now) < min_ttl)
    if not needs_refresh:
        return
    if not r:
        print("[session] refreshToken missing; cannot proactively refresh")
        return
    print(f"[session] token TTL low/expired (ttl={int(exp - now) if exp else 'n/a'}s); refreshing...")
    driver.execute_script("localStorage.removeItem('token');")
    driver.refresh()
    ok = _wait_for_refresh(driver, t, max_wait=15.0)
    print(f"[session] proactive refresh result={ok}, url={driver.current_url}")
    describe_tokens(driver, "proactive_refresh")


def save_progress(driver, tag: str = "sync") -> None:
    """توکن‌های تازه را فوراً در STATE_FILE ذخیره می‌کند تا در صورت قطع یا طولانی شدن اجرا از دست نروند."""
    try:
        t, r = driver.execute_script(
            "return [localStorage.getItem('token'), localStorage.getItem('refreshToken')]")
        if t and r and "sign-in" not in driver.current_url:
            STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
            STATE_FILE.write_text(json.dumps(
                {"secret_fp": _SECRET_FP, "local": {"token": t, "refreshToken": r}}))
            describe_tokens(driver, tag)
            print(f"[session] state saved ({tag})")
    except Exception as e:
        print(f"[session] save_progress ({tag}) failed:", e)


def finish_session(driver) -> None:
    """آخر هر اجرا: توکن‌های تازه را برای اجرای بعدی ذخیره می‌کند (با actions/cache)."""
    try:
        _force_refresh_if_needed(driver, min_ttl=120.0)
        describe_tokens(driver, "end")
        t, r = driver.execute_script(
            "return [localStorage.getItem('token'), localStorage.getItem('refreshToken')]")
        if t and r and "sign-in" not in driver.current_url:
            STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
            STATE_FILE.write_text(json.dumps(
                {"secret_fp": _SECRET_FP, "local": {"token": t, "refreshToken": r}}))
            print("[session] state saved for next run")
        else:
            print("[session] not logged in at end; state not saved")
    except Exception as e:
        print("[session] finish failed:", e)


def _parse(blob: str) -> dict:
    """هم base64 (خروجی save_session.py) و هم JSON خام کوکی (خروجی Cookie-Editor) را می‌پذیرد."""
    blob = blob.strip()
    if blob[:1] in "[{":
        raw = json.loads(blob)
        if isinstance(raw, list):
            raw = {"cookies": raw, "local": {}}
        elif "cookies" not in raw and "local" not in raw:
            raw = {"cookies": [], "local": raw}
    else:
        raw = json.loads(base64.b64decode(blob).decode())
    for c in raw.get("cookies", []):
        if "expirationDate" in c and "expiry" not in c:
            c["expiry"] = c["expirationDate"]
    return raw


def load_session(driver, blob: str) -> None:
    global _SECRET_FP
    _SECRET_FP = hashlib.sha256(blob.encode()).hexdigest()[:12]
    data = _parse(blob)
    if STATE_FILE.exists():
        try:
            st = json.loads(STATE_FILE.read_text())
            if st.get("secret_fp") == _SECRET_FP:
                data["local"] = st["local"]
                print("[session] using state saved by previous run")
            else:
                print("[session] RC_SESSION changed; ignoring old state")
        except Exception as e:
            print("[session] bad state file:", e)
    extra = os.environ.get("RC_LOCAL", "").strip()
    if extra:
        data.setdefault("local", {}).update(json.loads(extra))

    loc = data.get("local", {})
    raw_token = loc.get("token")
    exp = _jwt_exp(raw_token or "")
    dropped_token = False
    if loc.get("refreshToken") and exp is not None and (exp - time.time()) < 240:
        loc.pop("token", None)
        dropped_token = True
        print("[session] token near expiry -> dropped so the app refreshes it")

    driver.get(BASE_URL)
    time.sleep(3)
    added, failed = [], []
    for c in data.get("cookies", []):
        c = {k: v for k, v in c.items() if k in
             ("name", "value", "domain", "path", "secure", "httpOnly", "expiry")}
        if "expiry" in c:
            c["expiry"] = int(c["expiry"])
        try:
            driver.add_cookie(c)
            added.append(c["name"])
        except Exception:
            c.pop("domain", None)
            try:
                driver.add_cookie(c)
                added.append(c["name"])
            except Exception as e:
                failed.append(c.get("name"))
    for k, v in loc.items():
        if v is None:
            continue
        driver.execute_script("localStorage.setItem(arguments[0], arguments[1]);", k, str(v))

    print(f"[session] cookies added={len(added)} failed={len(failed)} {failed}")
    print(f"[session] cookie names: {added}")
    print(f"[session] localStorage keys: {list(loc.keys())}")
    describe_tokens(driver, "loaded")
    driver.refresh()
    if dropped_token:
        _wait_for_refresh(driver, None, max_wait=15.0)
    else:
        time.sleep(5)
    print(f"[session] url after refresh: {driver.current_url}")
    describe_tokens(driver, "after_refresh")
    save_progress(driver, "loaded_refreshed")
