"""Local-only rehearsal. Uses an isolated temporary database, fixture AI and an in-memory mailbox."""

if __name__ != "__main__":
    raise RuntimeError("Run as python demo.py on localhost only.")
import os, secrets, tempfile, threading, time
from pathlib import Path
from html import escape
import uvicorn

tmp = tempfile.TemporaryDirectory()
os.environ.update(
    DATABASE_URL="sqlite:///" + Path(tmp.name, "rehearsal.db").as_posix(),
    SECRET_KEY=secrets.token_urlsafe(),
    BOSS_PASSWORD=secrets.token_urlsafe(),
    BOSS_EMAIL="studio@example.org",
    PUBLIC_BASE_URL="http://127.0.0.1:8765",
    PROPOSAL_MODE="demo",
    USE_LITELLM="0",
    APPS_SCRIPT_URL="",
    APIFY_TOKEN="",
    GEMINI_API_KEY="",
    OPENROUTER_API_KEY="",
    GROQ_API_KEY="",
)
from app import main, agents, plans, engine
from app.db import SessionLocal, init_db, SalesLead, Task
from app.bridges import integrations as ix
from fastapi import Request
from fastapi.responses import HTMLResponse

init_db()
mail = []
ix.sheet_lead_upsert_async = ix.sheet_upsert_async = ix.sheet_upsert = lambda *a: True
ix._apps_script = lambda data, **kw: mail.append(data)
ix.apify_google_maps = ix.apify_instagram_users = lambda *a, **kw: []
samples = [
    (
        "Fresh from the oven",
        "Start your morning with a slice of rye",
        "The crust cracks as we slice our first rye loaf of the day. Come taste it warm. What’s your favourite topping?",
    ),
    (
        "Behind the bake",
        "Meet the hands that shape every loaf",
        "Flour, water, time and a pair of careful hands. Come see how a loaf takes shape in our bakery.",
    ),
    (
        "Keep it fresh",
        "Store your loaf cut side down",
        "A simple bread tip from our kitchen. Place a sliced loaf cut side down on a clean board to keep the crumb from drying out.",
    ),
    (
        "Why rye?",
        "A deep flavour for open sandwiches",
        "Rye brings a rich, earthy flavour to a simple sandwich. Try it with cucumber, dill and soft cheese.",
    ),
    (
        "Weekend table",
        "A loaf to share with friends",
        "Bring a loaf to the table this weekend. Slice it thick and pass the butter around.",
    ),
]


def fixture(system, prompt, **kw):
    i = next(
        (
            i
            for i, t in enumerate(
                [
                    "Start the week",
                    "Behind the scenes",
                    "A practical tip",
                    "Answer a frequent question",
                    "Weekend inspiration",
                ]
            )
            if t in prompt
        ),
        0,
    )
    head, sub, copy = samples[i]
    return dict(
        summary="The bakery makes rye bread in Riga. A weekly baking series could turn that specialty into a reason to visit.",
        opportunities=[
            "Show bread coming out of the oven",
            "Introduce the baker",
            "Invite followers to share topping ideas",
        ],
        title=head,
        headline=head,
        subline=sub,
        cta="Visit the bakery",
        caption=copy,
        hashtags=["Riga", "RyeBread"],
        bg_from="#482941",
        bg_to="#1e2238",
        accent="#ffcc84",
    )


agents.llm.ask_json = fixture
agents.llm.ask = lambda *a, **kw: (
    "We propose a weekly series following a loaf from the mixing bowl to the breakfast table. Each weekday, we will deliver a new graphic and matching caption. You can approve each piece or request edits in your portal. Review the sample below and choose YES to get started."
)
agents.llm.council = lambda *a, **kw: {"final": agents.llm.ask()}


def worker():
    while True:
        with SessionLocal() as db:
            plans.schedule(db)
            ids = [t.id for t in db.query(Task).filter_by(status="Queued")]
        for tid in ids:
            engine.process_task(tid)
        time.sleep(2)


engine.start_background_loop = lambda: threading.Thread(
    target=worker, daemon=True
).start()
with SessionLocal() as db:
    for i, brand in enumerate(["Daugava Bread Studio", "Amber Rye Bakery"]):
        l = SalesLead(
            company=brand,
            platform="Demo",
            handle="bakery" + str(i),
            industry="Bakery",
            location="Rīga",
            email=f"bakery{i}@example.org",
            source="Rehearsal fixture",
            bio="Rye bread made in Riga.",
        )
        t = Task(agent="closer", title="Sample research", status="Completed")
        db.add_all([l, t])
        db.commit()
        agents.research_lead(db, l, t)


@main.app.get("/demo")
def demo(request: Request):
    request.session["boss"] = True
    body = '<h1>LocalLift rehearsal</h1><p>Simulated AI, mail and payments. No external recipients. Restarting clears demo data.</p><p><a href="/boss/pipeline">Open sales pipeline</a> · <a href="/boss">Boss dashboard</a> · <a href="/client">Client portal</a> · <a href="/demo">Refresh inbox</a></p><h2>Local inbox</h2>'
    for msg in reversed(mail):
        body += (
            "<article><b>"
            + escape(msg["subject"])
            + "</b>"
            + msg["html"]
            + "</article>"
        )
    return HTMLResponse(
        '<meta charset="utf-8"><style>body{font:17px/1.6 system-ui;margin:6vh auto;max-width:760px;background:#eef2fa;color:#17233a}article{padding:24px;background:white;margin:20px auto;border-radius:16px;overflow-wrap:anywhere}a{color:#4338ca}</style>'
        + body
    )


uvicorn.run(main.app, host="127.0.0.1", port=8765, access_log=False)
