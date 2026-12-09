"""What each employee actually does when it picks up a task.

Pipeline: Scout finds Instagram business accounts -> Closer researches each account + Pixel makes an on-trend
sample graphic -> Closer writes the proposal -> Atlas (PM) sends it -> client clicks YES / NO on the proposal page ->
YES: Haven onboards the client (portal login) -> Atlas kicks off production -> Nova (trends), Quill (posts),
Pixel (graphics), Reel (videos) create content -> Haven delivers it to the client portal + email.
"""
import hashlib
import json
import re
import secrets
import statistics
from datetime import datetime, timedelta

from . import config, llm
from .bridges import integrations as ix
from .db import (Task, SalesLead, Proposal, Client, Deliverable, TrendReport, ClientMessage, utcnow, fmt,
                 local_today, log)
from .team import BY_KEY, KEYS, system_prompt, resolve_agent


class Blocked(Exception):
    """Raise to mark a task Blocked with a human-readable reason."""


def _routine(task):
    """'2026-12-02:scout:leads' -> 'leads'; non-routine -> ''."""
    return task.routine_key.split(":")[2] if task.routine_key and task.routine_key.count(":") >= 2 else ""


def today_niche():
    return config.LEAD_NICHES[local_today().toordinal() % len(config.LEAD_NICHES)]


def today_intl_city():
    return config.INTERNATIONAL_CITIES[local_today().toordinal() % len(config.INTERNATIONAL_CITIES)]


def new_task(db, agent, title, description="", priority="Medium", by="Atlas (PM)", client_id=None, lead_id=None,
             parent_id=None, routine_key=None, run_after=None):
    t = Task(assigned_by=by, agent=agent, title=title[:290], description=description[:4000], priority=priority,
             client_id=client_id, lead_id=lead_id, parent_id=parent_id, routine_key=routine_key)
    db.add(t)
    db.commit()
    ix.sheet_upsert_async(t.id)
    if run_after is not None:
        from .engine import process_task_later
        process_task_later(t.id, run_after)
    return t


# ============================ helpers ============================
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
HEX_RE = re.compile(r"^#[0-9a-fA-F]{6}$")


def _hex(v, default):
    return v if isinstance(v, str) and HEX_RE.match(v.strip()) else default


def _parse_dt(v):
    if not v:
        return None
    try:
        return datetime.fromisoformat(str(v).replace("Z", "+00:00")).replace(tzinfo=None)
    except Exception:
        return None


def latest_trend(db, industry):
    if not industry:
        return None
    return db.query(TrendReport).filter(TrendReport.industry.ilike(industry),
                                        TrendReport.created_at >= utcnow() - timedelta(days=7)) \
        .order_by(TrendReport.id.desc()).first()


def trend_text(tr):
    if not tr:
        return "No trend report available yet."
    try:
        trends = json.loads(tr.trends_json or "[]")
        tags = json.loads(tr.hashtags_json or "[]")
    except Exception:
        trends, tags = [], []
    lines = [f"Trend report for {tr.industry} ({fmt(tr.created_at, False)}): {tr.summary}"]
    for t in trends[:6]:
        if isinstance(t, dict):
            lines.append(f"- {t.get('name', '')}: {t.get('why', '')} Idea: {t.get('idea', '')}")
    if tags:
        lines.append("Hashtags: " + " ".join("#" + str(h.get('name', h) if isinstance(h, dict) else h).lstrip("#")
                                             for h in tags[:12]))
    return "\n".join(lines)


def hash_password(pw: str) -> str:
    salt = secrets.token_hex(8)
    h = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt.encode(), 120_000).hex()
    return f"{salt}${h}"


def check_password(pw: str, stored: str) -> bool:
    try:
        salt, h = stored.split("$", 1)
    except ValueError:
        return False
    return secrets.compare_digest(hashlib.pbkdf2_hmac("sha256", pw.encode(), salt.encode(), 120_000).hex(), h)


# ============================ SCOUT — Lead Generator ============================
def _save_ig_lead(db, it, keyword, location, region, task):
    handle = (it.get("username") or "").strip().lstrip("@")
    if not handle or it.get("private"):
        return None
    if db.query(SalesLead).filter(SalesLead.handle == handle).first():
        return None
    bio = it.get("biography") or ""
    m = EMAIL_RE.search(bio)
    posts = it.get("latestPosts") or []
    likes = [p.get("likesCount") for p in posts if isinstance(p, dict) and isinstance(p.get("likesCount"), (int, float))
             and p.get("likesCount") >= 0]
    comments = [p.get("commentsCount") or 0 for p in posts if isinstance(p, dict)]
    followers = it.get("followersCount")
    avg_likes = statistics.mean(likes) if likes else None
    er = None
    if followers and likes:
        er = (statistics.mean(likes) + (statistics.mean(comments) if comments else 0)) / followers * 100
    dates = sorted([d for d in (_parse_dt(p.get("timestamp")) for p in posts if isinstance(p, dict)) if d], reverse=True)
    acct = "Business" if it.get("isBusinessAccount") else ("Creator" if it.get("businessCategoryName") else "Personal")
    lead = SalesLead(
        platform="Instagram", handle=handle[:110], profile_url=it.get("url") or f"https://www.instagram.com/{handle}/",
        name=(it.get("fullName") or handle)[:290], company=(it.get("fullName") or handle)[:290], account_type=acct,
        industry=(it.get("businessCategoryName") or keyword.rsplit(" ", 1)[0]).title()[:110],
        followers=followers, following=it.get("followsCount"), posts_count=it.get("postsCount"),
        verified=bool(it.get("verified")), bio=bio[:2000], website=(it.get("externalUrl") or "")[:390],
        email=(m.group(0) if m else "")[:190], location=location, region=region,
        source=f"Instagram search via Apify: '{keyword}'", engagement_rate=er, avg_likes=avg_likes,
        last_post_at=dates[0] if dates else None, task_id=task.id,
        raw_json=json.dumps({"latestPosts": [{"caption": (p.get("caption") or "")[:300], "likes": p.get("likesCount"),
                                               "comments": p.get("commentsCount"), "type": p.get("type"),
                                               "timestamp": p.get("timestamp")} for p in posts[:8] if isinstance(p, dict)],
                             "facebookPage": it.get("facebookPage"), "posting_dates": [d.isoformat() for d in dates[:8]]})[:20000])
    db.add(lead)
    db.commit()
    ix.sheet_lead_upsert_async(lead.id)
    return lead


def _save_maps_lead(db, it, keyword, location, region, task):
    name = (it.get("title") or "").strip()
    if not name:
        return None
    socials = " ".join(str(v) for k, v in it.items() if isinstance(v, (str, list)) and "instagram" in str(v).lower())
    m = re.search(r"instagram\.com/([\w.]+)", socials)
    handle = m.group(1) if m else re.sub(r"[^a-z0-9]", "", name.lower())[:30]
    if db.query(SalesLead).filter(SalesLead.handle == handle).first():
        return None
    lead = SalesLead(platform="Instagram" if m else "Google Maps", handle=handle,
                     profile_url=f"https://www.instagram.com/{handle}/" if m else (it.get("url") or ""),
                     name=name[:290], company=name[:290], account_type="Business",
                     industry=(it.get("categoryName") or keyword.rsplit(" ", 1)[0]).title()[:110],
                     followers=None, posts_count=None, bio=(it.get("address") or "")[:500],
                     website=(it.get("website") or "")[:390], phone=(it.get("phone") or "")[:70], location=location,
                     region=region, source=f"Google Maps via Apify: '{keyword}' (rating {it.get('totalScore')}, "
                                           f"{it.get('reviewsCount')} reviews)", task_id=task.id,
                     raw_json=json.dumps({"google_rating": it.get("totalScore"), "google_reviews": it.get("reviewsCount"),
                                          "address": it.get("address"), "maps_url": it.get("url"),
                                          "latestPosts": [], "posting_dates": []}))
    db.add(lead)
    db.commit()
    ix.sheet_lead_upsert_async(lead.id)
    return lead


def scout(db, task):
    searches = []
    m = re.search(r"query\s*:\s*(.+)", task.description or "", re.I)
    if m:
        q = m.group(1).strip().splitlines()[0]
        region = "Local" if config.LOCAL_CITY.lower() in q.lower() else "International"
        searches.append((q, q, region))
    elif _routine(task):
        niche = today_niche()
        searches = [(f"{niche} {config.LOCAL_CITY}", config.LOCAL_CITY, "Local"),
                    (f"{niche} {today_intl_city()}", today_intl_city(), "International")]
    else:
        q = re.sub(r"(?i)\b(find|get|search|leads?|for|accounts?|instagram|on|new|some|in|the|\d+)\b", " ", task.title).strip()
        q = re.sub(r"\s+", " ", q) or today_niche() + " " + config.LOCAL_CITY
        region = "Local" if config.LOCAL_CITY.lower() in q.lower() else "International"
        searches.append((q, q, region))
    out, total_found, errors = [], 0, []

    def from_maps(keyword, location, region):
        nonlocal total_found
        items = ix.apify_google_maps(keyword)
        total_found += len(items)
        for it in items:
            lead = _save_maps_lead(db, it, keyword, location, region, task)
            if lead:
                out.append(f"{lead.company} ({lead.industry}, {lead.phone or 'no phone'}, "
                           f"{lead.website or 'no website'}, {region})")
        return items

    def from_instagram(keyword, location, region):
        nonlocal total_found
        items = ix.apify_instagram_users(keyword)
        total_found += len(items)
        for it in items:
            lead = _save_ig_lead(db, it, keyword, location, region, task)
            if lead:
                out.append(f"@{lead.handle} ({lead.company}, {lead.followers or '?'} followers, {region})")
        return items

    order = [from_maps, from_instagram] if config.LEAD_SOURCE == "maps" else [from_instagram, from_maps]
    for keyword, location, region in searches:
        for i, source in enumerate(order):
            try:
                if source(keyword, location, region):
                    break  # got results from the primary source
            except Exception as e:
                errors.append(f"{'Google Maps' if source is from_maps else 'Instagram'} '{keyword}': {str(e)[:150]}")
            if i == 0 and config.LEAD_SOURCE == "maps":
                break  # Maps primary: don't spend Apify credit on the slow Instagram fallback
    if not out and errors and total_found == 0:
        raise Blocked("Lead search failed: " + "; ".join(errors))
    src = "Google Maps" if config.LEAD_SOURCE == "maps" else "Instagram"
    return (f"Searched {src} for {', '.join(repr(s[0]) for s in searches)}: {total_found} businesses scanned, "
            f"{len(out)} new leads logged.\n" + "\n".join(out[:20])
            + (("\nWarnings: " + "; ".join(errors)) if errors else "")), f"{config.PUBLIC_BASE_URL}/boss/pipeline"


# ============================ NOVA — Research Analyst ============================
def make_trend_report(db, industry, task):
    hashtags, source = [], "LLM industry knowledge"
    try:
        items = ix.apify_instagram_hashtags(industry, 10)
        for it in items:
            name = it.get("name") or it.get("hashtag") or it.get("id")
            cnt = it.get("postsCount") or it.get("mediaCount") or it.get("posts")
            if name:
                hashtags.append({"name": str(name).lstrip("#"), "posts": cnt})
        if hashtags:
            source = "Instagram hashtag data (Apify) + LLM analysis"
    except Exception:
        pass
    tag_txt = ", ".join(f"#{h['name']} ({h['posts'] or '?'} posts)" for h in hashtags) or "none fetched"
    try:
        data = llm.ask_json(system_prompt("nova"),
                            f"Industry: {industry}\nLive Instagram hashtag data: {tag_txt}\nDate: {local_today().isoformat()}\n\n"
                            "Write a current social-media trend report for small businesses in this industry. "
                            'JSON: {"title":"...","summary":"2-3 sentences","trends":[{"name":"...","why":"...",'
                            '"idea":"concrete post/reel idea"}] (5 trends),"colors":["#hex","#hex","#hex"],'
                            '"hooks":["short hook lines"],"best_formats":["..."]}', max_tokens=1500)
    except Exception as e:
        raise Blocked(f"LLM unavailable for trend research: {e}")
    if not isinstance(data, dict):
        raise Blocked("Trend report came back in the wrong format.")
    trends = data.get("trends") or []
    trends.append({"name": "_meta", "colors": data.get("colors"), "hooks": data.get("hooks"),
                   "best_formats": data.get("best_formats")})
    tr = TrendReport(industry=industry.title()[:110], title=str(data.get("title") or f"{industry} trends")[:290],
                     summary=str(data.get("summary", ""))[:3000], trends_json=json.dumps(trends)[:20000],
                     hashtags_json=json.dumps(hashtags), source=source, task_id=task.id)
    db.add(tr)
    db.commit()
    return tr


def nova(db, task):
    industries = []
    if _routine(task):
        industries.append(today_niche())
        for c in db.query(Client).filter(Client.status == "Active").all():
            if c.industry and c.industry.lower() not in [i.lower() for i in industries]:
                industries.append(c.industry)
    else:
        txt = (task.title + " " + (task.description or "")).lower()
        found = [n for n in config.LEAD_NICHES if n in txt]
        if task.client_id:
            c = db.get(Client, task.client_id)
            if c and c.industry:
                found.append(c.industry)
        industries = found or [re.sub(r"(?i)\b(trends?|report|research|for|the|industry|current|latest)\b", " ",
                                      task.title).strip() or today_niche()]
    made = []
    for ind in industries[:3]:
        if _routine(task) and latest_trend(db, ind) and latest_trend(db, ind).created_at >= utcnow() - timedelta(days=3):
            made.append(f"{ind}: recent report already exists (#{latest_trend(db, ind).id})")
            continue
        tr = make_trend_report(db, ind, task)
        made.append(f"#{tr.id} {tr.title} [{tr.source}]")
    return "Trend reports:\n" + "\n".join(made), f"{config.PUBLIC_BASE_URL}/boss/trends"


# ============================ Content team: Quill / Pixel / Reel ============================
def _brand_for(db, client_id=None, lead_id=None):
    if client_id:
        c = db.get(Client, client_id)
        if c:
            return {"brand": c.company or c.name, "industry": c.industry or "local business", "handle": c.handle,
                    "about": ""}
    if lead_id:
        l = db.get(SalesLead, lead_id)
        if l:
            return {"brand": l.company or l.handle, "industry": l.industry or "local business", "handle": l.handle,
                    "about": l.bio[:400]}
    return {"brand": config.AGENCY_NAME, "industry": "local businesses", "handle": "", "about": ""}


def make_deliverable(db, kind, task, brief="", client_id=None, lead_id=None, proposal_id=None, status=None,
                     use_council=True):
    b = _brand_for(db, client_id, lead_id)
    tr = latest_trend(db, b["industry"])
    ctx = (f"Brand: {b['brand']} (@{b['handle']})\nIndustry: {b['industry']}\nAbout: {b['about']}\n"
           f"Brief: {brief or 'On-trend content for this week'}\n{trend_text(tr)}")
    if kind == "graphic":
        prompt = (ctx + "\n\nDesign ONE 1080x1080 Instagram graphic following the current trend. "
                  'JSON: {"title":"short internal title","headline":"max 7 words","subline":"max 14 words",'
                  '"cta":"max 4 words","emoji":"one emoji","layout":"center|split|badge","bg_from":"#hex","bg_to":"#hex",'
                  '"accent":"#hex","text_color":"#hex","caption":"post caption with 3-5 hashtags",'
                  '"trend_used":"which trend this follows"}')
        agent = "pixel"
    elif kind == "video":
        prompt = (ctx + "\n\nCreate ONE vertical 15-25 second Reel following the current trend. "
                  'JSON: {"title":"...","hook":"first 2 seconds text","scenes":[{"text":"on-screen text max 8 words",'
                  '"sub":"small text","emoji":"one emoji","seconds":3,"shot":"what to film","bg_from":"#hex","bg_to":"#hex"}] '
                  '(4-6 scenes),"voiceover":"full voice-over script","caption":"caption with hashtags",'
                  '"music_mood":"...","trend_used":"..."}')
        agent = "reel"
    else:
        prompt = (ctx + "\n\nWrite ONE ready-to-post Instagram post. "
                  'JSON: {"title":"short internal title","format":"single image|carousel|reel cover",'
                  '"caption":"full caption 60-150 words with line breaks","hashtags":["8 hashtags"],'
                  '"best_time":"best day/time to post","image_idea":"what the photo should show","trend_used":"..."}')
        agent = "quill"
    try:
        if kind == "post" and use_council:
            res = llm.council(prompt, system_prompt(agent), json_output=True, max_tokens=2500)
            try:
                spec = llm.extract_json(res["final"])
            except Exception:
                spec, res = llm.ask_json(system_prompt(agent), prompt), {}
        else:
            res = {}
            spec = llm.ask_json(system_prompt(agent), prompt)
    except Exception as e:
        raise Blocked(f"Could not create {kind} (LLM error): {e}")
    if not isinstance(spec, dict):
        raise Blocked(f"{kind} spec came back in the wrong format.")
    if kind == "graphic":
        spec["bg_from"] = _hex(spec.get("bg_from"), "#4f46e5")
        spec["bg_to"] = _hex(spec.get("bg_to"), "#0f172a")
        spec["accent"] = _hex(spec.get("accent"), "#facc15")
        spec["text_color"] = _hex(spec.get("text_color"), "#ffffff")
        spec["brand"] = b["brand"]
        body = spec.get("caption", "")
    elif kind == "video":
        for sc in spec.get("scenes", []) or []:
            if isinstance(sc, dict):
                sc["bg_from"] = _hex(sc.get("bg_from"), "#111827")
                sc["bg_to"] = _hex(sc.get("bg_to"), "#4f46e5")
                try:
                    sc["seconds"] = max(2, min(6, int(sc.get("seconds", 3))))
                except Exception:
                    sc["seconds"] = 3
        spec["brand"] = b["brand"]
        body = f"VOICE-OVER:\n{spec.get('voiceover', '')}\n\nCAPTION:\n{spec.get('caption', '')}"
    else:
        tags = spec.get("hashtags") or []
        body = str(spec.get("caption", "")) + ("\n\n" + " ".join("#" + str(t).lstrip("#") for t in tags) if tags else "")
    if res and res.get("stage1"):
        task.council_json = json.dumps(res)[:60000]
    d = Deliverable(client_id=client_id, lead_id=lead_id, proposal_id=proposal_id, kind=kind,
                    title=str(spec.get("title") or f"{kind.title()} for {b['brand']}")[:290], body=body[:8000],
                    spec_json=json.dumps(spec)[:20000], agent=agent, task_id=task.id,
                    status=status or ("Ready for delivery" if client_id else "Sample"))
    db.add(d)
    db.commit()
    return d


def _content_worker(kind):
    plural = {"post": "posts", "graphic": "graphics", "video": "videos"}[kind]

    def handler(db, task):
        txt = task.title + " " + (task.description or "")
        m = re.search(r"\b(\d{1,2})\b\s*(?:linkedin |instagram |social )?(posts?|graphics?|designs?|videos?|reels?)", txt, re.I)
        n = max(1, min(5, int(m.group(1)))) if m else 1
        made = [make_deliverable(db, kind, task, brief=txt + (f" (piece {i + 1} of {n} — make it different from the others)"
                                                              if n > 1 else ""),
                                 client_id=task.client_id, lead_id=task.lead_id, use_council=(i == 0))
                for i in range(n)]
        if task.client_id:  # hand over to Client Success for delivery
            exists = db.query(Task).filter(Task.agent == "haven", Task.client_id == task.client_id,
                                           Task.status == "Queued", Task.title.like("Deliver%")).first()
            if not exists:
                new_task(db, "haven", "Deliver finished content to client", "Deliver all ready content to the client portal "
                         "and notify the client by email.", client_id=task.client_id, parent_id=task.id, run_after=20)
        links = "\n".join(f"#{d.id} {d.title} -> {config.PUBLIC_BASE_URL}/content/{d.id}" for d in made)
        return f"Made {len(made)} {plural}:\n{links}", f"{config.PUBLIC_BASE_URL}/content/{made[0].id}"
    return handler


quill = _content_worker("post")
pixel = _content_worker("graphic")
reel = _content_worker("video")


# ============================ CLOSER — research + proposal ============================
def lead_score(l):
    s = 0
    if l.account_type == "Business":
        s += 20
    if l.followers is not None:
        s += 25 if 300 <= l.followers <= 20000 else (10 if l.followers < 300 else 5)
    if l.engagement_rate is not None and l.engagement_rate < 2:
        s += 15  # weak engagement = room to help
    if l.last_post_at is None or l.last_post_at < utcnow() - timedelta(days=14):
        s += 20  # inactive account = clear need
    if l.email or l.website:
        s += 10
    if l.region == "Local":
        s += 10
    return s


def research_lead(db, lead, task, use_council=False):
    raw = json.loads(lead.raw_json or "{}") if lead.raw_json else {}
    posts = raw.get("latestPosts", [])
    dates = [_parse_dt(d) for d in raw.get("posting_dates", [])]
    dates = [d for d in dates if d]
    per_week = None
    if len(dates) >= 2:
        span = max((dates[0] - dates[-1]).days, 1)
        per_week = round((len(dates) - 1) / span * 7, 1)
    metrics = {"followers": lead.followers, "following": lead.following, "posts": lead.posts_count,
               "avg_likes": round(lead.avg_likes, 1) if lead.avg_likes else None,
               "engagement_rate_%": round(lead.engagement_rate, 2) if lead.engagement_rate is not None else None,
               "posts_per_week": per_week, "last_post": fmt(lead.last_post_at) or "unknown",
               "reels_share": (sum(1 for p in posts if str(p.get("type", "")).lower() in ("video", "reel")) / len(posts))
               if posts else None}
    tr = latest_trend(db, lead.industry) or latest_trend(db, today_niche())
    facts = (f"Account: @{lead.handle} — {lead.company} ({lead.account_type}, {lead.industry}, {lead.region}: {lead.location})\n"
             f"Bio/address: {lead.bio}\nWebsite: {lead.website or 'none'}\nPhone: {lead.phone or 'none'}\n"
             f"Google rating: {raw.get('google_rating')} ({raw.get('google_reviews')} reviews)\n"
             f"Measured Instagram metrics (empty if found on Google Maps): {json.dumps(metrics)}\n"
             f"Recent captions: {[p.get('caption', '')[:120] for p in posts[:5]]}\n{trend_text(tr)}")
    try:
        audit = llm.ask_json(system_prompt("closer"), facts + "\n\nAudit this business's online and social-media presence (if Instagram data is missing, treat having no active Instagram as a gap). "
                             'JSON: {"summary":"2 sentences","strengths":["..."],"gaps":["..."],'
                             '"opportunities":["3 concrete things we would do"],"fit":"high|medium|low"}', max_tokens=900)
    except Exception as e:
        raise Blocked(f"LLM unavailable for lead research: {e}")
    if not isinstance(audit, dict):
        audit = {"summary": str(audit)[:500]}
    lead.research_json = json.dumps({"metrics": metrics, "audit": audit, "trend_report_id": tr.id if tr else None})
    lead.research_summary = str(audit.get("summary", ""))[:2000]
    lead.stage = "Researched"
    db.commit()

    # Sample graphic from Pixel in the industry's current trend style
    sample = make_deliverable(db, "graphic", task, brief=f"Free sample post for @{lead.handle} to show in our proposal; "
                              f"use one of the current {lead.industry} trends.", lead_id=lead.id, status="Sample")
    q = (facts + f"\n\nAudit: {json.dumps(audit)}\nWe made a free sample graphic: '{sample.title}'.\n\n"
         "Write a short, warm, personalised proposal (max 220 words) from LocalLift AI to this business: one real "
         "observation from the audit, what we will do (3 bullets), mention the free sample design, the Growth Starter "
         "Pack EUR 99/month (12 posts, 8 graphics, 4 reels, monthly trend report), that we never need their password, "
         "and ask them to click YES on the proposal page to start. Plain text, no placeholders like [Name].")
    try:
        res = llm.council(q, system_prompt("closer")) if use_council else {"final": llm.ask(system_prompt("closer"), q)}
    except Exception as e:
        raise Blocked(f"LLM unavailable for proposal writing: {e}")
    p = Proposal(lead_id=lead.id, token=secrets.token_urlsafe(16), title=f"Growth plan for {lead.company or lead.handle}",
                 audit=json.dumps(audit), body=res["final"][:6000], status="Ready", task_id=task.id,
                 council_json=json.dumps(res)[:60000] if res.get("stage1") else "")
    db.add(p)
    db.commit()
    sample.proposal_id = p.id
    lead.stage = "Proposal Ready"
    db.commit()
    ix.sheet_lead_upsert_async(lead.id)
    return p


def closer(db, task):
    leads = []
    m = re.search(r"@([\w.]+)", task.title + " " + (task.description or ""))
    if task.lead_id:
        leads = [db.get(SalesLead, task.lead_id)]
    elif m:
        leads = [db.query(SalesLead).filter(SalesLead.handle == m.group(1)).first()]
    leads = [l for l in leads if l]
    if not leads:
        leads = db.query(SalesLead).filter(SalesLead.stage == "New").order_by(SalesLead.id).limit(15).all()
        for l in leads:
            l.score = lead_score(l)
        db.commit()
        leads = sorted(leads, key=lambda l: -l.score)
        low = [l for l in leads if l.score < 35]
        for l in low[:10]:
            l.stage = "Low Fit"
            ix.sheet_lead_upsert_async(l.id)
        db.commit()
        leads = [l for l in leads if l.score >= 35][:config.LEADS_PER_RESEARCH]
    if not leads:
        return "No new leads to research right now.", ""
    out = []
    for i, l in enumerate(leads):
        l.score = l.score or lead_score(l)
        p = research_lead(db, l, task, use_council=(i == 0))
        out.append(f"@{l.handle}: researched (score {l.score}) -> proposal #{p.id} ready with sample graphic "
                   f"-> {config.PUBLIC_BASE_URL}/p/{p.token}")
    # hand the proposals to the Project Manager to review & send
    if not _routine(task):
        new_task(db, "atlas", "Review and send ready proposals", "Proposals prepared by Closer are waiting.",
                 parent_id=task.id, run_after=10)
    return "Research + proposals:\n" + "\n".join(out), f"{config.PUBLIC_BASE_URL}/boss/pipeline"


# ============================ ATLAS — Project Manager ============================
def proposal_email_html(p, lead):
    link = f"{config.PUBLIC_BASE_URL}/p/{p.token}"
    return (f"<div style='font-family:Arial,sans-serif;max-width:620px'><h2>{p.title}</h2>"
            f"<p>{p.body.replace(chr(10), '<br>')}</p>"
            f"<p style='margin:24px 0'><a href='{link}' style='background:#4f46e5;color:#fff;padding:12px 22px;"
            f"border-radius:8px;text-decoration:none'>View your free sample &amp; proposal</a></p>"
            f"<p style='color:#6b7280;font-size:12px'>LocalLift AI · Riga · We never ask for your social-media passwords.</p></div>")


def send_proposals(db, task):
    ready = db.query(Proposal).filter(Proposal.status == "Ready").order_by(Proposal.id).limit(10).all()
    if not ready:
        return "No proposals waiting to be sent.", ""
    out = []
    for p in ready:
        lead = db.get(SalesLead, p.lead_id)
        if not lead:
            continue
        if len(p.body or "") < 80 or "[" in (p.body or "")[:400]:
            p.status = "Rejected"
            log(db, "atlas", f"Proposal #{p.id} failed PM review (too short/placeholder) — sent back to Closer", "flag")
            out.append(f"#{p.id} @{lead.handle}: failed review, not sent")
            continue
        live = config.PROPOSAL_MODE == "live" and lead.email
        to = lead.email if live else config.BOSS_EMAIL
        subject = p.title if live else f"[DEMO → @{lead.handle}] {p.title}"
        note = "emailed" if to else "no email configured"
        if to and config.APPS_SCRIPT_URL:
            try:
                ix.send_email(to, subject, proposal_email_html(p, lead))
            except Exception as e:
                note = f"email failed: {str(e)[:80]}"
        p.status, p.sent_at, p.sent_to, p.sent_by, p.demo = "Sent", utcnow(), to or "", "Atlas (PM)", not live
        lead.stage = "Proposal Sent"
        db.commit()
        ix.sheet_lead_upsert_async(lead.id)
        out.append(f"#{p.id} @{lead.handle} -> {'LIVE to ' + to if live else 'DEMO to Boss inbox'} ({note}) · "
                   f"{config.PUBLIC_BASE_URL}/p/{p.token}")
    return f"Reviewed and sent {sum(1 for o in out if 'failed' not in o)} proposal(s):\n" + "\n".join(out), \
        f"{config.PUBLIC_BASE_URL}/boss/pipeline"


def kickoff_client(db, task):
    c = db.get(Client, task.client_id) if task.client_id else None
    if not c:
        raise Blocked("Kick-off task has no client attached.")
    made = []
    if not latest_trend(db, c.industry):
        made.append(new_task(db, "nova", f"Trend report: {c.industry}", f"New client {c.company}.", client_id=c.id,
                             parent_id=task.id, priority="High"))
    made += [
        new_task(db, "quill", "Welcome pack: 3 posts", "First week of captions for the new client.", client_id=c.id,
                 parent_id=task.id, priority="High"),
        new_task(db, "pixel", "Welcome pack: 2 graphics", "On-trend launch graphics.", client_id=c.id, parent_id=task.id,
                 priority="High"),
        new_task(db, "reel", "Welcome pack: 1 reel", "Intro reel in the current trend format.", client_id=c.id,
                 parent_id=task.id, priority="High"),
    ]
    from .engine import process_task_later
    for i, t in enumerate(made):
        process_task_later(t.id, 8 + i * 40)
    return f"Client {c.company} kicked off. Production started:\n" + "\n".join(f"{t.code} {BY_KEY[t.agent]['name']}: {t.title}"
                                                                              for t in made), ""


def atlas(db, task):
    r = _routine(task)
    if r == "plan":
        return "Daily plan created (routine tasks queued for every employee and every active client).", ""
    if r == "send" or "send" in task.title.lower() and "proposal" in task.title.lower():
        return send_proposals(db, task)
    if task.title.lower().startswith("kick off"):
        return kickoff_client(db, task)
    # Boss goal -> break down and delegate
    team_desc = "\n".join(f"- {k}: {BY_KEY[k]['name']}, {BY_KEY[k]['title']}" for k in KEYS if k != "atlas")
    client_txt = ""
    if task.client_id and db.get(Client, task.client_id):
        client_txt = f"\nThis is for client: {db.get(Client, task.client_id).company}"
    try:
        data = llm.ask_json(system_prompt("atlas"),
                            f"The Boss gave you this goal:\nTITLE: {task.title}\nDETAILS: {task.description}{client_txt}\n\n"
                            f"Your team:\n{team_desc}\n\nBreak it into 1-5 concrete sub-tasks for the right employees. "
                            'JSON: {"subtasks":[{"agent":"<key>","title":"...","description":"...",'
                            '"priority":"Low|Medium|High|Urgent"}]}')
    except Exception as e:
        raise Blocked(f"Could not plan the goal (LLM unavailable): {e}")
    subs = data.get("subtasks", []) if isinstance(data, dict) else data
    created = []
    from .engine import process_task_later
    for i, s in enumerate(subs[:5]):
        key = s.get("agent") if s.get("agent") in KEYS else resolve_agent(str(s.get("agent", "")))
        if not key or key == "atlas":
            continue
        t = new_task(db, key, str(s.get("title", ""))[:290] or task.title, str(s.get("description", "")),
                     priority=s.get("priority") if s.get("priority") in ("Low", "Medium", "High", "Urgent") else task.priority,
                     client_id=task.client_id, lead_id=task.lead_id, parent_id=task.id)
        process_task_later(t.id, 8 + i * 30)
        created.append(f"{t.code} -> {BY_KEY[key]['name']}: {t.title}")
    if not created:
        raise Blocked("Planner returned no valid sub-tasks.")
    return "Delegated:\n" + "\n".join(created), ""


# ============================ HAVEN — Client Success & Onboarding ============================
def onboard(db, proposal, task):
    lead = db.get(SalesLead, proposal.lead_id)
    if not lead:
        raise Blocked(f"Proposal #{proposal.id} has no lead.")
    if db.query(Client).filter(Client.proposal_id == proposal.id).first():
        return None, None
    login_email = (lead.email or f"{lead.handle.replace('.', '')}@clients.locallift.ai").lower()
    if db.query(Client).filter(Client.email == login_email).first():
        login_email = f"{lead.handle.replace('.', '')}-{proposal.id}@clients.locallift.ai"
    pw = secrets.token_urlsafe(7)
    c = Client(name=lead.name, company=lead.company or lead.handle, email=login_email, industry=lead.industry,
               handle=lead.handle, lead_id=lead.id, proposal_id=proposal.id, password_hash=hash_password(pw),
               status="Active", onboarded_at=utcnow())
    db.add(c)
    lead.stage = "Onboarded"
    db.commit()
    # deliver the proposal samples to the new client's portal
    for d in db.query(Deliverable).filter(Deliverable.lead_id == lead.id, Deliverable.client_id.is_(None)).all():
        d.client_id, d.status, d.delivered_at = c.id, "Delivered", utcnow()
    db.commit()
    live = config.PROPOSAL_MODE == "live" and lead.email
    to = lead.email if live else config.BOSS_EMAIL
    html = (f"<div style='font-family:Arial,sans-serif'><h2>Welcome to LocalLift AI, {c.company}! 🎉</h2>"
            f"<p>Your client portal is ready. Your posts, graphics and videos will appear there every week.</p>"
            f"<p><b>Portal:</b> <a href='{config.PUBLIC_BASE_URL}/client/login'>{config.PUBLIC_BASE_URL}/client/login</a><br>"
            f"<b>Login:</b> {c.email}<br><b>Password:</b> {pw}</p>"
            f"<p>We never need your social-media password — you approve and post the content yourself.</p>"
            f"<p>— Haven, Client Success</p></div>")
    if to and config.APPS_SCRIPT_URL:
        try:
            ix.send_email(to, ("" if live else f"[DEMO → @{lead.handle}] ") + "Your LocalLift AI client portal login", html)
            c.credentials_sent_to = to
        except Exception:
            pass
    db.commit()
    ix.sheet_lead_upsert_async(lead.id)
    new_task(db, "atlas", f"Kick off new client: {c.company}", "Client said YES and is onboarded. Plan production.",
             client_id=c.id, parent_id=task.id, priority="High", run_after=8)
    return c, pw


def deliver_for(db, client):
    items = db.query(Deliverable).filter(Deliverable.client_id == client.id,
                                         Deliverable.status == "Ready for delivery").all()
    if not items:
        return 0
    for d in items:
        d.status, d.delivered_at = "Delivered", utcnow()
    db.commit()
    live = config.PROPOSAL_MODE == "live" and not client.email.endswith("@clients.locallift.ai")
    to = client.email if live else config.BOSS_EMAIL
    if to and config.APPS_SCRIPT_URL:
        lst = "".join(f"<li>{d.kind.title()}: {d.title}</li>" for d in items)
        try:
            ix.send_email(to, ("" if live else f"[DEMO → {client.company}] ") + f"{len(items)} new content pieces are ready",
                          f"<div style='font-family:Arial'><p>Hi {client.company}, new content is ready in your portal:</p>"
                          f"<ul>{lst}</ul><p><a href='{config.PUBLIC_BASE_URL}/client/login'>Open your portal</a></p>"
                          f"<p>— Haven, LocalLift AI</p></div>")
        except Exception:
            pass
    return len(items)


def haven(db, task):
    out = []
    # 1) Onboard every client who said YES
    for p in db.query(Proposal).filter(Proposal.status == "Accepted").all():
        c, _ = onboard(db, p, task)
        if c:
            out.append(f"Onboarded {c.company} — portal login {c.email} (credentials emailed{' (DEMO to Boss)' if config.PROPOSAL_MODE != 'live' else ''})")
    # 2) Deliver finished content
    clients = [db.get(Client, task.client_id)] if task.client_id else db.query(Client).filter(Client.status == "Active").all()
    for c in [c for c in clients if c]:
        n = deliver_for(db, c)
        if n:
            out.append(f"Delivered {n} piece(s) of content to {c.company}'s portal")
    # 3) Answer client messages
    for m in db.query(ClientMessage).filter(ClientMessage.sender == "client", ClientMessage.handled == False).limit(5).all():  # noqa
        c = db.get(Client, m.client_id)
        try:
            reply = llm.ask(system_prompt("haven"), f"Client {c.company if c else ''} wrote in the portal: {m.content}\n"
                            "Reply helpfully in max 80 words. If they ask for new content, say the team has started on it.")
        except Exception as e:
            raise Blocked(f"LLM unavailable to answer client message: {e}")
        m.handled = True
        db.add(ClientMessage(client_id=m.client_id, sender="agency", content=reply, handled=True))
        db.commit()
        if re.search(r"(?i)\b(post|graphic|design|video|reel|content|make|create)\b", m.content):
            kind = "reel" if re.search(r"(?i)video|reel", m.content) else ("pixel" if re.search(r"(?i)graphic|design|image", m.content) else "quill")
            new_task(db, kind, f"Client request: {m.content[:80]}", m.content, by=f"Client ({c.company if c else ''})",
                     client_id=m.client_id, parent_id=task.id, run_after=10)
        out.append(f"Answered message from {c.company if c else 'client'}")
    return ("\n".join(out) or "Nothing to onboard, deliver or answer right now."), f"{config.PUBLIC_BASE_URL}/boss/clients"


HANDLERS = {"atlas": atlas, "scout": scout, "closer": closer, "nova": nova, "quill": quill, "pixel": pixel,
            "reel": reel, "haven": haven}


def generic(db, task):
    try:
        return llm.ask(system_prompt(task.agent if task.agent in KEYS else "atlas"),
                       f"Task from the Boss:\nTITLE: {task.title}\nDETAILS: {task.description}\n\nProduce the deliverable."), ""
    except Exception as e:
        raise Blocked(f"LLM unavailable: {e}")


def handler_for(task):
    return HANDLERS.get(task.agent, generic)
