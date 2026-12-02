"""Daily status bulletin (HTML) for the Boss."""
from datetime import timedelta
from html import escape

from . import config, metrics
from .db import Task, Proposal, SalesLead, day_start_utc, local_today, fmt, utcnow
from .team import BY_KEY


def _row(cells, head=False):
    tag = "th" if head else "td"
    style = "padding:6px 8px;border-bottom:1px solid #e5e7eb;text-align:left;font-size:13px"
    return "<tr>" + "".join(f"<{tag} style='{style}'>{escape(str(c))}</{tag}>" for c in cells) + "</tr>"


def _table(head, rows):
    return ("<table style='border-collapse:collapse;width:100%'>" + _row(head, True)
            + "".join(_row(r) for r in rows) + "</table>")


def daily_bulletin(db):
    s = metrics.agency_summary(db, "daily")
    w = metrics.agency_summary(db, "weekly")
    since = day_start_utc()
    y = local_today() - timedelta(days=1)
    yesterday = metrics.completed_between(db, day_start_utc(y), since).count()
    completed = db.query(Task).filter(Task.status == "Completed", Task.completed_at >= since).order_by(Task.completed_at).all()
    inprog = db.query(Task).filter(Task.status.in_(["In Progress", "Queued"])).order_by(Task.id).all()
    blocked = db.query(Task).filter(Task.status == "Blocked").order_by(Task.id).all()
    responses = db.query(Proposal).filter(Proposal.responded_at >= since - timedelta(days=1)).all()
    sa, ct = s["sales"], s["content"]

    subject = (f"[{config.AGENCY_NAME}] Daily brief {local_today().isoformat()} — {sa['leads']} leads, "
               f"{sa['proposals_sent']} proposals, {sa['yes']} YES · {ct['post'] + ct['graphic'] + ct['video']} content · "
               f"{s['blocked']} blocked")
    sales_tbl = _table(["", "Today", "Last 7 days"], [
        ["Leads generated (local / intl)", f"{sa['leads']} ({sa['leads_local']}/{sa['leads_intl']})",
         w["sales"]["leads"]],
        ["Leads researched + proposals prepared", sa["researched"], w["sales"]["researched"]],
        ["Proposals sent by PM", sa["proposals_sent"], w["sales"]["proposals_sent"]],
        ["Client said YES / NO", f"{sa['yes']} / {sa['no']}", f"{w['sales']['yes']} / {w['sales']['no']}"],
        ["Waiting for answer", sa["waiting"], ""],
        ["Clients onboarded (total)", f"{sa['clients_onboarded']} ({sa['clients_total']})", w["sales"]["clients_onboarded"]]])
    content_tbl = _table(["", "Today", "Last 7 days"], [
        ["Posts written", ct["post"], w["content"]["post"]], ["Graphics made", ct["graphic"], w["content"]["graphic"]],
        ["Videos made", ct["video"], w["content"]["video"]], ["Trend reports", ct["trend_reports"], w["content"]["trend_reports"]],
        ["Delivered to client portals", ct["delivered"], w["content"]["delivered"]]])
    emp = _table(["Employee", "Done today", "Pending", "KPI today"],
                 [[f"{e['emoji']} {e['name']} — {e['title']}", e["completed"], e["pending"],
                   f"{e['kpi_label']}: {e['kpi_value']}"] for e in s["employees"]])
    resp = _table(["Lead", "Answer", "When", "Note"],
                  [[("@" + (db.get(SalesLead, p.lead_id).handle if db.get(SalesLead, p.lead_id) else "?")),
                    "YES ✅" if p.status == "Accepted" else "NO ❌", fmt(p.responded_at), p.response_note[:80]]
                   for p in responses]) if responses else "<p style='color:#6b7280'>No answers yet.</p>"

    def tlist(tasks, reason=False):
        if not tasks:
            return "<p style='color:#6b7280'>None</p>"
        return _table(["Task", "Employee", "Title", "Reason" if reason else "Status"],
                      [[t.code, BY_KEY.get(t.agent, {}).get("name", t.agent), t.title[:80],
                        t.blocked_reason[:120] if reason else t.status] for t in tasks[:25]])

    links = f"<a href='{config.PUBLIC_BASE_URL}/boss'>Open Boss Command Center</a>"
    if config.SHEET_URL:
        links += f" · <a href='{config.SHEET_URL}'>Google Sheet ledger</a>"
    html = f"""<div style='font-family:Arial,sans-serif;max-width:760px'>
<h2 style='margin:0'>🧭 {escape(config.AGENCY_NAME)} — Daily Brief</h2>
<p style='color:#6b7280;margin-top:4px'>Prepared by Atlas (Project Manager) · {fmt(utcnow())} {escape(config.TIMEZONE)}</p>
<h3>💼 Sales pipeline</h3>{sales_tbl}
<h3>📩 Client answers (last 24h)</h3>{resp}
<h3>🎨 Content production</h3>{content_tbl}
<h3>👥 Per employee</h3>{emp}
<h3>✅ Completed today ({len(completed)}) · yesterday: {yesterday}</h3>{tlist(completed)}
<h3>⏳ In progress / queued ({len(inprog)})</h3>{tlist(inprog)}
<h3>⛔ Blocked ({len(blocked)})</h3>{tlist(blocked, True)}
<p style='margin-top:20px'>{links}</p></div>"""
    return subject, html
