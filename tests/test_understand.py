"""Messages the 300 samples do not contain. These run on the backup rules, without Grok."""
import json

import pytest

from app import understand as u


@pytest.fixture(autouse=True)
def no_grok(monkeypatch):
    monkeypatch.delenv("XAI_API_KEY", raising=False)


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
    ("Plot no. 9, MG Road, opposite City Mall, Pune 411 021", "Plot no. 9, MG Road, Pune", "City Mall", "411021"),
    ("My correct address is 14/2 Gandhi Nagar, behind Apollo hospital, pin code: 600020.", "14/2 Gandhi Nagar", "Apollo hospital", "600020"),
    ("H.No 22\nShivaji Colony\nnear post office\n226010", "H.No 22, Shivaji Colony", "post office", "226010"),
    ("मकान नंबर 12, गांधी नगर, मंदिर के पास, पिनकोड २२६०१०", "मकान नंबर 12, गांधी नगर", "मंदिर", "226010"),
    ("வீடு எண் 7, காமராஜ் நகர், பள்ளி அருகில், 641012", "வீடு எண் 7, காமராஜ் நகர்", "பள்ளி", "641012"),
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


def test_private_details_never_reach_grok(monkeypatch):
    sent = []

    class Http:
        @staticmethod
        def post(url, **kw):
            sent.append(json.dumps(kw["json"], ensure_ascii=False))
            raise TimeoutError

    monkeypatch.setenv("XAI_API_KEY", "k")
    real = u.ask_grok
    monkeypatch.setattr(u, "ask_grok", lambda masked, context: real(masked, context, Http))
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


def test_grok_reply_is_read_and_priced(monkeypatch):
    out = {"intents": ["reschedule"], "day": "day_of_month", "day_of_month": 25, "slot": "evening", "language": "hinglish"}

    class Http:
        @staticmethod
        def post(url, **kw):
            import httpx
            return httpx.Response(200, request=httpx.Request("POST", url), json={
                "output": [{"type": "message", "content": [{"type": "output_text", "text": json.dumps(out)}]}],
                "usage": {"input_tokens": 1000, "output_tokens": 100}})

    monkeypatch.setenv("XAI_API_KEY", "k")
    m = u.ask_grok("x", "", Http)
    assert (m.day, m.slot, m.lang, m.source) == ("date:25", "evening", "hinglish", "grok")
    assert m.cost_usd == pytest.approx(0.0015)


def test_stop_wins_over_grok_and_off_topic_has_no_day(monkeypatch):
    monkeypatch.setattr(u, "ask_grok", lambda *a: u.Meaning({"abuse"}, source="grok"))
    assert u.understand("mujhe message mat karo")[0].intents == {"opt_out"}
    monkeypatch.setattr(u, "ask_grok", lambda *a: u.Meaning({"off_topic"}, day="today", source="grok"))
    assert u.understand("Aaj match kaun jeeta?")[0].day is None
