"""Bugs found by the review before going online. Each test failed before its fix."""
from datetime import timedelta

import pytest
import sqlalchemy as sa

from app import main
from app.db import Store, connect, conversations, messages
from app.replies import T
from app.tms import TmsUnavailable
from app.understand import find_day, understand
from tests.test_agent import Chat, Feed, no_ai, taps  # noqa: F401  (no_ai switches the AI off for every test)
from tests.test_hard_chats import actions, later
from tests.test_web import NDR, staff, web  # noqa: F401


# ---------- what is saved in the TMS ----------

@pytest.mark.parametrize("text, other", [("I will pay online, come tomorrow evening", "payment-mode"), ("Flat 3, MG Road, near City Mall, 400021. Come tomorrow evening", "address")])
def test_the_same_day_is_never_booked_twice(text, other):
    c = Chat()
    c.say("tomorrow evening", "yes", text, "yes")
    assert actions(c) == ["reattempt", other] and c.status == "resolved"
    assert "booked for" in c.say("tomorrow evening") and len(c.booked) == 1


def test_a_late_yes_that_moves_to_the_booked_day_does_not_book_it_again():
    c = Chat()
    c.say("tomorrow morning", "yes")
    c.now = c.now.replace(hour=11, minute=50)
    c.say("make it today morning")
    c.now = c.now.replace(hour=12)
    assert "24 December, morning" in c.say("yes")  # today's morning is over, so the next one is offered
    assert "booked for" in c.say("yes") and c.booked == [("24", "morning")]


def test_yes_to_paying_online_is_kept_when_a_day_comes_with_it():
    c = Chat("COD_NOT_READY")
    c.say("Yes, tomorrow evening", "yes")
    assert actions(c) == ["payment-mode", "reattempt"]
    c = Chat("COD_NOT_READY")
    c.say("cash ready hai, kal shaam ko aana", "yes")
    assert actions(c) == ["reattempt"]


def test_a_return_does_not_ask_for_a_delivery_time():
    c = Chat()
    c.say("tomorrow", "return it")
    assert "What time" not in c.say("yes") and actions(c) == ["rto"] and c.status == "returned"


# ---------- addresses ----------

@pytest.mark.parametrize("line1", ["12 Marathahalli", "12 Mayapuri", "9 Marolnaka", "12 Janakpuri"])
def test_a_place_that_starts_like_a_month_is_not_a_date(line1):
    c = Chat("ADDRESS_ISSUE")
    c.say(f"{line1}, near Innovative Multiplex, 560037", "yes")
    assert [a["line1"] for _, a in c.tms.writes] == [line1]


@pytest.mark.parametrize("text", ["25 dec", "25th December", "Dec 25", "25 decmber", "25dec", "25 दिसंबर"])
def test_real_months_are_still_dates(text):
    assert find_day(text) == "date:25"


@pytest.mark.parametrize("lang", T["hello"])
def test_the_recorded_street_is_saved_but_never_shown(lang):
    c = Chat("ADDRESS_ISSUE", lang=lang)
    c.say("400021", "SBI ATM")
    said = " ".join(m["text"] for m in c.store.rows(messages, c.id))  # only the words: the random chat id may contain "108"
    assert "108" not in said and "Civil Lines" not in said
    c.say(taps(c)[0])
    assert c.tms.writes[0][1]["line1"] == "108, Civil Lines"


# ---------- STOP ----------

@pytest.mark.parametrize("text", [
    "Don't forget to message me before coming tomorrow evening", "don't come without texting me", "do not deliver without contacting me", "don't come before texting me",
    "bina message kiye mat aana", "contact mat bhulna", "message karna mat bhoolna", "मैसेज करना मत भूलना"])
def test_asking_for_a_message_is_not_a_stop(text):
    assert "opt_out" not in understand(text)[0].intents


def test_a_stop_while_the_parcel_fails_again_stays_a_stop(monkeypatch):
    old = Chat()
    real = old.store.older

    def older(*a):  # the STOP arrives just after we looked for older chats
        found = real(*a)
        old.say("STOP")
        return found

    monkeypatch.setattr(old.store, "older", older)
    new = Chat(store=old.store)
    assert old.status == new.status == "opted_out" and new.first == []


# ---------- a copy of the site is stopped halfway ----------

def test_a_chat_that_never_got_its_first_message_gets_it_later(monkeypatch):
    c = Chat()
    for i, stopped in ((1, False), (2, True)):
        with monkeypatch.context() as mp:
            mp.setattr(c.agent, "_event", lambda *a, **k: 1 / 0)
            with pytest.raises(ZeroDivisionError):
                c.agent.contact(Feed.row(i), stopped=stopped)
    c.now += timedelta(hours=2)
    c.agent.tick_all()
    first, told_the_desk_to_stop = (c.store.rows(messages, c.store.by_ndr(n)) for n in ("N1", "N2"))
    assert len(first) == 1 and "Hello from Dellivery" in first[0]["text"] and "When should we come" in first[0]["text"]
    assert told_the_desk_to_stop == []


def test_a_customer_whose_answer_got_lost_goes_to_staff():
    c = Chat()
    c.store.add_message(c.id, "customer", "tomorrow evening", c.now)
    assert later(c, 1) == [] and c.status == "staff"


# ---------- after an end or a hand-back ----------

def test_buttons_and_a_reminder_come_back_when_the_customer_does():
    c = Chat("CUSTOMER_REFUSED")
    c.say("return it", "yes")
    assert taps(c) == []
    c.say("sorry, bring it tomorrow evening")
    assert taps(c) == ["Yes", "No"]
    c = Chat()
    c.say("you idiots")
    assert c.status == "closed" and taps(c) == []
    c.say("sorry, come tomorrow")
    assert taps(c) == ["Morning", "Afternoon", "Evening"] and len(later(c, 1)) == 1


def test_not_understood_calls_a_person_again_after_a_hand_back():
    c = Chat()
    c.say("asdf", "qwer")
    c.agent.staff(c.id, "takeover"), c.agent.staff(c.id, "release")
    c.say("asdf", "qwer")
    assert c.status == "staff"


# ---------- the website ----------

def test_an_impossible_date_is_refused_and_the_chat_still_works(web, staff):  # noqa: F811
    cid = main.agent.start({**NDR, "awb": "D1", "ndr_id": "D1"})[0]["id"]
    ops = f"/api/ops/conversations/{cid}"
    staff.post(ops, json={"action": "takeover"})
    for day in ("2026-02-30", "2026-13-45", "soon", ""):
        assert staff.post(ops, json={"action": "book", "date": day, "slot": "morning"}).status_code == 422
    assert staff.post(ops, json={"action": "release"}).status_code == 200
    assert web.post(f"/api/chat/{cid}", json={"text": "tomorrow evening"}).json()["choices"] == ["Yes", "No"]


def test_trying_it_from_the_first_page(web, monkeypatch):  # noqa: F811
    made = iter(range(9000, 9100))
    monkeypatch.setattr(main.Tms, "new_test_case", lambda self, reason, language: {**Feed.row(next(made)), "reason_code": reason})
    start = lambda: web.post("/api/demo", json={"reason": "COD_NOT_READY", "language": "en"})  # noqa: E731
    first = web.get(f"/api/chat/{start().json()['conversation_id']}").json()
    assert "pay online" in first["messages"][0]["text"] and first["choices"] == ["Yes", "No"]
    assert [start().status_code for _ in range(6)] == [200] * 5 + [429]
    main.agent.store.forget_turns("demo")

    def down(*a):
        raise TmsUnavailable("down")

    monkeypatch.setattr(main.Tms, "new_test_case", down)
    assert start().status_code == 503


def test_a_database_error_does_not_show_private_details():
    store = Store(connect("sqlite://"))
    with store.engine.begin() as c:
        conversations.drop(c)
    with pytest.raises(sa.exc.OperationalError) as e:
        store.create(NDR, {"lang": "en"}, "pilot", "secret-key", None)
    for private in ("9167021521", "Civil Lines", "Kavya", "secret-key"):
        assert private not in str(e.value)
