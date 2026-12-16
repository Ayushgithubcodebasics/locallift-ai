"""Boss <-> Project Manager / employee chat. Answers are computed from the real database
(the same functions the dashboard and the Sheet use) — the LLM only helps understand the question
and phrase open-ended answers, never invents numbers."""
import json
import re
from datetime import datetime, timedelta

from . import llm, metrics, config
from .bridges import integrations as ix
from .db import (Task, SalesLead, Proposal, Client, Deliverable, TrendReport, ClientMessage, ChatMessage, fmt,
                 local_today, local_to_utc, TZ, day_start_utc)
from .team import BY_KEY, KEYS, resolve_agent, system_prompt, label

CREATE_RE = re.compile(r"\b(assign|create|add|give|schedule|delegate|make|send)\b.*\b(task|to|for)\b", re.I)


# ---------------- helpers ----------------
def parse_deadline(text):
    t = (text or "").lower()
    today = local_today()
    d = None
    if "tomorrow" in t:
        d = today + timedelta(days=1)
    elif "today" in t or "tonight" in t:
        d = today
    else:
        m = re.search(r"in (\d+) days?", t)
        if m:
            d = today + timedelta(days=int(m.group(1)))
        m2 = re.search(r"(20\d\d-\d\d-\d\d)", t)
        if m2:
            d = datetime.strptime(m2.group(1), "%Y-%m-%d").date()
        for i, wd in enumerate(["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]):
            if wd in t:
                d = today + timedelta(days=(i - today.weekday()) % 7 or 7)
    if not d:
        return None
    return local_to_utc(datetime(d.year, d.month, d.day, 18, 0, tzinfo=TZ))


def parse_priority(text):
    t = (text or "").lower()
    for p in ("urgent", "high", "low", "medium"):
        if p in t:
            return p.title()
    return "Medium"


def find_client(db, text):
    t = (text or "").lower()
    best = None
    for c in db.query(Client).all():
        for n in (c.company, c.name, c.handle):
            if n and len(n) > 2 and n.lower() in t:
                best = c
    return best


def create_task_from_text(db, text, default_agent=None, by="Boss (chat)"):
    agent = default_agent if default_agent and default_agent != "atlas" else None
    found = resolve_agent(re.sub(r"\b(assign|task|to)\b", " ", text, flags=re.I))
    if found:
        agent = found
    client = find_client(db, text)
    title, desc = None, text
    try:
        data = llm.ask_json("You extract task details for a task manager.",
                            f"Boss message: {text}\nEmployees: " + ", ".join(f"{k}={label(k)}" for k in KEYS)
                            + '\nJSON: {"agent":"<key>","title":"short imperative title","description":"full details"}')
        if data.get("agent") in KEYS and not found:
            agent = data["agent"]
        title = (data.get("title") or "").strip() or None
        desc = (data.get("description") or text).strip()
    except Exception:
        pass
    agent = agent or "atlas"
    if not title:
        m = re.search(r":\s*(.+)", text)
        title = re.split(r",?\s*due\b", (m.group(1) if m else text), flags=re.I)[0].strip()[:150]
    t = Task(assigned_by=by, agent=agent, title=title[:290], description=desc[:3000], priority=parse_priority(text),
             deadline=parse_deadline(text), client_id=client.id if client else None)
    db.add(t)
    db.commit()
    ix.sheet_upsert_async(t.id)
    from .engine import process_task_later
    process_task_later(t.id, 6)
    return t


# ---------------- data answers ----------------
def ans_running(db):
    c = metrics.status_counts(db)
    running = db.query(Task).filter(Task.status == "In Progress").all()
    lines = [f"Right now: **{c['In Progress']} in progress**, {c['Queued']} queued, {c['Blocked']} blocked "
             f"(total active: {c['In Progress'] + c['Queued'] + c['Blocked']}). "
             f"Completed today: {metrics.completed_between(db, day_start_utc()).count()}, all-time: {c['Completed']}."]
    for t in running:
        lines.append(f"- {t.code} · {BY_KEY[t.agent]['name']}: {t.title} (started {fmt(t.started_at)})")
    q = db.query(Task).filter(Task.status == "Queued").order_by(Task.id).limit(8).all()
    if q:
        lines.append("Next in queue: " + "; ".join(f"{t.code} {BY_KEY[t.agent]['name']}: {t.title}" for t in q))
    return "\n".join(lines)


def ans_sales(db):
    leads = metrics.leads_today(db)
    s = metrics.sales_stats(db, day_start_utc())
    st = metrics.stage_counts(db)
    lines = [f"Sales team (Scout = Lead Generator, Closer): **{len(leads)} leads generated today** "
             f"({s['leads_local']} local, {s['leads_intl']} international). Today: {s['researched']} researched with proposals, "
             f"**{s['proposals_sent']} proposals sent**, answers: **{s['yes']} YES / {s['no']} NO**, {s['waiting']} waiting. "
             "Pipeline: " + ", ".join(f"{k} {v}" for k, v in st.items() if v)]
    for l in leads[:25]:
        lines.append(f"- @{l.handle} | {l.company} | {l.account_type} | {l.industry} | {l.followers or '?'} followers | "
                     f"ER {round(l.engagement_rate, 2) if l.engagement_rate is not None else '?'}% | {l.region} ({l.location}) | "
                     f"{l.website or 'no website'} | stage: {l.stage}")
    if not leads:
        lines.append("No leads yet today — Scout's daily Instagram search creates them.")
    return "\n".join(lines)


def ans_proposals(db):
    s = metrics.sales_stats(db, day_start_utc())
    total = metrics.sales_stats(db, datetime(2000, 1, 1))
    lines = [f"Proposals sent: **{s['proposals_sent']} today**, {total['proposals_sent']} in total. "
             f"Answers: **{total['yes']} YES**, **{total['no']} NO**, {total['waiting']} still waiting."]
    for p in db.query(Proposal).filter(Proposal.status.in_(["Sent", "Responded", "Accepted", "Declined"])).order_by(Proposal.id.desc()).limit(10):
        l = db.get(SalesLead, p.lead_id)
        ans = {"Accepted": "YES ✅", "Declined": "NO ❌","Responded":"Responded"}.get(p.status, "waiting")
        lines.append(f"- #{p.id} @{l.handle if l else '?'} — sent {fmt(p.sent_at)} — {ans}"
                     + (f" ({p.response_note[:60]})" if p.response_note else ""))
    return "\n".join(lines)


def ans_content(db):
    since = day_start_utc()
    c = metrics.content_stats(db, since)
    items = db.query(Deliverable).filter(Deliverable.created_at >= since).order_by(Deliverable.id).all()
    lines = [f"Content made today: **{c['post']} posts**, **{c['graphic']} graphics**, **{c['video']} videos**, "
             f"{c['trend_reports']} trend reports; {c['delivered']} pieces delivered to client portals. All content is for "
             "**Instagram** (and Reels/TikTok for videos) — clients post it themselves, we never use their passwords."]
    for d in items[:20]:
        who = db.get(Client, d.client_id).company if d.client_id and db.get(Client, d.client_id) else \
            (f"prospect @{db.get(SalesLead, d.lead_id).handle}" if d.lead_id and db.get(SalesLead, d.lead_id) else "agency")
        lines.append(f"- #{d.id} {d.kind} by {BY_KEY.get(d.agent, {}).get('name', d.agent)} for {who}: '{d.title}' "
                     f"[{d.status}] {config.PUBLIC_BASE_URL}/content/{d.id}")
    return "\n".join(lines)


def ans_clients(db):
    cl = db.query(Client).order_by(Client.id).all()
    if not cl:
        return "No clients yet. When a lead clicks YES on a proposal, Haven onboards them automatically."
    return f"**{len(cl)} client(s):**\n" + "\n".join(
        f"- {c.company} (@{c.handle}) · {c.industry} · {c.status} since {fmt(c.onboarded_at)} · "
        f"{db.query(Deliverable).filter(Deliverable.client_id == c.id).count()} deliverables" for c in cl)


def ans_trends(db):
    trs = db.query(TrendReport).order_by(TrendReport.id.desc()).limit(5).all()
    if not trs:
        return "No trend reports yet — Nova publishes them daily."
    return "Latest trend reports by Nova:\n" + "\n".join(f"- #{t.id} {t.industry}: {t.title} — {t.summary[:160]}" for t in trs)


def ans_blocked(db):
    bl = db.query(Task).filter(Task.status == "Blocked").order_by(Task.id).all()
    if not bl:
        return "No tasks are blocked right now. ✅"
    return f"**{len(bl)} blocked task(s):**\n" + "\n".join(
        f"- {t.code} · {BY_KEY[t.agent]['name']}: {t.title} — why: {t.blocked_reason}" for t in bl)


def ans_top(db):
    rows = metrics.top_employee_week(db)
    if not rows:
        return "No tasks completed yet this week."
    top = rows[0]
    return (f"**{BY_KEY[top[0]]['name']} ({BY_KEY[top[0]]['title']})** completed the most tasks this week: {top[1]}.\n"
            + "Ranking: " + ", ".join(f"{BY_KEY[a]['name']} {n}" for a, n in rows))


def ans_employee(db, key):
    s = metrics.employee_stats(db, key)
    cur = s["current"] or s["next"]
    return (f"{s['emoji']} **{s['name']} — {s['title']}** is {'ACTIVE' if s['active'] else 'idle'}. "
            f"Today: {s['completed']} completed, {s['pending']} pending ({s['blocked']} blocked). "
            f"{s['kpi_label']} today: {s['kpi_value']}. "
            + (f"{'Working on' if s['active'] else 'Next up'}: {cur.code} {cur.title}." if cur else "No open tasks."))


def snapshot(db):
    s = metrics.agency_summary(db, "daily")
    s["employees"] = [{k: v for k, v in e.items() if k not in ("current", "next")} for e in s["employees"]]
    s["blocked_tasks"] = [{"id": t.code, "agent": t.agent, "title": t.title, "reason": t.blocked_reason}
                          for t in db.query(Task).filter(Task.status == "Blocked").limit(10)]
    s["recent_tasks"] = [{"id": t.code, "agent": t.agent, "title": t.title, "status": t.status}
                         for t in db.query(Task).order_by(Task.id.desc()).limit(15)]
    s["clients"] = [{"company": c.company, "industry": c.industry, "status": c.status} for c in db.query(Client).limit(20)]
    return s


INTENT_PATTERNS = [
    ("blocked", r"\bblock"),
    ("top", r"\b(most tasks|top employee|best employee|completed the most|most productive|who did the most)"),
    ("proposals", r"\b(proposals?|said yes|said no|accepted|declined|yes or no|response)"),
    ("sales", r"\b(sales|leads?|pipeline|prospects?|lead generat)"),
    ("content", r"\b(posts?|published|publish|platforms?|graphics?|videos?|reels?|content|designs?)\b"),
    ("clients", r"\b(clients?|customers?|onboard)"),
    ("trends", r"\b(trends?|trending)\b"),
    ("running", r"\b(running|in progress|currently|how many (projects|tasks)|active tasks|status of (all|the agency))"),
]


def detect_intent(msg):
    m = msg.lower()
    if CREATE_RE.search(m) and ("task" in m or resolve_agent(m) or "client" in m):
        return "create"
    for name, pat in INTENT_PATTERNS:
        if re.search(pat, m):
            return name
    k = resolve_agent(m)
    if k and re.search(r"\b(status|doing|working|how is|what is)\b", m):
        return "employee:" + k
    return "general"


ANSWERS = {"running": ans_running, "sales": ans_sales, "proposals": ans_proposals, "content": ans_content,
           "blocked": ans_blocked, "top": ans_top, "clients": ans_clients, "trends": ans_trends}


def answer_atlas(db, msg):
    intent = detect_intent(msg)
    if intent == "create":
        t = create_task_from_text(db, msg)
        c = db.get(Client, t.client_id) if t.client_id else None
        return (f"✅ Created **{t.code}** for {label(t.agent)}: “{t.title}” · priority {t.priority}"
                + (f" · for client {c.company}" if c else "") + (f" · due {fmt(t.deadline)}" if t.deadline else "")
                + ". Logged in the Google Sheet; watch it move Queued → In Progress → Completed on the Task Board.")
    if intent in ANSWERS:
        return ANSWERS[intent](db)
    if intent.startswith("employee:"):
        return ans_employee(db, intent.split(":", 1)[1])
    data = json.dumps(snapshot(db), default=str)[:12000]
    try:
        return llm.ask(system_prompt("atlas") + "\nAnswer the Boss using ONLY the JSON data provided. If the data does not "
                                                "contain the answer, say so.", f"DATA:\n{data}\n\nBOSS: {msg}")
    except Exception:
        return "(LLM offline — here is the live status instead)\n" + ans_running(db)


def answer_employee(db, key, msg):
    if CREATE_RE.search(msg.lower()) and ("task" in msg.lower() or "make" in msg.lower()):
        t = create_task_from_text(db, msg, default_agent=key)
        return f"Got it — I created {t.code} “{t.title}” for {label(t.agent)}. I'll pick it up shortly."
    mine = db.query(Task).filter(Task.agent == key).order_by(Task.id.desc()).limit(15).all()
    data = {"me": {k: v for k, v in metrics.employee_stats(db, key).items() if k not in ("current", "next")},
            "my_recent_tasks": [{"id": t.code, "title": t.title, "status": t.status, "created": fmt(t.created_at),
                                 "completed": fmt(t.completed_at), "output": (t.output or t.blocked_reason)[:400]}
                                for t in mine]}
    if key == "scout":
        data["leads_today"] = [{"handle": l.handle, "company": l.company, "industry": l.industry, "followers": l.followers,
                                "region": l.region, "stage": l.stage} for l in metrics.leads_today(db)]
    if key == "closer":
        data["proposals"] = [{"id": p.id, "status": p.status, "lead_id": p.lead_id} for p in
                             db.query(Proposal).order_by(Proposal.id.desc()).limit(15)]
    if key in ("quill", "pixel", "reel"):
        data["my_content_today"] = [{"id": d.id, "title": d.title, "status": d.status} for d in
                                    db.query(Deliverable).filter(Deliverable.agent == key,
                                                                 Deliverable.created_at >= day_start_utc())]
    if key == "nova":
        data["reports"] = [{"industry": t.industry, "title": t.title, "summary": t.summary[:200]} for t in
                           db.query(TrendReport).order_by(TrendReport.id.desc()).limit(5)]
    try:
        return llm.ask(system_prompt(key) + "\nYou are chatting with your Boss about your own work. Answer in first "
                                            "person using ONLY this JSON data.",
                       f"DATA:\n{json.dumps(data, default=str)[:10000]}\n\nBOSS: {msg}")
    except Exception:
        return ans_employee(db, key)


def handle(db, thread, msg):
    db.add(ChatMessage(thread=thread, role="boss", content=msg))
    db.commit()
    reply = answer_atlas(db, msg) if thread == "atlas" else answer_employee(db, thread, msg)
    db.add(ChatMessage(thread=thread, role="agent", content=reply))
    db.commit()
    return reply
