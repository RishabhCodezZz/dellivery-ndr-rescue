"""The website: who may see what, and the exact shape the judges' tests expect."""
from datetime import date, datetime

import pytest
from fastapi.testclient import TestClient

from app import main
from app.agent import IST
from tests.fake_tms import FakeTms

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
    main.agent.store.forget_turns("login")
    main.agent.store.forget_turns("demo")
    return client


@pytest.fixture
def staff(web):
    client = TestClient(main.app)
    assert client.post("/api/login", json={"password": "test-password"}).status_code == 200
    return client


def test_judges_hooks(web):
    r = web.post("/api/eval/conversations", json={"awb": "DLV1", "tms_api_key": "secret-key"})
    assert r.status_code == 200 and set(r.json()) == {"conversation_id", "messages"} and set(r.json()["messages"][0]) == {"text"}
    url = f"/api/eval/conversations/{r.json()['conversation_id']}/messages"
    web.post(url, json={"text": "tomorrow evening"})
    done = web.post(url, json={"text": "Yes, correct"}).json()
    assert set(done) == {"messages"} and web.tms.writes == [("reattempt", {"date": "2026-12-24", "slot": "evening"})]
    assert web.post("/api/eval/conversations", json={"awb": "NOPE", "tms_api_key": "k"}).status_code == 404


def shut(client):
    """Every staff door is closed, and no answer makes the browser open its own password box."""
    page = client.get("/ops", follow_redirects=False)
    assert page.status_code == 303 and page.headers["location"] == "/login"
    for method, path in (("GET", "/api/ops/conversations"), ("GET", "/api/ops/conversations/x"), ("POST", "/api/ops/conversations/x")):
        r = client.request(method, path, json={"action": "takeover"})
        assert r.status_code == 401 and "www-authenticate" not in r.headers, path
    return True


def test_staff_pages_need_a_login(web, staff):
    assert shut(web) and web.get("/login").status_code == 200
    wrong = web.post("/api/login", json={"password": "wrong"})
    assert wrong.status_code == 401 and "set-cookie" not in wrong.headers and shut(web)
    assert staff.get("/ops", follow_redirects=False).status_code == staff.get("/api/ops/conversations").status_code == 200
    assert staff.get("/login", follow_redirects=False).headers["location"] == "/ops"
    staff.post("/api/logout")
    assert shut(staff)


def test_a_made_up_old_or_cancelled_login_does_not_work(web, staff, monkeypatch):
    real = staff.cookies["staff"]
    until, _, signed = real.partition(".")
    for fake in ("", ".", "x", "9999999999", f"{int(until) + 9}.{signed}", "9999999999." + "0" * 64, main._pass_card("1")):
        assert shut(TestClient(main.app, cookies={"staff": fake})), fake
    assert "test-password" not in real
    monkeypatch.setenv("STAFF_PASSWORD", "a-new-password")
    assert shut(staff)


def test_no_password_set_means_nobody_gets_in(web, monkeypatch):
    monkeypatch.setenv("STAFF_PASSWORD", "")
    assert web.post("/api/login", json={"password": ""}).status_code == 401
    assert shut(TestClient(main.app, cookies={"staff": main._pass_card("9999999999")}))


def test_the_login_cookie_is_hidden_from_scripts_and_guessing_is_slow(web):
    cookie = web.post("/api/login", json={"password": "test-password"}, headers={"x-forwarded-proto": "https"}).headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie and "secure" in cookie
    assert "secure" not in web.post("/api/login", json={"password": "test-password"}).headers["set-cookie"].lower()  # a plain localhost still works
    assert [web.post("/api/login", json={"password": "wrong"}).status_code for _ in range(11)] == [401] * 10 + [429]


def test_takeover_from_the_staff_screen(web, staff):
    cid = main.agent.start({**NDR, "awb": "DLV2", "ndr_id": "N2"})[0]["id"]
    ops, chat = f"/api/ops/conversations/{cid}", f"/api/chat/{cid}"
    assert staff.post(ops, json={"action": "takeover"}).json()["status"] == "human"
    staff.post(ops, json={"action": "message", "text": "Hello, this is Fatima"})
    assert web.post(chat, json={"text": "tomorrow please"}).json()["messages"][-1]["sender"] == "customer"  # the agent stays silent
    assert [m["sender"] for m in web.get(chat).json()["messages"]] == ["agent", "staff", "customer"]
    assert staff.post(ops, json={"action": "book", "date": "2026-12-27", "slot": "morning"}).status_code == 409
    seen = staff.post(ops, json={"action": "book", "date": "2026-12-24", "slot": "morning"}).json()
    assert seen["booked"] == {"date": "2026-12-24", "slot": "morning"} and "reattempt_booked" in [e["kind"] for e in seen["timeline"]]
    found = staff.get("/api/ops/conversations", params={"search": "DLV2"}).json()
    assert [r["id"] for r in found["rows"]] == [cid] and found["numbers"]["contacted"] >= 1


def test_customers_never_receive_keys_or_contact_details(web, staff):
    cid = web.post("/api/eval/conversations", json={"awb": "DLV1", "tms_api_key": "secret-key"}).json()["conversation_id"]
    assert "secret-key" not in staff.get(f"/api/ops/conversations/{cid}").text + staff.get("/api/ops/conversations?source=eval").text
    page = web.get(f"/api/chat/{cid}").text
    for private in ("9167021521", "Civil Lines", "Kavya", "secret-key"):
        assert private not in page


def test_fonts_are_kept_but_chats_are_not(web, staff):
    font = web.get("/static/sans-latin.woff2")
    assert font.status_code == 200 and "max-age" in font.headers["cache-control"]
    assert web.get("/").headers["cache-control"] == staff.get("/ops").headers["cache-control"] == "no-store"
    shown = web.get("/api/examples").json()
    assert shown["chats"]["COD_NOT_READY"]["ta"] and date.fromisoformat(shown["day"]).weekday() != 6


def test_the_staff_list_says_why_a_person_is_needed(web, staff):
    wrong = main.agent.start({**NDR, "awb": "W1", "ndr_id": "W1"})[0]["id"]
    web.post(f"/api/chat/{wrong}", json={"text": "wrong number"})
    stuck = main.agent.start({**NDR, "awb": "W2", "ndr_id": "W2"})[0]["id"]
    web.tms.down = True
    for text in ("tomorrow evening", "yes"):
        web.post(f"/api/chat/{stuck}", json={"text": text})
    why = {r["id"]: r["why"] for r in staff.get("/api/ops/conversations").json()["rows"]}
    assert (why[wrong], why[stuck]) == ("wrong number", "TMS not answering")


def test_stop_works_even_in_a_full_chat(web):
    cid = main.agent.start({**NDR, "awb": "F1", "ndr_id": "F1"})[0]["id"]
    for _ in range(60):
        main.agent.store.add_message(cid, "customer", "hi", main.agent.clock())
    assert web.post(f"/api/chat/{cid}", json={"text": "tomorrow"}).status_code == 429
    assert web.post(f"/api/chat/{cid}", json={"text": "STOP"}).json()["stopped"]


def test_writing_to_an_unknown_chat_is_not_found(web):
    assert web.post("/api/chat/nope", json={"text": "hello"}).status_code == 404
