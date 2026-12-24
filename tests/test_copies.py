"""On Vercel several copies of the site run at once, and nothing runs between visits.

The tests with `copies` need a real Postgres: set TEST_DATABASE_URL to an EMPTY one. Without it they are skipped.
"""
import os
import threading
import time
from collections import defaultdict
from datetime import datetime, timedelta

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient

from app import db, main
from app.agent import IST, Agent
from app.db import Store, connect
from tests.fake_tms import FakeTms
from tests.test_agent import Feed

NOW = datetime(2026, 12, 23, 10, 0, tzinfo=IST)


# ---------- the timer's address ----------

@pytest.fixture
def site(monkeypatch):
    store = Store(connect("sqlite://"))
    monkeypatch.setattr(main, "agent", Agent(store, tms_for=lambda c: FakeTms(NOW.date()), clock=lambda: NOW))
    monkeypatch.setenv("POLL_TMS", "1")
    monkeypatch.setenv("CRON_SECRET", "timer-secret")
    monkeypatch.setenv("PUBLIC_URL", "https://site.example")
    feed, told = Feed(3), []
    monkeypatch.setattr(main.Tms, "ndr_page", lambda self, page, spare=10: feed.ndr_page(page))
    monkeypatch.setattr(main.Tms, "shipment", lambda self, awb: feed.shipment(awb))
    monkeypatch.setattr(main.Tms, "webhook", lambda self, url: told.append(url))
    client = TestClient(main.app)  # not started with "with", so no background clock: as on Vercel
    client.feed, client.told, client.store = feed, told, store
    client.tick = lambda secret="timer-secret": client.get("/api/tick", headers={"Authorization": f"Bearer {secret}"})
    return client


def test_only_the_timer_may_use_its_address(site, monkeypatch):
    assert site.get("/api/tick").status_code == site.tick("wrong").status_code == site.tick("").status_code == 401
    monkeypatch.setenv("CRON_SECRET", "")
    assert site.tick("").status_code == site.tick().status_code == 401
    assert site.feed.asked == []


def test_one_visit_does_a_whole_round_and_signs_up_once(site):
    assert site.tick().status_code == site.tick().status_code == 200
    assert site.store.by_ndr("N0") and site.store.by_ndr("N2")
    assert site.told == [f"https://site.example/webhooks/tms/{main.WEBHOOK_PATH}"]


def test_a_reminder_goes_out_when_the_timer_comes(site, monkeypatch):
    site.tick()
    monkeypatch.setattr(main.agent, "clock", lambda: NOW + timedelta(minutes=61))
    site.tick(), site.tick()
    assert [e["kind"] for e in site.store.timeline("A0")].count("reminder_sent") == 1


def test_an_alert_is_handled_before_we_answer(site):
    assert site.post(f"/webhooks/tms/{main.WEBHOOK_PATH}").status_code == 200
    assert site.store.by_ndr("N2")
    assert site.post("/webhooks/tms/guess").status_code == 404


def test_an_alert_during_a_read_is_not_lost(site, monkeypatch):
    real, late = main.agent.poll, []

    def poll(api, until):
        found = real(api, until)
        if not late:  # a second alert comes in when this read is already past the new case
            site.feed.rows.append(Feed.row(77))
            late.append(threading.Thread(target=main.look))
            late[0].start(), late[0].join(5)
        return found

    monkeypatch.setattr(main.agent, "poll", poll)
    main.look()
    assert site.store.by_ndr("N77")


def test_a_long_read_stops_in_time_and_goes_on_after_a_restart():
    store, feed = Store(connect("sqlite://")), Feed(120)
    page = feed.ndr_page
    feed.ndr_page = lambda n: page(n) if n < 3 else pytest.fail("read on after the time was up")
    until = [float("inf")]
    seen = store.by_ndr
    store.by_ndr = lambda n: (until.__setitem__(0, 0) if n == "N60" else None, seen(n))[1]

    class Until(float):  # the time is up at the 60th case
        def __lt__(self, now):
            return until[0] < now

    Agent(store, clock=lambda: NOW).poll(feed, Until("inf"))
    assert store.by_ndr("N59") and not store.by_ndr("N61") and not store.remembers("feed_read")
    feed.ndr_page, feed.asked = page, []
    Agent(store, clock=lambda: NOW).poll(feed)  # a new copy
    assert store.by_ndr("N119") and store.remembers("feed_read") and feed.asked == [1, 2, 3]


# ---------- counters ----------

def test_turns_run_out_and_come_back(monkeypatch):
    store, now = Store(connect("sqlite://")), [1000.0]
    monkeypatch.setattr(db.time, "time", lambda: now[0])
    assert [store.take_turn("x", 2, 60) for _ in range(3)] == [0, 0, 60]
    assert store.take_turn("y", 2, 60) == 0
    now[0] += 61
    assert store.take_turn("x", 2, 60) == 0


def test_a_missing_database_on_vercel_is_said_clearly(monkeypatch):
    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.setenv("DATABASE_URL", "")
    with pytest.raises(RuntimeError, match="DATABASE_URL"):
        connect()


# ---------- two copies on one real Postgres ----------

class SlowTms(FakeTms):
    """Remembers which body came with which number, and is slow enough for two copies to get in each other's way."""
    def __init__(self, today):
        super().__init__(today)
        self.bodies = defaultdict(set)

    def write(self, awb, action, body, idem):
        self.bodies[idem].add((awb, action, str(body)))
        time.sleep(0.15)
        return super().write(awb, action, body, idem)


@pytest.fixture
def copies(monkeypatch):
    url = os.getenv("TEST_DATABASE_URL")
    if not url:
        pytest.skip("needs TEST_DATABASE_URL")
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    tms, made = SlowTms(NOW.date()), []

    def start():  # both also create the tables at the same moment
        made.append(Agent(Store(connect(url)), tms_for=lambda c: tms, clock=lambda: NOW))

    together(start, start)
    with made[0].store.engine.begin() as c:
        for table in db.meta.sorted_tables:
            c.execute(table.delete())
    made[0].tms = tms
    yield made
    for a in made:
        a.store.engine.dispose(), a.store._lock_engine.dispose()


def together(*jobs):
    ready, errors = threading.Barrier(len(jobs)), []

    def go(job):
        ready.wait()
        try:
            job()
        except Exception as e:
            errors.append(e)

    threads = [threading.Thread(target=go, args=(j,)) for j in jobs]
    [t.start() for t in threads], [t.join(40) for t in threads]
    assert not errors and not any(t.is_alive() for t in threads), errors


def booked(tms):
    return [w for w in tms.writes if w[0] == "reattempt"]


def test_two_yes_at_once_book_once(copies):
    a, b = copies
    for i in range(8):
        cid = a.start(Feed.row(i))[0]["id"]
        a.receive(cid, "tomorrow evening")
        together(lambda: a.receive(cid, "yes"), lambda: b.receive(cid, "yes"))
        assert len(booked(a.tms)) == i + 1
    assert all(len(bodies) == 1 for bodies in a.tms.bodies.values())


def test_two_different_days_at_once_never_share_a_number(copies):
    a, b = copies
    cid = a.start(Feed.row(1))[0]["id"]
    a.staff(cid, "takeover")
    together(lambda: a.staff(cid, "book", day="2026-12-24", slot="morning"), lambda: b.staff(cid, "book", day="2026-12-26", slot="evening"))
    assert len(booked(a.tms)) == 2 and all(len(bodies) == 1 for bodies in a.tms.bodies.values())
    assert a.store.get(cid)["state"]["booked"] == booked(a.tms)[-1][1]  # what we show is what the TMS has


def test_the_timer_and_the_customer_at_once_save_once(copies):
    a, b = copies
    cid = a.start(Feed.row(1))[0]["id"]
    a.tms.down = True
    a.receive(cid, "tomorrow evening"), a.receive(cid, "yes")
    a.tms.down = False
    together(lambda: a.tick(cid), lambda: b.receive(cid, "yes"), lambda: b.tick(cid))
    assert len(booked(a.tms)) == 1


def test_two_reads_at_once_start_one_chat_per_parcel(copies):
    a, b = copies
    feed = Feed(60)
    together(lambda: a.poll(feed), lambda: b.poll(feed))
    with a.store.engine.begin() as c:
        assert c.execute(sa.select(sa.func.count()).select_from(db.conversations)).scalar() == 60


def test_the_limit_counts_all_copies_together(copies):
    a, b = copies
    waits = []
    together(*[lambda s=s: [waits.append(s.take_turn("x", 28, 60)) for _ in range(10)] for s in (a.store, b.store, a.store, b.store)])
    assert waits.count(0) == 28 and len(waits) == 40


def test_many_waiting_chats_do_not_use_up_the_connections(copies):
    a, _ = copies
    cid = a.start(Feed.row(1))[0]["id"]
    together(*[lambda: a.receive(cid, "hello")] * 35)


def test_a_lost_lock_holder_does_not_block_the_chat(copies):
    a, b = copies
    held = a.store.lock("chat")
    held.__enter__()
    with b.store.lock("chat", wait=False) as ours:
        assert not ours
    with b.store.engine.begin() as c:  # what Postgres sees when Vercel kills a copy: its connection is gone
        c.execute(sa.text("select pg_terminate_backend(pid) from pg_locks where locktype = 'advisory' "
                          "and database = (select oid from pg_database where datname = current_database())"))
    together(lambda: b.store.lock("chat").__enter__())  # gets it, instead of waiting for ever
    with pytest.raises(sa.exc.DBAPIError):
        held.__exit__(None, None, None)
