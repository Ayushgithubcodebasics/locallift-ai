# 🚀 LocalLift AI — an Autonomous AI Agency

LocalLift AI is a social-media growth agency run by **8 autonomous AI employees**:
- **Sales:** the Lead Generator finds local and international Instagram business accounts. The Closer researches each account and writes a proposal with a free on-trend sample. The Project Manager sends it, and the business answers **YES / NO** on its proposal page.
- **After a YES:** the client is onboarded with their **own portal login**. The delivery team (Research Analyst, Content Writer, Graphic Designer, Video Creator) produces posts, graphics and reels, and Client Success delivers them.
- **The Boss / admin** sees everything (leads, proposals sent, YES/NO, graphics and videos made) and can command the team from the **Command Center**.
- **We never take a client's social-media password.** Clients receive ready-to-post content.

| # | Employee | Team | Role | KPI |
|---|---|---|---|---|
| 1 | 🧭 Atlas | Management | Project Manager: plans, sends proposals, receives YES clients, daily email | proposals sent |
| 2 | 🔎 Scout | Sales | Lead Generator: Instagram accounts (local + international) → leads | leads / day |
| 3 | 🤝 Closer | Sales | Sales Closer: social-media research, proposal with sample, tracks YES/NO | proposals prepared |
| 4 | 📈 Nova | Delivery | Research Analyst: industry trend reports | trend reports |
| 5 | ✍️ Quill | Delivery | Content Writer: captions / posts | posts written |
| 6 | 🎨 Pixel | Delivery | Graphic Designer: 1080×1080 graphics | graphics made |
| 7 | 🎬 Reel | Delivery | Video Creator: animated reels + scripts | videos made |
| 8 | 🛟 Haven | Delivery | Client Success: onboarding, portal logins, delivery, messages | clients onboarded |

The full plan, the requirement mapping and the workflow diagram are in `docs/AGENCY_PLAN.md`.

**Logins:**
- Admin: `/login`
- Client portal: `/client/login` (credentials are emailed by Haven, or created on the Boss → Clients page)
- Proposal pages: `/p/<token>`

## Architecture

```
GitHub Actions (every 10 min) ──► Render web service (FastAPI)
                                   ├─ Boss Command Center (login, assign, board, reports, chat, employees)
                                   ├─ Public site + contact form + blog
                                   ├─ Engine: Atlas daily plan → employees pick up tasks → status updates
                                   ├─ LiteLLM router → Gemini / OpenRouter free / (Groq) / (OpenJarvis)
                                   ├─ LLM Council (karpathy/llm-council port) for client-facing text
                                   ├─ Apify REST → Google Maps leads
                                   └─ Telegram Bot API → channel posts
Neon Postgres  ◄── single source of truth (tasks, leads, posts, tickets, chat history)
Apps Script web app ◄── Google Sheet ledger mirror + Gmail daily email + customer replies
```

Google Sheet tabs: **Ledger** (every task) and **Leads** (every lead, its stage and the client's YES/NO). Ledger columns: `Task ID | Timestamp | Assigned By | Agent Name | Task Description | Priority | Status | Output / Result Link | Completion Time`.

## Deploy (all free tiers)

### 1. Google Sheet and email bridge
1. Open your Google Sheet, then go to **Extensions → Apps Script**.
2. Delete the existing code and paste in `apps_script/Code.gs`.
3. Change `SECRET` to a long random string and click **Save**.
4. Select `testSetup` and click **Run**. Allow the permissions it asks for; you'll get a test email.
5. Click **Deploy → New deployment**, choose the type **Web app**, set **Execute as: Me** and **Who has access: Anyone**, then click **Deploy**.
6. Copy the `/exec` URL.

### 2. Render
1. Go to **New → Web Service** and connect this GitHub repo.
2. Set Runtime to **Python 3**, Build to `pip install -r requirements.txt`, Start to `uvicorn app.main:app --host 0.0.0.0 --port $PORT`, and Instance type to **Free**.
3. Add the environment variables from `.env.example`. At minimum: `DATABASE_URL`, `SECRET_KEY`, `CRON_SECRET`, `BOSS_USERNAME`, `BOSS_PASSWORD`, `PUBLIC_BASE_URL`, `GEMINI_API_KEY`, `OPENROUTER_API_KEY`, `APIFY_TOKEN`, `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHANNEL`, `APPS_SCRIPT_URL`, `APPS_SCRIPT_SECRET`, `BOSS_EMAIL`, `SHEET_URL`, and `PYTHON_VERSION=3.11.9`.
4. Deploy, then open `https://<your-app>.onrender.com`.

### 3. Heartbeat (makes the agency run 24/7)
1. In the GitHub repo, go to **Settings → Secrets and variables → Actions → New repository secret**.
2. Add `APP_URL` (your Render URL, with no trailing slash) and `CRON_SECRET` (the same value as on Render).
3. Go to **Actions**, enable workflows, open **Agency heartbeat** and click **Run workflow** once.

### 4. Check that everything works
1. Log in at `/login` and go to **System**.
2. Use **Test every LLM model** and **Test Google Sheet**.
3. Click **Run one agent heartbeat now**, then watch the **Live Task Board**.
4. Click **Send the daily email now** to get the first email.

## Free-tier notes
- The Render free tier sleeps after ~15 minutes idle. The GitHub heartbeat wakes it every 10 minutes, and all data lives in Neon, so nothing is lost.
- If a model's free quota runs out, LiteLLM falls back to the next model. If all models fail, the task is marked **Blocked** with the reason, and that reason shows on the board, in the Sheet, in the email and in chat.
- Closer never sends cold email (GDPR). It only writes drafts for the Boss to approve.
- If the `litellm` package ever fails to install or uses too much memory, set `USE_LITELLM=0`. The same router then calls the OpenAI-compatible endpoints directly.

## Optional: OpenJarvis
OpenJarvis (Stanford, local-first) can be installed on any VM and started with `jarvis serve --port 8000`, which exposes an OpenAI-compatible API. Set `JARVIS_BASE_URL=http://<vm>:8000/v1` and Lens will use it first for insights.

## Local run
```bash
pip install -r requirements.txt
python scripts/hire_employees.py      # regenerates employees/*/.installed.json
uvicorn app.main:app --reload         # uses SQLite if DATABASE_URL is not set
```

## Test login (for the lecturer)
The credentials are set by the `BOSS_USERNAME` / `BOSS_PASSWORD` environment variables on Render.
