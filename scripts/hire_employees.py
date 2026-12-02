"""Generates employees/<key>/ (ROLE.md, SCHEDULE.md, RELEASES.md, routines/*/SKILL.md, .installed.json)
for the 8 LocalLift employees, following the markfulton/ai-employees folder convention.
The runtime (app/engine.py) uses these same roles.

Run:  python scripts/hire_employees.py
Optional (to also pull the upstream templates with the official installer, needs Node):
      npx ai-employees hire gtm-engineer --to employees/_upstream/gtm-engineer
"""
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.team import TEAM  # noqa: E402

ROUTINES = {
    "atlas": [("plan", "Every day, first heartbeat", "Create the daily plan: routines for every employee and every active client."),
              ("send", "Daily, after Closer", "Review proposals prepared by Closer and send them (counts as 'proposals sent by PM')."),
              ("kickoff", "When a client says YES", "Start production for the new client: trend report, posts, graphics, reel."),
              ("daily-email", "Every day after 08:00 Europe/Riga", "Email the Boss the daily status bulletin.")],
    "scout": [("leads", "Daily", "Search Instagram (Apify) for today's niche in Riga (local) and one international city; log each account as a lead.")],
    "closer": [("research", "Daily, after Scout", "Score new leads, audit their social media, get a sample graphic from Pixel, write the proposal.")],
    "nova": [("trends", "Daily", "Trend report for today's niche and every active client's industry (Instagram hashtags + LLM).")],
    "quill": [("posts", "Daily per active client + samples for the hottest prospect", "Ready-to-post captions (LLM Council picks the best).")],
    "pixel": [("graphics", "Daily per active client + one sample per proposal", "On-trend 1080x1080 graphics (SVG).")],
    "reel": [("reels", "Mon/Wed/Fri per active client + samples for prospects", "Animated 9:16 reel + shot list + voice-over + caption.")],
    "haven": [("inbox", "Daily + instantly when a client says YES or writes", "Onboard YES clients (portal login), deliver content, answer messages.")],
}

for e in TEAM:
    d = ROOT / "employees" / e["key"]
    (d / "routines").mkdir(parents=True, exist_ok=True)
    (d / "ROLE.md").write_text(
        f"# {e['emoji']} {e['name']} — {e['title']}\n\n"
        f"**Responsibilities:** {e['responsibilities']}\n\n**Inputs:** {e['inputs']}\n\n**Outputs:** {e['outputs']}\n\n"
        f"**Tools & integrations:** {e['tools']}\n\n**KPIs:** {e['kpis']}\n\n"
        f"**Reports to:** {e['reports_to']} · **Hands work to:** {e['hands_to']}\n", encoding="utf-8")
    sched = "# Schedule\n\n| Routine | When | What |\n|---|---|---|\n" + "".join(
        f"| {r} | {w} | {x} |\n" for r, w, x in ROUTINES[e["key"]])
    (d / "SCHEDULE.md").write_text(sched, encoding="utf-8")
    (d / "RELEASES.md").write_text(
        "# Released channels\n\nChannels this employee may act on without a Boss click.\n\n"
        + {"haven": "- email: client portal logins, delivery notifications, replies to client messages\n",
           "atlas": "- email-boss: daily bulletin to the Boss\n- sheet: Google Sheet ledger\n"}.get(
            e["key"], "- (none — outputs wait for Boss approval)\n"), encoding="utf-8")
    for r, w, x in ROUTINES[e["key"]]:
        rd = d / "routines" / r
        rd.mkdir(exist_ok=True)
        (rd / "SKILL.md").write_text(f"---\nname: {e['key']}-{r}\ndescription: {x}\n---\n\n# {r}\n\nWhen: {w}\n\n{x}\n\n"
                                     f"Implementation: app/agents.py -> `{e['key']}()`; scheduling: app/engine.py.\n",
                                     encoding="utf-8")
    installed = {
        "employee": e["key"], "name": e["name"], "title": e["title"],
        "template": "markfulton/ai-employees folder convention (ROLE.md, SCHEDULE.md, RELEASES.md, routines/*/SKILL.md)",
        "installed_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "agency": "LocalLift AI", "runtime": "locallift-ai worker (app/engine.py)",
        "reports_to": e["reports_to"], "hands_to": e["hands_to"],
        "routines": [{"id": r, "when": w, "skill": f"routines/{r}/SKILL.md"} for r, w, _ in ROUTINES[e["key"]]],
        "tools": e["tools"], "kpis": e["kpis"],
        "released_channels": {"haven": ["email-client"], "atlas": ["email-proposals", "email-boss", "sheet"]}.get(e["key"], []),
        "never": ["ask for or use client social-media passwords", "post on a client's account"],
        "ledger": "Google Sheet via Apps Script (APPS_SCRIPT_URL)",
    }
    (d / ".installed.json").write_text(json.dumps(installed, indent=2), encoding="utf-8")
    print("hired", e["name"])

(ROOT / "employees" / ".installed.json").write_text(json.dumps({
    "agency": "LocalLift AI", "employees": [e["key"] for e in TEAM],
    "project_manager": "atlas", "installed_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}, indent=2))
print("done")
