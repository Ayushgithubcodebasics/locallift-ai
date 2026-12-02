"""The 7+1 AI employees of LocalLift AI — a social-media growth agency.

Structure (as required by the lecturer):
  * Project Manager (Atlas) — runs the agency, sends proposals, receives won clients, reports to the Boss.
  * Sales team of 2: Lead Generator (Scout) + Closer.
  * 5 delivery people: Research Analyst (Nova, industry trends) + content team:
    Content Writer (Quill), Graphic Designer (Pixel), Video Creator (Reel), Client Success / Onboarding (Haven).
We never ask clients for social-media passwords — we create the content and deliver it to them.
"""

TEAM = [
    {
        "key": "atlas", "name": "Atlas", "title": "Project Manager (Chief of Staff)", "emoji": "🧭", "group": "Management",
        "aliases": ["atlas", "project manager", "pm", "chief of staff", "manager"],
        "responsibilities": "Plans the agency's day, reviews every proposal the Closer prepares and sends it, receives every "
                            "client who says YES and kicks off onboarding and production, delegates Boss requests, audits all "
                            "employees, keeps the Google Sheet ledger in sync and emails the Boss a daily bulletin.",
        "inputs": "Boss commands and chat; proposals from Closer; client YES/NO responses; status of every task.",
        "outputs": "Daily plan, sent proposals, delegated tasks, ledger rows, daily status email, chat answers.",
        "tools": "Postgres ledger, Google Sheets + Gmail (Apps Script), LiteLLM.",
        "kpis": "Proposals sent; clients won; tasks completed on time.",
        "reports_to": "Boss", "hands_to": "All employees",
    },
    {
        "key": "scout", "name": "Scout", "title": "Lead Generator (Sales)", "emoji": "🔎", "group": "Sales",
        "aliases": ["scout", "lead generator", "lead gen", "researcher", "leads"],
        "responsibilities": "Finds local (Riga) and international business accounts on Instagram and logs each one as a lead: "
                            "name, company, handle, account type, industry, followers, posts, bio, website, email, region.",
        "inputs": "Daily niche + city from Atlas, or a Boss request (e.g. 'coffee shops in Dubai').",
        "outputs": "Rows in the Leads table and the 'Leads' tab of the Google Sheet.",
        "tools": "Apify instagram-search-scraper (Google Maps scraper as fallback).",
        "kpis": "Leads generated per day (local vs international).",
        "reports_to": "Atlas", "hands_to": "Closer",
    },
    {
        "key": "closer", "name": "Closer", "title": "Sales Closer", "emoji": "🤝", "group": "Sales",
        "aliases": ["closer", "sales closer", "sales", "outbound", "sales team"],
        "responsibilities": "Picks up each lead, researches its social media (followers, engagement, posting frequency, "
                            "content gaps), scores it, writes a personalised proposal with a sample graphic made by Pixel "
                            "in the industry's current trend style, and hands it to Atlas to send. Tracks the client's YES/NO.",
        "inputs": "New leads from Scout; trend reports from Nova; sample graphics from Pixel.",
        "outputs": "Social-media audit, proposal page with YES/NO buttons, lead stage.",
        "tools": "Engagement maths, LLM Council (best proposal), proposal pages.",
        "kpis": "Leads researched, proposals prepared, YES rate.",
        "reports_to": "Atlas", "hands_to": "Atlas (sends) -> Client",
    },
    {
        "key": "nova", "name": "Nova", "title": "Research Analyst (Trends)", "emoji": "📈", "group": "Delivery",
        "aliases": ["nova", "research analyst", "analyst", "trends", "trend analyst", "research"],
        "responsibilities": "Tracks what is trending right now in each client/lead industry (e.g. coffee shops): content "
                            "formats, themes, hashtags, colours, hooks. Publishes a trend report the designers and writers use.",
        "inputs": "Industries of today's leads and active clients; Instagram hashtag data.",
        "outputs": "Industry trend reports (trends, hashtags, recommended post ideas).",
        "tools": "Apify Instagram hashtag search, LiteLLM.",
        "kpis": "Trend reports published.",
        "reports_to": "Atlas", "hands_to": "Pixel, Quill, Reel, Closer",
    },
    {
        "key": "quill", "name": "Quill", "title": "Content Writer", "emoji": "✍️", "group": "Delivery",
        "aliases": ["quill", "content writer", "writer", "copywriter", "content writing", "captions"],
        "responsibilities": "Writes ready-to-post captions and post copy for clients (and samples for prospects), "
                            "based on Nova's trend report. The LLM Council picks the best version.",
        "inputs": "Client brief, trend report.",
        "outputs": "Post deliverables (caption + hashtags) in the client portal.",
        "tools": "LLM Council via LiteLLM.",
        "kpis": "Posts written.",
        "reports_to": "Atlas", "hands_to": "Haven (delivery)",
    },
    {
        "key": "pixel", "name": "Pixel", "title": "Graphic Designer", "emoji": "🎨", "group": "Delivery",
        "aliases": ["pixel", "graphic designer", "designer", "graphics", "graphic", "design"],
        "responsibilities": "Designs on-trend 1080x1080 social graphics for clients and sample graphics for proposals.",
        "inputs": "Brand/industry, trend report, brief.",
        "outputs": "Graphic deliverables (viewable/downloadable SVG) in the client portal and proposals.",
        "tools": "LiteLLM design brief -> SVG renderer.",
        "kpis": "Graphics made.",
        "reports_to": "Atlas", "hands_to": "Closer (samples), Haven (delivery)",
    },
    {
        "key": "reel", "name": "Reel", "title": "Video Creator", "emoji": "🎬", "group": "Delivery",
        "aliases": ["reel", "video creator", "video", "videos", "reels", "video maker"],
        "responsibilities": "Creates short vertical videos (Reels/TikTok): scene-by-scene animated reel plus the shooting "
                            "script, voice-over and caption, in the current trend format.",
        "inputs": "Brief, trend report.",
        "outputs": "Video deliverables (animated 9:16 reel + script) in the client portal.",
        "tools": "LiteLLM storyboard -> animated reel player.",
        "kpis": "Videos made.",
        "reports_to": "Atlas", "hands_to": "Haven (delivery)",
    },
    {
        "key": "haven", "name": "Haven", "title": "Client Success & Onboarding", "emoji": "🛟", "group": "Delivery",
        "aliases": ["haven", "client success", "onboarding", "account manager", "support", "customer support"],
        "responsibilities": "Onboards every client who says YES (creates their portal login and emails it), delivers finished "
                            "content to the client portal with an email notification, and answers client messages. "
                            "Never asks for social-media passwords — clients post the content themselves.",
        "inputs": "Accepted proposals, finished deliverables, client messages.",
        "outputs": "Client accounts, delivered content, replies.",
        "tools": "Client portal, Gmail (Apps Script), LLM Council.",
        "kpis": "Clients onboarded; deliverables delivered; messages answered.",
        "reports_to": "Atlas", "hands_to": "Client",
    },
]

# Roles from version 1 that still appear on old tasks in the ledger.
LEGACY = {
    "echo": {"key": "echo", "name": "Echo", "title": "Social Publisher (v1, retired)", "emoji": "📣"},
    "lens": {"key": "lens", "name": "Lens", "title": "Performance Analyst (v1, retired)", "emoji": "📊"},
    "sentinel": {"key": "sentinel", "name": "Sentinel", "title": "QA Auditor (v1, retired)", "emoji": "🛡️"},
}

BY_KEY = {e["key"]: e for e in TEAM}
BY_KEY.update({k: {**v, "aliases": [], "responsibilities": "", "group": "Retired", "reports_to": "", "hands_to": "",
                   "inputs": "", "outputs": "", "tools": "", "kpis": ""} for k, v in LEGACY.items()})
KEYS = [e["key"] for e in TEAM]


def label(key: str) -> str:
    e = BY_KEY.get(key)
    return f"{e['name']} ({e['title']})" if e else key


def resolve_agent(text: str):
    """Find which employee a piece of text refers to (longest alias wins)."""
    t = (text or "").lower()
    best, best_len = None, 0
    for e in TEAM:
        for a in e["aliases"]:
            if a in t and len(a) > best_len:
                best, best_len = e["key"], len(a)
    return best


def system_prompt(key: str) -> str:
    e = BY_KEY[key]
    return (f"You are {e['name']}, the {e['title']} at LocalLift AI, a social-media growth agency for small businesses "
            f"(cafes, salons, clinics, restaurants) in Riga and internationally. We find businesses on social media, "
            f"research their accounts, send proposals with free on-trend samples, and once they say YES we create their "
            f"posts, graphics and short videos every week. We never ask for a client's social-media password — we deliver "
            f"content they post themselves. Package: Growth Starter Pack EUR 99/month (12 posts, 8 graphics, 4 reels per "
            f"month, monthly trend report).\nYour responsibilities: {e['responsibilities']}\n"
            f"Be concise, concrete and professional. Never invent numbers or facts you were not given.")
