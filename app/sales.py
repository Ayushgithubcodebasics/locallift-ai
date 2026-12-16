"""Only an authenticated Boss POST may dispatch an individual reviewed offer."""

import base64
import hashlib
import json
import re
import secrets
from datetime import timedelta
from html import escape
from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import RedirectResponse, Response
from . import agents, config, plans
from .db import (
    SessionLocal,
    SalesLead,
    Proposal,
    Client,
    Deliverable,
    utcnow,
    set_setting,
    local_today,
)
from .plans import Offer, Purchase, prices
from .packet import packet
from .bridges import integrations as ix

router = APIRouter()


def render(*a, **kw):
    from .main import render as view

    return view(*a, **kw)


def back(url):
    return RedirectResponse(url, 303)


def boss(req):
    if not req.session.get("boss"):
        raise HTTPException(403, "Boss access required")


def check(value, error):
    if not value:
        raise HTTPException(409, error)


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def offer_for(db, p, l):
    o = db.get(Offer, p.id)
    if not o:
        d = db.query(Deliverable).filter_by(proposal_id=p.id, kind="graphic").first()
        o = Offer(
            id=p.id,
            address=l.email or "",
            caption=(d.body if d else "") or "",
            prices=json.dumps(prices(db)),
            reference=secrets.token_hex(16),
        )
        db.add(o)
        db.flush()
    return o


def quote(p, o):
    p.package = "Studio · 5 graphics + 5 captions weekly"
    p.price = f"EUR {json.loads(o.prices)['1'] / 100:.2f} for 1 month"


@router.get("/boss/offers/{pid}")
def editor(request: Request, pid: int):
    boss(request)
    with SessionLocal() as db:
        p = db.get(Proposal, pid)
        check(p, "Proposal unavailable")
        l = db.get(SalesLead, p.lead_id)
        o = db.get(Offer, pid)
        d = db.query(Deliverable).filter_by(proposal_id=pid, kind="graphic").first()
        return render(
            request,
            "review.html",
            active="pipeline",
            p=p,
            l=l,
            o=o,
            d=d,
            rates=prices(db, o),
            notice=request.session.pop("notice", ""),
            live=config.PROPOSAL_MODE == "live",
        )


@router.post("/boss/rates")
async def rates(request: Request):
    boss(request)
    form = await request.form()
    with SessionLocal() as db:
        set_setting(db, "prices_v3", json.dumps(read_rates(form)))
    return back("/boss/clients")


def read_rates(form):
    from decimal import Decimal

    out = {}
    for m in plans.TERMS:
        s = form.get("eur" + str(m), "")
        check(
            re.fullmatch(r"[0-9]{1,6}(?:[.][0-9]{1,2})?", s) and Decimal(s) > 0,
            "Invalid EUR total",
        )
        out[m] = int(Decimal(s) * 100)
    return out


@router.post("/boss/offers/{pid}/edit")
async def save(request: Request, pid: int):
    boss(request)
    f = await request.form()
    with SessionLocal() as db:
        p = db.query(Proposal).filter_by(id=pid).with_for_update().first()
        check(p and p.status == "Ready", "Only drafts can be edited")
        l = db.get(SalesLead, p.lead_id)
        o = offer_for(db, p, l)
        addr = f.get("address", "").strip().lower()
        check(
            not addr
            or len(addr) <= 200
            and re.fullmatch(r"[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}", addr),
            "Enter one valid client email",
        )
        if addr:
            l.email = addr
        o.address = addr
        p.title, p.body, o.caption = [
            f[k].strip() for k in ("title", "body", "caption")
        ]
        check(
            0 < len(p.title) <= 300
            and not re.search(r"[\r\n]", p.title)
            and 0 < len(p.body) <= 6000
            and 0 < len(o.caption) <= 2000,
            "Check title, message and caption lengths",
        )
        audit = json.loads(p.audit or "{}")
        audit["summary"] = f["summary"].strip()[:1800]
        audit["opportunities"] = [
            v.strip() for v in f["ideas"].splitlines() if v.strip()
        ][:3]
        p.audit = json.dumps(audit)
        sample = db.query(Deliverable).filter_by(proposal_id=p.id, kind="post").first()
        if sample:
            sample.body = o.caption
        art = db.query(Deliverable).filter_by(proposal_id=p.id, kind="graphic").first()
        if art:
            spec = json.loads(art.spec_json)
            for name in ("headline", "subline", "cta"):
                if name in f:
                    spec[name] = f[name].strip()[:200]
            check(spec.get("headline"), "The graphic needs a headline")
            spec["caption"] = o.caption
            art.spec_json = json.dumps(spec)
            art.body = o.caption
            art.title = str(spec["headline"])[:290]
            if sample:
                sample.title = art.title + " · Caption"
                sample.spec_json = json.dumps(
                    dict(
                        caption=o.caption,
                        format="Single image",
                        image_idea=art.title,
                        best_time="Choose a time based on account insights",
                    )
                )
        o.prices = json.dumps(read_rates(f))
        quote(p, o)
        o.reference = secrets.token_hex(16)
        db.commit()
        ix.sheet_lead_upsert_async(l.id)
        request.session["notice"] = (
            "Saved. Review the PDF and recipient before sending."
        )
    return back(f"/boss/offers/{pid}")


@router.get("/proposal/{token}.pdf")
def pdf(request: Request, token: str):
    with SessionLocal() as db:
        p = db.query(Proposal).filter_by(token=token).first()
        if not p or (not p.sent_at and not request.session.get("boss")):
            raise HTTPException(404)
        return Response(
            packet(db, p, db.get(SalesLead, p.lead_id), db.get(Offer, p.id)),
            media_type="application/pdf",
            headers={
                "Cache-Control": "private, no-store",
                "Content-Disposition": f'inline; filename="LocalLift-{p.id}.pdf"',
            },
        )


@router.post("/boss/offers/{pid}/send")
def dispatch(
    request: Request, pid: int, revision: str = Form(...), confirm: str = Form(...)
):
    boss(request)
    with SessionLocal() as db:
        p = db.query(Proposal).filter_by(id=pid).with_for_update().first()
        o = db.get(Offer, pid)
        check(
            p and p.status == "Ready" and o and o.reference == revision and o.address,
            "Save and review this draft first",
        )
        l = db.get(SalesLead, p.lead_id)
        demo = config.PROPOSAL_MODE != "live"
        to = config.BOSS_EMAIL if demo else o.address
        check(
            len(o.address) <= 200
            and re.fullmatch(
                r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}", o.address
            ),
            "Save one valid client email first",
        )
        check(to and confirm == to, "Recipient changed. Review again.")
        data = packet(db, p, l, o)
        if (
            db.query(Proposal)
            .filter_by(id=pid, status="Ready")
            .update({"status": "Sending"})
            != 1
        ):
            raise HTTPException(409)
        db.commit()
        subject = ("[DEMO] " if demo else "") + p.title + f" [LL-{pid}]"
        base = config.PUBLIC_BASE_URL
        html = (
            f"<p>Hello {escape(l.company)},</p><p>{escape(p.body).replace(chr(10), '<br>')}</p>"
            f'<p><a href="{base}/proposal/{p.token}.pdf">Read the full PDF with sample and pricing</a></p>'
            f'<p><a href="{base}/p/{p.token}">Review and accept or decline</a></p>'
            "<p>Questions? Reply to this email. Keep the subject so we can match your reply.</p>"
        )
        try:
            ix._apps_script(
                dict(
                    action="email",
                    to=to,
                    subject=subject,
                    html=html,
                    pdf=base64.b64encode(data).decode(),
                ),
                timeout=60,
            )
        except Exception:
            p.status = "Ready"
            request.session["notice"] = (
                "Mail service did not confirm sending. Check Sent mail before retrying."
            )
        else:
            p.status, p.sent_at, p.sent_to, p.sent_by, p.demo = (
                "Sent",
                utcnow(),
                to,
                "Boss",
                demo,
            )
            l.stage = "Proposal Sent"
            request.session["notice"] = "Mail service accepted the proposal."
        db.commit()
        ix.sheet_lead_upsert_async(l.id)
    return back(f"/boss/offers/{pid}")


def welcome(db, p, l, o):
    if o.registered:
        return
    token = secrets.token_urlsafe(32)
    o.invite_hash = digest(token)
    o.expires = utcnow() + timedelta(days=7)
    o.welcome = "Pending"
    db.commit()
    try:
        check(p.sent_to, "Missing address")
        ix.send_email(
            p.sent_to,
            ("[DEMO] " if p.demo else "") + "Welcome to LocalLift AI",
            f"<p>Welcome, {escape(l.company)}! Choose your password and Studio term.</p>"
            f'<p><a href="{config.PUBLIC_BASE_URL}/register/{token}">Register for your dashboard</a></p>'
            "<p>This single-use link expires in seven days.</p>",
        )
        o.welcome = "Sent"
    except Exception:
        o.welcome = "Unconfirmed — retry"
    db.commit()


def decide(db, p, answer, note):
    check(
        p and p.status in ("Sent", "Responded") and answer in ("yes", "no"),
        "This proposal is not awaiting a decision",
    )
    l = db.get(SalesLead, p.lead_id)
    o = offer_for(db, p, l)
    if not o.address:
        o.address = f"demo-{p.id}@example.org" if p.demo else p.sent_to.lower()
    p.status = l.stage = "Accepted" if answer == "yes" else "Declined"
    p.responded_at, p.response_note = utcnow(), note[:1000]
    db.commit()
    ix.sheet_lead_upsert_async(l.id)
    if answer == "yes":
        welcome(db, p, l, o)


@router.post("/p/{token}/respond")
def respond(token: str, answer: str = Form(...), note: str = Form("")):
    with SessionLocal() as db:
        decide(
            db,
            db.query(Proposal).filter_by(token=token).with_for_update().first(),
            answer,
            note,
        )
    return back("/p/" + token)


@router.post("/boss/offers/{pid}/response")
def record(request: Request, pid: int, answer: str = Form(...), note: str = Form("")):
    boss(request)
    with SessionLocal() as db:
        p = db.query(Proposal).filter_by(id=pid).with_for_update().first()
        check(p and p.sent_at, "Send first")
        o = offer_for(db, p, db.get(SalesLead, p.lead_id))
        if answer == "invite":
            check(
                p.status == "Accepted" and not o.registered, "No pending registration"
            )
            welcome(db, p, db.get(SalesLead, p.lead_id), o)
        elif answer == "reply":
            check(p.status == "Sent" and note.strip(), "Enter the reply first")
            mark_reply(db, p, o, note)
        else:
            decide(db, p, answer, note or "Decision recorded by Boss")
    return back(f"/boss/offers/{pid}")


def mark_reply(db, p, o, note):
    o.reply, o.reply_at = note[:1500], utcnow()
    p.status = "Responded"
    db.get(SalesLead, p.lead_id).stage = "Responded"
    db.commit()
    ix.sheet_lead_upsert_async(p.lead_id)


@router.api_route("/register/{token}", methods=["GET", "POST"])
async def register(request: Request, token: str):
    form = await request.form() if request.method == "POST" else None
    with SessionLocal() as db:
        o = (
            db.query(Offer)
            .filter_by(invite_hash=digest(token))
            .with_for_update()
            .first()
        )
        check(
            o and not o.registered and o.expires > utcnow(),
            "Registration link used or expired. Request a fresh invitation.",
        )
        p = db.get(Proposal, o.id)
        l = db.get(SalesLead, p.lead_id)
        if form is None:
            return render(request, "register.html", o=o, l=l)
        pw = form.get("password", "")
        check(
            10 <= len(pw) <= 128 and pw == form.get("repeat"),
            "Use matching passwords of 10–128 characters",
        )
        check(
            not db.query(Client).filter_by(email=o.address).first(),
            "Already registered. Use client login.",
        )
        c = Client(
            name=l.name,
            company=l.company,
            email=o.address,
            industry=l.industry,
            handle=l.handle,
            lead_id=l.id,
            proposal_id=p.id,
            password_hash=agents.hash_password(pw),
            onboarded_at=utcnow(),
            status="Unpaid",
            plan="Select a plan",
        )
        db.add(c)
        o.registered, o.invite_hash = utcnow(), None
        l.stage = "Onboarded"
        db.commit()
        ix.sheet_lead_upsert_async(l.id)
        request.session["client_id"] = c.id
    return back("/client")


@router.post("/client/checkout")
def checkout(
    request: Request,
    months: int = Form(...),
    method: str = Form(...),
    amount: int = Form(...),
):
    with SessionLocal() as db:
        c = (
            db.query(Client)
            .filter_by(id=request.session.get("client_id"))
            .with_for_update()
            .first()
        )
        check(
            c and months in plans.TERMS and method in ("demo", "manual"),
            "Invalid selection",
        )
        check(
            method != "demo" or config.PROPOSAL_MODE != "live",
            "Simulated checkout is disabled for live outreach",
        )
        order = plans.current(db, c.id)
        check(
            not order
            or (order.end and order.end <= local_today())
            or order.state == "Cancelled",
            "An order already exists",
        )
        cents = prices(
            db,
            db.get(Offer, c.proposal_id)
            if c.proposal_id and (not order or order.state == "Cancelled")
            else None,
        )[months]
        check(amount == cents, "Prices changed. Refresh checkout.")
        order = Purchase(client_id=c.id, months=months, cents=cents, state="Pending")
        db.add(order)
        if method == "demo":
            plans.activate(order, c, "Demo paid")
        db.commit()
        plans.schedule(db)
    return back("/client")


@router.post("/boss/orders/{oid}")
def confirm(request: Request, oid: int, action: str = Form(...)):
    boss(request)
    with SessionLocal() as db:
        order = db.query(Purchase).filter_by(id=oid).with_for_update().first()
        check(
            order and order.state == "Pending" and action in ("confirm", "cancel"),
            "Order no longer pending",
        )
        if action == "confirm":
            plans.activate(order, db.get(Client, order.client_id), "Manual paid")
        else:
            order.state = "Cancelled"
        db.commit()
        plans.schedule(db)
    return back("/boss/clients")
