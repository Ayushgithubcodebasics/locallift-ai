"""Offline acceptance checks. Run with python test_workflow.py from a fresh process."""

import os, re, secrets, tempfile, base64
from pathlib import Path
from datetime import date
from unittest.mock import patch

tmp = tempfile.TemporaryDirectory()
os.environ.update(
    DATABASE_URL="sqlite:///" + Path(tmp.name, "test.db").as_posix(),
    USE_LITELLM="0",
    BOSS_PASSWORD=secrets.token_urlsafe(),
    BOSS_EMAIL="boss@example.org",
    PROPOSAL_MODE="demo",
    SECRET_KEY=secrets.token_urlsafe(),
)
from fastapi.testclient import TestClient
from app import main, agents, plans, sales, engine, config
from app.db import SessionLocal, init_db, SalesLead, Proposal, Client, Task, Deliverable
from app.bridges import integrations as ix

init_db()
mail = []
ix.sheet_lead_upsert_async = ix.sheet_upsert_async = ix.sheet_upsert = lambda *a: True
ix._apps_script = lambda data, **kw: mail.append(data)
agents.llm.ask_json = lambda system, prompt, **kw: dict(
    summary="Rīga bakery with seasonal breads.",
    opportunities=["Show the morning bake", "Feature rye bread", "Invite pre-orders"],
    title="Morning bake",
    headline="Fresh from the oven",
    subline="Hand-shaped rye loaves",
    cta="Visit today",
    caption="Our rye loaves are ready. Stop by this morning for a warm slice.",
    hashtags=["Riga"],
)
agents.llm.ask = lambda *a, **kw: (
    "We propose a weekly series about the bakers behind your rye loaves. Share the process from early mornings to the first slice. We will deliver five images and captions each week."
)
b = TestClient(main.app)
u = TestClient(main.app)
assert (
    b.post(
        "/login",
        data=dict(username=config.BOSS_USERNAME, password=config.BOSS_PASSWORD),
    ).status_code
    == 200
)
with SessionLocal() as db:
    for i in range(3):
        l = SalesLead(
            company="Rīga Bakery " + str(i),
            handle="bakery" + str(i),
            industry="Bakery",
            location="Rīga",
            email=f"bakery{i}@example.org",
        )
        t = Task(agent="closer", title="Research")
        db.add_all([l, t])
        db.commit()
        p = agents.research_lead(db, l, t)
    assert not mail
    p = db.get(Proposal, 1)
    token = p.token
    graphic = db.query(Deliverable).filter_by(proposal_id=1, kind="graphic").one()
    assert u.get(f"/art/{graphic.id}.png").status_code == 404
    assert u.get("/p/" + token).status_code == 404
    assert u.post("/p/" + token + "/respond", data={"answer": "yes"}).status_code == 409
for path in [
    "/",
    "/boss",
    "/boss/clients",
    "/boss/pipeline",
    "/boss/leads/1",
    "/boss/offers/1",
    "/boss/reports",
    "/boss/board",
    "/boss/content",
    "/boss/command",
    "/boss/employees",
    "/boss/trends",
    "/boss/chat",
    "/p/" + token,
]:
    assert b.get(path).status_code == 200, path
print("PASS pages and draft privacy")
rates = {"eur1": "99", "eur3": "279", "eur6": "534", "eur12": "996"}
assert b.post("/boss/rates", data=rates).status_code == 200
assert u.post("/boss/rates", data=rates).status_code == 403
assert (
    b.post(
        "/boss/offers/1/edit",
        data=dict(
            address="correct@example.org",
            headline="Morning rye",
            summary="Local bakery in Riga.",
            ideas="Show the morning bake",
            title=p.title,
            body=p.body,
            caption="Fresh bread this morning at the bakery.",
            **rates,
        ),
    ).status_code
    == 200
)


assert "Morning rye" in b.get("/boss/offers/1").text
with SessionLocal() as db:
    t = Task(
        agent="atlas", title="Review and send proposals", routine_key="day:atlas:send"
    )
    assert "Only the Boss" in agents.atlas(db, t)[0] and not mail


def send(i):
    with SessionLocal() as db:
        data = dict(
            revision=db.get(plans.Offer, i).reference, confirm=config.BOSS_EMAIL
        )
    assert u.post(f"/boss/offers/{i}/send", data=data).status_code == 403
    return b.post(f"/boss/offers/{i}/send", data=data)


with patch.object(ix, "_apps_script", side_effect=RuntimeError()):
    assert "did not confirm" in send(1).text
with SessionLocal() as db:
    assert not db.get(Proposal, 1).sent_at
assert send(1).status_code == 200 and send(1).status_code == 409
assert len(mail) == 1 and mail[0]["to"] == config.BOSS_EMAIL
data = base64.b64decode(mail[0]["pdf"])
assert (
    data.startswith(b"%PDF") and u.get("/proposal/" + token + ".pdf").status_code == 200
)
if os.getenv("SAMPLE_PATH"):
    Path(os.environ["SAMPLE_PATH"]).write_bytes(data)
assert u.get(f"/art/{graphic.id}.png").status_code == 200
assert b.post("/boss/offers/1/edit", data={"title": "changed"}).status_code == 409
print("PASS approval, failed mail, demo routing, PDF, duplicate send")
assert (
    b.post(
        "/boss/offers/1/response",
        data=dict(answer="reply", note="Can we start this week?"),
    ).status_code
    == 200
)
with SessionLocal() as db:
    assert db.get(Proposal, 1).status == "Responded"
assert "Responded" in b.get("/boss/pipeline").text


def accept(i, user):
    with SessionLocal() as db:
        url = "/p/" + db.get(Proposal, i).token + "/respond"
    assert user.post(url, data={"answer": "yes"}).status_code == 200
    assert user.post(url, data={"answer": "no"}).status_code == 409
    link = re.search(r"/register/[\w-]+", mail[-1]["html"])[0]
    assert user.get(link).status_code == 200
    pw = secrets.token_urlsafe()
    assert "Simulate payment" in user.post(link, data=dict(password=pw, repeat=pw)).text
    assert user.get(link).status_code == 409


accept(1, u)
assert send(2).status_code == 200
v = TestClient(main.app)
accept(2, v)
assert send(3).status_code == 200
with SessionLocal() as db:
    assert (
        u.post(
            "/p/" + db.get(Proposal, 3).token + "/respond", data=dict(answer="no")
        ).status_code
        == 200
    )
    assert db.query(Client).count() == 2
print("PASS reply, YES, NO, welcome, single-use registration")
with (
    patch.object(plans, "local_today", return_value=date(2026, 12, 14)),
    patch.object(sales, "local_today", return_value=date(2026, 12, 14)),
    patch.object(agents, "local_today", return_value=date(2026, 12, 14)),
):
    assert (
        u.post(
            "/client/checkout", data=dict(months=3, method="demo", amount=1)
        ).status_code
        == 409
    )
    assert (
        "Demo paid"
        in u.post(
            "/client/checkout", data=dict(months=3, method="demo", amount=27900)
        ).text
    )
    assert (
        u.post(
            "/client/checkout", data=dict(months=3, method="demo", amount=27900)
        ).status_code
        == 409
    )
    assert (
        v.post(
            "/client/checkout", data=dict(months=6, method="manual", amount=53400)
        ).status_code
        == 200
    )
    with SessionLocal() as db:
        plans.schedule(db)
        tasks = db.query(Task).filter(Task.client_id != None).all()
        assert len(tasks) == 2
        for t in tasks:
            engine.process_task(t.id)
    with SessionLocal() as db:
        d = db.query(Deliverable).filter_by(client_id=1, kind="graphic").one()
        assert u.get(f"/art/{d.id}.png").content.startswith(b"\x89PNG")
        assert d.delivered_at and u.get(f"/g/{d.id}.svg").status_code == 200
        assert (
            v.get(f"/g/{d.id}.svg").status_code == 404
            and v.get(f"/content/{d.id}").status_code == 404
        )
        assert plans.roster(db)[-1][1:3] == (1, 1)
    assert v.post("/boss/orders/2", data={"action": "confirm"}).status_code == 403
    assert b.post("/boss/orders/2", data={"action": "confirm"}).status_code == 200
    assert b.post("/boss/orders/2", data={"action": "confirm"}).status_code == 409
with (
    patch.object(plans, "local_today", return_value=date(2026, 12, 20)),
    SessionLocal() as db,
):
    plans.schedule(db)
    plans.schedule(db)
    assert db.query(plans.Slot).count() == 20
with (
    patch.object(plans, "local_today", return_value=date(2027, 7, 1)),
    SessionLocal() as db,
):
    plans.schedule(db)
    assert db.query(plans.Slot).count() == 20 and db.get(Client, 1).status == "Expired"
print(
    "PASS payments, authorization, weekday catch-up, delivery, isolation, metrics and expiry"
)
from app.db import engine as sql

sql.dispose()
tmp.cleanup()
