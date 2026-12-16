# LocalLift AI

A course project for a social media agency with eight AI roles. Scout finds prospects. Nova researches their business, Pixel designs the graphic and Quill drafts the sample caption. Closer prepares the proposal. The Boss reviews and sends it. Atlas schedules paid work, Haven supports clients and Reel creates optional video samples.

## Rehearse locally

Use Python 3.11 in the project directory. Install the requirements inside a virtual environment.

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python demo.py
```

Open [the local inbox](http://127.0.0.1:8765/demo). The rehearsal uses fixture research, two fictional bakeries, a private temporary SQLite database, simulated email and demo payments. It grants local Boss access for the walkthrough. Never deploy demo.py. Restarting clears the rehearsal. Browser styling loads from Tailwind CDN.

## Run the application

Set SECRET_KEY, BOSS_USERNAME, BOSS_PASSWORD, BOSS_EMAIL, PUBLIC_BASE_URL and CRON_SECRET in your environment. Use a strong random secret for each purpose. Use DATABASE_URL for PostgreSQL or omit it for local SQLite. The app creates missing tables on startup. Configure GEMINI_API_KEY or OPENROUTER_API_KEY and compatible LLM_MODELS, COUNCIL_MODELS and CHAIRMAN_MODEL. Configure APIFY_TOKEN and LEAD_SOURCE (maps or instagram). Use Europe/Riga for TZ.

Run `uvicorn app.main:app --port 8000`. Render uses `uvicorn app.main:app --host 0.0.0.0 --port $PORT`. Run a single application worker. The background loop and GitHub heartbeat share a process lock. Set APP_URL and CRON_SECRET in GitHub Actions for the heartbeat. The hosted application uses /login and /client/login. Keep all passwords and credentials outside source control.

## Email and ledger

Use apps_script/Code.gs for new installations. Set SECRET and SHEET_ID in Apps Script project properties, deploy as the mailbox owner and set APPS_SCRIPT_URL, APPS_SCRIPT_SECRET and SHEET_URL on Render. Match BOSS_EMAIL to the sending account. Rotate previously exposed secrets before using real client data.

Keep PROPOSAL_MODE=demo for grading. The Boss sees the intended client address and actual destination. Demo proposal and welcome messages go to the Boss inbox. Only the Boss can dispatch a proposal. A successful mail-service response indicates submission, not proof of receipt. Record replies manually from the inbox. The application does not read Gmail. Keep the demo payment option isolated from real commerce.

## Verification

Run `python -m pip install httpx` followed by `python test_workflow.py`. This offline suite substitutes mail, model and sheet calls. It checks access controls, PDF generation, email failure, decision handling, one-time registration, package pricing, payment states, scheduling, account separation and expiry. See [the course walkthrough](docs/AGENCY_PLAN.md).
