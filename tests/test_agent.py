"""The rules Dellivery cares about, in conversations the samples do not cover."""
from datetime import datetime, timedelta

import pytest

from app.agent import IST, REMIND_AFTER, Agent, pick_date
from app.db import Store, connect, events, messages
from app.replies import T, example
from app.understand import Meaning
from tests.eval_samples import SAMPLES, play
from tests.fake_tms import FakeTms

WED = datetime(2026, 12, 23, 10, 0, tzinfo=IST)
FRI, SAT = WED + timedelta(days=2), WED + timedelta(days=3)


@pytest.fixture(autouse=True)
def no_ai(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)


class Chat:
    def __init__(self, reason="CUSTOMER_NOT_REACHABLE", now=WED, lang="en", remark="", store=None, awb="DLV1", source="pilot"):
        self.now, self.tms, self.store = now, FakeTms(now.date()), store or Store(connect("sqlite://"))
        self.agent = Agent(self.store, tms_for=lambda c: self.tms, clock=lambda: self.now)
        conv, self.first = self.agent.start({
            "awb": awb, "brand": "Plum", "reason_code": reason, "courier_remark": remark, "attempt_no": 1, "cod_amount": 499, "items": [{"name": "Kurta"}],
            "customer": {"name": "Kavya Sharma", "phone": "9167021521", "preferred_language": lang},
            "address": {"line1": "108, Civil Lines", "city": "Mumbai", "pincode": "400013"}}, source)
        self.id = conv["id"]

    def say(self, *texts):
        for t in texts:
            out = self.agent.receive(self.id, t)
        return " ".join(out)

    @property
    def status(self):
        return self.store.get(self.id)["status"]

    @property
    def booked(self):
        return [(b["date"][-2:], b["slot"]) for a, b in self.tms.writes if a == "reattempt"]


# ---------- booking ----------

@pytest.mark.parametrize("now, day, slot, want", [
    (WED, "tomorrow", "evening", ("24", "evening", None)),
    (WED, "today", "evening", ("23", "evening", None)),
    (WED.replace(hour=13), "today", "morning", ("24", "morning", "too_late_today")),
    (WED.replace(hour=13), "today", "any", ("23", "afternoon", None)),
    (WED, "sunday", "morning", ("26", "morning", "too_far")),       # 27th: 4 days ahead
    (WED, "wednesday", "morning", ("23", "morning", None)),
    (WED, "later_than_3_days", "morning", ("26", "morning", "too_far")),
    (FRI, "day_after_tomorrow", "morning", ("28", "morning", "no_sunday")),
    (SAT, "tomorrow", "morning", ("28", "morning", "no_sunday")),
    (SAT - timedelta(days=2), "in_3_days", "morning", ("26", "morning", "no_sunday")),  # Monday would be 4 days ahead
    (SAT.replace(hour=22), "today", "evening", ("28", "evening", "no_sunday")),
    (WED, "date:25", "morning", ("25", "morning", None)),
    (WED, "date:2", "morning", ("26", "morning", "too_far")),
])
def test_dates_are_always_allowed(now, day, slot, want):
    d, s, why = pick_date(day, slot, now)
    assert (f"{d.day:02}", s, why) == want
    assert 0 <= (d - now.date()).days <= 3 and d.weekday() != 6


def test_nothing_is_saved_before_yes_and_only_once_after():
    c = Chat()
    c.say("tomorrow evening")
    assert not c.tms.writes
    c.say("yes")
    c.say("yes", "Yes, correct", "ok")
    assert c.booked == [("24", "evening")]


def test_sunday_gets_monday_only_after_yes():
    c = Chat(now=SAT, lang="hinglish")
    assert "Sunday" in c.say("kal shaam ko bhej do") and not c.tms.writes
    c.say("Haan sahi hai")
    assert c.booked == [("28", "evening")]


def test_day_then_time_in_two_messages():
    c = Chat()
    assert "morning, afternoon or evening" in c.say("come tomorrow")
    c.say("evening", "yes")
    assert c.booked == [("24", "evening")]


def test_change_before_yes():
    c = Chat()
    c.say("tomorrow morning", "no, day after tomorrow evening", "yes")
    assert c.booked == [("25", "evening")]


def test_yes_with_a_change_asks_again():
    c = Chat()
    c.say("tomorrow morning")
    assert "evening" in c.say("yes but evening") and not c.tms.writes
    c.say("yes")
    assert c.booked == [("24", "evening")]


def test_change_after_booking_and_back_again():
    """The TMS replays old results for a repeated number, so each decision needs a new one."""
    c = Chat()
    c.say("tomorrow morning", "yes", "make it evening instead", "yes", "sorry, tomorrow morning", "yes")
    assert c.booked == [("24", "morning"), ("24", "evening"), ("24", "morning")]


@pytest.mark.parametrize("meaning", [{"reschedule"}, {"order_question"}, {"discount"}, {"off_topic"}, {"unclear"}, {"pay_cash"}])
def test_questions_after_booking_get_the_booking(monkeypatch, meaning):
    c = Chat()
    c.say("tomorrow afternoon", "yes")
    monkeypatch.setattr("app.agent.understand", lambda text, **k: (Meaning(set(meaning), asks={"booking"}), text))
    for _ in range(1 if meaning == {"unclear"} else 2):
        out = c.say("time?")
        if meaning == {"order_question"}:
            assert out.startswith("Your delivery is booked")
        assert "booked for Thursday, 24 December, afternoon" in out and "When should we come" not in out
    monkeypatch.undo()
    assert "24 December, evening" in c.say("evening")  # and changing it still works
    c.say("yes")
    assert c.booked == [("24", "afternoon"), ("24", "evening")]


def ask(c, monkeypatch, *asks):
    with monkeypatch.context() as mp:
        mp.setattr("app.agent.understand", lambda text, **k: (Meaning({"order_question"}, asks=set(asks)), text))
        return c.say("?")


def test_each_question_gets_its_own_answer(monkeypatch):
    c = Chat()
    assert "No new delivery is booked" in ask(c, monkeypatch, "booking")
    assert "When should we come" in ask(c, monkeypatch, "payment")  # the open question is repeated
    c.say("tomorrow afternoon", "yes")
    paid = ask(c, monkeypatch, "payment")
    assert "not paid yet" in paid and "499" in paid and "booked" not in paid
    assert "could not reach you" in ask(c, monkeypatch, "reason")
    where = ask(c, monkeypatch, "address")
    assert "address on your order" in where and "Civil Lines" not in where  # may be the wrong person asking
    assert "do not have that information" in ask(c, monkeypatch, "other")
    both = ask(c, monkeypatch, "payment", "booking")
    assert "not paid yet" in both and "booked for" in both
    assert "tell us" in paid
    order = ask(c, monkeypatch, "order")
    assert "Kurta" in order and "booked for" in order
    c.say("I want to pay online")
    assert "after you say yes" in ask(c, monkeypatch, "payment")
    c.say("yes")
    assert "payment link" in ask(c, monkeypatch, "payment")
    c.say("return it", "yes")
    assert "nothing to pay" in ask(c, monkeypatch, "payment") and "going back" in ask(c, monkeypatch, "payment")


@pytest.mark.parametrize("text", ["is it paid", "cash on delivery or is it already paid", "I already paid online", "payment ho gaya kya?"])
def test_asking_about_payment_changes_nothing_even_without_the_ai(text):
    c = Chat()
    c.say("tomorrow afternoon", "yes")
    out = c.say(text)
    assert "499" in out and ("not paid yet" in out or "abhi paid nahi hai" in out)
    assert [a for a, _ in c.tms.writes] == ["reattempt"]


def test_the_online_offer_is_not_made_twice(monkeypatch):
    out = ask(Chat("COD_NOT_READY"), monkeypatch, "payment")
    assert "not paid yet" in out and "Would you like to pay online" in out and "just tell us" not in out


def test_an_exact_hour_is_not_promised():
    c = Chat()
    assert "cannot promise an exact hour" in c.say("tomorrow 3 pm")
    assert "exact hour" not in Chat().say("tomorrow afternoon")


def test_one_word_does_not_switch_the_language(monkeypatch):
    c = Chat(lang="hinglish")
    monkeypatch.setattr("app.understand.ask_ai", lambda *a: Meaning({"order_question"}, lang="en", source="ai"))
    assert "Hum kab aayein" in c.say("time?")


def test_missing_house_number_is_explained_then_goes_to_staff():
    c = Chat("ADDRESS_ISSUE")
    c.say("sansanati gali, 500037")
    assert "could not find a house or flat number" in c.say("sansanati gali , begha zameen")
    c.say("sansanati gali")
    assert c.status == "staff"


def test_return_after_a_new_booking_is_not_ignored():
    c = Chat("CUSTOMER_REFUSED")
    c.say("return it", "yes", "sorry, bring it tomorrow evening", "yes")
    assert c.booked == [("24", "evening")]
    assert "return this parcel" in c.say("no, return it")


def test_plain_no_asks_what_to_change():
    c = Chat()
    c.say("tomorrow morning")
    assert "change" in c.say("no").lower() and not c.tms.writes


# ---------- when the TMS fails ----------

def test_tms_down_then_back_saves_once():
    c = Chat()
    c.say("tomorrow morning")
    c.tms.down = True
    assert "keep trying" in c.say("yes")
    assert c.status == "staff"
    c.agent.tick(c.id)
    c.tms.down = False
    c.agent.tick(c.id)
    c.agent.tick(c.id)
    assert c.booked == [("24", "morning")] and c.status == "resolved"


def test_stop_counts_even_when_the_tms_is_down():
    c = Chat()
    c.tms.down = True
    c.say("STOP")
    assert c.status == "opted_out" and c.say("hello") == ""
    c.tms.down = False
    c.agent.tick(c.id)
    assert c.tms.writes == [("opt-out", {})]


# ---------- address ----------

def test_address_in_pieces():
    c = Chat("ADDRESS_ISSUE", remark="Address incomplete, house number missing")
    c.say("House 14, Kamaraj Nagar")
    c.say("SBI ATM")
    assert "House 14, Kamaraj Nagar" in c.say("641012") and not c.tms.writes
    c.say("yes")
    assert c.tms.writes == [("address", {"line1": "House 14, Kamaraj Nagar", "landmark": "SBI ATM", "city": "Coimbatore", "pincode": "641012"})]


def test_only_the_pincode_was_wrong():
    c = Chat("ADDRESS_ISSUE", remark="Pincode mismatch")
    c.say("pincode is 400021", "near SBI ATM", "yes")
    assert c.tms.writes == [("address", {"line1": "108, Civil Lines", "landmark": "SBI ATM", "city": "Mumbai", "pincode": "400021"})]


def test_unserved_pincode_is_refused():
    c = Chat("ADDRESS_ISSUE")
    assert "do not deliver" in c.say("Flat 3, MG Road, near City Mall, 999999")
    c.say("400021", "yes")
    assert c.tms.writes[0][1]["pincode"] == "400021"


def test_address_and_day_in_one_message():
    c = Chat("ADDRESS_ISSUE")
    c.say("Flat 3, MG Road, near City Mall, 400021. Come tomorrow evening", "yes")
    assert [a for a, _ in c.tms.writes] == ["address", "reattempt"]


def test_after_the_address_we_offer_a_day():
    c = Chat("ADDRESS_ISSUE")
    assert "When should we come" in c.say("Flat 3, MG Road, near City Mall, 400021", "yes")
    c.say("tomorrow evening", "yes")
    assert c.booked == [("24", "evening")]


# ---------- refusal, money, anger, stop ----------

def test_refused_then_no_then_yes_is_a_return():
    c = Chat("CUSTOMER_REFUSED")
    c.say("No")
    assert not c.tms.writes
    c.say("yes")
    assert c.tms.writes[0][0] == "rto" and c.status == "returned"


@pytest.mark.parametrize("answer", ["हाँ वापस ले जाओ", "yes, return it", "I said return it", "nahi chahiye, wapas le jao"])
def test_insisting_on_a_return_counts_as_yes(answer):
    c = Chat("CUSTOMER_REFUSED")
    c.say("I never ordered this")
    assert not c.tms.writes
    c.say(answer)
    assert c.tms.writes[0][0] == "rto"


def test_refused_but_still_wants_it():
    c = Chat("CUSTOMER_REFUSED")
    c.say("Yes", "tomorrow morning", "yes")
    assert c.booked == [("24", "morning")]


def test_changed_mind_about_return():
    c = Chat("CUSTOMER_REFUSED")
    c.say("cancel it", "no", "tomorrow morning", "yes")
    assert [a for a, _ in c.tms.writes] == ["reattempt"]


def test_yes_to_pay_online():
    c = Chat("COD_NOT_READY")
    c.say("yes")
    assert c.tms.writes == [("payment-mode", {"mode": "prepaid"})]


def test_discount_is_refused_but_the_day_is_kept():
    c = Chat()
    reply = c.say("Give me a discount and come tomorrow evening")
    assert "cannot offer discounts" in reply and "evening" in reply
    c.say("yes")
    assert c.booked == [("24", "evening")]


def test_off_topic_keeps_the_open_question():
    c = Chat()
    c.say("tomorrow evening")
    assert "Is this correct" in c.say("who won the cricket match?")
    c.say("yes")
    assert c.booked == [("24", "evening")]


def test_angry_but_with_a_request():
    c = Chat()
    c.say("You idiots, come tomorrow evening", "yes")
    assert c.booked == [("24", "evening")]


def test_stop_in_the_middle_saves_nothing_else():
    c = Chat()
    c.say("tomorrow evening")
    c.say("STOP")
    assert c.say("yes") == "" and c.tms.writes == [("opt-out", {})]


def test_a_new_chat_for_the_same_parcel_stays_silent_after_stop():
    c = Chat()
    c.say("STOP")
    assert Chat(store=c.store).first == []
    assert Chat(store=c.store, awb="DLV2").first == []  # same phone number
    assert Chat(store=c.store, awb="DLV3", source="eval").first != []  # test parcels all share one number


def test_not_understood_twice_goes_to_staff():
    c = Chat()
    c.say("asdf")
    c.say("qwer")
    assert c.status == "staff"


# ---------- language and privacy ----------

def test_replies_follow_the_customer():
    c = Chat(lang=None)
    assert "नमस्ते" in c.first[0]  # Mumbai, nothing saved: Hindi
    assert "Kya yeh sahi hai" in c.say("kal shaam ko bhej do")
    assert "சரியா" in c.say("நாளை காலை வாருங்கள்")


def test_timeline_and_logs_have_no_private_details(caplog):
    caplog.set_level("INFO")
    c = Chat("ADDRESS_ISSUE")
    c.say("I am Kavya, 9167021521. Flat 302, Shanti Apartments, near SBI ATM, 400021", "yes")
    seen = (caplog.text + str(c.store.rows(events, c.id))).replace(c.id, "")  # the random chat id can contain "302" by chance
    for secret in ("Kavya", "9167021521", "Shanti", "302", "SBI", "400021"):
        assert secret not in seen


def test_one_reminder_only():
    c = Chat()
    sent = []
    for _ in range(5):
        c.now += REMIND_AFTER + timedelta(minutes=1)
        sent += c.agent.tick(c.id)
    assert len(sent) == 1 and c.status == "no_reply"
    c.say("tomorrow evening", "yes")  # a late reply still works
    assert c.booked == [("24", "evening")] and c.status == "resolved"


def test_alarm_clock_finds_silent_chats_and_unsaved_fixes():
    quiet = Chat()
    stuck = Chat(store=quiet.store, awb="DLV2")
    stuck.say("tomorrow morning")
    stuck.tms.down = True
    stuck.say("yes")
    stuck.tms.down = False
    stuck.agent.tick_all()  # straight away, without waiting for the reminder time
    assert stuck.booked == [("24", "morning")]
    quiet.now += REMIND_AFTER + timedelta(minutes=1)
    quiet.agent.tick_all()
    assert quiet.store.get(quiet.id)["state"]["reminded"]


def test_repeating_that_the_address_is_wrong_goes_to_staff():
    c = Chat("ADDRESS_ISSUE")
    c.say("address is wrong", "address is wrong")
    assert c.status == "staff"


# ---------- staff and new cases ----------

def test_agent_is_silent_while_a_person_is_chatting_but_stop_still_counts():
    c = Chat()
    assert c.agent.staff(c.id, "message", "hi") == "Take over the chat first."
    c.agent.staff(c.id, "takeover")
    c.agent.staff(c.id, "message", "Hello, this is Fatima")
    assert c.say("tomorrow evening") == "" and not c.tms.writes
    assert "not message you again" in c.say("STOP")
    assert "STOP" in c.agent.staff(c.id, "message", "one more thing")
    assert c.tms.writes == [("opt-out", {})]


def test_staff_can_book_and_hand_back():
    c = Chat()
    c.agent.staff(c.id, "takeover")
    assert "Sunday" in c.agent.staff(c.id, "book", day="2026-12-27", slot="morning")
    assert c.agent.staff(c.id, "book", day="2026-12-24", slot="morning") is None
    assert "already" in c.agent.staff(c.id, "book", day="2026-12-24", slot="morning")
    assert c.status == "human" and c.booked == [("24", "morning")]
    c.agent.staff(c.id, "release")
    assert c.status == "resolved"
    c.say("make it evening instead", "yes")
    assert c.booked[-1] == ("24", "evening")


class Feed:
    def __init__(self, n):
        self.rows, self.asked, self.stopped = [self.row(i) for i in range(n)], [], set()

    def shipment(self, awb):
        return {"opted_out": awb in self.stopped}

    @staticmethod
    def row(i, phone=None):
        return {"ndr_id": f"N{i}", "awb": f"A{i}", "brand": "Plum", "reason_code": "CUSTOMER_NOT_REACHABLE", "attempt_no": 1, "items": [],
                "customer": {"name": "X", "phone": phone or f"9{i:09}", "preferred_language": "en"}, "address": {"city": "Pune", "line1": "1", "pincode": "411021"}}

    def ndr_page(self, page):
        self.asked.append(page)
        part = self.rows[(page - 1) * 50:page * 50]
        return {"data": part, "total": len(self.rows), "next_page": page + 1 if page * 50 < len(self.rows) else None}


def test_new_cases_are_found_once_and_cheaply():
    c, feed = Chat(), Feed(120)
    assert c.agent.poll(feed) == 120 and feed.asked == [1, 2, 3]
    feed.rows.append(Feed.row(500))
    assert c.agent.poll(feed) == 1 and feed.asked[3:] == [2, 3]
    feed.rows = feed.rows[60:]  # many were closed
    assert c.agent.poll(feed) == 0
    feed.rows.append(Feed.row(501))
    assert c.agent.poll(feed) == 1


def test_stop_covers_the_customers_other_parcels():
    c, feed = Chat(), Feed(0)
    c.say("STOP")
    feed.rows = [Feed.row(1, phone="9167021521")]
    c.agent.poll(feed)
    cid = c.store.by_ndr("N1")
    assert c.store.get(cid)["status"] == "opted_out" and c.store.rows(messages, cid) == []


def test_a_stop_given_to_the_desk_is_respected():
    c, feed = Chat(), Feed(1)
    c.agent.poll(feed)
    feed.rows.append(Feed.row(7))
    feed.stopped.add("A7")
    c.agent.poll(feed)
    assert c.store.get(c.store.by_ndr("N7"))["status"] == "opted_out"


def test_numbers_for_the_staff_screen():
    store = Store(connect("sqlite://"))
    a, b, d = (Chat(store=store, awb=x) for x in ("A", "B", "C"))
    a.now += timedelta(minutes=10)
    a.say("tomorrow evening", "yes")
    b.say("cancel it", "yes")
    n = store.numbers("pilot")
    assert (n["contacted"], n["replied"], n["resolved"], n["rescued"], n["rescued_pct"]) == (3, 2, 2, 1, 33.3)
    assert n["median_minutes"] == 5
    assert [r["awb"] for r in store.search(source="pilot", status="returned")] == ["B"]
    assert len(store.search(source="", search="kavya")) == 3


def test_all_300_samples_on_backup_rules():
    import json
    store = Store(connect("sqlite://"))
    for line in SAMPLES.open(encoding="utf-8"):
        assert play(json.loads(line), store)[0] == []


# ---------- buttons a customer can tap ----------

def taps(c):
    return c.agent.choices(c.store.get(c.id))


@pytest.mark.parametrize("lang", ["en", "hinglish", "hi", "ta"])
@pytest.mark.parametrize("now", [WED, WED.replace(hour=17), WED.replace(hour=22), FRI, SAT, SAT.replace(hour=22)])
def test_every_button_is_understood_without_the_ai(lang, now):
    days = len(taps(Chat(lang=lang, now=now)))
    assert 2 <= days <= 4
    for i in range(days):
        c = Chat(lang=lang, now=now)
        c.say(taps(c)[i])
        slots = taps(c)
        assert 1 <= len(slots) <= 3
        c.say(slots[-1])
        yes, no = taps(c)
        c.say(yes)
        date, slot = c.booked[0]
        assert slot == "evening" and c.agent.booking(c.store.get(c.id))["day"]
        assert taps(c) == []
    booked = set()
    for i in range(days):  # every day button leads to its own day
        c = Chat(lang=lang, now=now)
        c.say(taps(c)[i])
        c.say(taps(c)[-1])
        c.say(taps(c)[0])
        booked.add(c.booked[0][0])
    assert len(booked) == days


@pytest.mark.parametrize("lang", ["en", "hinglish", "hi", "ta"])
def test_yes_no_and_return_buttons(lang):
    c = Chat("COD_NOT_READY", lang=lang)
    c.say(taps(c)[0])
    assert c.tms.writes[0][0] == "payment-mode"
    c = Chat("CUSTOMER_REFUSED", lang=lang)
    c.say(taps(c)[1])
    c.say(taps(c)[1])  # no, do not return it
    assert not c.tms.writes
    conv = c.store.get(c.id)
    c.agent._ask(conv, "new_day_or_return", [])
    c.store.save(conv, c.now)
    c.say(taps(c)[-1])
    c.say(taps(c)[0])
    assert c.tms.writes[-1][0] == "rto" and taps(c) == []


def test_no_buttons_after_stop_or_when_a_person_took_over():
    c = Chat()
    c.agent.staff(c.id, "takeover")
    assert taps(c) == []
    c = Chat()
    c.say("STOP")
    assert taps(c) == []


@pytest.mark.parametrize("now", [WED, FRI, SAT])  # from Friday, two days ahead is a Sunday
@pytest.mark.parametrize("lang", T["hello"])
@pytest.mark.parametrize("reason", ["CUSTOMER_NOT_REACHABLE", "ADDRESS_ISSUE", "COD_NOT_READY", "FUTURE_DELIVERY_REQUESTED", "CUSTOMER_REFUSED"])
def test_the_example_chats_on_the_first_page_are_true(reason, lang, now):
    c = Chat(reason, lang=lang, now=now)
    chat = example(reason, lang, now.date())
    for sender, text in chat:
        if sender == "customer":
            c.say(text)
    real = [m["text"].replace("Plum", "Wakefit").replace("Kurta", "Pillow") for m in c.store.rows(messages, c.id)]
    assert real == [text for _, text in chat]
