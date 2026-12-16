"""Database models (single source of truth). The Google Sheet is a mirror of the tasks table."""
from datetime import datetime, timedelta, timezone, date
from zoneinfo import ZoneInfo

from sqlalchemy import (create_engine, Column, Integer, String, Text, DateTime, Boolean, Float)
from sqlalchemy.orm import declarative_base, sessionmaker

from . import config

TZ = ZoneInfo(config.TIMEZONE)


def _db_url(url: str) -> str:
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    if url.startswith("postgresql://"):
        url = "postgresql+psycopg2://" + url[len("postgresql://"):]
    return url


_url = _db_url(config.DATABASE_URL)
_kwargs = {"pool_pre_ping": True}
if _url.startswith("sqlite"):
    _kwargs["connect_args"] = {"check_same_thread": False}
else:
    _kwargs.update(pool_size=5, max_overflow=5, pool_recycle=280)
engine = create_engine(_url, **_kwargs)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
Base = declarative_base()

STATUSES = ["Queued", "In Progress", "Blocked", "Completed"]
PRIORITIES = ["Low", "Medium", "High", "Urgent"]


# ---------------- time helpers ----------------
def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def to_local(dt):
    if dt is None:
        return None
    return dt.replace(tzinfo=timezone.utc).astimezone(TZ)


def fmt(dt, with_time=True) -> str:
    if dt is None:
        return ""
    return to_local(dt).strftime("%Y-%m-%d %H:%M" if with_time else "%Y-%m-%d")


def local_today() -> date:
    return datetime.now(TZ).date()


def day_start_utc(d: date = None) -> datetime:
    d = d or local_today()
    return datetime(d.year, d.month, d.day, tzinfo=TZ).astimezone(timezone.utc).replace(tzinfo=None)


def week_start_utc() -> datetime:
    d = local_today()
    return day_start_utc(d - timedelta(days=d.weekday()))


def local_to_utc(dt_local: datetime) -> datetime:
    if dt_local.tzinfo is None:
        dt_local = dt_local.replace(tzinfo=TZ)
    return dt_local.astimezone(timezone.utc).replace(tzinfo=None)


# ---------------- models ----------------
class Task(Base):
    __tablename__ = "tasks"
    id = Column(Integer, primary_key=True)
    created_at = Column(DateTime, default=utcnow, index=True)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow)
    assigned_by = Column(String(80), default="Boss")
    agent = Column(String(30), index=True)
    title = Column(String(300))
    description = Column(Text, default="")
    priority = Column(String(10), default="Medium")
    deadline = Column(DateTime, nullable=True)
    status = Column(String(20), default="Queued", index=True)
    output = Column(Text, default="")
    output_link = Column(String(500), default="")
    blocked_reason = Column(Text, default="")
    started_at = Column(DateTime, nullable=True)
    completed_at = Column(DateTime, nullable=True)
    routine_key = Column(String(120), nullable=True, index=True)
    parent_id = Column(Integer, nullable=True)
    council_json = Column(Text, default="")
    sheet_synced = Column(Boolean, default=False)
    client_id = Column(Integer, nullable=True, index=True)
    lead_id = Column(Integer, nullable=True, index=True)

    @property
    def code(self):
        return f"T-{self.id:04d}"


class Lead(Base):
    __tablename__ = "leads"
    id = Column(Integer, primary_key=True)
    created_at = Column(DateTime, default=utcnow, index=True)
    name = Column(String(300))
    category = Column(String(200), default="")
    address = Column(String(400), default="")
    phone = Column(String(80), default="")
    website = Column(String(400), default="")
    rating = Column(Float, nullable=True)
    reviews = Column(Integer, nullable=True)
    maps_url = Column(String(600), default="")
    search_query = Column(String(300), default="")
    source = Column(String(80), default="Google Maps via Apify")
    status = Column(String(30), default="New", index=True)  # New / Draft Ready / Low Fit
    score = Column(Integer, default=0)
    outreach_draft = Column(Text, default="")
    task_id = Column(Integer, nullable=True)


class Post(Base):
    __tablename__ = "posts"
    id = Column(Integer, primary_key=True)
    created_at = Column(DateTime, default=utcnow, index=True)
    platform = Column(String(40), default="LinkedIn")  # intended platform
    title = Column(String(300), default="")
    body = Column(Text, default="")
    status = Column(String(20), default="Draft", index=True)  # Draft / Approved / Rejected / Published
    qa_note = Column(Text, default="")
    published_on = Column(String(120), default="")  # e.g. "Telegram, Blog"
    published_at = Column(DateTime, nullable=True, index=True)
    link = Column(String(500), default="")
    task_id = Column(Integer, nullable=True)


class Ticket(Base):
    __tablename__ = "tickets"
    id = Column(Integer, primary_key=True)
    created_at = Column(DateTime, default=utcnow, index=True)
    customer_name = Column(String(200), default="")
    email = Column(String(200), default="")
    subject = Column(String(300), default="")
    message = Column(Text, default="")
    category = Column(String(60), default="")
    priority = Column(String(10), default="Medium")
    status = Column(String(20), default="Open", index=True)  # Open / Resolved / Escalated
    reply = Column(Text, default="")
    escalation_reason = Column(Text, default="")
    resolved_at = Column(DateTime, nullable=True)
    task_id = Column(Integer, nullable=True)


class ChatMessage(Base):
    __tablename__ = "chat_messages"
    id = Column(Integer, primary_key=True)
    created_at = Column(DateTime, default=utcnow, index=True)
    thread = Column(String(30), index=True)  # agent key
    role = Column(String(10))  # boss / agent
    content = Column(Text)


class Activity(Base):
    __tablename__ = "activity"
    id = Column(Integer, primary_key=True)
    created_at = Column(DateTime, default=utcnow, index=True)
    agent = Column(String(30), index=True)
    level = Column(String(10), default="info")  # info / flag / error
    message = Column(Text)


class Report(Base):
    __tablename__ = "reports"
    id = Column(Integer, primary_key=True)
    created_at = Column(DateTime, default=utcnow, index=True)
    kind = Column(String(20))  # daily / weekly / email
    for_date = Column(String(20), index=True)
    content = Column(Text, default="")


class Setting(Base):
    __tablename__ = "settings"
    key = Column(String(120), primary_key=True)
    value = Column(Text, default="")


# ---------------- v2: social-media agency pipeline ----------------
STAGES = ["New", "Researched", "Proposal Ready", "Proposal Sent", "Responded", "Accepted", "Declined", "Onboarded", "Low Fit"]


class SalesLead(Base):
    """A social-media account found by the Lead Generator (the 'Excel' of leads)."""
    __tablename__ = "sales_leads"
    id = Column(Integer, primary_key=True)
    created_at = Column(DateTime, default=utcnow, index=True)
    platform = Column(String(30), default="Instagram")
    handle = Column(String(120), index=True)
    profile_url = Column(String(400), default="")
    name = Column(String(300), default="")
    company = Column(String(300), default="")
    account_type = Column(String(40), default="")  # Business / Creator / Personal
    industry = Column(String(120), default="")
    followers = Column(Integer, nullable=True)
    following = Column(Integer, nullable=True)
    posts_count = Column(Integer, nullable=True)
    verified = Column(Boolean, default=False)
    bio = Column(Text, default="")
    website = Column(String(400), default="")
    email = Column(String(200), default="")
    phone = Column(String(80), default="")
    location = Column(String(120), default="")
    region = Column(String(20), default="Local")  # Local / International
    source = Column(String(300), default="")
    stage = Column(String(30), default="New", index=True)
    score = Column(Integer, default=0)
    engagement_rate = Column(Float, nullable=True)
    avg_likes = Column(Float, nullable=True)
    last_post_at = Column(DateTime, nullable=True)
    research_json = Column(Text, default="")
    research_summary = Column(Text, default="")
    raw_json = Column(Text, default="")
    task_id = Column(Integer, nullable=True)


class Proposal(Base):
    __tablename__ = "proposals"
    id = Column(Integer, primary_key=True)
    created_at = Column(DateTime, default=utcnow, index=True)
    lead_id = Column(Integer, index=True)
    token = Column(String(64), unique=True, index=True)
    title = Column(String(300), default="")
    audit = Column(Text, default="")
    body = Column(Text, default="")
    package = Column(String(120), default="Growth Starter Pack")
    price = Column(String(60), default="EUR 99 / month")
    status = Column(String(20), default="Ready", index=True)  # Ready / Sent / Accepted / Declined
    sent_at = Column(DateTime, nullable=True, index=True)
    sent_to = Column(String(200), default="")
    sent_by = Column(String(60), default="")
    demo = Column(Boolean, default=True)
    viewed_at = Column(DateTime, nullable=True)
    responded_at = Column(DateTime, nullable=True, index=True)
    response_note = Column(Text, default="")
    council_json = Column(Text, default="")
    task_id = Column(Integer, nullable=True)


class Client(Base):
    __tablename__ = "clients"
    id = Column(Integer, primary_key=True)
    created_at = Column(DateTime, default=utcnow, index=True)
    name = Column(String(200), default="")
    company = Column(String(200), default="")
    email = Column(String(200), unique=True, index=True)
    industry = Column(String(120), default="")
    handle = Column(String(120), default="")
    lead_id = Column(Integer, nullable=True)
    proposal_id = Column(Integer, nullable=True)
    password_hash = Column(String(300), default="")
    plan = Column(String(120), default="Growth Starter Pack")
    status = Column(String(20), default="Onboarding")  # Onboarding / Active
    onboarded_at = Column(DateTime, nullable=True)
    last_login_at = Column(DateTime, nullable=True)
    credentials_sent_to = Column(String(200), default="")


class Deliverable(Base):
    """Content made by the content team: post copy, graphic, video (reel), trend report for a client or prospect."""
    __tablename__ = "deliverables"
    id = Column(Integer, primary_key=True)
    created_at = Column(DateTime, default=utcnow, index=True)
    client_id = Column(Integer, nullable=True, index=True)
    lead_id = Column(Integer, nullable=True, index=True)
    proposal_id = Column(Integer, nullable=True)
    kind = Column(String(20), index=True)  # post / graphic / video
    title = Column(String(300), default="")
    body = Column(Text, default="")       # caption / copy / script
    spec_json = Column(Text, default="")  # graphic design spec or video scenes
    status = Column(String(30), default="Draft", index=True)  # Draft / Sample / Delivered / Approved / Changes requested
    agent = Column(String(30), default="")
    task_id = Column(Integer, nullable=True)
    delivered_at = Column(DateTime, nullable=True)
    feedback = Column(Text, default="")


class TrendReport(Base):
    __tablename__ = "trend_reports"
    id = Column(Integer, primary_key=True)
    created_at = Column(DateTime, default=utcnow, index=True)
    industry = Column(String(120), index=True)
    title = Column(String(300), default="")
    summary = Column(Text, default="")
    trends_json = Column(Text, default="")
    hashtags_json = Column(Text, default="")
    source = Column(String(300), default="")
    task_id = Column(Integer, nullable=True)


class ClientMessage(Base):
    __tablename__ = "client_messages"
    id = Column(Integer, primary_key=True)
    created_at = Column(DateTime, default=utcnow, index=True)
    client_id = Column(Integer, index=True)
    sender = Column(String(20))  # client / agency
    content = Column(Text)
    handled = Column(Boolean, default=False)


def _add_missing_columns():
    """create_all() never alters existing tables, so add new columns to old tables here."""
    from sqlalchemy import inspect, text
    insp = inspect(engine)
    wanted = {"tasks": {"client_id": "INTEGER", "lead_id": "INTEGER"}}
    with engine.begin() as conn:
        for table, cols in wanted.items():
            if not insp.has_table(table):
                continue
            have = {c["name"] for c in insp.get_columns(table)}
            for col, typ in cols.items():
                if col not in have:
                    conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {col} {typ}"))


def init_db():
    Base.metadata.create_all(engine)
    _add_missing_columns()


def get_setting(db, key, default=""):
    s = db.get(Setting, key)
    return s.value if s else default


def set_setting(db, key, value):
    s = db.get(Setting, key)
    if s:
        s.value = value
    else:
        db.add(Setting(key=key, value=value))
    db.commit()


def log(db, agent, message, level="info"):
    db.add(Activity(agent=agent, message=message[:2000], level=level))
    db.commit()
