"""Messages the 300 samples do not contain. These run on the backup rules, without the AI."""
import json

import pytest

from app import understand as u


@pytest.fixture(autouse=True)
def no_ai(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    u._resting.clear()


@pytest.mark.parametrize("text, day, slot", [
    ("kal nahi, parso shaam ko bhejna", "day_after_tomorrow", "evening"),
    ("not tomorrow, day after tomorrow morning", "day_after_tomorrow", "morning"),
    ("Kal ghar pe nahi tha, parso subah bhejo", "day_after_tomorrow", "morning"),
    ("Friday evening please", "friday", "evening"),
    ("शनिवार सुबह", "saturday", "morning"),
    ("aaj shaam 6 baje", "today", "evening"),
    ("kal 5 baje ke baad", "tomorrow", "evening"),
    ("tomorrow at 11 am", "tomorrow", "morning"),
    ("tomorrow 2pm", "tomorrow", "afternoon"),
    ("25 dec morning", "date:25", "morning"),
    ("deliver next week", "later_than_3_days", None),
    ("anytime tomorrow", "tomorrow", "any"),
    ("tommorow evning", "tomorrow", "evening"),
    ("Good morning, please come tomorrow evening", "tomorrow", "evening"),
    ("நாளைக்கு சாயங்காலம் வேண்டாம், காலை வாங்க", "tomorrow", "morning"),
    ("naalai kaalai vaanga", "tomorrow", "morning"),
    ("पैसे निकल गए", None, None),  # निकल contains कल
])
def test_day_and_time(text, day, slot):
    m, _ = u.understand(text)
    assert (m.day, m.slot) == (day, slot)


@pytest.mark.parametrize("text, intent", [
    ("stop", "opt_out"), ("STOP.", "opt_out"), ("Please stop", "opt_out"), ("stop messaging me", "opt_out"),
    ("mujhe message mat karo", "opt_out"), ("मुझे मैसेज मत भेजो", "opt_out"), ("Don't contact me again", "opt_out"),
    ("stop wasting my time", "abuse"), ("baar baar message kyun", "abuse"), ("परेशान मत करो", "abuse"),
    ("free delivery doge?", "discount"), ("Refund my money", "discount"),
    ("I did not order this", "return"), ("order hi nahi kiya maine", "return"), ("இனி வேண்டாம்", "return"),
    ("wrong number hai", "wrong_number"), ("I want to talk to a human", "human"), ("which order is this?", "order_question"),
    ("gpay se karun?", "prepaid"), ("asdf", "unclear"), ("haan ji", "yes"), ("👍", "yes"), ("nahi", "no"), ("ഹലോ", "unclear"),
])
def test_intent(text, intent):
    assert intent in u.understand(text)[0].intents


def test_a_stop_word_is_not_enough():
    for text in ("the bus stop is near my house", "kal mat bhejo parso bhejo", "stop wasting my time"):
        assert "opt_out" not in u.understand(text)[0].intents, text


def test_dont_cancel_is_not_a_return():
    m, _ = u.understand("don't cancel, bring it tomorrow morning")
    assert "return" not in m.intents and "reschedule" in m.intents


@pytest.mark.parametrize("text, line1, landmark, pincode", [
    ("Plot no. 9, MG Road, opposite City Mall, Pune 411 021", "Plot no. 9, MG Road, Pune", "opposite City Mall", "411021"),
    ("My correct address is 14/2 Gandhi Nagar, behind Apollo hospital, pin code: 600020.", "14/2 Gandhi Nagar", "behind Apollo hospital", "600020"),
    ("H.No 22\nShivaji Colony\nnear post office\n226010", "H.No 22, Shivaji Colony", "post office", "226010"),
    ("मकान नंबर 12, गांधी नगर, मंदिर के पास, पिनकोड २२६०१०", "मकान नंबर 12, गांधी नगर", "मंदिर", "226010"),
    ("வீடு எண் 7, காமராஜ் நகர், பள்ளி அருகில், 641012", "வீடு எண் 7, காமராஜ் நகர்", "பள்ளி", "641012"),
    ("புது முகவரி 14 காமராஜ் நகர், பள்ளி அருகில், 641012", "14 காமராஜ் நகர்", "பள்ளி", "641012"),
    ("Pincode 400012 galat hai, sahi 400021 hai", None, None, "400021"),
])
def test_addresses(text, line1, landmark, pincode):
    m, masked = u.understand(text)
    assert (m.address.get("line1"), m.address.get("landmark"), m.address.get("pincode")) == (line1, landmark, pincode)
    for private in filter(None, (line1, landmark, pincode)):
        assert private not in masked


def test_address_and_day_together():
    m, masked = u.understand("Flat 5, Rose Society, near SBI ATM, pincode 411021. Kal shaam ko bhej dena")
    assert m.address == {"line1": "Flat 5, Rose Society", "landmark": "SBI ATM", "pincode": "411021"}
    assert (m.day, m.slot) == ("tomorrow", "evening") and "Rose" not in masked


def test_private_details_never_reach_the_ai(monkeypatch):
    sent = []

    class Http:
        @staticmethod
        def post(url, **kw):
            sent.append(json.dumps(kw["json"], ensure_ascii=False))
            raise TimeoutError

    monkeypatch.setenv("GROQ_API_KEY", "k")
    real = u.ask_ai
    monkeypatch.setattr(u, "ask_ai", lambda masked, context: real(masked, context, Http))
    u._resting.clear()
    for text in ("I am Kavya, call me on 98765 43210 or a@b.com",
                 "Kavya here. Flat 302, Shanti Apartments, near SBI ATM, 400021. Come tomorrow evening",
                 "+91-9876543210 pe call karo"):
        u.understand(text, name="Kavya Sharma")
    u.understand("SBI ATM", expecting="landmark")
    u.understand("Shanti Apartments", expecting="line1")
    u.understand("we live in Shanti Nagar", expecting="address")
    assert len(sent) == 3
    for secret in ("Kavya", "98765", "43210", "a@b.com", "302", "Shanti", "SBI", "400021"):
        assert not any(secret in s for s in sent), secret


def test_ai_reply_is_read_and_priced(monkeypatch):
    out = {"intents": ["reschedule"], "day": "day_of_month", "day_of_month": 25, "slot": "evening", "language": "hinglish"}

    class Http:
        @staticmethod
        def post(url, **kw):
            import httpx
            return httpx.Response(200, request=httpx.Request("POST", url), json={
                "choices": [{"message": {"content": json.dumps(out)}}],
                "usage": {"prompt_tokens": 1000, "completion_tokens": 100}})

    monkeypatch.setenv("GROQ_API_KEY", "k")
    m = u.ask_ai("x", "", Http)
    assert (m.day, m.slot, m.lang, m.source) == ("date:25", "evening", "hinglish", "ai")
    assert m.cost_usd == pytest.approx(0.0012)


def test_stop_wins_over_the_ai_and_off_topic_has_no_day(monkeypatch):
    monkeypatch.setattr(u, "ask_ai", lambda *a: u.Meaning({"abuse"}, source="ai"))
    assert u.understand("mujhe message mat karo")[0].intents == {"opt_out"}
    monkeypatch.setattr(u, "ask_ai", lambda *a: u.Meaning({"off_topic"}, day="today", source="ai"))
    assert u.understand("Aaj match kaun jeeta?")[0].day is None


def test_when_one_model_is_used_up_the_next_one_answers(monkeypatch):
    import httpx
    asked, out = [], {"intents": ["human"], "day": "none", "day_of_month": 0, "slot": "none", "language": "en"}

    class Http:
        @staticmethod
        def post(url, **kw):
            asked.append(kw["json"]["model"])
            if len(asked) == 1:
                return httpx.Response(429, headers={"retry-after": "600"}, request=httpx.Request("POST", url))
            return httpx.Response(200, request=httpx.Request("POST", url), json={"choices": [{"message": {"content": json.dumps(out)}}]})

    monkeypatch.setenv("GROQ_API_KEY", "k")
    u._resting.clear()
    assert u.ask_ai("x", "", Http).intents == {"human"} and u.ask_ai("x", "", Http)
    first, second = list(u._MODELS)[:2]
    assert asked == [first, second, second]  # the tired model is left alone
    u._resting.clear()


@pytest.mark.parametrize("text, plain", [
    ("kal shaam ko bhej do", True), ("I don't want it anymore, return it", True), ("Online pay kar sakta hoon kya?", True),
    ("kal nahi, parso shaam ko", False), ("office se 7 baje aata hoon, kal uske baad", False), ("online nahi karunga", False),
    ("wapas kab aaoge?", False), ("tomorrow morning or evening", False),
])
def test_only_plain_messages_skip_the_ai(monkeypatch, text, plain):
    asked = []
    monkeypatch.setattr(u, "ask_ai", lambda *a: asked.append(1))
    u.understand(text)
    assert (not asked) == plain


def test_a_refused_key_is_visible(monkeypatch):
    import httpx

    class Http:
        @staticmethod
        def post(url, **kw):
            return httpx.Response(401, request=httpx.Request("POST", url))

    monkeypatch.setenv("GROQ_API_KEY", "expired")
    assert u.ask_ai("x", "", Http) is None and "refused" in u.ai_state["last"]


@pytest.mark.parametrize("text", ["post office ke paas", "near post office", "post office"])
def test_landmark_answers(text):
    assert u.understand(text, expecting="landmark")[0].address == {"landmark": "post office"}
    assert u.understand("post office ke saamne", expecting="landmark")[0].address == {"landmark": "post office ke saamne"}
