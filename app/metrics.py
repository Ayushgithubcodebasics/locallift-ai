"""All numbers shown on the dashboard, in chat, in exports and in the daily email come from here,
so every channel always agrees with the ledger."""
from datetime import timedelta

from sqlalchemy import func

from .db import (Task, SalesLead, Proposal, Client, Deliverable, TrendReport, ClientMessage, day_start_utc,
                 week_start_utc, local_today, utcnow, fmt)
from .team import TEAM, BY_KEY


def status_counts(db, since=None):
    q = db.query(Task.status, func.count(Task.id))
    if since:
        q = q.filter(Task.created_at >= since)
    d = {s: 0 for s in ["Queued", "In Progress", "Blocked", "Completed"]}
    d.update(dict(q.group_by(Task.status).all()))
    return d


def completed_between(db, start, end=None, agent=None):
    q = db.query(Task).filter(Task.status == "Completed", Task.completed_at >= start)
    if end:
        q = q.filter(Task.completed_at < end)
    if agent:
        q = q.filter(Task.agent == agent)
    return q


def leads_since(db, since):
    return db.query(SalesLead).filter(SalesLead.created_at >= since).order_by(SalesLead.score.desc(), SalesLead.id).all()


def leads_today(db):
    return leads_since(db, day_start_utc())


def stage_counts(db):
    d = dict(db.query(SalesLead.stage, func.count(SalesLead.id)).group_by(SalesLead.stage).all())
    from .db import STAGES
    return {s: d.get(s, 0) for s in STAGES}


def sales_stats(db, since):
    sent = db.query(Proposal).filter(Proposal.sent_at >= since)
    return {
        "leads": db.query(SalesLead).filter(SalesLead.created_at >= since).count(),
        "leads_local": db.query(SalesLead).filter(SalesLead.created_at >= since, SalesLead.region == "Local").count(),
        "leads_intl": db.query(SalesLead).filter(SalesLead.created_at >= since, SalesLead.region == "International").count(),
        "researched": db.query(Proposal).filter(Proposal.created_at >= since).count(),
        "proposals_sent": sent.count(),
        "yes": db.query(Proposal).filter(Proposal.status == "Accepted", Proposal.responded_at >= since).count(),
        "no": db.query(Proposal).filter(Proposal.status == "Declined", Proposal.responded_at >= since).count(),
        "waiting": db.query(Proposal).filter(Proposal.status == "Sent").count(),
        "clients_onboarded": db.query(Client).filter(Client.onboarded_at >= since).count(),
        "clients_total": db.query(Client).count(),
    }


def content_stats(db, since):
    q = db.query(Deliverable.kind, func.count(Deliverable.id)).filter(Deliverable.created_at >= since) \
        .group_by(Deliverable.kind).all()
    d = {"post": 0, "graphic": 0, "video": 0}
    d.update(dict(q))
    d["trend_reports"] = db.query(TrendReport).filter(TrendReport.created_at >= since).count()
    d["delivered"] = db.query(Deliverable).filter(Deliverable.delivered_at >= since).count()
    d["samples"] = db.query(Deliverable).filter(Deliverable.created_at >= since, Deliverable.status == "Sample").count()
    return d


def kpi_for(db, key, since):
    if key == "atlas":
        return "Tasks delegated", db.query(Task).filter(Task.assigned_by=="Atlas (PM)",Task.created_at>=since).count()
    if key == "scout":
        return "Leads generated", db.query(SalesLead).filter(SalesLead.created_at >= since).count()
    if key == "closer":
        return "Proposals prepared", db.query(Proposal).filter(Proposal.created_at >= since).count()
    if key == "nova":
        return "Trend reports", db.query(TrendReport).filter(TrendReport.created_at >= since).count()
    if key in ("quill", "pixel", "reel"):
        kind = {"quill": "post", "pixel": "graphic", "reel": "video"}[key]
        return {"post": "Posts written", "graphic": "Graphics made", "video": "Videos made"}[kind], \
            db.query(Deliverable).filter(Deliverable.kind == kind, Deliverable.created_at >= since).count()
    if key == "haven":
        return "Clients onboarded", db.query(Client).filter(Client.onboarded_at >= since).count()
    return "-", 0


def employee_stats(db, key, since=None):
    since = since or day_start_utc()
    done = completed_between(db, since, agent=key).all()
    durations = [(t.completed_at - t.started_at).total_seconds() / 60 for t in done if t.started_at and t.completed_at]
    current = db.query(Task).filter(Task.agent == key, Task.status == "In Progress").order_by(Task.started_at.desc()).first()
    nxt = None if current else db.query(Task).filter(Task.agent == key, Task.status == "Queued").order_by(Task.id).first()
    pending = db.query(Task).filter(Task.agent == key, Task.status.in_(["Queued", "In Progress", "Blocked"])).count()
    blocked = db.query(Task).filter(Task.agent == key, Task.status == "Blocked").count()
    kpi_label, kpi_val = kpi_for(db, key, since)
    e = BY_KEY[key]
    return {
        "key": key, "name": e["name"], "title": e["title"], "emoji": e["emoji"], "group": e.get("group", ""),
        "completed": len(done), "pending": pending, "blocked": blocked,
        "avg_minutes": round(sum(durations) / len(durations), 1) if durations else None,
        "kpi_label": kpi_label, "kpi_value": kpi_val,
        "current": current, "next": nxt, "active": current is not None,
        "total_completed": db.query(Task).filter(Task.agent == key, Task.status == "Completed").count(),
    }


def all_employee_stats(db, since=None):
    return [employee_stats(db, e["key"], since) for e in TEAM]


def top_employee_week(db):
    return db.query(Task.agent, func.count(Task.id)).filter(Task.status == "Completed",
                                                            Task.completed_at >= week_start_utc()) \
        .group_by(Task.agent).order_by(func.count(Task.id).desc()).all()


def daily_series(db, days=7):
    today = local_today()
    out = []
    for i in range(days - 1, -1, -1):
        d = today - timedelta(days=i)
        s, e = day_start_utc(d), day_start_utc(d + timedelta(days=1))
        out.append({
            "date": d.isoformat(),
            "completed": db.query(Task).filter(Task.status == "Completed", Task.completed_at >= s, Task.completed_at < e).count(),
            "leads": db.query(SalesLead).filter(SalesLead.created_at >= s, SalesLead.created_at < e).count(),
            "proposals": db.query(Proposal).filter(Proposal.sent_at >= s, Proposal.sent_at < e).count(),
            "content": db.query(Deliverable).filter(Deliverable.created_at >= s, Deliverable.created_at < e).count(),
        })
    return out


def agency_summary(db, period="daily"):
    since = day_start_utc() if period == "daily" else day_start_utc(local_today() - timedelta(days=6))
    now_counts = status_counts(db)
    return {
        "period": period, "since": fmt(since), "generated": fmt(utcnow()),
        "tasks_created": db.query(Task).filter(Task.created_at >= since).count(),
        "tasks_completed": completed_between(db, since).count(),
        "in_progress": now_counts["In Progress"], "queued": now_counts["Queued"], "blocked": now_counts["Blocked"],
        "sales": sales_stats(db, since), "content": content_stats(db, since),
        "employees": all_employee_stats(db, since),
    }
