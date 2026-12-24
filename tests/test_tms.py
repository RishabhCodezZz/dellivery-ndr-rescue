"""The TMS connection must survive failures without ever saving twice."""
import httpx
import pytest

from app import tms
from app.tms import Tms, TmsRejected, TmsUnavailable


@pytest.fixture(autouse=True)
def fast(monkeypatch):
    clock = [0.0]
    monkeypatch.setattr(tms.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(tms.time, "sleep", lambda s: clock.__setitem__(0, clock[0] + s))
    monkeypatch.setattr(tms, "count", tms._count_here)
    tms._calls.clear()
    tms._pincodes.clear()
    return clock


def client(handler, **kw):
    return Tms("k", "http://tms", httpx.Client(transport=httpx.MockTransport(handler)), **kw)


def test_lost_reply_is_retried_with_the_same_key_and_saved_once():
    saved, keys = {}, []

    def handler(req):
        key = req.headers["Idempotency-Key"]
        keys.append(key)
        saved.setdefault(key, req.content)
        if len(keys) == 1:
            raise httpx.ReadTimeout("reply lost")  # it WAS saved
        return httpx.Response(200, json={"status": "REATTEMPT_SCHEDULED"})

    client(handler).write("A1", "reattempt", {"date": "2026-12-24", "slot": "morning"}, "c1-1")
    assert keys == ["c1-1", "c1-1"] and len(saved) == 1


def test_waits_as_long_as_the_tms_asks(fast):
    replies = [httpx.Response(429, headers={"Retry-After": "37"}), httpx.Response(200, json={"data": []})]
    assert client(lambda r: replies.pop(0)).ndr("X") is None
    assert fast[0] >= 37


def test_a_clear_no_is_not_retried():
    n = []

    def handler(req):
        n.append(1)
        return httpx.Response(422, json={"error": {"code": "BAD_DATE", "message": "no"}})

    with pytest.raises(TmsRejected) as e:
        client(handler).write("A1", "reattempt", {}, "k")
    assert e.value.code == "BAD_DATE" and len(n) == 1


def test_gives_up_in_the_end(fast):
    with pytest.raises(TmsUnavailable):
        client(lambda r: httpx.Response(500), patience=20).ndr("X")
    assert fast[0] <= 20


def test_never_faster_than_the_limit(fast):
    times = []

    def handler(req):
        times.append(fast[0])
        return httpx.Response(200, json={"data": []})

    c = client(handler, patience=500)
    for _ in range(90):
        c.ndr("X")
    assert all(sum(t <= x < t + 60 for x in times) <= 30 for t in times)


def test_a_save_without_a_key_is_refused():
    with pytest.raises(ValueError):
        client(lambda r: httpx.Response(200, json={})).write("A1", "rto", {}, "")
