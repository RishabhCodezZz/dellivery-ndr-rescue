"""The rules Dellivery cares about, in conversations the samples do not cover."""
from datetime import datetime, timedelta

import pytest

from app.agent import IST, REMIND_AFTER, Agent, pick_date
from app.db import Store, connect, events
from tests.eval_samples import SAMPLES, play
from tests.fake_tms import FakeTms

WED = datetime(2026, 12, 23, 10, 0, tzinfo=IST)
FRI, SAT = WED + timedelta(days=2), WED + timedelta(days=3)


@pytest.fixture(autouse=True)
def no_grok(monkeypatch):
    monkeypatch.delenv("XAI_API_KEY", raising=False)


class Chat:
    def __init__(self, reason="CUSTOMER_NOT_REACHABLE", now=WED, lang="en", remark="", store=None, awb="DLV1"):
        self.now, self.tms, self.store = now, FakeTms(now.date()), store or Store(connect("sqlite://"))
        self.agent = Agent(self.store, tms_for=lambda c: self.tms, clock=lambda: self.now)
        conv, self.first = self.agent.start({
            "awb": awb, "brand": "Plum", "reason_code": reason, "courier_remark": remark, "attempt_no": 1, "cod_amount": 499, "items": [{"name": "Kurta"}],
            "customer": {"name": "Kavya Sharma", "phone": "9167021521", "preferred_language": lang},
            "address": {"line1": "108, Civil Lines", "city": "Mumbai", "pincode": "400013"}})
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
    assert Chat(store=c.store, awb="DLV2").first != []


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
    seen = caplog.text + str(c.store.rows(events, c.id))
    for secret in ("Kavya", "9167021521", "Shanti", "302", "SBI", "400021"):
        assert secret not in seen


def test_one_reminder_only():
    c = Chat()
    sent = []
    for _ in range(5):
        c.now += REMIND_AFTER + timedelta(minutes=1)
        sent += c.agent.tick(c.id)
    assert len(sent) == 1 and c.status == "staff"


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


def test_all_300_samples_on_backup_rules():
    import json
    store = Store(connect("sqlite://"))
    for line in SAMPLES.open(encoding="utf-8"):
        assert play(json.loads(line), store)[0] == []
