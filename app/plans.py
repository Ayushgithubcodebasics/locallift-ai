"""Commercial records are additive so historical proposals and tasks survive upgrades."""

import calendar
import json
from datetime import date, timedelta
from sqlalchemy import Column, Integer, String, Text, Date, DateTime, func
from sqlalchemy.exc import IntegrityError
from .db import (
    Base,
    Client,
    Task,
    Proposal,
    Deliverable,
    local_today,
    utcnow,
    get_setting,
)
from .bridges import integrations as ix

TERMS = (1, 3, 6, 12)
DEFAULTS = {1: 9900, 3: 27900, 6: 53400, 12: 99600}


class Offer(Base):
    __tablename__ = "offers"
    id = Column(Integer, primary_key=True, autoincrement=False)  # proposal
    address = Column(String(200))
    prices = Column(Text)
    caption = Column(Text)
    reference = Column(String(64), unique=True)
    reply = Column(Text)
    reply_at = Column(DateTime)
    invite_hash = Column(String(64), unique=True)
    expires = Column(DateTime)
    welcome = Column(String(80))
    registered = Column(DateTime)


class Purchase(Base):
    __tablename__ = "purchases"
    id = Column(Integer, primary_key=True)
    client_id = Column(Integer, index=True)
    months = Column(Integer)
    cents = Column(Integer)
    state = Column(String(30))
    start = Column(Date)
    end = Column(Date)
    paid_at = Column(DateTime)
    created = Column(DateTime, default=utcnow)


class Slot(Base):
    __tablename__ = "production_slots"
    key = Column(String(100), primary_key=True)
    task_id = Column(Integer, unique=True)


def prices(db, offer=None):
    raw = offer.prices if offer and offer.prices else get_setting(db, "prices_v3")
    return {int(k): v for k, v in json.loads(raw).items()} if raw else DEFAULTS.copy()


def current(db, cid):
    return (
        db.query(Purchase).filter_by(client_id=cid).order_by(Purchase.id.desc()).first()
    )


def activate(order, client, method):
    today = local_today()
    y, m = divmod(today.year * 12 + today.month - 1 + order.months, 12)
    order.start, order.end = (
        today,
        date(y, m + 1, min(today.day, calendar.monthrange(y, m + 1)[1])),
    )
    order.state, order.paid_at = method, utcnow()
    client.status, client.plan = "Active", f"Studio · {order.months} month(s)"


def schedule(db):
    # Reconcile missed weekdays after downtime. Unique reservations and tasks commit together.
    today = local_today()
    orders = (
        db.query(Purchase)
        .filter(Purchase.end != None)
        .order_by(Purchase.id.desc())
        .all()
    )
    seen = set()
    for order in orders:
        if order.client_id in seen:
            continue
        seen.add(order.client_id)
        c = db.get(Client, order.client_id)
        if not c or c.status != "Active":
            continue
        if today >= order.end:
            c.status = "Expired"
            db.commit()
            continue
        existing = {
            k for (k,) in db.query(Slot.key).filter(Slot.key.like(f"{order.id}:%"))
        }
        for offset in range((today - order.start).days + 1):
            day = order.start + timedelta(days=offset)
            if day.weekday() >= 5:
                continue
            for agent, kind in [("quill", "caption"), ("pixel", "graphic")]:
                key = f"{order.id}:{day}:{agent}"
                if key in existing:
                    continue
                try:
                    t = Task(
                        agent=agent,
                        assigned_by="Atlas (PM)",
                        client_id=c.id,
                        priority="High",
                        title=f"{day} · {kind} for {c.company}"[:299],
                        description="Create one original piece. Theme: "
                        + [
                            "Start the week",
                            "Behind the scenes",
                            "A practical tip",
                            "Answer a frequent question",
                            "Weekend inspiration",
                        ][day.weekday()],
                        routine_key="studio:" + key,
                    )
                    db.add(t)
                    db.flush()
                    db.add(Slot(key=key, task_id=t.id))
                    db.commit()
                    ix.sheet_upsert_async(t.id)
                except IntegrityError:
                    db.rollback()


def roster(db):
    sent = dict(
        db.query(Proposal.lead_id, func.count())
        .filter(Proposal.sent_at != None)
        .group_by(Proposal.lead_id)
    )
    images = dict(
        db.query(Deliverable.client_id, func.count())
        .filter(Deliverable.kind == "graphic", Deliverable.delivered_at != None)
        .group_by(Deliverable.client_id)
    )
    orders = {p.client_id: p for p in db.query(Purchase).order_by(Purchase.id)}
    return [
        (c, sent.get(c.lead_id, 0), images.get(c.id, 0), orders.get(c.id))
        for c in db.query(Client).order_by(Client.id.desc())
    ]


def retry_production(db):
    """Retry temporary provider failures using the original task and reservation."""
    from .db import Setting

    for task in db.query(Task).filter(
        Task.routine_key.like("studio:%"), Task.status == "Blocked"
    ):
        if not any(
            w in task.blocked_reason.lower()
            for w in ("llm", "429", "timeout", "stalled", "retry generation")
        ):
            continue
        key = f"studio_retry_{task.id}"
        counter = db.get(Setting, key)
        count = int(counter.value) if counter else 0
        if count >= 5 or task.updated_at + timedelta(minutes=5 * (2**count)) > utcnow():
            continue
        if not counter:
            counter = Setting(key=key)
            db.add(counter)
        counter.value = str(count + 1)
        task.status, task.started_at, task.blocked_reason = "Queued", None, ""
        db.commit()
        ix.sheet_upsert_async(task.id)
