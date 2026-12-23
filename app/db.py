"""Notebook: remembers every conversation, message and event.

Postgres on Render, a local file while developing. The same code works with both.
"""
import json
import os
import statistics
import uuid
from datetime import datetime

import sqlalchemy as sa

meta = sa.MetaData()
conversations = sa.Table(
    "conversations", meta,
    sa.Column("id", sa.String, primary_key=True),
    sa.Column("awb", sa.String, index=True, nullable=False),
    sa.Column("source", sa.String, nullable=False),    # "pilot" or "eval" (the judges)
    # The judges' practice key: needed for later messages in the chat. Never shown or logged. Empty for our own.
    sa.Column("tms_key", sa.String, nullable=False),
    # open, staff (needs a person), human (a person is chatting), no_reply, resolved, returned, closed, opted_out
    sa.Column("status", sa.String, index=True, nullable=False),
    sa.Column("ndr_id", sa.String, index=True, nullable=False),
    sa.Column("phone", sa.String, index=True, nullable=False),
    sa.Column("brand", sa.String, nullable=False),
    sa.Column("reason", sa.String, nullable=False),
    sa.Column("customer", sa.String, nullable=False),
    sa.Column("lang", sa.String, nullable=False),
    sa.Column("resolved_at", sa.DateTime(timezone=True)),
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


class Store:
    def __init__(self, engine: sa.Engine):
        self.engine = engine

    def create(self, ndr: dict, state: dict, source: str, tms_key: str, at: datetime) -> dict:
        who = ndr.get("customer") or {}
        row = {"id": uuid.uuid4().hex, "awb": ndr["awb"], "source": source, "tms_key": tms_key, "status": "open",
               "ndr_id": ndr.get("ndr_id") or "", "phone": who.get("phone") or "", "customer": who.get("name") or "",
               "brand": ndr.get("brand") or "", "reason": ndr.get("reason_code") or "", "lang": state["lang"], "resolved_at": None,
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
                      .values(status=conv["status"], state=json.dumps(conv["state"]), lang=conv["state"]["lang"],
                              resolved_at=conv["resolved_at"], updated_at=at))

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

    def opted_out(self, awb: str, phone: str = "") -> bool:
        """Has this parcel, or this phone number in our own pilot, asked us to stop?"""
        c = conversations.c
        same = c.awb == awb
        if phone:
            same = sa.or_(same, sa.and_(c.phone == phone, c.source == "pilot"))
        with self.engine.begin() as db:
            return db.execute(sa.select(c.id).where(same, c.status == "opted_out")).first() is not None

    def by_ndr(self, ndr_id: str) -> str | None:
        c = conversations.c
        with self.engine.begin() as db:
            return db.execute(sa.select(c.id).where(c.ndr_id == ndr_id, c.source == "pilot")).scalar()

    # ---------- for the staff screen ----------

    def _filters(self, source: str, status: str = "", reason: str = "", lang: str = "", brand: str = "", search: str = "") -> list:
        c, out = conversations.c, []
        for column, value in ((c.source, source), (c.status, status), (c.reason, reason), (c.lang, lang), (c.brand, brand)):
            if value:
                out.append(column == value)
        if search:
            like = f"%{search.replace('%', '').replace('_', '')}%"
            out.append(sa.or_(c.awb.ilike(like), c.customer.ilike(like), c.brand.ilike(like), c.phone.like(like)))
        return out

    def search(self, limit: int = 50, offset: int = 0, **filters) -> list[dict]:
        c = conversations.c
        needs_person_first = sa.case((c.status == "staff", 0), (c.status == "human", 1), else_=2)
        with self.engine.begin() as db:
            rows = db.execute(sa.select(c.id, c.awb, c.status, c.brand, c.reason, c.customer, c.lang, c.source, c.updated_at)
                              .where(*self._filters(**filters)).order_by(needs_person_first, c.updated_at.desc(), c.id).limit(limit).offset(offset))
            return [dict(r) for r in rows.mappings()]

    def numbers(self, source: str) -> dict:
        """The results Ritu asked for."""
        c, m = conversations.c, messages.c
        with self.engine.begin() as db:
            by_status = dict(db.execute(sa.select(c.status, sa.func.count()).where(*self._filters(source)).group_by(c.status)).all())
            ours = sa.select(c.id).where(*self._filters(source))
            contacted = db.execute(sa.select(sa.func.count(sa.distinct(m.conversation_id))).where(m.sender == "agent", m.conversation_id.in_(ours))).scalar()
            replied = db.execute(sa.select(sa.func.count(sa.distinct(m.conversation_id))).where(m.sender == "customer", m.conversation_id.in_(ours))).scalar()
            cost = db.execute(sa.select(sa.func.coalesce(sa.func.sum(events.c.cost_usd), 0)).where(events.c.conversation_id.in_(ours))).scalar()
            times = db.execute(sa.select(c.created_at, c.resolved_at).where(*self._filters(source), c.resolved_at.is_not(None))).all()
            saved = [events.c.kind.in_(("reattempt_booked", "address_updated", "switched_to_online_payment")), events.c.conversation_id.in_(ours)]
            rescued = db.execute(sa.select(sa.func.count(sa.distinct(events.c.conversation_id))).join(conversations, c.id == events.c.conversation_id)
                                 .where(*saved, c.status != "returned")).scalar()
        rupees = float(cost) * float(os.getenv("USD_INR") or 90)
        return {"total": sum(by_status.values()), "by_status": by_status, "contacted": contacted, "replied": replied,
                "resolved": len(times), "rescued": rescued, "rescued_pct": round(100 * rescued / contacted, 1) if contacted else None,
                "median_minutes": round(statistics.median((b - a).total_seconds() / 60 for a, b in times), 1) if times else None,
                "ai_cost_inr": round(rupees, 2), "cost_per_rescue_inr": round(rupees / rescued, 2) if rescued else None}

    def brands(self) -> list[str]:
        with self.engine.begin() as db:
            return list(db.execute(sa.select(conversations.c.brand).distinct().order_by(conversations.c.brand)).scalars())
