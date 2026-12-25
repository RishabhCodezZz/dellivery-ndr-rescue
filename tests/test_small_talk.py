"""Everyday messages that are neither a request nor a question: hello, thanks, bye, "nothing", "what?"."""
import pytest

from app.replies import T
from app.understand import Meaning, small_talk, understand
from tests.test_agent import FRI, Chat, no_ai  # noqa: F401

SORRY = list(T["not_clear"].values())
BOOKED = ("monday afternoon", "yes")


def booked():
    c = Chat(now=FRI)
    c.say(*BOOKED)
    return c


def test_the_chat_from_the_screenshots():
    c = booked()
    assert c.say("thanks") == "You're welcome!"
    assert "keep it as it is" in c.say("no done")
    out = c.say("nothing")
    assert "keep it as it is" in out and "Monday, 28 December, afternoon" in out
    out = c.say("what")
    assert "I can change" in out and "What should we change" not in out and "Sorry" not in out
    assert c.status == "resolved" and c.booked == [("28", "afternoon")]


@pytest.mark.parametrize("text", ["how are you", "hi, how are you?", "How r u", "kaise ho", "aap kaise hain?", "आप कैसे हैं?", "எப்படி இருக்கீங்க?", "hi", "Hello", "good morning", "namaste", "வணக்கம்", "नमस्ते", "thanks", "Thank you so much!", "ok thanks", "thanks 🙏", "dhanyavaad", "bahut dhanyavaad bhaiya",
                                  "धन्यवाद", "ரொம்ப நன்றி", "bye", "ok bye", "good night", "nothing", "no thanks", "never mind", "kuch nahi", "कुछ नहीं", "ஒன்றும் இல்லை", "what?", "??", "kya?", "I don't understand"])
@pytest.mark.parametrize("before", [(), BOOKED, (*BOOKED, "no"), ("monday afternoon",)])
def test_small_talk_never_gets_an_apology_or_a_person(text, before):
    c = Chat(now=FRI)
    c.say(*before) if before else None
    had, status = list(c.booked), c.status
    if before == ("monday afternoon",) and text.startswith("ok"):
        pytest.skip("a yes, see below")
    for _ in range(3):  # also when repeated
        out = c.say(text)
        assert out and not any(s in out for s in SORRY), out
    assert c.booked == had and c.status == status


@pytest.mark.parametrize("text", ["thanks", "hello", "bye", "what?"])
def test_small_talk_is_never_a_yes_and_keeps_the_question(text):
    c = Chat(now=FRI, reason="CUSTOMER_REFUSED")
    c.say("no")  # "do you still want it?"
    out = c.say(text)
    assert "Is this correct?" in out and "return this parcel" in out and not c.tms.writes


@pytest.mark.parametrize("text", ["ok thanks", "ok bye", "yes thank you"])
def test_ok_thanks_is_a_yes(text):
    c = Chat(now=FRI)
    c.say("monday afternoon", text)
    assert c.booked == [("28", "afternoon")]


def test_no_thanks_still_answers_a_question():
    assert "When should we come?" in Chat(reason="COD_NOT_READY").say("no thanks")
    assert "return this parcel" in Chat(reason="CUSTOMER_REFUSED").say("no thanks")


@pytest.mark.parametrize("text", ["how are you going to deliver it", "how is my order", "how are you handling my parcel", "kaise milega", "thanks, come tomorrow evening", "hi, my address is wrong", "thanks but I don't want it", "hello why was it not delivered", "nothing works, call me", "no thanks, return it",
                                  "what is this order", "Hello Street 14", "bye the way come tomorrow", "ok", "yes", "no", "no problem", "done", "rehne do", "all good", "stop"])
def test_these_are_not_small_talk(text):
    assert small_talk(text) is None


def test_how_are_you_gets_a_friendly_answer_and_no_repeated_booking():
    assert booked().say("how are you") == T["talk_how"]["en"]
    out = Chat(now=FRI).say("how are you")
    assert out.startswith(T["talk_how"]["en"]) and "When should we come?" in out


@pytest.mark.parametrize("reason, why", [("CUSTOMER_NOT_REACHABLE", "couldn't reach you"), ("ADDRESS_ISSUE", "couldn't find your home"), ("COD_NOT_READY", "cash wasn't ready"),
                                         ("FUTURE_DELIVERY_REQUESTED", "later delivery"), ("CUSTOMER_REFUSED", "refused"), ("SOMETHING_NEW", "When should we come?")])
def test_the_first_message_says_why_the_delivery_failed(reason, why):
    assert why in Chat(reason=reason).first[0]


def test_small_talk_is_no_address():
    c = Chat(reason="ADDRESS_ISSUE")
    c.say("Flat 302, Shanti Apartments, 400013")
    assert "landmark" in c.say("thanks") and "landmark" in c.say("hello")
    assert "landmark -" in c.say("nothing")


def test_giving_up_a_change_keeps_the_booking():
    c = booked()
    assert "26 December" in c.say("come tomorrow morning")
    assert "28 December, afternoon" in c.say("never mind") and c.booked == [("28", "afternoon")]
    c.say("yes")
    assert c.booked == [("28", "afternoon")]


def test_nothing_is_no_answer_to_a_return():
    c = Chat()
    c.say("return it")
    assert "return this parcel" in c.say("nothing") and not c.tms.writes


def test_only_two_unclear_messages_in_a_row_call_a_person():
    c = Chat()
    c.say("asdf", "thanks", "asdf", "who is this", "asdf")
    assert c.status == "open"
    c.say("asdf")
    assert c.status == "staff"


def test_small_talk_does_not_change_the_language():
    c = Chat(lang="hinglish")
    c.say("good morning")
    assert "Hum kab aayein" in c.say("what?")


@pytest.mark.parametrize("ask, want", [("change", "3 days"), ("help", "automatic assistant")])
def test_questions_about_changing_and_about_us(monkeypatch, ask, want):
    c = booked()
    monkeypatch.setattr("app.agent.understand", lambda *a, **k: (Meaning({"order_question"}, {ask}), ""))
    assert want in c.say("?") and c.status == "resolved"


@pytest.mark.parametrize("text, ask", [("are you a robot?", "help"), ("what can you do for me?", "help"), ("which days are available?", "change"), ("can i change it later?", "change")])
def test_the_word_rules_know_these_questions_too(text, ask):
    assert ask in understand(text)[0].asks
