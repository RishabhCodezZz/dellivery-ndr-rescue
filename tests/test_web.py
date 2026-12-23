"""The website: who may see what, and the exact shape the judges' tests expect."""
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from app import main
from app.agent import IST
from tests.fake_tms import FakeTms

STAFF = ("anyone", "test-password")
NDR = {"ndr_id": "N1", "awb": "DLV1", "brand": "Plum", "reason_code": "CUSTOMER_NOT_REACHABLE", "courier_remark": "", "attempt_no": 1, "cod_amount": 499,
       "items": [{"name": "Kurta"}], "customer": {"name": "Kavya Sharma", "phone": "9167021521", "preferred_language": "en"},
       "address": {"line1": "108, Civil Lines", "city": "Mumbai", "pincode": "400013"}}


@pytest.fixture
def web(monkeypatch):
    now = datetime(2026, 12, 23, 10, 0, tzinfo=IST)
    tms = FakeTms(now.date())
    monkeypatch.setattr(main.agent, "tms_for", lambda conv: tms)
    monkeypatch.setattr(main.agent, "clock", lambda: now)
    monkeypatch.setattr(main.Tms, "ndr", lambda self, awb: NDR if awb == "DLV1" else None)
    client = TestClient(main.app)
    client.tms = tms
    return client


def test_judges_hooks(web):
    r = web.post("/api/eval/conversations", json={"awb": "DLV1", "tms_api_key": "secret-key"})
    assert r.status_code == 200 and set(r.json()) == {"conversation_id", "messages"} and set(r.json()["messages"][0]) == {"text"}
    url = f"/api/eval/conversations/{r.json()['conversation_id']}/messages"
    web.post(url, json={"text": "tomorrow evening"})
    done = web.post(url, json={"text": "Yes, correct"}).json()
    assert set(done) == {"messages"} and web.tms.writes == [("reattempt", {"date": "2026-12-24", "slot": "evening"})]
    assert web.post("/api/eval/conversations", json={"awb": "NOPE", "tms_api_key": "k"}).status_code == 404


def test_staff_pages_need_the_password(web):
    for method, path in (("GET", "/ops"), ("GET", "/api/ops/conversations"), ("GET", "/api/ops/conversations/x"), ("POST", "/api/ops/conversations/x")):
        assert web.request(method, path, json={"action": "takeover"}).status_code == 401, path
        assert web.request(method, path, json={"action": "takeover"}, auth=("anyone", "wrong")).status_code == 401, path
    assert web.get("/ops", auth=STAFF).status_code == 200


def test_no_password_set_means_nobody_gets_in(web, monkeypatch):
    monkeypatch.setenv("STAFF_PASSWORD", "")
    assert web.get("/ops", auth=("anyone", "")).status_code == 401


def test_takeover_from_the_staff_screen(web):
    cid = main.agent.start({**NDR, "awb": "DLV2", "ndr_id": "N2"})[0]["id"]
    ops, chat = f"/api/ops/conversations/{cid}", f"/api/chat/{cid}"
    assert web.post(ops, json={"action": "takeover"}, auth=STAFF).json()["status"] == "human"
    web.post(ops, json={"action": "message", "text": "Hello, this is Fatima"}, auth=STAFF)
    assert web.post(chat, json={"text": "tomorrow please"}).json()["messages"][-1]["sender"] == "customer"  # the agent stays silent
    assert [m["sender"] for m in web.get(chat).json()["messages"]] == ["agent", "staff", "customer"]
    assert web.post(ops, json={"action": "book", "date": "2026-12-27", "slot": "morning"}, auth=STAFF).status_code == 409
    seen = web.post(ops, json={"action": "book", "date": "2026-12-24", "slot": "morning"}, auth=STAFF).json()
    assert seen["booked"] == {"date": "2026-12-24", "slot": "morning"} and "reattempt_booked" in [e["kind"] for e in seen["timeline"]]
    found = web.get("/api/ops/conversations", params={"search": "DLV2"}, auth=STAFF).json()
    assert [r["id"] for r in found["rows"]] == [cid] and found["numbers"]["contacted"] >= 1


def test_customers_never_receive_keys_or_contact_details(web):
    cid = web.post("/api/eval/conversations", json={"awb": "DLV1", "tms_api_key": "secret-key"}).json()["conversation_id"]
    assert "secret-key" not in web.get(f"/api/ops/conversations/{cid}", auth=STAFF).text + web.get("/api/ops/conversations?source=eval", auth=STAFF).text
    page = web.get(f"/api/chat/{cid}").text
    for private in ("9167021521", "Civil Lines", "Kavya", "secret-key"):
        assert private not in page
