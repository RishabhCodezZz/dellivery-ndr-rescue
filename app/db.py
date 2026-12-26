"""Notebook: remembers every conversation, message and event.

Postgres online, a local file while developing. The same code works with both.
It also holds what several copies of the site must share: who is busy with which chat, and the counters.
"""
import hashlib
import json
import os
import statistics
import threading
import time
import uuid
from collections import defaultdict
from contextlib import contextmanager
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

notes = sa.Table("notes", meta, sa.Column("name", sa.String, primary_key=True))  # things to remember after a restart
facts = sa.Table("facts", meta, sa.Column("name", sa.String, primary_key=True), sa.Column("value", sa.Text, nullable=False))  # the same, with a value
turns = sa.Table(  # who used a limited thing, and when: TMS requests, demo chats, login tries
    "turns", meta,
    sa.Column("id", sa.Integer, primary_key=True),
    sa.Column("name", sa.String, index=True, nullable=False),
    sa.Column("at", sa.Float, nullable=False),
)


def _lock_number(name: str) -> int:
    return int.from_bytes(hashlib.sha256(name.encode()).digest()[:8], signed=True)


def connect(url: str | None = None) -> sa.Engine:
    url = (url or os.getenv("DATABASE_URL") or "").strip()  # a copied address may bring a space or tab along
    if not url and os.getenv("VERCEL"):  # a local file would vanish there, and every chat with it
        raise RuntimeError("Set DATABASE_URL to the Postgres address")
    url = url or "sqlite:///ndr.db"
    url = url.replace("postgres://", "postgresql://", 1).replace("postgresql://", "postgresql+psycopg://", 1)
    extra = {}
    if url.startswith("sqlite"):
        extra["connect_args"] = {"check_same_thread": False}
        if url == "sqlite://":  # in memory, for tests
            extra["poolclass"] = sa.StaticPool
    else:
        extra["connect_args"] = {"prepare_threshold": None}  # hosted databases share connections, which breaks prepared statements
    engine = sa.create_engine(url, pool_pre_ping=True, hide_parameters=True, **extra)  # an error must not write a phone number to the log
    with engine.begin() as c:
        if engine.dialect.name == "postgresql":  # two copies starting together must not both create the tables
            c.execute(sa.select(sa.func.pg_advisory_xact_lock(_lock_number("tables"))))
        meta.create_all(c)
    return engine


class Store:
    def __init__(self, engine: sa.Engine):
        self.engine = engine
        self._here = defaultdict(threading.Lock)
        # Locks keep a connection busy while they are held, so they get their own: else waiting chats could use up all of them
        self._lock_engine = sa.create_engine(engine.url, pool_pre_ping=True, hide_parameters=True, max_overflow=40, connect_args={"prepare_threshold": None}
                                             ) if engine.dialect.name == "postgresql" else None

    # ---------- shared by all copies of the site ----------

    @contextmanager
    def lock(self, name: str, wait: bool = True):
        """Only one at a time, over all copies of the site. Gives True, or False if someone else has it and we don't wait.

        Postgres lets go by itself when the transaction ends, also when a copy is killed halfway.
        """
        here = self._here[name]
        if not here.acquire(blocking=wait):
            yield False
            return
        try:
            if self._lock_engine is None:
                yield True
                return
            with self._lock_engine.begin() as c:
                if wait:
                    c.execute(sa.select(sa.func.pg_advisory_xact_lock(_lock_number(name))))
                    yield True
                else:
                    yield c.execute(sa.select(sa.func.pg_try_advisory_xact_lock(_lock_number(name)))).scalar()
        finally:
            here.release()

    def take_turn(self, name: str, limit: int, window: float) -> float:
        """Count one use if there were fewer than `limit` in the last `window` seconds. Gives 0, or how many seconds to wait."""
        t = turns.c
        with self.lock(f"turns:{name}"), self.engine.begin() as db:
            now = time.time()
            db.execute(turns.delete().where(t.name == name, t.at <= now - window))
            used, oldest = db.execute(sa.select(sa.func.count(), sa.func.min(t.at)).where(t.name == name)).one()
            if used < limit:
                db.execute(turns.insert().values(name=name, at=now))
                return 0.0
            return max(oldest + window - now, 0.01)

    def forget_turns(self, name: str):
        with self.engine.begin() as db:
            db.execute(turns.delete().where(turns.c.name == name))

    def fact(self, name: str) -> str | None:
        with self.engine.begin() as db:
            return db.execute(sa.select(facts.c.value).where(facts.c.name == name)).scalar()

    def set_fact(self, name: str, value: str):
        with self.lock(f"fact:{name}"), self.engine.begin() as db:
            if not db.execute(facts.update().where(facts.c.name == name).values(value=value)).rowcount:
                db.execute(facts.insert().values(name=name, value=value))

    def create(self, ndr: dict, state: dict, source: str, tms_key: str, at: datetime, status: str = "open") -> dict:
        who = ndr.get("customer") or {}
        row = {"id": uuid.uuid4().hex, "awb": ndr["awb"], "source": source, "tms_key": tms_key, "status": status,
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

    def older(self, awb: str) -> list[str]:
        """Our own chats about this parcel so far that were not stopped."""
        c = conversations.c
        with self.engine.begin() as db:
            return list(db.execute(sa.select(c.id).where(c.awb == awb, c.source == "pilot", c.status != "opted_out")).scalars())

    def by_ndr(self, ndr_id: str) -> str | None:
        c = conversations.c
        with self.engine.begin() as db:
            return db.execute(sa.select(c.id).where(c.ndr_id == ndr_id, c.source == "pilot")).scalar()

    def idle_parcel(self, customer: str, reason: str, quiet_since: datetime) -> dict | None:
        """A parcel of this customer that nobody used lately, with nothing saved or waiting. The same reason if there is one."""
        c = conversations.c
        used = sa.select(c.awb).where(sa.or_(c.updated_at > quiet_since, c.status.in_(("opted_out", "human")),
                                             c.state.not_like('%"done": []%'), c.state.not_like('%"outbox": []%')))
        with self.engine.begin() as db:
            found = db.execute(sa.select(c.ndr).where(c.source == "pilot", c.customer == customer, c.awb.not_in(used))
                               .order_by(sa.case((c.reason == reason, 0), else_=1), c.updated_at).limit(1)).scalar()
        return json.loads(found) if found else None

    def remembers(self, name: str) -> bool:
        with self.engine.begin() as db:
            return db.execute(sa.select(notes).where(notes.c.name == name)).first() is not None

    def remember(self, name: str):
        with self.lock(f"note:{name}"):
            if not self.remembers(name):
                with self.engine.begin() as db:
                    db.execute(notes.insert().values(name=name))

    # ---------- for the staff screen ----------

    def timeline(self, awb: str) -> list[dict]:
        """Everything that happened to a parcel, also when it failed twice and had two chats."""
        with self.engine.begin() as db:
            return [dict(r) for r in db.execute(sa.select(events).where(events.c.awb == awb).order_by(events.c.id)).mappings()]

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
        c, m = conversations.c, messages.c
        rank = sa.case((c.status == "staff", 0), (c.status == "human", 1), (c.status == "no_reply", 2), else_=3)
        waiting = sa.case((c.status.in_(("staff", "no_reply")), c.updated_at))  # who needs a person: longest wait first. All others: newest first
        last_sender = sa.select(m.sender).where(m.conversation_id == c.id).order_by(m.id.desc()).limit(1).scalar_subquery()
        e = events.c  # why a person is needed: the newest reason we wrote down
        why = sa.select(sa.case((e.kind == "tms_unavailable", "TMS not answering"), else_=e.detail)).where(
            e.conversation_id == c.id, e.kind.in_(("handed_to_staff", "tms_unavailable"))).order_by(e.id.desc()).limit(1).scalar_subquery()
        with self.engine.begin() as db:
            rows = db.execute(sa.select(c.id, c.awb, c.status, c.brand, c.reason, c.customer, c.lang, c.source, c.updated_at, last_sender.label("last_sender"), why.label("why"))
                              .where(*self._filters(**filters)).order_by(rank, waiting, c.updated_at.desc(), c.id).limit(limit).offset(offset))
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
            # Rescued = a new delivery is booked in the TMS. A new address alone brings no courier.
            rescued = db.execute(sa.select(sa.func.count()).where(*self._filters(source), c.state.not_like('%"booked": null%'))).scalar()
        rupees = float(cost) * float(os.getenv("USD_INR") or 90)
        return {"total": sum(by_status.values()), "by_status": by_status, "contacted": contacted, "replied": replied,
                "resolved": len(times), "rescued": rescued, "rescued_pct": round(100 * rescued / contacted, 1) if contacted else None,
                "median_minutes": round(statistics.median((b - a).total_seconds() / 60 for a, b in times), 1) if times else None,
                "ai_cost_inr": round(rupees, 2), "cost_per_rescue_inr": round(rupees / rescued, 2) if rescued else None}

    def brands(self) -> list[str]:
        with self.engine.begin() as db:
            return list(db.execute(sa.select(conversations.c.brand).distinct().order_by(conversations.c.brand)).scalars())
