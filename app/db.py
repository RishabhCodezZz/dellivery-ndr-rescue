"""Notebook: remembers every conversation, message and event.

Postgres on Render, a local file while developing. The same code works with both.
"""
import json
import os
import uuid
from datetime import datetime, timezone

import sqlalchemy as sa

meta = sa.MetaData()
conversations = sa.Table(
    "conversations", meta,
    sa.Column("id", sa.String, primary_key=True),
    sa.Column("awb", sa.String, index=True, nullable=False),
    sa.Column("source", sa.String, nullable=False),    # "pilot" or "eval" (the judges)
    # The judges' practice key: needed for later messages in the chat. Never shown or logged. Empty for our own.
    sa.Column("tms_key", sa.String, nullable=False),
    sa.Column("status", sa.String, index=True, nullable=False),
    sa.Column("ndr", sa.Text, nullable=False),
    sa.Column("state", sa.Text, nullable=False),
    sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
)
messages = sa.Table(
    "messages", meta,
    sa.Column("id", sa.Integer, primary_key=True),
    sa.Column("conversation_id", sa.String, index=True, nullable=False),
    sa.Column("sender", sa.String, nullable=False),    # customer, agent or staff
    sa.Column("text", sa.Text, nullable=False),
    sa.Column("at", sa.DateTime(timezone=True), nullable=False),
)
events = sa.Table(  # the timeline. No phone numbers or addresses in here.
    "events", meta,
    sa.Column("id", sa.Integer, primary_key=True),
    sa.Column("conversation_id", sa.String, index=True, nullable=False),
    sa.Column("awb", sa.String, index=True, nullable=False),
    sa.Column("kind", sa.String, nullable=False),
    sa.Column("detail", sa.Text, nullable=False),
    sa.Column("cost_usd", sa.Float, nullable=False, default=0.0),
    sa.Column("at", sa.DateTime(timezone=True), nullable=False),
)


def connect(url: str | None = None) -> sa.Engine:
    url = url or os.getenv("DATABASE_URL") or "sqlite:///ndr.db"
    url = url.replace("postgres://", "postgresql://", 1).replace("postgresql://", "postgresql+psycopg://", 1)
    extra = {}
    if url.startswith("sqlite"):
        extra["connect_args"] = {"check_same_thread": False}
        if url == "sqlite://":  # in memory, for tests
            extra["poolclass"] = sa.StaticPool
    engine = sa.create_engine(url, pool_pre_ping=True, **extra)
    meta.create_all(engine)
    return engine


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Store:
    def __init__(self, engine: sa.Engine):
        self.engine = engine

    def create(self, ndr: dict, state: dict, source: str, tms_key: str, at: datetime) -> dict:
        row = {"id": uuid.uuid4().hex, "awb": ndr["awb"], "source": source, "tms_key": tms_key, "status": "open",
               "ndr": json.dumps(ndr), "state": json.dumps(state), "created_at": at, "updated_at": at}
        with self.engine.begin() as c:
            c.execute(conversations.insert().values(**row))
        return {**row, "ndr": ndr, "state": state}

    def get(self, cid: str) -> dict | None:
        with self.engine.begin() as c:
            row = c.execute(sa.select(conversations).where(conversations.c.id == cid)).mappings().first()
        return {**row, "ndr": json.loads(row["ndr"]), "state": json.loads(row["state"])} if row else None

    def save(self, conv: dict, at: datetime):
        with self.engine.begin() as c:
            c.execute(conversations.update().where(conversations.c.id == conv["id"])
                      .values(status=conv["status"], state=json.dumps(conv["state"]), updated_at=at))

    def add_message(self, cid: str, sender: str, text: str, at: datetime):
        with self.engine.begin() as c:
            c.execute(messages.insert().values(conversation_id=cid, sender=sender, text=text, at=at))

    def add_event(self, conv: dict, kind: str, detail: str, at: datetime, cost_usd: float = 0.0):
        with self.engine.begin() as c:
            c.execute(events.insert().values(conversation_id=conv["id"], awb=conv["awb"], kind=kind, detail=detail, cost_usd=cost_usd, at=at))

    def rows(self, table: sa.Table, cid: str) -> list[dict]:
        with self.engine.begin() as c:
            return [dict(r) for r in c.execute(sa.select(table).where(table.c.conversation_id == cid).order_by(table.c.id)).mappings()]

    def due(self, quiet_since: datetime) -> list[str]:
        """Conversations with an unsaved fix, or open ones where nothing has happened for a while."""
        c = conversations.c
        with self.engine.begin() as db:
            return list(db.execute(sa.select(c.id).where(sa.or_(
                c.state.not_like('%"outbox": []%'), sa.and_(c.status == "open", c.updated_at <= quiet_since)))).scalars())

    def opted_out(self, awb: str) -> bool:
        with self.engine.begin() as c:
            return c.execute(sa.select(conversations.c.id).where(conversations.c.awb == awb, conversations.c.status == "opted_out")).first() is not None
