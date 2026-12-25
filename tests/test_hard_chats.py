"""Chats and outages that once went wrong. Each test is a bug a review found."""
import time
from datetime import timedelta

import httpx
import pytest

from app import understand as u
from app.agent import REMIND_AFTER, Agent
from app.db import events, messages
from app.tms import TmsRejected
from app.understand import understand
from tests.test_agent import WED, Chat, Feed, no_ai  # noqa: F401  (no_ai switches the AI off for every test)


def actions(c):
    return [a for a, _ in c.tms.writes]


def later(c, hours):
    out = []
    for _ in range(hours):
        c.now += REMIND_AFTER + timedelta(minutes=1)
        out += c.agent.tick(c.id)
    return out


# ---------- a day or a payment wish before the address is complete ----------

@pytest.mark.parametrize("wish, saved", [("deliver tomorrow evening", ["address", "reattempt"]), ("can I pay by UPI instead?", ["address", "payment-mode"])])
def test_a_wish_in_the_middle_of_the_address_is_remembered(wish, saved):
    c = Chat("ADDRESS_ISSUE")
    c.say("Flat 12, MG Road")
    assert "landmark" in c.say(wish)
    c.say("near SBI bank", "400021", "yes")
    assert actions(c) == saved


# ---------- "don't cancel" ----------

@pytest.mark.parametrize("text", ["cancel mat karo, soch raha hu", "No, don't cancel it", "रद्द मत करो", "ரத்து செய்ய வேண்டாம்", "cancel pannadheenga"])
def test_dont_cancel_never_returns_the_parcel(text):
    c = Chat("CUSTOMER_REFUSED")
    c.say("I don't want it", text)
    assert not c.tms.writes
    c.say("tomorrow morning", "yes")
    assert c.booked == [("24", "morning")]


def test_the_ai_cannot_turn_dont_cancel_into_a_return(monkeypatch):
    monkeypatch.setattr(u, "ask_ai", lambda *a: u.Meaning({"return"}, source="ai"))
    assert "return" not in understand("cancel mat karo, soch raha hu")[0].intents


def test_why_not_cancel_is_still_a_return():
    assert "return" in understand("Cancel it please, why not cancel it already")[0].intents


def test_someone_at_home_ordered_it():
    c = Chat("CUSTOMER_REFUSED")
    c.say("I never ordered this", "Yes, my brother ordered it")
    assert not c.tms.writes


# ---------- STOP ----------

@pytest.mark.parametrize("text", [
    "Flat 3, MG Road, near City Mall, 400021, stop messaging me", "STOP IT", "pls stop", "STOP STOP", "remove my number", "mera number hata do",
    "Stop it with these messages, enough", "mujhe message nahi chahiye", "मैसेज नहीं चाहिए", "மெசேஜ் வேண்டாம்", "இனி எனக்கு மெசேஜ் அனுப்பாதீங்க",
    "enakku message anuppadheenga", "message panradha niruthunga", "I don't want to be contacted", "I don't want any more messages", "I don't want you to message me", "message mat karo, delivery band mat karo", "." * 1200 + " stop messaging me"])
def test_stop_in_many_words(text):
    c = Chat("ADDRESS_ISSUE")
    c.say(text)
    assert c.status == "opted_out" and actions(c) == ["opt-out"]


@pytest.mark.parametrize("text", [
    "The courier never contacted me. Come tomorrow evening", "I never got any message from you before. Deliver tomorrow evening",
    "I don't have your contact number, come tomorrow evening", "don't stop messaging me, come tomorrow evening", "message band mat karo, kal shaam ko aana",
    "I don't want to pay by WhatsApp link, I'll pay cash tomorrow evening", "I don't need the SMS code, come tomorrow evening",
    "koi message na aaya, kal shaam ko bhej do", "மெசேஜ் நிறுத்த வேண்டாம், நாளை மாலை வாங்க"])
def test_a_complaint_is_not_a_stop(text):
    c = Chat()
    c.say(text, "yes")
    assert c.booked == [("24", "evening")]


def test_stop_during_a_staff_chat():
    c = Chat()
    c.agent.staff(c.id, "takeover")
    c.say("remove my number")
    assert c.status == "opted_out"


# ---------- the day and time are not part of the address ----------

@pytest.mark.parametrize("text, line1, landmark", [
    ("Flat 302, Shanti Apartments, SBI ATM ke paas, 400058, kal shaam ko bhej do", "Flat 302, Shanti Apartments", "SBI ATM"),
    ("Flat 302, Shanti Apartments, near SBI ATM, 400058, please deliver tomorrow evening", "Flat 302, Shanti Apartments", "SBI ATM"),
    ("Flat 302, Shanti Apartments, near SBI ATM 400058 deliver tomorrow evening", "Flat 302, Shanti Apartments", "SBI ATM"),
    ("मकान नंबर 12, गांधी नगर, मंदिर के पास, 400058, कल शाम को भेज दो", "मकान नंबर 12, गांधी नगर", "मंदिर"),
    ("வீடு எண் 7, காமராஜ் நகர், பள்ளி அருகில், 400058, நாளை மாலை அனுப்புங்கள்", "வீடு எண் 7, காமராஜ் நகர்", "பள்ளி"),
])
def test_day_and_address_in_one_sentence(text, line1, landmark):
    m, _ = understand(text)
    assert m.address == {"line1": line1, "landmark": landmark, "pincode": "400058"} and (m.day, m.slot) == ("tomorrow", "evening")


@pytest.mark.parametrize("start", ["my address is wrong: ", "Address galat hai, ", "wrong address, ", "पता गलत है, "])
def test_saying_the_address_is_wrong_is_not_part_of_it(start):
    assert understand(start + "Flat 3, MG Road, near City Mall, 400021")[0].address["line1"] == "Flat 3, MG Road"


@pytest.mark.parametrize("text, line1, landmark", [
    ("Flat 3, Evening Star Apartments, near Friday Market, 400021", "Flat 3, Evening Star Apartments", "Friday Market"),
    ("Flat 3, Sector 5, near Kal Bhairav Mandir, 400021", "Flat 3, Sector 5", "Kal Bhairav Mandir"),
])
def test_places_named_after_days_stay_in_the_address(text, line1, landmark):
    assert understand(text)[0].address == {"line1": line1, "landmark": landmark, "pincode": "400021"}


# ---------- private details ----------

@pytest.mark.parametrize("text, secrets", [
    ("I'm at Shanti Nagar near SBI bank, but come tomorrow", ["Shanti", "SBI"]),
    ("deliver to B-204 Lake View instead, but after 5", ["204", "Lake"]),
    ("मेरा घर गोमती नगर में है लेकिन कल आना", ["गोमती"]),
    ("my number is 98 76 54 32 10 but call after 5", ["98 76", "32 10"]),
    ("pin 4 1 1 0 0 1 but come later", ["4 1 1", "411001"]),
    ("काव्या शर्मा बोल रही हूँ, लेकिन कल आना", ["काव्या", "शर्मा"]),
    ("காவ்யா பேசுறேன், ஆனா நாளை வாங்க", ["காவ்யா"]),
])
def test_hidden_from_the_ai(text, secrets):
    masked = understand(text, name="Kavya Sharma")[1]
    assert not [s for s in secrets if s in masked], masked


def test_hiding_keeps_the_meaning():
    for text in ("aap ke paas online option hai?", "mere paas cash nahi hai, kal aana", "नहीं चाहिए, मत भेजो", "come tomorrow after 5 but not before"):
        assert understand(text, name="Neha Amit")[1].rstrip(".") == text.rstrip("."), text


@pytest.mark.parametrize("name, word", [("Pillai", "இல்லை"), ("Meena", "मैं"), ("Divya", "दिया"), ("Kavya", "गया"), ("Anjali", "ஆனால்"), ("Rao", "आओ"), ("Nair", "नई"), ("Pillai", "फ्लैट"), ("Verma", "வாரம்"), ("Verma", "வரும்")])
def test_ordinary_words_that_sound_like_a_name_stay(name, word):
    assert u.hide(word, name) == word


@pytest.mark.parametrize("name, written", [
    ("Anjali", "अंजलि"), ("Arjun", "अर्जुन"), ("Divya", "दिव्या"), ("Ganesh", "गणेश"), ("Gupta", "गुप्ता"), ("Imran", "इमरान"), ("Karthik", "कार्तिक"), ("Krishnan", "कृष्णन"),
    ("Lakshmi", "लक्ष्मी"), ("Meena", "मीना"), ("Mishra", "मिश्रा"), ("Pooja", "पूजा"), ("Priya", "प्रिया"), ("Rahul", "राहुल"), ("Reddy", "रेड्डी"), ("Rohit", "रोहित"), ("Singh", "सिंह"),
    ("Sneha", "स्नेहा"), ("Suresh", "सुरेश"), ("Verma", "वर्मा"), ("Vikram", "विक्रम"), ("Yadav", "यादव"),
    ("Divya", "திவ்யா"), ("Ganesh", "கணேஷ்"), ("Karthik", "கார்த்திக்"), ("Lakshmi", "லக்ஷ்மி"), ("Meena", "மீனா"), ("Pillai", "பிள்ளை"), ("Priya", "பிரியா"), ("Suresh", "சுரேஷ்")])
def test_names_in_hindi_and_tamil_letters_are_hidden(name, written):
    assert u.hide(u.clean(written), name) == "[NAME]"


def test_messages_are_not_written_to_the_log(caplog):
    caplog.set_level("INFO")
    Chat().say("my aunt Lakshmi will take it")
    assert "Lakshmi" not in caplog.text


# ---------- worried is not rude ----------

@pytest.mark.parametrize("text", ["बहुत परेशान हूँ, मेरा पार्सल कब आएगा?", "पार्सल चोरी तो नहीं हो गया?", "Any news on my order?"])
def test_a_worried_customer_is_not_sent_away(text):
    assert not understand(text)[0].intents & {"abuse", "off_topic"}


def test_a_very_long_message_is_quick():
    import time
    start = time.perf_counter()
    understand("." * 4000)
    understand("a, " * 1300)
    assert time.perf_counter() - start < 3


@pytest.mark.parametrize("text, day, slot", [
    ("2 din baad dopahar mein bhejna", "day_after_tomorrow", "afternoon"), ("दो दिन बाद सुबह भेजना", "day_after_tomorrow", "morning"),
    ("இரண்டு நாள் கழித்து மதியம் அனுப்புங்கள்", "day_after_tomorrow", "afternoon"), ("kl sbh bhj do", "tomorrow", "morning"),
    ("nalaiku saayangalam anuppunga", "tomorrow", "evening"), ("not tomorrow, Thursday would be better, before noon", "thursday", "morning")])
def test_more_ways_to_say_a_day(text, day, slot):
    m, _ = understand(text)
    assert (m.day, m.slot) == (day, slot)


@pytest.mark.parametrize("text, intent", [
    ("yess", "yes"), ("chalega", "yes"), ("I don't have cash right now, any other way?", "prepaid"), ("अभी कैश नहीं है, फ़ोनपे से दे दूँ?", "prepaid"),
    ("கையில் பணம் இல்லை, ஜிபே பண்ணலாமா?", "prepaid"), ("தவறான நம்பர்", "wrong_number"), ("thirumba eduthutu ponga", "return")])
def test_more_ways_to_say_other_things(text, intent):
    assert intent in understand(text)[0].intents


def test_a_correct_address_is_not_an_address_problem():
    assert "address" not in understand("The address is correct, your guy didn't even call me. Come tomorrow evening")[0].intents
    assert "address" in understand("the address is not correct")[0].intents


# ---------- the TMS is down ----------

def test_repeating_yourself_while_the_tms_is_down_books_once():
    c = Chat()
    c.tms.down = True
    c.say("tomorrow evening", "yes")
    assert "still" in c.say("yes") and "still" in c.say("tomorrow evening")
    c.tms.down = False
    c.agent.tick(c.id)
    c.say("yes", "tomorrow evening", "yes")
    assert c.booked == [("24", "evening")]


def test_the_customer_hears_when_a_late_save_worked():
    c = Chat()
    c.tms.down = True
    c.say("tomorrow evening", "yes")
    assert c.agent.tick(c.id) == []  # still down: do not repeat ourselves
    c.tms.down = False
    assert "booked for Thursday" in " ".join(c.agent.tick(c.id))
    assert c.agent.tick(c.id) == [] and c.status == "resolved"


def test_a_message_after_the_outage_saves_first_then_answers():
    c = Chat()
    c.tms.down = True
    c.say("tomorrow evening", "yes")
    c.tms.down = False
    assert "booked for Thursday" in c.say("make it morning") and c.booked == [("24", "evening")]
    c.say("yes")
    assert c.booked == [("24", "evening"), ("24", "morning")]


def test_half_a_package_is_never_saved():
    c = Chat("ADDRESS_ISSUE")
    c.tms.down = True
    c.say("Flat 3, MG Road, near City Mall, 999999. Come tomorrow evening", "yes")
    c.tms.down = False
    assert "do not deliver" in " ".join(c.agent.tick(c.id))
    assert not c.tms.writes and c.status == "open"
    c.say("400021", "yes")
    assert actions(c) == ["address", "reattempt"]


def test_a_save_that_became_too_old_is_asked_again():
    c = Chat()
    c.tms.down = True
    c.say("today evening", "yes")
    c.now += timedelta(days=1)
    c.tms.down, c.tms.today = False, c.now.date()
    assert "When should we come" in " ".join(c.agent.tick(c.id)) and not c.tms.writes
    c.say("tomorrow evening", "yes")
    assert c.booked == [("25", "evening")]


def test_retrying_does_not_reset_how_long_someone_has_waited():
    c = Chat()
    c.tms.down = True
    c.say("tomorrow evening", "yes")
    before = c.store.get(c.id)["updated_at"]
    c.now += timedelta(hours=2)
    c.agent.tick(c.id)
    assert c.store.get(c.id)["updated_at"] == before


def test_stop_goes_before_anything_unsaved():
    c = Chat()
    c.tms.down = True
    c.say("tomorrow evening", "yes", "STOP")
    c.tms.down = False
    assert c.agent.tick(c.id) == [] and actions(c) == ["opt-out"]


def test_nothing_is_sent_while_a_person_is_chatting():
    c = Chat()
    c.tms.down = True
    c.say("tomorrow evening", "yes")
    c.agent.staff(c.id, "takeover")
    c.tms.down = False
    assert c.agent.tick(c.id) == [] and c.booked == [("24", "evening")] and c.status == "human"


def test_an_outage_is_one_line_in_the_timeline():
    c = Chat()
    c.tms.down = True
    c.say("tomorrow evening", "yes")
    for _ in range(5):
        c.agent.tick(c.id)
    assert [e["kind"] for e in c.store.rows(events, c.id)].count("tms_unavailable") == 1


# ---------- rescued means a delivery is booked ----------

@pytest.mark.parametrize("reason, turns", [("ADDRESS_ISSUE", ["Flat 3, MG Road, near City Mall, 400021", "yes"]), ("COD_NOT_READY", ["yes"])])
def test_a_fix_without_a_day_is_not_finished(reason, turns):
    c = Chat(reason)
    c.say(*turns)
    assert c.status == "open" and c.store.numbers("pilot")["rescued"] == c.store.numbers("pilot")["resolved"] == 0
    assert "When should we come" in " ".join(later(c, 1))
    later(c, 1)
    assert c.status == "no_reply"
    c.say("tomorrow evening", "yes")
    assert c.status == "resolved" and c.store.numbers("pilot")["rescued"] == 1


def test_a_parcel_staff_returned_is_not_rescued():
    c = Chat()
    c.say("tomorrow evening", "yes")
    c.agent.staff(c.id, "takeover")
    c.agent.staff(c.id, "return")
    assert c.store.numbers("pilot")["rescued"] == 0
    assert "already" in c.agent.staff(c.id, "return") and actions(c) == ["reattempt", "rto"]


# ---------- staff ----------

def test_handing_back_an_unfinished_chat_asks_the_question_again():
    c = Chat()
    c.agent.staff(c.id, "takeover")
    c.agent.staff(c.id, "message", "Hi, how can I help?")
    c.say("tomorrow morning please")
    c.agent.staff(c.id, "release")
    assert "When should we come" in c.store.rows(messages, c.id)[-1]["text"] and c.status == "open"
    c.say("tomorrow morning", "yes")
    assert c.booked == [("24", "morning")]


def test_staff_cannot_book_a_time_that_has_passed():
    c = Chat(now=WED.replace(hour=17))
    c.agent.staff(c.id, "takeover")
    assert "passed" in c.agent.staff(c.id, "book", day="2026-12-23", slot="morning") and not c.tms.writes
    assert c.agent.staff(c.id, "book", day="2026-12-23", slot="evening") is None


def test_the_timeline_says_when_staff_booked():
    c = Chat()
    c.agent.staff(c.id, "takeover")
    c.agent.staff(c.id, "book", day="2026-12-24", slot="morning")
    assert c.store.rows(events, c.id)[-1]["detail"] == "2026-12-24 morning, by staff"


def test_those_who_wait_longest_come_first():
    first = Chat(awb="A")
    chats = [first, *(Chat(store=first.store, awb=x, now=WED + timedelta(minutes=i)) for i, x in enumerate("BCDE", 1))]
    a, b, c, d, e = chats
    for x in (c, a):
        x.say("asdf", "qwer")  # needs a person; A has waited longer
    later(b, 2)  # never answered
    d.agent.staff(d.id, "takeover")
    d.say("hello?? koi hai")
    rows = first.store.search(source="pilot")
    assert [r["awb"] for r in rows] == ["A", "C", "D", "B", "E"]  # D is with a person, B never answered
    assert {r["awb"]: r["last_sender"] for r in rows}["D"] == "customer"


def test_the_timeline_covers_the_whole_parcel():
    a = Chat()
    a.say("tomorrow evening", "yes")
    b = Chat(store=a.store)
    assert "reattempt_booked" in [e["kind"] for e in a.store.timeline("DLV1")] and b.id != a.id


# ---------- new cases ----------

def test_one_bad_parcel_does_not_block_the_others():
    c, feed = Chat(), Feed(1)
    c.agent.poll(feed)
    feed.rows += [Feed.row(i) for i in (3, 4, 5)]
    good = feed.shipment

    def shipment(awb):
        if awb == "A3":
            raise TmsRejected(404, "NOT_FOUND", "")
        return good(awb)

    feed.shipment = shipment
    c.agent.poll(feed)
    assert c.store.by_ndr("N4") and c.store.by_ndr("N5") and not c.store.by_ndr("N3")


def test_a_restart_still_respects_a_stop_given_to_the_desk():
    c, feed = Chat(), Feed(1)
    c.agent.poll(feed)
    feed.rows.append(Feed.row(7))
    feed.stopped.add("A7")
    Chat(store=c.store, awb="other").agent.poll(feed)  # a new Agent, as after a restart
    assert c.store.get(c.store.by_ndr("N7"))["status"] == "opted_out"


def test_an_outage_in_the_first_read_does_not_slow_it_down():
    c, feed, looked = Chat(), Feed(120), []
    page = feed.ndr_page

    def broken(n):
        if n == 2 and len(feed.asked) == 1:
            feed.asked.append("down")
            raise TmsRejected(500, "X", "")
        return page(n)

    feed.ndr_page, feed.shipment = broken, lambda awb: looked.append(awb) or {"opted_out": False}
    with pytest.raises(TmsRejected):
        c.agent.poll(feed)
    c.agent.poll(feed)
    assert c.store.by_ndr("N119") and not looked


def test_an_empty_answer_from_the_tms_is_tried_again(monkeypatch):
    from app import tms
    monkeypatch.setattr(tms.time, "sleep", lambda s: None)
    replies = [{}, None, {"data": [{"awb": "X"}]}]
    http = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json=replies.pop(0))))
    assert tms.Tms("fresh-key", "http://tms", http).ndr("X") == {"awb": "X"}


# ---------- found by the second review: STOP must be neither missed nor invented ----------

@pytest.mark.parametrize("text", ["messag" * 660, "contact" * 570, "செய்தி" * 660, "मैसेज" * 800, "stop" * 1000])
def test_no_message_can_freeze_the_site(text):
    start = time.perf_counter()
    understand(text[:4000])
    assert time.perf_counter() - start < 1


@pytest.mark.parametrize("text", [
    "don't lose my contact number, come tomorrow evening", "Please don't share my contact with anyone, come tomorrow evening", "contact number mat dena kisi ko, kal shaam aana",
    "mera whatsapp band hai, kal shaam ko aana", "mera contact number band ho gaya, kal shaam aana", "I never use whatsapp, come tomorrow evening", "stop at the gate and text me tomorrow evening"])
def test_these_are_not_stop(text):
    assert understand(text)[0].intents == {"reschedule"}


@pytest.mark.parametrize("text", ["STOP please, thanks", "stop. thanks", "stop now ok", "Stop, thank you", "no messages", "no message please", "don't contact me", "do not contact this number again", "stop contacting me",
                                  "don't whatsapp me", "whatsapp band karo", "whatsapp mat karo", "mujhe contact mat karo", "message band karo", "message mat bhejo"])
def test_these_are_stop(text):
    assert understand(text)[0].intents == {"opt_out"}


# ---------- a time that has passed ----------

def test_a_late_yes_never_books_a_time_that_has_passed():
    c = Chat()
    c.now = WED.replace(hour=11, minute=50)
    c.say("today morning")
    c.now = WED.replace(hour=12, minute=55)
    reminder = c.agent.tick(c.id)[0]
    assert "24 December, morning" in reminder and "already passed" in reminder
    c.say("yes")
    assert c.booked == [("24", "morning")]


@pytest.mark.parametrize("asked_at, answered_at, booked", [
    (WED.replace(hour=11, minute=50), WED.replace(hour=11, minute=59), [("23", "morning")]),
    (WED.replace(hour=11, minute=50), WED.replace(hour=12), []),
    (WED.replace(hour=11, minute=50), WED + timedelta(days=1), [])])
def test_yes_just_before_and_just_after_the_time_ends(asked_at, answered_at, booked):
    c = Chat()
    c.now = asked_at
    c.say("today morning")
    c.now = answered_at
    c.tms.today = answered_at.date()
    reply = c.say("yes")
    assert c.booked == booked and ("Is this correct" in reply) == (not booked)


def test_a_booking_stuck_in_an_outage_is_dropped_once_its_time_has_passed():
    c = Chat()
    c.tms.down = True
    c.say("today morning", "yes")
    c.now, c.tms.down = WED.replace(hour=13), False
    assert "When should we come?" in c.agent.tick(c.id)[0]
    assert not c.booked and c.status == "open"


# ---------- STOP counts for the customer, not for one chat ----------

def test_stop_in_one_chat_silences_the_other_chats_of_that_phone():
    a = Chat()
    b, other_judge = Chat(store=a.store, awb="DLV2"), Chat(store=a.store, awb="DLV3", source="eval")
    b.agent.staff(b.id, "takeover")
    d = Chat(store=a.store, awb="DLV4")
    a.say("STOP")
    assert "STOP" in b.agent.staff(b.id, "message", text="hello")
    assert later(d, 1) == [] and d.status == "opted_out"
    assert d.say("tomorrow evening") == ""
    assert "Is this correct" in other_judge.say("tomorrow evening")  # every practice parcel has the same phone


# ---------- outages ----------

def test_asking_for_a_person_during_an_outage_is_not_forgotten():
    c = Chat()
    c.tms.down = True
    c.say("tomorrow evening", "yes")
    assert "Someone from our team" in c.say("I want to talk to a person")
    c.tms.down = False
    assert "booked" in c.agent.tick(c.id)[0]
    assert c.status == "staff" and c.store.search(source="pilot")[0]["why"] == "asked for a person"


def test_background_tries_are_short_so_one_outage_does_not_hold_up_everyone():
    c = Chat()
    real = Agent(c.store).tms_for
    assert real(c.store.get(c.id)).patience == 75
    c.tms.down = True
    c.say("tomorrow evening", "yes")
    assert real(c.store.get(c.id)).patience <= 5


def test_the_history_says_who_booked():
    c = Chat()
    c.tms.down = True
    c.say("tomorrow evening", "yes")
    c.agent.staff(c.id, "takeover")
    c.tms.down = False
    c.agent.tick(c.id)
    assert c.store.rows(events, c.id)[-1]["detail"] == "2026-12-24 evening"
    c.tms.down = True
    c.agent.staff(c.id, "book", day="2026-12-26", slot="morning")
    c.agent.staff(c.id, "release")
    c.tms.down = False
    c.agent.tick(c.id)
    assert c.store.rows(events, c.id)[-1]["detail"] == "2026-12-26 morning, by staff"


# ---------- the old address was fine ----------

def test_saying_the_old_address_is_right_ends_the_address_questions():
    c = Chat("ADDRESS_ISSUE")
    c.say("Flat 3, MG Road, near City Mall")
    reply = c.say("the address you have is correct, just come tomorrow evening")
    assert "24 December, evening" in reply and "New address" not in reply
    c.say("yes")
    assert c.tms.writes == [("reattempt", {"date": "2026-12-24", "slot": "evening"})]


def test_saying_the_address_is_right_agrees_to_the_one_we_just_read_out():
    c = Chat("ADDRESS_ISSUE")
    c.say("Flat 3, MG Road, near City Mall, 400021", "the address is correct")
    assert actions(c) == ["address"]


def test_a_missing_pincode_is_not_asked_for_ever():
    c = Chat("ADDRESS_ISSUE")
    c.say("Flat 3, MG Road, near City Mall")
    replies = [c.say("just come tomorrow evening") for _ in range(4)]
    assert "pincode" in replies[0] and c.status == "staff"


# ---------- cancelled or not ----------

@pytest.mark.parametrize("text", ["order cancel nahi hua abhi tak", "mera order abhi tak cancel nahi kiya", "aana mat cancel karo", "ऑर्डर रद्द नहीं हुआ अभी तक", "I do not want it, you are not returning calls, cancel it"])
def test_a_cancel_that_did_not_happen_still_means_cancel(text):
    assert "return" in understand(text)[0].intents


def test_not_cancelled_yet_is_not_a_wish_for_delivery():
    assert "reschedule" not in understand("why is my order not cancelled yet")[0].intents


@pytest.mark.parametrize("text", ["The address is correct but the pincode is wrong", "address is right but landmark is wrong", "address sahi hai lekin pincode galat hai"])
def test_a_right_address_with_a_wrong_part_is_an_address_problem(text):
    assert "address" in understand(text)[0].intents
    c = Chat("ADDRESS_ISSUE")
    assert "return" not in c.say(text)


# ---------- two failures, two chats ----------

def test_a_new_chat_for_the_same_parcel_replaces_the_old_one():
    old = Chat()
    old.say("tomorrow evening")
    new = Chat(store=old.store)
    new.tms = old.tms
    assert "newest message" in old.say("yes")
    assert "newer chat" in old.agent.staff(old.id, "takeover")
    assert later(old, 3) == [] and old.status == "closed"
    new.say("tomorrow evening", "yes")
    assert new.booked == [("24", "evening")]
    old.say("STOP")
    assert old.status == "opted_out" and new.say("hello") == ""


# ---------- words after the address ----------

@pytest.mark.parametrize("text, line1", [
    ("Flat 2, Sham Nagar, near City Mall, please deliver, 400021", "Flat 2, Sham Nagar"),
    ("Flat 3, MG Road, near City Mall, send it there, 400021", "Flat 3, MG Road"),
    ("Flat 3, MG Road, near City Mall, come fast, 400021", "Flat 3, MG Road"),
    ("Flat 3, MG Road, near City Mall, jaldi bhej do, 400021", "Flat 3, MG Road"),
    ("Flat 3, Fast Food Street, near City Mall, 400021", "Flat 3, Fast Food Street")])
def test_polite_words_are_not_part_of_the_address(text, line1):
    assert understand(text)[0].address["line1"] == line1


@pytest.mark.parametrize("text, right", [
    ("address is already correct", True), ("the address I gave is right", True), ("pata bilkul sahi hai", True), ("पता सही है", True), ("முகவரி சரி", True),
    ("पता सही नहीं है", False), ("முகவரி சரியில்லை", False), ("address theek kar do", False), ("address is not correct", False), ("Is my address right? pincode is wrong", False)])
def test_is_the_old_address_right(text, right):
    assert u.by_rules(u.clean(text)).address_ok == right


@pytest.mark.parametrize("text", ["is the address correct?", "address sahi hai kya?", "kya address sahi hai", "is my address right", "address is correct?", "क्या पता सही है?", "पता सही है क्या", "முகவரி சரியா?"])
def test_asking_if_the_address_is_right_is_not_a_yes(text):
    c = Chat("ADDRESS_ISSUE")
    c.say("Flat 3, MG Road, near City Mall, 400021")
    c.say(text)
    assert not c.tms.writes
    c.say("yes")
    assert actions(c) == ["address"]


@pytest.mark.parametrize("text", ["leave me alone", "leave me alone, stop this", "stop all this", "unsubcribe", "band karo ye sab", "ye sab band karo", "please leave me alone"])
def test_more_ways_to_say_stop(text):
    assert understand(text)[0].intents == {"opt_out"}


@pytest.mark.parametrize("text", ["leave it alone at the gate, come tomorrow evening", "gate band karo, kal shaam aana", "leave the parcel with the guard tomorrow evening"])
def test_more_that_is_not_stop(text):
    assert "opt_out" not in understand(text)[0].intents


def test_visitors_practising_on_the_home_page_do_not_disturb_each_other():
    c, base = Chat(), Feed(0).row(1)
    ids = [c.agent.contact({**base, "awb": f"T{i}", "ndr_id": f"T{i}"}, demo=True) for i in range(2)]
    c.agent.receive(ids[0], "STOP")
    ids.append(c.agent.contact({**base, "awb": "T2", "ndr_id": "T2"}, demo=True))
    assert [c.store.get(i)["status"] for i in ids] == ["opted_out", "open", "open"]
    assert c.agent.receive(ids[1], "tomorrow evening")


# ---------- found by the strict review of 25 December ----------

@pytest.mark.parametrize("text", [
    "sure, tomorrow morning I'll give cash", "Yes I have the money with me now, come tomorrow morning", "ok come tomorrow morning, I'll keep the money ready", "yes tomorrow morning, will pay cash on delivery", "yes, I was not home. Come tomorrow morning, I'll give cash",
    "yeah tomorrow morning is fine, cash will be with my wife", "haan paise ready hain, kal subah aao", "haan kal subah aao, paise de dunga", "हाँ, अब पैसे तैयार हैं, कल सुबह आइए", "हाँ कल सुबह आइए, नकद दे दूँगा",
    "ஆமா, நாளை காலை பணம் தரேன்", "ஆமா, பணம் ரெடியா இருக்கு, நாளை காலை வாங்க", "seri, naalai kaalai panam tharen"])
def test_a_customer_who_will_pay_cash_is_not_switched_to_online(text):
    c = Chat("COD_NOT_READY")
    c.say(text, "yes")
    assert actions(c) == ["reattempt"] and c.booked == [("24", "morning")]


def test_the_ai_cannot_miss_the_cash(monkeypatch):
    monkeypatch.setattr(u, "ask_ai", lambda *a: u.Meaning({"yes", "reschedule"}, day="tomorrow", slot="morning", source="ai"))
    c = Chat("COD_NOT_READY")
    c.say("yes but after I am back, tomorrow morning I'll give cash", "yes")
    assert actions(c) == ["reattempt"]


@pytest.mark.parametrize("text", [
    "yes, I don't have cash, come tomorrow morning", "haan cash nahi hai, kal subah aao", "हाँ, पैसे नहीं हैं, कल सुबह आइए", "ஆமா, பணம் இல்லை, நாளை காலை வாங்க", "yes, I can't pay cash. tomorrow morning"])
def test_having_no_cash_is_not_a_promise_to_pay_cash(text):
    assert "pay_cash" not in understand(text)[0].intents


@pytest.mark.parametrize("text", ["I will pay the money online", "haan link bhej do, paise de dunga", "give me my money back", "paise wapas de do", "how much money do I have to give?"])
def test_other_talk_about_money_is_not_a_promise_to_pay_cash(text):
    assert "pay_cash" not in understand(text)[0].intents


def test_yes_with_cash_agrees_to_the_day_we_read_out():
    c = Chat("COD_NOT_READY")
    c.say("tomorrow morning", "yes, I'll keep the cash ready")
    assert actions(c) == ["reattempt"]


@pytest.mark.parametrize("text, line1", [
    ("bhai galat address likh diya tha, sahi yeh hai: 77 Nehru Nagar, SBI ke bagal mein, 226016", "77 Nehru Nagar"),
    ("Sorry the address was incomplete, it should be 14/2 Palm Grove Road, near City Mall, 400050", "14/2 Palm Grove Road"),
    ("There was a typo, correct one is House 51, Rose Lane, behind City Mall, 400050", "House 51, Rose Lane"),
    ("address adhura tha, yeh lo: 5/11 Subhash Nagar, City Mall ke saamne, pin 400050", "5/11 Subhash Nagar"),
    ("पता अधूरा था, सही पता है मकान 31, तिलक नगर, डाकघर के पास, 400050", "मकान 31, तिलक नगर"),
    ("முகவரி தப்பா இருக்கு, சரியானது: எண் 14, பாரதி தெரு, கோவில் அருகில், 600050", "எண் 14, பாரதி தெரு"),
    ("address thappu, correct address: No 14, Bharathi street, near City Mall, 600050", "No 14, Bharathi street"),
    ("Actually we shifted last week to Flat 7, Lotus Court, near City Mall, 400050", "Flat 7, Lotus Court"),
    ("Flat 3 is wrong, it should be Flat 4, MG Road, near City Mall, 400050", "Flat 4, MG Road")])
def test_talk_before_the_address_is_not_part_of_it(text, line1):
    assert understand(text, expecting="address")[0].address["line1"] == line1


@pytest.mark.parametrize("line1", ["My Home Apartments, Flat 12", "Rose Apartments, Flat 12, Sector 4", "Flat 12, Sahi Residency, Sector 4", "Bhai Vir Singh Marg 14", "Shanti Nagar mein ghar hai, number 14", "Hill Road, Flat 12", "Noida Sector 14", "Flat 9, Correct Tower, Plot 3"])
def test_names_of_buildings_are_not_talk(line1):
    assert understand(f"{line1}, near City Mall, 400050", expecting="address")[0].address["line1"] == line1


@pytest.mark.parametrize("first, second, line1", [
    ("ghar ka number 12 hai", "Laxmi Colony, Andheri", "12, Laxmi Colony, Andheri"), ("Flat 9", "Sunrise Towers, MG Road", "Flat 9, Sunrise Towers, MG Road"),
    ("it's house 27B", "Rosewood Lane, Bandra West", "house 27B, Rosewood Lane, Bandra West"), ("मकान नंबर 12", "नेहरू नगर", "मकान नंबर 12, नेहरू नगर"), ("12", "Andheri West", "12, Andheri West"), ("B-12", "Sector 9, Vashi", "B-12, Sector 9, Vashi"), ("Flat 9", "Flat 9, Hill Road", "Flat 9, Hill Road"), ("Flat 9", "Hill Road, Flat 9", "Hill Road, Flat 9"),
    ("Flat 9", "I don't know the street", "Flat 9"), ("Flat 9", "no", "Flat 9")])
def test_a_house_number_first_and_the_street_after_it(first, second, line1):
    c = Chat("ADDRESS_ISSUE")
    c.say(first, second, "City Mall", "400053", "yes")
    assert c.tms.writes == [("address", {"line1": line1, "landmark": "City Mall", "city": "Mumbai", "pincode": "400053"})]


def test_the_street_is_asked_only_once():
    c = Chat("ADDRESS_ISSUE")
    assert "street" in c.say("Flat 9")
    assert "landmark" in c.say("Flat 9")


SAME_HOUSE = ("address", {"line1": "108, Civil Lines", "landmark": "SBI ATM", "city": "Mumbai", "pincode": "400013"})


@pytest.mark.parametrize("text", ["landmark is near SBI ATM", "SBI ATM ke paas", "SBI ATM ke paas hai"])
def test_only_the_landmark_was_missing(text):
    c = Chat("ADDRESS_ISSUE", remark="Could not locate, landmark needed")
    assert "Civil Lines" not in c.say(text)
    c.say("yes")
    assert c.tms.writes == [SAME_HOUSE]


@pytest.mark.parametrize("texts", [["landmark is near SBI ATM", "my address is correct"], ["The address is correct, landmark is SBI ATM"]])
def test_a_landmark_for_an_address_that_is_right(texts):
    c = Chat("ADDRESS_ISSUE")
    c.say(*texts)
    assert not c.tms.writes
    c.say("yes")
    assert c.tms.writes == [SAME_HOUSE]


@pytest.mark.parametrize("text", ["The address is right. He never came near our building. Send him tomorrow morning", "address bilkul sahi hai, courier mere ghar ke paas aaya hi nahi. kal subah bhejo"])
def test_the_address_is_right_and_near_our_building_is_no_landmark(text):
    c = Chat("ADDRESS_ISSUE")
    c.say(text, "yes")
    assert c.tms.writes == [("reattempt", {"date": "2026-12-24", "slot": "morning"})]


def test_a_chat_a_person_is_handling_is_listed_above_those_without_reply():
    c = Chat()
    for n, status in enumerate(["resolved", "no_reply", "human", "staff"]):
        conv = c.store.get(Chat(store=c.store, awb=f"L{n}").id)
        c.store.save({**conv, "status": status}, WED)
    assert [r["status"] for r in c.store.search(source="pilot")][:3] == ["staff", "human", "no_reply"]
