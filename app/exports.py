"""CSV and PDF exports for the Reports section."""
import csv
import io
from datetime import timedelta

from . import metrics
from .db import Task, SalesLead, Proposal, Client, Deliverable, TrendReport, fmt, day_start_utc, local_today
from .team import BY_KEY


def csv_export(db, kind):
    buf = io.StringIO()
    w = csv.writer(buf)
    if kind == "leads":
        w.writerow(["Lead ID", "Found", "Platform", "Handle", "Name / Company", "Account type", "Industry", "Followers",
                    "Following", "Posts", "Engagement %", "Avg likes", "Last post", "Region", "Location", "Website",
                    "Email", "Bio", "Stage", "Score", "Source", "Profile URL"])
        for l in db.query(SalesLead).order_by(SalesLead.id):
            w.writerow([f"L-{l.id:04d}", fmt(l.created_at), l.platform, "@" + l.handle, l.company, l.account_type,
                        l.industry, l.followers, l.following, l.posts_count,
                        round(l.engagement_rate, 2) if l.engagement_rate is not None else "", l.avg_likes,
                        fmt(l.last_post_at), l.region, l.location, l.website, l.email, l.bio, l.stage, l.score, l.source,
                        l.profile_url])
    elif kind == "proposals":
        w.writerow(["Proposal", "Created", "Lead", "Title", "Status", "Sent at", "Sent to", "Sent by", "Demo",
                    "Client answer", "Answered at", "Note"])
        for p in db.query(Proposal).order_by(Proposal.id):
            l = db.get(SalesLead, p.lead_id)
            w.writerow([p.id, fmt(p.created_at), "@" + l.handle if l else "", p.title, p.status, fmt(p.sent_at), p.sent_to,
                        p.sent_by, p.demo, {"Accepted": "YES", "Declined": "NO"}.get(p.status, ""), fmt(p.responded_at),
                        p.response_note])
    elif kind == "clients":
        w.writerow(["Client", "Company", "Login email", "Industry", "Handle", "Plan", "Status", "Onboarded", "Deliverables"])
        for c in db.query(Client).order_by(Client.id):
            w.writerow([c.id, c.company, c.email, c.industry, c.handle, c.plan, c.status, fmt(c.onboarded_at),
                        db.query(Deliverable).filter(Deliverable.client_id == c.id).count()])
    elif kind == "content":
        w.writerow(["ID", "Created", "Type", "Title", "Made by", "Client", "Prospect lead", "Status", "Delivered", "Text"])
        for d in db.query(Deliverable).order_by(Deliverable.id):
            c = db.get(Client, d.client_id) if d.client_id else None
            w.writerow([d.id, fmt(d.created_at), d.kind, d.title, BY_KEY.get(d.agent, {}).get("name", d.agent),
                        c.company if c else "", d.lead_id or "", d.status, fmt(d.delivered_at), d.body])
    elif kind == "employees":
        w.writerow(["Employee", "Title", "Completed today", "Pending", "Blocked", "Avg completion (min)", "KPI",
                    "KPI value", "Completed all-time"])
        for e in metrics.all_employee_stats(db):
            w.writerow([e["name"], e["title"], e["completed"], e["pending"], e["blocked"], e["avg_minutes"],
                        e["kpi_label"], e["kpi_value"], e["total_completed"]])
    else:
        w.writerow(["Task ID", "Timestamp", "Assigned By", "Agent Name", "Task Description", "Priority", "Status",
                    "Output / Result Link", "Completion Time", "Deadline", "Blocked reason"])
        for t in db.query(Task).order_by(Task.id):
            w.writerow([t.code, fmt(t.created_at), t.assigned_by, BY_KEY.get(t.agent, {}).get("name", t.agent), t.title,
                        t.priority, t.status, t.output_link or (t.output or "")[:300], fmt(t.completed_at),
                        fmt(t.deadline), t.blocked_reason])
    return buf.getvalue()


def _latin(s):
    return str(s).encode("latin-1", "replace").decode("latin-1")


def pdf_export(db, period="daily"):
    from fpdf import FPDF
    s = metrics.agency_summary(db, period)
    sa, ct = s["sales"], s["content"]
    pdf = FPDF()
    pdf.set_auto_page_break(True, 15)
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 16)
    pdf.cell(0, 10, _latin(f"LocalLift AI - {period.title()} Agency Report"), new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 10)
    pdf.cell(0, 6, _latin(f"Period since {s['since']} | generated {s['generated']}"), new_x="LMARGIN", new_y="NEXT")

    def section(title, rows):
        pdf.ln(3)
        pdf.set_font("Helvetica", "B", 12)
        pdf.cell(0, 8, title, new_x="LMARGIN", new_y="NEXT")
        pdf.set_font("Helvetica", "", 10)
        for k, v in rows:
            pdf.cell(110, 7, _latin(k), border=1)
            pdf.cell(80, 7, _latin(v), border=1, new_x="LMARGIN", new_y="NEXT")

    section("Sales", [("Leads generated (local / international)", f"{sa['leads']} ({sa['leads_local']} / {sa['leads_intl']})"),
                      ("Proposals prepared", sa["researched"]), ("Proposals sent by Project Manager", sa["proposals_sent"]),
                      ("Client answers YES / NO", f"{sa['yes']} / {sa['no']}"), ("Waiting for answer", sa["waiting"]),
                      ("Clients onboarded", sa["clients_onboarded"])])
    section("Content", [("Posts written", ct["post"]), ("Graphics made", ct["graphic"]), ("Videos made", ct["video"]),
                        ("Trend reports", ct["trend_reports"]), ("Delivered to clients", ct["delivered"])])
    section("Tasks", [("Created", s["tasks_created"]), ("Completed", s["tasks_completed"]),
                      ("In progress / queued / blocked (now)", f"{s['in_progress']} / {s['queued']} / {s['blocked']}")])
    pdf.ln(3)
    pdf.set_font("Helvetica", "B", 12)
    pdf.cell(0, 8, "Per employee", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "B", 9)
    widths = [62, 18, 18, 22, 70]
    for h, wd in zip(["Employee", "Done", "Pending", "Avg min", "KPI"], widths):
        pdf.cell(wd, 7, h, border=1)
    pdf.ln()
    pdf.set_font("Helvetica", "", 9)
    for e in s["employees"]:
        for v, wd in zip([f"{e['name']} ({e['title'][:26]})", e["completed"], e["pending"], e["avg_minutes"] or "-",
                          f"{e['kpi_label']}: {e['kpi_value']}"], widths):
            pdf.cell(wd, 7, _latin(v)[:48], border=1)
        pdf.ln()
    since = day_start_utc() if period == "daily" else day_start_utc(local_today() - timedelta(days=6))
    pdf.ln(3)
    pdf.set_font("Helvetica", "B", 12)
    pdf.cell(0, 8, "Leads", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 9)
    for l in db.query(SalesLead).filter(SalesLead.created_at >= since).order_by(SalesLead.id).limit(50):
        pdf.multi_cell(0, 5, _latin(f"- @{l.handle} | {l.company} | {l.industry} | {l.followers or '?'} followers | "
                                    f"{l.region} | {l.stage}"), new_x="LMARGIN", new_y="NEXT")
    return bytes(pdf.output())
