# LocalLift AI — Agency Plan (v2, after lecturer feedback)

## What changed after the review
| Lecturer's requirement | Where it is in the system |
|---|---|
| 2 sales roles: **Lead Generator** and **Closer** | 🔎 Scout and 🤝 Closer |
| Lead Generator puts local and international **social-media accounts** into an Excel-like list (name, company, account type, industry, all details) | Instagram search through Apify → **Sales Pipeline** table, the **Leads** tab of the Google Sheet, and the Leads CSV |
| Closer picks a lead, **researches its social media** and sends a **proposal** | Audit (followers, engagement %, posting frequency, gaps) plus a proposal page; the PM sends it |
| Client's **YES or NO shows on the dashboard** | YES / NO buttons on the proposal page → shown in the Overview, Pipeline, Lead page, Sheet (green/red) and daily email |
| 5 more people: **video, content writing, graphics** + **Research Analyst (trends)** | 🎬 Reel, ✍️ Quill, 🎨 Pixel, 📈 Nova, plus 🛟 Haven (onboarding and delivery) |
| Analyst makes a **trend-based graphic for a found coffee shop** and sends it with the proposal | Nova's trend report → Pixel's sample graphic, attached to each proposal |
| On YES the lead goes to the **Project Manager** | Haven onboards → Atlas "Kick off new client" → production tasks |
| **Client onboarding with a client login** | Client Portal (`/client`): content, approve / request changes, messages |
| **Admin login** shows leads generated, videos and graphics made, and proposals sent by the PM | Boss dashboard: sales and content KPIs, Content Studio, Reports, PDF/CSV |
| **Command Center**: "new client, make something and send it" | `/boss/command` + "New client" form + chat ("make 2 graphics for …") |
| Don't take social-media access, only send content | No password fields anywhere; the policy appears on proposals, the portal and every content page |

## The team (7+1)
| # | Employee | Role | Inputs → Outputs | Tools | KPI |
|---|---|---|---|---|---|
| 1 | 🧭 **Atlas** | Project Manager | Boss commands, Closer's proposals, YES clients → daily plan, sent proposals, kick-offs, ledger, daily email | Postgres, Sheets, Gmail, LiteLLM | Proposals sent, clients won |
| 2 | 🔎 **Scout** | Lead Generator (Sales) | Niche + city → Instagram business accounts as leads | Apify instagram-search-scraper | Leads / day (local vs intl) |
| 3 | 🤝 **Closer** | Sales Closer | Leads + trends → social-media audit, score, proposal with sample | Engagement maths, LLM Council | Proposals prepared, YES rate |
| 4 | 📈 **Nova** | Research Analyst | Industry → trend report (trends, ideas, hooks, colours, live hashtags) | Apify hashtag search, LiteLLM | Trend reports |
| 5 | ✍️ **Quill** | Content Writer | Brief + trends → ready-to-post captions | LLM Council | Posts written |
| 6 | 🎨 **Pixel** | Graphic Designer | Brief + trends → 1080×1080 graphics (SVG) | LiteLLM + SVG renderer | Graphics made |
| 7 | 🎬 **Reel** | Video Creator | Brief + trends → animated 9:16 reel, shot list, voice-over | LiteLLM + reel player | Videos made |
| 8 | 🛟 **Haven** | Client Success & Onboarding | YES clients, finished content, client messages → portal login, delivery, replies | Portal, Gmail | Clients onboarded, deliveries |

## Workflow
```mermaid
flowchart LR
  Boss((Boss / Admin)) -- commands, new clients --> Atlas[🧭 Atlas PM]
  Atlas -- daily plan --> Scout[🔎 Scout<br/>Lead Generator]
  Scout -- Instagram accounts --> Leads[(Leads table + Sheet)]
  Leads --> Closer[🤝 Closer<br/>research + proposal]
  Nova[📈 Nova<br/>trends] --> Pixel[🎨 Pixel] -- sample graphic --> Closer
  Closer -- proposal --> Atlas -- sends --> Lead((Business))
  Lead -- YES / NO --> Dashboard[[Admin dashboard]]
  Lead -- YES --> Haven[🛟 Haven<br/>onboarding] -- portal login --> Client((Client portal))
  Haven --> Atlas -- kick-off --> Quill[✍️ Quill] & Pixel & Reel[🎬 Reel]
  Quill & Pixel & Reel -- content --> Haven -- delivers --> Client
```

## Proposal sending mode
`PROPOSAL_MODE=demo` (the default) sends every proposal and login email to the Boss inbox marked **[DEMO → @handle]**, so no unsolicited email goes to real businesses (GDPR). The proposal page and its YES / NO buttons work the same way. `PROPOSAL_MODE=live` emails the lead's public business email when one exists.
