"""LocalLift AI — public site, proposal pages, client portal, Boss Command Center and cron API."""
import hmac
import json
import secrets
from datetime import datetime, timedelta
from pathlib import Path

from fastapi import FastAPI, Request, Form, BackgroundTasks
from fastapi.responses import HTMLResponse, RedirectResponse, JSONResponse, Response
from fastapi.templating import Jinja2Templates
from starlette.concurrency import run_in_threadpool
from starlette.middleware.sessions import SessionMiddleware

from . import config, metrics, chat, exports, llm, engine, agents
from .bridges import integrations as ix
from .db import (SessionLocal, init_db, Task, SalesLead, Proposal, Client, Deliverable, TrendReport, ClientMessage,
                 ChatMessage, Activity, Report, fmt, utcnow, local_to_utc, TZ, STATUSES, PRIORITIES, STAGES,
                 day_start_utc, local_today, log)
from .render import graphic_svg
from .team import TEAM, BY_KEY, KEYS, label

app = FastAPI(title="LocalLift AI")
app.add_middleware(SessionMiddleware, secret_key=config.SECRET_KEY, max_age=60 * 60 * 24 * 7, https_only=False)
templates = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))


def _loads(s):
    try:
        return json.loads(s) if s else {}
    except Exception:
        return {}


templates.env.globals.update(fmt=fmt, BY_KEY=BY_KEY, TEAM=TEAM, config=config, label=label)
templates.env.filters["loads"] = _loads


@app.on_event("startup")
def startup():
    init_db()
    engine.start_background_loop()


def render(request, name, **ctx):
    return templates.TemplateResponse(request, name, ctx)


def is_boss(request):
    return request.session.get("boss") is True


def guard(request):
    return None if is_boss(request) else RedirectResponse("/login", status_code=303)


# ======================= Public site =======================
@app.get("/", response_class=HTMLResponse)
def home(request: Request):
    db = SessionLocal()
    try:
        work = db.query(Deliverable).filter(Deliverable.kind == "graphic").order_by(Deliverable.id.desc()).limit(6).all()
        return render(request, "public_home.html", work=work, sent=request.query_params.get("sent"))
    finally:
        db.close()


@app.head("/")
def home_head():
    return Response(status_code=200)


@app.post("/contact")
def contact(name: str = Form(...), email: str = Form(...), company: str = Form(""), instagram: str = Form(""),
            industry: str = Form(""), message: str = Form("")):
    """Inbound lead: goes straight into the sales pipeline for the Closer."""
    db = SessionLocal()
    try:
        handle = instagram.strip().lstrip("@").split("/")[-1] or (company or name).lower().replace(" ", "")
        lead = SalesLead(platform="Website", handle=handle[:110], name=name[:290], company=(company or name)[:290],
                         account_type="Business", industry=(industry or "Local business")[:110], email=email[:190],
                         bio=message[:2000], location=config.LOCAL_CITY, region="Local", source="Website contact form",
                         profile_url=f"https://www.instagram.com/{handle}/" if instagram else "")
        db.add(lead)
        db.commit()
        ix.sheet_lead_upsert_async(lead.id)
        agents.new_task(db, "closer", f"Inbound lead: research @{lead.handle} and prepare proposal",
                        f"Website enquiry from {name} ({email}): {message}", priority="High", by="Website (contact form)",
                        lead_id=lead.id, run_after=5)
        log(db, "scout", f"Inbound lead from website: {lead.company}")
    finally:
        db.close()
    return RedirectResponse("/?sent=1#contact", status_code=303)


@app.get("/healthz")
def healthz():
    return {"ok": True, "time": utcnow().isoformat()}


# ---------- Proposal page (YES / NO) ----------
@app.get("/p/{token}", response_class=HTMLResponse)
def proposal_page(request: Request, token: str):
    db = SessionLocal()
    try:
        p = db.query(Proposal).filter(Proposal.token == token).first()
        if not p:
            return HTMLResponse("Proposal not found", status_code=404)
        if not p.viewed_at and not is_boss(request):
            p.viewed_at = utcnow()
            db.commit()
        lead = db.get(SalesLead, p.lead_id)
        samples = db.query(Deliverable).filter(Deliverable.lead_id == p.lead_id).order_by(Deliverable.id).all()
        return render(request, "public_proposal.html", p=p, lead=lead, samples=samples, audit=_loads(p.audit),
                      research=_loads(lead.research_json if lead else ""))
    finally:
        db.close()


@app.post("/p/{token}/respond")
def proposal_respond(token: str, answer: str = Form(...), note: str = Form("")):
    db = SessionLocal()
    try:
        p = db.query(Proposal).filter(Proposal.token == token).first()
        if not p or p.status in ("Accepted", "Declined"):
            return RedirectResponse(f"/p/{token}", status_code=303)
        lead = db.get(SalesLead, p.lead_id)
        p.status = "Accepted" if answer == "yes" else "Declined"
        p.responded_at, p.response_note = utcnow(), note[:1000]
        if p.status == "Declined" and lead:
            lead.stage = "Declined"
        elif lead:
            lead.stage = "Accepted"
        db.commit()
        if lead:
            ix.sheet_lead_upsert_async(lead.id)
        log(db, "closer", f"Proposal #{p.id} — client @{lead.handle if lead else '?'} said "
                          f"{'YES ✅' if p.status == 'Accepted' else 'NO ❌'} {note[:80]}", "flag" if p.status == "Accepted" else "info")
        if p.status == "Accepted":
            agents.new_task(db, "haven", f"Onboard new client @{lead.handle if lead else ''} (said YES)",
                            "Create the client's portal login, email it, move samples to their portal.", priority="Urgent",
                            by="Client (proposal YES)", lead_id=p.lead_id, run_after=3)
    finally:
        db.close()
    return RedirectResponse(f"/p/{token}?answered=1", status_code=303)


# ---------- Content viewer (graphics / videos / posts) ----------
@app.get("/g/{did}.svg")
def graphic(did: int):
    db = SessionLocal()
    try:
        d = db.get(Deliverable, did)
        if not d or d.kind != "graphic":
            return Response(status_code=404)
        return Response(graphic_svg(_loads(d.spec_json)), media_type="image/svg+xml",
                        headers={"Cache-Control": "public, max-age=3600"})
    finally:
        db.close()


@app.get("/content/{did}", response_class=HTMLResponse)
def content_view(request: Request, did: int):
    db = SessionLocal()
    try:
        d = db.get(Deliverable, did)
        if not d:
            return HTMLResponse("Not found", status_code=404)
        c = db.get(Client, d.client_id) if d.client_id else None
        l = db.get(SalesLead, d.lead_id) if d.lead_id else None
        return render(request, "public_content.html", d=d, spec=_loads(d.spec_json), client=c, lead=l)
    finally:
        db.close()


# ======================= Client portal =======================
def current_client(request, db):
    cid = request.session.get("client_id")
    return db.get(Client, cid) if cid else None


@app.get("/client/login", response_class=HTMLResponse)
def client_login_page(request: Request):
    return render(request, "client_login.html", error=None)


@app.post("/client/login")
def client_login(request: Request, email: str = Form(...), password: str = Form(...)):
    db = SessionLocal()
    try:
        c = db.query(Client).filter(Client.email == email.strip().lower()).first()
        if c and agents.check_password(password, c.password_hash):
            request.session["client_id"] = c.id
            c.last_login_at = utcnow()
            db.commit()
            return RedirectResponse("/client", status_code=303)
        return render(request, "client_login.html", error="Wrong email or password")
    finally:
        db.close()


@app.get("/client/logout")
def client_logout(request: Request):
    request.session.pop("client_id", None)
    return RedirectResponse("/client/login", status_code=303)


@app.get("/client", response_class=HTMLResponse)
def client_home(request: Request):
    db = SessionLocal()
    try:
        c = current_client(request, db)
        if not c:
            return RedirectResponse("/client/login", status_code=303)
        items = db.query(Deliverable).filter(Deliverable.client_id == c.id,
                                             Deliverable.status.in_(["Delivered", "Approved", "Changes requested"])) \
            .order_by(Deliverable.id.desc()).all()
        in_work = db.query(Task).filter(Task.client_id == c.id, Task.status.in_(["Queued", "In Progress"])).count()
        msgs = db.query(ClientMessage).filter(ClientMessage.client_id == c.id).order_by(ClientMessage.id).all()
        trend = agents.latest_trend(db, c.industry)
        return render(request, "client_portal.html", c=c, items=items, in_work=in_work, msgs=msgs, trend=trend)
    finally:
        db.close()


@app.post("/client/feedback/{did}")
def client_feedback(request: Request, did: int, action: str = Form(...), feedback: str = Form("")):
    db = SessionLocal()
    try:
        c = current_client(request, db)
        d = db.get(Deliverable, did)
        if not c or not d or d.client_id != c.id:
            return RedirectResponse("/client/login", status_code=303)
        d.status = "Approved" if action == "approve" else "Changes requested"
        d.feedback = feedback[:2000]
        db.commit()
        if action != "approve":
            agent = {"post": "quill", "graphic": "pixel", "video": "reel"}.get(d.kind, "quill")
            agents.new_task(db, agent, f"Revise {d.kind} #{d.id} for {c.company}", f"Client feedback: {feedback}",
                            priority="High", by=f"Client ({c.company})", client_id=c.id, run_after=5)
        log(db, "haven", f"{c.company} {'approved' if action == 'approve' else 'requested changes to'} {d.kind} #{d.id}")
    finally:
        db.close()
    return RedirectResponse("/client#content", status_code=303)


@app.post("/client/message")
def client_message(request: Request, message: str = Form(...)):
    db = SessionLocal()
    try:
        c = current_client(request, db)
        if not c:
            return RedirectResponse("/client/login", status_code=303)
        db.add(ClientMessage(client_id=c.id, sender="client", content=message[:3000]))
        db.commit()
        agents.new_task(db, "haven", f"Answer message from {c.company}", message[:300], priority="High",
                        by=f"Client ({c.company})", client_id=c.id, run_after=4)
    finally:
        db.close()
    return RedirectResponse("/client#messages", status_code=303)


# ======================= Boss auth =======================
@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request):
    return render(request, "login.html", error=None)


@app.post("/login")
def login(request: Request, username: str = Form(...), password: str = Form(...)):
    if hmac.compare_digest(username, config.BOSS_USERNAME) and hmac.compare_digest(password, config.BOSS_PASSWORD):
        request.session["boss"] = True
        return RedirectResponse("/boss", status_code=303)
    return render(request, "login.html", error="Wrong username or password")


@app.get("/logout")
def logout(request: Request):
    request.session.pop("boss", None)
    return RedirectResponse("/login", status_code=303)


# ======================= Boss Command Center =======================
@app.get("/boss", response_class=HTMLResponse)
def boss_home(request: Request):
    if (r := guard(request)):
        return r
    db = SessionLocal()
    try:
        return render(request, "boss_home.html", active="home", summary=metrics.agency_summary(db, "daily"),
                      total=metrics.sales_stats(db, datetime(2000, 1, 1)), stages=metrics.stage_counts(db),
                      counts=metrics.status_counts(db),
                      activity=db.query(Activity).order_by(Activity.id.desc()).limit(30).all(),
                      responses=db.query(Proposal).filter(Proposal.status.in_(["Accepted", "Declined"]))
                      .order_by(Proposal.responded_at.desc()).limit(8).all(),
                      leads_by_id={l.id: l for l in db.query(SalesLead).order_by(SalesLead.id.desc()).limit(400)})
    finally:
        db.close()


@app.get("/boss/pipeline", response_class=HTMLResponse)
def boss_pipeline(request: Request, stage: str = "", region: str = ""):
    if (r := guard(request)):
        return r
    db = SessionLocal()
    try:
        q = db.query(SalesLead)
        if stage:
            q = q.filter(SalesLead.stage == stage)
        if region:
            q = q.filter(SalesLead.region == region)
        leads = q.order_by(SalesLead.id.desc()).limit(400).all()
        props = {}
        for p in db.query(Proposal).order_by(Proposal.id).all():
            props[p.lead_id] = p
        return render(request, "boss_pipeline.html", active="pipeline", leads=leads, props=props,
                      stages=metrics.stage_counts(db), STAGES=STAGES, f={"stage": stage, "region": region},
                      today=metrics.sales_stats(db, day_start_utc()), total=metrics.sales_stats(db, datetime(2000, 1, 1)))
    finally:
        db.close()


@app.get("/boss/leads/{lid}", response_class=HTMLResponse)
def boss_lead(request: Request, lid: int):
    if (r := guard(request)):
        return r
    db = SessionLocal()
    try:
        l = db.get(SalesLead, lid)
        if not l:
            return RedirectResponse("/boss/pipeline")
        props = db.query(Proposal).filter(Proposal.lead_id == lid).order_by(Proposal.id).all()
        samples = db.query(Deliverable).filter(Deliverable.lead_id == lid).order_by(Deliverable.id).all()
        client = db.query(Client).filter(Client.lead_id == lid).first()
        return render(request, "boss_lead.html", active="pipeline", l=l, props=props, samples=samples, client=client,
                      research=_loads(l.research_json), raw=_loads(l.raw_json))
    finally:
        db.close()


@app.post("/boss/leads/{lid}/action")
def boss_lead_action(request: Request, lid: int, action: str = Form(...)):
    if (r := guard(request)):
        return r
    db = SessionLocal()
    try:
        l = db.get(SalesLead, lid)
        if l:
            if action == "research":
                agents.new_task(db, "closer", f"Research @{l.handle} and prepare proposal", "Requested by Boss.",
                                priority="High", by="Boss", lead_id=l.id, run_after=3)
            elif action == "send":
                agents.new_task(db, "atlas", "Review and send ready proposals", f"Boss asked to send @{l.handle}'s proposal.",
                                priority="High", by="Boss", run_after=3)
            elif action in ("yes", "no"):  # Boss records an answer received by phone/DM
                p = db.query(Proposal).filter(Proposal.lead_id == lid).order_by(Proposal.id.desc()).first()
                if p and p.status not in ("Accepted", "Declined"):
                    p.status, p.responded_at = ("Accepted" if action == "yes" else "Declined"), utcnow()
                    p.response_note = "Recorded by Boss"
                    l.stage = "Accepted" if action == "yes" else "Declined"
                    db.commit()
                    ix.sheet_lead_upsert_async(l.id)
                    if action == "yes":
                        agents.new_task(db, "haven", f"Onboard new client @{l.handle} (said YES)", "Recorded by Boss.",
                                        priority="Urgent", by="Boss", lead_id=l.id, run_after=3)
    finally:
        db.close()
    return RedirectResponse(f"/boss/leads/{lid}", status_code=303)


@app.get("/boss/clients", response_class=HTMLResponse)
def boss_clients(request: Request):
    if (r := guard(request)):
        return r
    db = SessionLocal()
    try:
        clients = db.query(Client).order_by(Client.id.desc()).all()
        counts = {c.id: {k: db.query(Deliverable).filter(Deliverable.client_id == c.id, Deliverable.kind == k).count()
                         for k in ("post", "graphic", "video")} for c in clients}
        return render(request, "boss_clients.html", active="clients", clients=clients, counts=counts,
                      new_pw=request.session.pop("new_pw", None))
    finally:
        db.close()


@app.post("/boss/clients/new")
def boss_client_new(request: Request, company: str = Form(...), email: str = Form(...), industry: str = Form(""),
                    handle: str = Form("")):
    """Boss: 'this is a new client' — create, onboard and start production in one step."""
    if (r := guard(request)):
        return r
    db = SessionLocal()
    try:
        email = email.strip().lower()
        if db.query(Client).filter(Client.email == email).first():
            return RedirectResponse("/boss/clients", status_code=303)
        pw = secrets.token_urlsafe(7)
        c = Client(name=company, company=company, email=email, industry=industry or "Local business",
                   handle=handle.lstrip("@"), password_hash=agents.hash_password(pw), status="Active", onboarded_at=utcnow())
        db.add(c)
        db.commit()
        request.session["new_pw"] = {"company": c.company, "email": c.email, "password": pw}
        log(db, "haven", f"Boss added new client {c.company}; portal login created")
        agents.new_task(db, "atlas", f"Kick off new client: {c.company}", "Added by Boss in the Command Center.",
                        priority="High", by="Boss", client_id=c.id, run_after=4)
    finally:
        db.close()
    return RedirectResponse("/boss/clients", status_code=303)


@app.post("/boss/clients/{cid}/reset")
def boss_client_reset(request: Request, cid: int):
    if (r := guard(request)):
        return r
    db = SessionLocal()
    try:
        c = db.get(Client, cid)
        if c:
            pw = secrets.token_urlsafe(7)
            c.password_hash = agents.hash_password(pw)
            db.commit()
            request.session["new_pw"] = {"company": c.company, "email": c.email, "password": pw}
    finally:
        db.close()
    return RedirectResponse("/boss/clients", status_code=303)


@app.get("/boss/command", response_class=HTMLResponse)
def boss_command(request: Request):
    if (r := guard(request)):
        return r
    db = SessionLocal()
    try:
        return render(request, "boss_command.html", active="command", clients=db.query(Client).order_by(Client.company).all(),
                      prospects=db.query(SalesLead).filter(SalesLead.stage.in_(["Researched", "Proposal Ready",
                                                                                "Proposal Sent"])).order_by(SalesLead.id.desc()).limit(50).all(),
                      done=request.query_params.get("done"))
    finally:
        db.close()


@app.post("/boss/command")
def boss_command_send(request: Request, target: str = Form(...), brief: str = Form(""), posts: int = Form(0),
                      graphics: int = Form(0), videos: int = Form(0), trend: str = Form("")):
    """'This is a new client, make something and send it' — creates the work for the content team."""
    if (r := guard(request)):
        return r
    db = SessionLocal()
    try:
        client_id = lead_id = None
        if target.startswith("c"):
            client_id = int(target[1:])
        elif target.startswith("l"):
            lead_id = int(target[1:])
        made = []
        delay = 5
        if trend:
            ind = (db.get(Client, client_id).industry if client_id else db.get(SalesLead, lead_id).industry if lead_id else "")
            made.append(agents.new_task(db, "nova", f"Trend report: {ind or 'industry'}", brief, priority="High", by="Boss",
                                        client_id=client_id, lead_id=lead_id, run_after=delay))
            delay += 40
        for agent, n, word in (("quill", posts, "posts"), ("pixel", graphics, "graphics"), ("reel", videos, "videos")):
            n = max(0, min(5, int(n or 0)))
            if n:
                made.append(agents.new_task(db, agent, f"Make {n} {word}" + (f": {brief[:120]}" if brief else ""), brief,
                                            priority="High", by="Boss (Command Center)", client_id=client_id,
                                            lead_id=lead_id, run_after=delay))
                delay += 35
        log(db, "atlas", f"Boss command: {len(made)} task(s) created " + ", ".join(t.code for t in made))
    finally:
        db.close()
    return RedirectResponse("/boss/command?done=1", status_code=303)


@app.get("/boss/content", response_class=HTMLResponse)
def boss_content(request: Request, kind: str = "", client: str = ""):
    if (r := guard(request)):
        return r
    db = SessionLocal()
    try:
        q = db.query(Deliverable)
        if kind:
            q = q.filter(Deliverable.kind == kind)
        if client.isdigit():
            q = q.filter(Deliverable.client_id == int(client))
        items = q.order_by(Deliverable.id.desc()).limit(200).all()
        clients = {c.id: c for c in db.query(Client).all()}
        leads = {l.id: l for l in db.query(SalesLead).filter(SalesLead.id.in_([i.lead_id for i in items if i.lead_id])).all()} \
            if items else {}
        return render(request, "boss_content.html", active="content", items=items, clients=clients, leads=leads, kind=kind,
                      stats=metrics.content_stats(db, day_start_utc()))
    finally:
        db.close()


@app.get("/boss/trends", response_class=HTMLResponse)
def boss_trends(request: Request):
    if (r := guard(request)):
        return r
    db = SessionLocal()
    try:
        return render(request, "boss_trends.html", active="trends",
                      reports=db.query(TrendReport).order_by(TrendReport.id.desc()).limit(50).all())
    finally:
        db.close()


@app.get("/boss/employees", response_class=HTMLResponse)
def boss_employees(request: Request):
    if (r := guard(request)):
        return r
    db = SessionLocal()
    try:
        return render(request, "boss_employees.html", active="employees", stats=metrics.all_employee_stats(db))
    finally:
        db.close()


@app.get("/boss/board", response_class=HTMLResponse)
def boss_board(request: Request, agent: str = "", status: str = "", priority: str = "", day: str = ""):
    if (r := guard(request)):
        return r
    db = SessionLocal()
    try:
        q = db.query(Task)
        if agent:
            q = q.filter(Task.agent == agent)
        if status:
            q = q.filter(Task.status == status)
        if priority:
            q = q.filter(Task.priority == priority)
        if day:
            try:
                d = datetime.strptime(day, "%Y-%m-%d").date()
                q = q.filter(Task.created_at >= day_start_utc(d), Task.created_at < day_start_utc(d + timedelta(days=1)))
            except ValueError:
                pass
        tasks = q.order_by(Task.id.desc()).limit(300).all()
        columns = {s: [t for t in tasks if t.status == s] for s in STATUSES}
        return render(request, "boss_board.html", active="board", tasks=tasks, columns=columns,
                      f={"agent": agent, "status": status, "priority": priority, "day": day},
                      STATUSES=STATUSES, PRIORITIES=PRIORITIES, view=request.query_params.get("view", "kanban"))
    finally:
        db.close()


@app.get("/boss/tasks/{tid}", response_class=HTMLResponse)
def boss_task(request: Request, tid: int):
    if (r := guard(request)):
        return r
    db = SessionLocal()
    try:
        t = db.get(Task, tid)
        if not t:
            return RedirectResponse("/boss/board")
        council = _loads(t.council_json) or None
        children = db.query(Task).filter(Task.parent_id == t.id).all()
        made = db.query(Deliverable).filter(Deliverable.task_id == t.id).all()
        client = db.get(Client, t.client_id) if t.client_id else None
        return render(request, "boss_task.html", active="board", t=t, council=council, children=children, made=made,
                      client=client)
    finally:
        db.close()


@app.post("/boss/tasks/{tid}/retry")
def boss_task_retry(request: Request, tid: int):
    if (r := guard(request)):
        return r
    db = SessionLocal()
    try:
        t = db.get(Task, tid)
        if t and t.status in ("Blocked", "Completed"):
            t.status, t.blocked_reason, t.started_at, t.completed_at = "Queued", "", None, None
            db.commit()
            ix.sheet_upsert_async(t.id)
            engine.process_task_later(t.id, 3)
    finally:
        db.close()
    return RedirectResponse(f"/boss/tasks/{tid}", status_code=303)


@app.get("/boss/assign", response_class=HTMLResponse)
def assign_page(request: Request):
    if (r := guard(request)):
        return r
    db = SessionLocal()
    try:
        return render(request, "boss_assign.html", active="assign", PRIORITIES=PRIORITIES,
                      preset=request.query_params.get("agent", "atlas"), clients=db.query(Client).all())
    finally:
        db.close()


@app.post("/boss/assign")
def assign(request: Request, title: str = Form(...), description: str = Form(""), agent: str = Form(...),
           priority: str = Form("Medium"), deadline: str = Form(""), client_id: str = Form("")):
    if (r := guard(request)):
        return r
    db = SessionLocal()
    try:
        dl = None
        if deadline:
            try:
                dl = local_to_utc(datetime.strptime(deadline, "%Y-%m-%dT%H:%M").replace(tzinfo=TZ))
            except ValueError:
                dl = None
        t = Task(assigned_by="Boss", agent=agent if agent in KEYS else "atlas", title=title[:290],
                 description=description[:5000], priority=priority if priority in PRIORITIES else "Medium", deadline=dl,
                 client_id=int(client_id) if client_id.isdigit() else None)
        db.add(t)
        db.commit()
        ix.sheet_upsert_async(t.id)
        engine.process_task_later(t.id, 6)
        log(db, t.agent, f"Boss assigned {t.code}: {t.title}")
        return RedirectResponse(f"/boss/tasks/{t.id}", status_code=303)
    finally:
        db.close()


@app.get("/boss/reports", response_class=HTMLResponse)
def boss_reports(request: Request):
    if (r := guard(request)):
        return r
    db = SessionLocal()
    try:
        return render(request, "boss_reports.html", active="reports",
                      daily=metrics.agency_summary(db, "daily"), weekly=metrics.agency_summary(db, "weekly"),
                      series=metrics.daily_series(db, 7), stages=metrics.stage_counts(db),
                      leads=metrics.leads_today(db),
                      weekly_stats=metrics.all_employee_stats(db, day_start_utc(local_today() - timedelta(days=6))))
    finally:
        db.close()


@app.get("/boss/reports/export.csv")
def export_csv(request: Request, kind: str = "tasks"):
    if (r := guard(request)):
        return r
    db = SessionLocal()
    try:
        data = exports.csv_export(db, kind)
    finally:
        db.close()
    return Response(data, media_type="text/csv",
                    headers={"Content-Disposition": f"attachment; filename=locallift_{kind}_{local_today()}.csv"})


@app.get("/boss/reports/export.pdf")
def export_pdf(request: Request, period: str = "daily"):
    if (r := guard(request)):
        return r
    db = SessionLocal()
    try:
        data = exports.pdf_export(db, "weekly" if period == "weekly" else "daily")
    finally:
        db.close()
    return Response(data, media_type="application/pdf",
                    headers={"Content-Disposition": f"attachment; filename=locallift_{period}_report_{local_today()}.pdf"})


@app.get("/boss/chat", response_class=HTMLResponse)
@app.get("/boss/chat/{thread}", response_class=HTMLResponse)
def chat_page(request: Request, thread: str = "atlas"):
    if (r := guard(request)):
        return r
    thread = thread if thread in KEYS else "atlas"
    db = SessionLocal()
    try:
        msgs = db.query(ChatMessage).filter(ChatMessage.thread == thread).order_by(ChatMessage.id).limit(300).all()
        return render(request, "boss_chat.html", active="chat", thread=thread, msgs=msgs)
    finally:
        db.close()


@app.post("/boss/chat/{thread}")
async def chat_send(request: Request, thread: str):
    if not is_boss(request):
        return JSONResponse({"error": "login required"}, status_code=401)
    form = await request.form()
    msg = (form.get("message") or "").strip()
    if not msg:
        return JSONResponse({"reply": ""})
    db = SessionLocal()
    try:
        reply = await run_in_threadpool(chat.handle, db, thread if thread in KEYS else "atlas", msg)
    finally:
        db.close()
    return JSONResponse({"reply": reply})


@app.get("/boss/system", response_class=HTMLResponse)
def boss_system(request: Request, test: str = ""):
    if (r := guard(request)):
        return r
    llm_health = llm.health() if test == "llm" else None
    sheet = None
    if test == "sheet":
        try:
            ix._apps_script({"action": "ping"})
            sheet = "OK — Apps Script reachable"
        except Exception as e:
            sheet = f"FAIL — {e}"
    return render(request, "boss_system.html", active="system", integrations=config.integration_status(),
                  llm_health=llm_health, sheet=sheet, stats=llm.STATS, router="litellm" if llm._litellm else "direct-http")


@app.post("/boss/run-now")
def run_now(request: Request, background: BackgroundTasks):
    if (r := guard(request)):
        return r
    background.add_task(engine.tick)
    return RedirectResponse("/boss/board", status_code=303)


@app.post("/boss/send-email-now")
def send_email_now(request: Request):
    if (r := guard(request)):
        return r
    db = SessionLocal()
    try:
        res = engine.maybe_send_daily_email(db, force=True)
    finally:
        db.close()
    return RedirectResponse(f"/boss/system?email={res}", status_code=303)


@app.post("/boss/sync-leads-sheet")
def sync_leads_sheet(request: Request, background: BackgroundTasks):
    if (r := guard(request)):
        return r

    def run():
        db = SessionLocal()
        try:
            for l in db.query(SalesLead).order_by(SalesLead.id).all():
                p = db.query(Proposal).filter(Proposal.lead_id == l.id).order_by(Proposal.id.desc()).first()
                ix.sheet_lead_upsert(l, p)
        finally:
            db.close()
    background.add_task(run)
    return RedirectResponse("/boss/system?email=leads-sheet-sync-started", status_code=303)


# ======================= Cron API (GitHub Actions heartbeat) =======================
def _cron_ok(key):
    return hmac.compare_digest(key or "", config.CRON_SECRET)


@app.get("/api/cron/tick")
@app.post("/api/cron/tick")
def cron_tick(key: str = ""):
    if not _cron_ok(key):
        return JSONResponse({"error": "bad key"}, status_code=403)
    engine.tick_async()
    return {"ok": True, "started": utcnow().isoformat()}


@app.get("/api/cron/daily-email")
def cron_daily(key: str = "", force: int = 0):
    if not _cron_ok(key):
        return JSONResponse({"error": "bad key"}, status_code=403)
    db = SessionLocal()
    try:
        return {"result": engine.maybe_send_daily_email(db, force=bool(force))}
    finally:
        db.close()
