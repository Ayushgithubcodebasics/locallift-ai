"""Scripted automation bridges: Google Sheet ledger + Email (Apps Script), Apify, Telegram."""
import threading

import requests

from .. import config
from ..db import fmt
from ..team import BY_KEY


# ---------------- Google Sheet + Gmail via Apps Script ----------------
def _apps_script(payload: dict, timeout=30) -> dict:
    if not config.APPS_SCRIPT_URL:
        raise RuntimeError("APPS_SCRIPT_URL not configured")
    payload = {"secret": config.APPS_SCRIPT_SECRET, **payload}
    r = requests.post(config.APPS_SCRIPT_URL, json=payload, timeout=timeout, allow_redirects=True)
    try:
        data = r.json()
    except Exception:
        raise RuntimeError(f"Apps Script returned non-JSON (HTTP {r.status_code}): {r.text[:150]}")
    if not data.get("ok"):
        raise RuntimeError(f"Apps Script error: {data.get('error')}")
    return data


def task_row(t) -> dict:
    out = t.output_link or (t.output or "")[:300]
    if t.status == "Blocked" and t.blocked_reason:
        out = "BLOCKED: " + t.blocked_reason[:280]
    return {
        "task_id": t.code,
        "timestamp": fmt(t.created_at),
        "assigned_by": t.assigned_by,
        "agent": BY_KEY[t.agent]["name"] + " - " + BY_KEY[t.agent]["title"] if t.agent in BY_KEY else t.agent,
        "description": t.title + (f" — {t.description[:200]}" if t.description else ""),
        "priority": t.priority,
        "status": t.status,
        "output": out,
        "completion_time": fmt(t.completed_at),
    }


def sheet_upsert(task) -> bool:
    if not config.APPS_SCRIPT_URL:
        return False
    try:
        _apps_script({"action": "upsert", "row": task_row(task)})
        return True
    except Exception:
        return False


def sheet_upsert_async(task_id: int):
    """Sync one task row in the background and mark it synced."""
    def run():
        from ..db import SessionLocal, Task
        db = SessionLocal()
        try:
            t = db.get(Task, task_id)
            if t:
                t.sheet_synced = sheet_upsert(t)
                db.commit()
        finally:
            db.close()
    threading.Thread(target=run, daemon=True).start()


def send_email(to: str, subject: str, html: str) -> None:
    _apps_script({"action": "email", "to": to, "subject": subject, "html": html, "name": config.AGENCY_NAME},
                 timeout=45)


# ---------------- Apify: Google Maps scraper ----------------
def apify_google_maps(query: str, max_places: int = None) -> list:
    return _apify_run(config.APIFY_ACTOR, {
        "searchStringsArray": [query], "maxCrawledPlacesPerSearch": max_places or config.APIFY_MAX_PLACES,
        "language": "en", "skipClosedPlaces": True, "scrapePlaceDetailPage": False})


# ---------------- Apify: Instagram search (social-media leads + hashtags) ----------------
def _req(method, url, tries=4, **kw):
    """HTTP call that retries on network errors / timeouts / 5xx (Apify sometimes answers slowly)."""
    import time
    last = None
    for i in range(tries):
        try:
            r = requests.request(method, url, timeout=kw.pop("timeout", 90), **kw)
            if r.status_code < 500:
                return r
            last = RuntimeError(f"HTTP {r.status_code}: {r.text[:150]}")
        except requests.RequestException as e:
            last = e
        time.sleep(5 * (i + 1))
    raise RuntimeError(f"Apify not reachable after {tries} tries: {last}")


def _apify_run(actor: str, body: dict, max_wait=600) -> list:
    """Start an Apify actor run, poll until it finishes (or times out) and return the dataset items.
    Partial results from a timed-out run are still returned. Network hiccups are retried."""
    import time
    if not config.APIFY_TOKEN:
        raise RuntimeError("APIFY_TOKEN not configured")
    base = "https://api.apify.com/v2"
    r = _req("POST", f"{base}/acts/{actor}/runs?token={config.APIFY_TOKEN}&timeout={max_wait}", json=body)
    if r.status_code >= 400:
        raise RuntimeError(f"Apify start HTTP {r.status_code}: {r.text[:200]}")
    run = r.json()["data"]
    run_id, dataset = run["id"], run["defaultDatasetId"]
    status = run.get("status")
    deadline = time.time() + max_wait + 60
    while status in ("READY", "RUNNING") and time.time() < deadline:
        time.sleep(10)
        try:
            status = _req("GET", f"{base}/actor-runs/{run_id}?token={config.APIFY_TOKEN}").json()["data"]["status"]
        except Exception:
            continue  # keep polling; a slow status reply must not fail the whole search
    items = _req("GET", f"{base}/datasets/{dataset}/items?token={config.APIFY_TOKEN}&clean=true").json()
    items = [i for i in items if isinstance(i, dict) and not i.get("error")] if isinstance(items, list) else []
    if not items and status not in ("SUCCEEDED",):
        raise RuntimeError(f"Apify run {run_id} ended with status {status} and no results")
    return items


def apify_google_maps(query: str, max_places: int = None) -> list:
    return _apify_run(config.APIFY_ACTOR, {
        "searchStringsArray": [query], "maxCrawledPlacesPerSearch": max_places or config.APIFY_MAX_PLACES,
        "language": "en", "skipClosedPlaces": True, "scrapePlaceDetailPage": False})


# ---------------- Apify: Instagram search (social-media leads + hashtags) ----------------
def _apify_run(actor: str, body: dict, max_wait=600) -> list:
    """Start an Apify actor run, poll until it finishes (or times out) and return the dataset items.
    Partial results from a timed-out run are still returned."""
    import time
    if not config.APIFY_TOKEN:
        raise RuntimeError("APIFY_TOKEN not configured")
    base = "https://api.apify.com/v2"
    r = requests.post(f"{base}/acts/{actor}/runs?token={config.APIFY_TOKEN}&timeout={max_wait}", json=body, timeout=60)
    if r.status_code >= 400:
        raise RuntimeError(f"Apify start HTTP {r.status_code}: {r.text[:200]}")
    run = r.json()["data"]
    run_id, dataset = run["id"], run["defaultDatasetId"]
    status = run.get("status")
    deadline = time.time() + max_wait + 60
    while status in ("READY", "RUNNING") and time.time() < deadline:
        time.sleep(10)
        status = requests.get(f"{base}/actor-runs/{run_id}?token={config.APIFY_TOKEN}", timeout=30).json()["data"]["status"]
    items = requests.get(f"{base}/datasets/{dataset}/items?token={config.APIFY_TOKEN}&clean=true", timeout=60).json()
    items = [i for i in items if isinstance(i, dict) and not i.get("error")] if isinstance(items, list) else []
    if not items and status not in ("SUCCEEDED",):
        raise RuntimeError(f"Apify run {run_id} ended with status {status} and no results")
    return items


def apify_instagram_users(keyword: str, limit: int = None) -> list:
    return _apify_run(config.APIFY_IG_ACTOR, {"search": keyword, "searchType": "user",
                                              "searchLimit": limit or config.IG_SEARCH_LIMIT})


def apify_instagram_hashtags(keyword: str, limit: int = 10) -> list:
    return _apify_run(config.APIFY_IG_ACTOR, {"search": keyword, "searchType": "hashtag", "searchLimit": limit})


LEAD_HEADERS = ["Lead ID", "Found", "Platform", "Handle", "Name / Company", "Account Type", "Industry", "Followers",
                "Posts", "Engagement %", "Region", "Location", "Website", "Email", "Stage", "Score", "Proposal",
                "Client Response", "Profile URL"]


def lead_row(l, proposal=None) -> dict:
    resp = ""
    if proposal is not None:
        resp = {"Accepted": "YES", "Declined": "NO","Responded":"Responded"}.get(proposal.status, "Waiting" if proposal.status == "Sent" else "")
    return {"values": [f"L-{l.id:04d}", fmt(l.created_at), l.platform, ("@" if l.platform=="Instagram" else "") + (l.handle or ""), l.company or l.name,
                       l.account_type, l.industry, l.followers, l.posts_count,
                       round(l.engagement_rate, 2) if l.engagement_rate is not None else "", l.region, l.location,
                       l.website, l.email, l.stage, l.score, proposal.status if proposal is not None else "", resp,
                       l.profile_url]}


def sheet_lead_upsert(lead, proposal=None) -> bool:
    if not config.APPS_SCRIPT_URL:
        return False
    try:
        _apps_script({"action": "lead_upsert", "headers": LEAD_HEADERS, **lead_row(lead, proposal)})
        return True
    except Exception:
        return False


def sheet_lead_upsert_async(lead_id: int):
    def run():
        from ..db import SessionLocal, SalesLead, Proposal
        db = SessionLocal()
        try:
            l = db.get(SalesLead, lead_id)
            if l:
                p = db.query(Proposal).filter(Proposal.lead_id == l.id).order_by(Proposal.id.desc()).first()
                sheet_lead_upsert(l, p)
        finally:
            db.close()
    threading.Thread(target=run, daemon=True).start()


# ---------------- Telegram ----------------
def telegram_publish(text: str) -> str:
    if not config.TELEGRAM_BOT_TOKEN:
        raise RuntimeError("TELEGRAM_BOT_TOKEN not configured")
    r = requests.post(f"https://api.telegram.org/bot{config.TELEGRAM_BOT_TOKEN}/sendMessage", timeout=30, json={
        "chat_id": config.TELEGRAM_CHANNEL, "text": text[:4000], "disable_web_page_preview": True})
    data = r.json()
    if not data.get("ok"):
        raise RuntimeError(f"Telegram error: {data.get('description')}")
    msg_id = data["result"]["message_id"]
    chat = data["result"]["chat"]
    username = chat.get("username") or config.TELEGRAM_CHANNEL.lstrip("@")
    return f"https://t.me/{username}/{msg_id}"
