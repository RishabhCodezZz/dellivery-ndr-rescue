"""Bugs found by the review before going online. Each test failed before its fix."""
from datetime import timedelta

import pytest
import sqlalchemy as sa

from app import main, understand as u
from app.agent import Agent
from app.db import Store, connect, conversations, messages
from app.replies import T
from app.tms import TmsUnavailable
from app.understand import Meaning, find_day, understand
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
    assert len(first) == 1 and "this is Dellivery" in first[0]["text"] and "When should we come" in first[0]["text"]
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
    assert start().status_code == 503  # the demo chats above are too fresh: someone may still be in them


def test_the_first_page_still_works_when_the_tms_makes_no_new_parcels(web, monkeypatch):  # noqa: F811
    def down(*a):
        raise TmsUnavailable("down")

    monkeypatch.setattr(main.Tms, "new_test_case", down)
    agent, now = main.agent, main.agent.clock()
    demo = lambda n, reason: agent.contact({**NDR, "awb": n, "ndr_id": n, "reason_code": reason, "courier_remark": "House number missing"}, demo=True)  # noqa: E731
    monkeypatch.setattr(main.tms, "DEMO_NAME", NDR["customer"]["name"])
    ask = lambda reason, lang="en": web.post("/api/demo", json={"reason": reason, "language": lang})  # noqa: E731
    stopped, saved, pending, idle, other = [demo(n, r) for n, r in (("S", "COD_NOT_READY"), ("B", "COD_NOT_READY"), ("P", "COD_NOT_READY"), ("I", "COD_NOT_READY"), ("O", "ADDRESS_ISSUE"))]
    agent.receive(stopped, "STOP")
    for text in ("tomorrow evening", "yes"):
        agent.receive(saved, text)
    web.tms.down = True
    for text in ("tomorrow evening", "yes"):
        agent.receive(pending, text)
    assert ask("COD_NOT_READY").status_code == 503  # all are fresh
    monkeypatch.setattr(agent, "clock", lambda: now + timedelta(hours=2))

    chat = agent.store.get(ask("COD_NOT_READY", "ta").json()["conversation_id"])
    assert (chat["awb"], chat["status"], chat["lang"], chat["phone"]) == ("I", "open", "ta", "") and agent.store.get(idle)["status"] == "closed"
    chat = agent.store.get(ask("FUTURE_DELIVERY_REQUESTED").json()["conversation_id"])  # none with this reason: any idle one will do
    assert (chat["awb"], chat["reason"], chat["ndr"]["courier_remark"]) == ("O", "FUTURE_DELIVERY_REQUESTED", "") and agent.store.get(other)["status"] == "closed"
    assert ask("COD_NOT_READY").status_code == 503  # never a stopped, saved or waiting parcel


def test_a_database_error_does_not_show_private_details():
    store = Store(connect("sqlite://"))
    with store.engine.begin() as c:
        conversations.drop(c)
    with pytest.raises(sa.exc.OperationalError) as e:
        store.create(NDR, {"lang": "en"}, "pilot", "secret-key", None)
    for private in ("9167021521", "Civil Lines", "Kavya", "secret-key"):
        assert private not in str(e.value)


# ---------- found by the last check before going online ----------

@pytest.mark.parametrize("text", ["don't send it back", "do not take it back", "wait, I don't want it cancelled", "I don't want my order returned", "cancel the return please", "maine cancel nahi kiya",
                                  "वापस मत भेजो", "திருப்பி அனுப்ப வேண்டாம்", "yes deliver it", "haan mujhe chahiye", "ok bring it", "हाँ भेज दो", "ஆம் வேண்டும்"])
def test_wanting_the_parcel_never_returns_it(text):
    c = Chat("CUSTOMER_REFUSED")
    c.say("No", text)
    assert actions(c) == [] and c.status == "open"
    c.say("tomorrow morning", "yes")
    assert actions(c) == ["reattempt"]


@pytest.mark.parametrize("text", ["வேண்டாம்", "nahi chahiye", "नहीं चाहिए", "vendam"])
def test_a_bare_no_is_not_taken_as_a_return(text):
    c = Chat("COD_NOT_READY")
    assert "return" not in c.say(text) and "cancel" not in c.say("hmm") and actions(c) == []
    c = Chat("CUSTOMER_REFUSED")
    c.say("No", text)
    assert actions(c) == []


@pytest.mark.parametrize("text", ["I don't want to pay online", "no, I will not pay online"])
def test_refusing_to_pay_online(text):
    c = Chat("COD_NOT_READY")
    assert "online" not in c.say(text)
    c.say("tomorrow evening", "yes")
    assert actions(c) == ["reattempt"]


@pytest.mark.parametrize("text", ["Stop, I don't want this parcel", "STOP. I don't want it", "Stop. Return it", "I said STOP. Cancel the order", "ok stop", "stop bhai", "Stop bothering me", "stop calling me",
                                  "remove me from your list", "बंद करो", "எனக்கு மெசேஜ் பண்ணாதீங்க", "do not call or message me", "don't send me any more messages", "don't ever text me again", "please never message me", "don't keep messaging me"])
def test_a_stop_is_never_missed(text):
    c = Chat()
    c.say(text)
    assert actions(c) == ["opt-out"] and c.status == "opted_out"


@pytest.mark.parametrize("text", ["I don't understand your message", "I don't trust this message", "I don't read messages, come tomorrow evening", "you never message before coming", "Do not call just text me", "never mind the message",
                                  "remove this number, use my new number", "don't message, call me", "please don't call, send message", "stop the return", "Stop, don't cancel my order", "stop, wait a minute", "Stop! that address is wrong", "stop at the gate", "stop wasting my time",
                                  "Stop, you are wasting my time", "Stop! Wasting my time", "stop. baar baar message kyun", "stop, idiots"])
def test_a_stop_is_never_invented(text):
    c = Chat()
    c.say(text)
    assert actions(c) == [] and c.status != "opted_out"


@pytest.mark.parametrize("text", ["ok wait", "ok let me check", "ok no", "yes but not tomorrow", "ok but not evening", "yes?", "சரி இல்லை"])
def test_a_half_yes_saves_nothing(text):
    c = Chat()
    c.say("tomorrow evening", text)
    assert actions(c) == []


@pytest.mark.parametrize("text", ["yes please deliver", "ok send it", "haan bhej do", "yes, tomorrow evening", "Yes. Worst service", "yes, stupid people", "haan, bekaar service hai", "yes, call me before coming",
                                  "ok no problem", "yes no issues", "haan koi dikkat nahi", "हाँ कोई दिक्कत नहीं", "ஆம், பிரச்சனை இல்லை"])
def test_a_yes_with_more_words_is_still_a_yes(text):
    c = Chat()
    c.say("tomorrow evening", text)
    assert c.booked == [("24", "evening")]


@pytest.mark.parametrize("text", ["I won't be home tomorrow evening", "don't come tomorrow evening", "kal shaam main bahar hoon", "I am busy tomorrow evening", "can't do tomorrow evening", "कल शाम को मैं बाहर हूँ", "kal shaam ko ghar par nahi rahunga"])
def test_being_away_is_not_a_wish_for_that_time(text):
    c = Chat()
    assert "24 December" not in c.say(text)
    c = Chat()
    c.say("tomorrow evening", "yes")
    assert "booked for" not in c.say(text) and len(c.booked) == 1
    c.say("friday morning", "yes")
    assert c.booked[-1] == ("25", "morning")


def test_the_ai_cannot_book_the_time_they_are_away(monkeypatch):
    c = Chat()
    c.say("tomorrow evening", "yes")
    monkeypatch.setattr(u, "ask_ai", lambda *a: Meaning({"reschedule"}, day="tomorrow", slot="evening", source="ai"))
    assert "booked for" not in c.say("I won't be home tomorrow evening") and len(c.booked) == 1


def test_away_now_but_free_on_another_day():
    c = Chat()
    c.say("मैं बाहर हूँ, 26 तारीख को सुबह ले लूँगा", "हाँ")
    assert c.booked == [("26", "morning")]


def test_having_been_away_is_no_problem():
    c = Chat()
    c.say("I was busy, come tomorrow evening", "yes")
    assert c.booked == [("24", "evening")]


NEW = "Flat 3, MG Road, near City Mall, 400021"


def saved_address(c):
    return [(a["line1"], a["landmark"], a["pincode"]) for name, a in c.tms.writes if name == "address"][-1]


def test_a_new_pincode_later_keeps_the_new_street():
    c = Chat("ADDRESS_ISSUE")
    c.say("Flat 3, MG Road, near City Mall, 400013", "yes", "sorry pincode is 400021", "yes")
    assert saved_address(c) == ("Flat 3, MG Road", "City Mall", "400021")


@pytest.mark.parametrize("fix, want", [
    ("yes but landmark is Big Bazaar", ("Flat 3, MG Road", "Big Bazaar", "400021")), ("no, flat 4", ("flat 4, MG Road", "City Mall", "400021")),
    ("no, pincode is 400013 not 400021", ("Flat 3, MG Road", "City Mall", "400013")), ("sahi pincode 400013 hai, 400021 nahi", ("Flat 3, MG Road", "City Mall", "400013")),
    ("400013 instead of 400021", ("Flat 3, MG Road", "City Mall", "400013"))])
def test_a_correction_changes_only_that_part(fix, want):
    c = Chat("ADDRESS_ISSUE")
    c.say(NEW, fix)
    assert actions(c) == []
    c.say("yes")
    assert saved_address(c) == want


def test_other_words_stay_out_of_the_address():
    c = Chat("ADDRESS_ISSUE")
    c.say(f"{NEW}, deliver on 25th evening", "yes")
    assert saved_address(c) == ("Flat 3, MG Road", "City Mall", "400021") and c.booked == [("25", "evening")]
    c = Chat("ADDRESS_ISSUE")
    c.say(f"{NEW}, call me on 9876543210", "yes")
    assert saved_address(c) == ("Flat 3, MG Road", "City Mall", "400021")


def test_no_landmark():
    c = Chat("ADDRESS_ISSUE")
    c.say("Flat 3, MG Road, 400021", "landmark nahi hai", "yes")
    assert saved_address(c) == ("Flat 3, MG Road", "-", "400021")


@pytest.mark.parametrize("mark", ["\\u0000", "\\ud83d"])
def test_odd_characters_never_lose_a_stop(web, mark):  # noqa: F811
    cid = main.agent.start({**NDR, "awb": "ODD", "ndr_id": "ODD"})[0]["id"]
    send = lambda text: web.post(f"/api/chat/{cid}", content=f'{{"text": "{text}"}}', headers={"Content-Type": "application/json"})  # noqa: E731
    assert send(f"hello {mark}").status_code == 200
    assert send(f"STOP{mark if mark.endswith('0') else ''}").json()["stopped"]
    assert web.post("/api/login", content=f'{{"password": "x{mark}"}}', headers={"Content-Type": "application/json"}).status_code == 401


def test_a_demo_parcel_from_the_feed_never_shares_the_practice_phone_number(web):  # noqa: F811
    parcel = lambda n: {**NDR, "awb": n, "ndr_id": n, "customer": {**NDR["customer"], "name": "Demo Customer"}}  # noqa: E731
    main.agent.receive(main.agent.contact(parcel("D1")), "STOP")  # found in the feed, not through the first page
    assert main.agent.store.get(main.agent.contact(parcel("D2"), demo=True))["status"] == "open"


def test_one_broken_case_does_not_hold_up_the_rest(monkeypatch):
    c, start = Chat(), Agent.start
    monkeypatch.setattr(Agent, "start", lambda self, ndr, **k: start(self, ndr, **k) if ndr["ndr_id"] != "N1" else 1 / 0)
    c.agent.poll(Feed(3))
    assert c.store.by_ndr("N0") and c.store.by_ndr("N2") and not c.store.by_ndr("N1")


def test_health_names_missing_settings_but_never_shows_them(web, monkeypatch):  # noqa: F811
    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.delenv("CRON_SECRET", raising=False)
    seen = web.get("/health")
    assert seen.json()["missing"] == ["GROQ_API_KEY", "CRON_SECRET"] and "test-password" not in seen.text


def test_a_mistyped_judge_key_is_refused_at_once(web):  # noqa: F811
    ask = lambda key: web.post("/api/eval/conversations", json={"awb": "DLV1", "tms_api_key": key}).status_code  # noqa: E731
    assert ask("caf\u00e9") == ask("two words") == 422 and ask(" good-key\n") == 200


def test_a_database_address_copied_with_a_tab_or_space_still_works(monkeypatch):
    """The first try on Vercel failed on this: a tab came along when the address was copied."""
    monkeypatch.setenv("DATABASE_URL", " sqlite://\t\n")
    connect().dispose()


# ---------- Hindi day names in English letters: the AI read "somvaar" (Monday) as Sunday ----------

@pytest.mark.parametrize("text, seen", [
    ("theek hai kal nahi, somvaar subah le aao", "theek hai kal nahi, monday subah le aao"), ("kal nahi, Shukrawar ko", "kal nahi, friday ko"),
    ("I sat waiting till sun set, not coming?", "I sat waiting till sun set, not coming?"), ("parivaar ke saath bahar hu, baad mein", "parivaar ke saath bahar hu, baad mein")])
def test_the_ai_gets_hindi_day_names_in_english(monkeypatch, text, seen):
    asked = []
    monkeypatch.setattr(u, "ask_ai", lambda masked, context: asked.append(masked))
    understand(text)
    assert [a.rstrip(".") for a in asked] == [seen]


@pytest.mark.parametrize("word, day", [("somwar", "monday"), ("mangalwar", "tuesday"), ("budhwar", "wednesday"), ("guruwar", "thursday"), ("shukrawar", "friday"),
                                       ("shaniwaar", "saturday"), ("raviwar", "sunday"), ("itwar", "sunday"), ("somvar", "monday"), ("parivaar", None), ("sarkar", None)])
def test_day_names_spelled_with_w(word, day):
    assert find_day(f"{word} ko bhej do") == day


@pytest.mark.parametrize("area", ["Somwar Peth", "Shaniwar Wada", "Budhwar Peth", "Shukravar Peth"])
def test_pune_areas_named_after_days_are_addresses_and_not_days(area):
    m, _ = understand(f"Flat 12, {area}, near City Mall, 411030")
    assert m.day is None and area in m.address["line1"] and m.address["pincode"] == "411030"
    assert find_day(f"{area} mein rehta hu, mangalwar ko aana") == "tuesday"
