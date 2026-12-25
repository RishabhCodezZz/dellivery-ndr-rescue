"""The Listen button: what Murf is told, what it is never told, and what happens when it fails."""
import httpx
import pytest

from app import main, voice
from app.replies import T, say
from tests.test_web import NDR, staff, web  # noqa: F401

HOME = {"line1": "Flat 302, Shanti Apartments. Wing B", "landmark": "near SBI, 2nd gate", "city": "Mumbai", "pincode": "400013"}


@pytest.fixture
def murf(monkeypatch):
    """A pretend Murf that remembers what it was asked. Set .answer to change what it does."""
    class Murf:
        asked, answer = [], staticmethod(lambda: httpx.Response(200, content=b"mp3", request=httpx.Request("POST", voice.URL)))

    def post(url, headers, json, timeout):
        murf.asked.append(json)
        return murf.answer()
    murf = Murf()
    murf.asked = []
    monkeypatch.setenv("MURF_API_KEY", "murf-secret")
    monkeypatch.setattr(voice.httpx, "post", post)
    return murf


def chat(web, *texts):  # noqa: F811
    cid = main.agent.start({**NDR, "awb": "V1", "ndr_id": "V1"})[0]["id"]
    for text in texts:
        assert web.post(f"/api/chat/{cid}", json={"text": text}).status_code == 200
    return f"/api/chat/{cid}"


def test_a_message_is_read_aloud(web, murf):  # noqa: F811
    url = chat(web)
    r = web.get(f"{url}/voice/0")
    assert (r.status_code, r.content, r.headers["content-type"]) == (200, b"mp3", "audio/mpeg")
    page = web.get(url)
    assert page.json()["voice"] is True and "murf-secret" not in page.text
    assert murf.asked[0]["text"] == page.json()["messages"][0]["text"] and murf.asked[0]["model"] == "falcon-2.1"


@pytest.mark.parametrize("lang", T["hello"])
def test_the_address_is_never_sent(lang):
    text = f"{say('item_address', lang, **HOME)} {say('item_reattempt', lang, date='2026-12-28', slot='morning')} {say('is_this_right', lang)}"
    out = voice.speakable(text)
    assert not any(part in out for part in ("302", "Shanti", "Wing", "SBI", "gate", "Mumbai", "400013")), out
    assert out.startswith(T["spoken_address"][lang]) and say("is_this_right", lang) in out and "28" in out


def test_an_address_given_in_the_chat_is_never_sent(web, murf):  # noqa: F811
    url = chat(web, "my address is wrong", "Flat 302, Shanti Apartments, landmark City Mall, 400013", "no", "Flat 9, Rose Villa, landmark SBI Bank, 400021")
    said = web.get(url).json()["messages"]
    assert sum("Shanti" in m["text"] or "Rose" in m["text"] for m in said if m["sender"] == "agent") >= 2  # the old one is still on screen
    for n, m in enumerate(said):
        assert web.get(f"{url}/voice/{n}").status_code == (200 if m["sender"] == "agent" else 404)
    told = str(murf.asked)
    assert not any(part in told for part in ("Shanti", "Rose", "City Mall", "SBI", "4000"))


@pytest.mark.parametrize("phone", ["9167021521", "91670 21521", "+91 9167021521", "09167021521", "916-702-1521"])
def test_a_phone_number_typed_as_a_pincode_is_never_sent(web, murf, phone):  # noqa: F811
    url = chat(web, "my address is wrong", "Flat 302, Shanti Apartments, landmark City Mall", phone, f"pincode {phone}", f"pin code is {phone}")
    for n, m in enumerate(web.get(url).json()["messages"]):
        if m["sender"] == "agent":
            assert web.get(f"{url}/voice/{n}").status_code == 200
    told = "".join(c for asked in murf.asked for c in asked["text"] if c.isdigit())
    assert "9167" not in told and "21521" not in told, [a["text"] for a in murf.asked]


def test_every_reply_with_a_blank_for_an_address_is_known():
    """If a new sentence ever repeats an address, voice.py must learn to hide it."""
    assert [key for key, words in T.items() if any(blank in words["en"] for blank in ("{line1}", "{landmark}", "{city}"))] == ["item_address"]


def test_a_lone_pincode_is_read_digit_by_digit():
    assert "4 0 0 0 1 3" in voice.speakable(say("bad_pincode", "en", pincode="400013"))


@pytest.mark.parametrize("lang, locale", [("en", "en-IN"), ("hinglish", "hi-LATN"), ("hi", "hi-IN"), ("ta", "ta-IN")])
def test_an_old_message_is_read_in_its_own_language(murf, lang, locale):
    voice.speech(say("ask_when", lang), "en" if lang != "en" else "ta")
    assert murf.asked[0]["locale"] == locale


def test_only_our_automatic_messages_can_be_heard(web, staff, murf):  # noqa: F811
    url = chat(web, "tomorrow evening")
    ops = url.replace("/api/chat/", "/api/ops/conversations/")
    staff.post(ops, json={"action": "takeover"})
    staff.post(ops, json={"action": "message", "text": "Hello, this is Fatima"})
    for n, m in enumerate(web.get(url).json()["messages"]):
        assert web.get(f"{url}/voice/{n}").status_code == (200 if m["sender"] == "agent" else 404)
    for n in ("-1", "99"):
        assert web.get(f"{url}/voice/{n}").status_code == 404
    assert web.get("/api/chat/nope/voice/0").status_code == 404


def test_without_a_key_there_is_no_voice(web):  # noqa: F811
    url = chat(web)
    assert web.get(url).json()["voice"] is False and web.get(f"{url}/voice/0").status_code == 404


def test_a_broken_murf_does_not_break_the_chat(web, murf):  # noqa: F811
    url = chat(web)

    def slow():
        raise httpx.ReadTimeout("slow")
    for answer in (slow, *(lambda code=code: httpx.Response(code, request=httpx.Request("POST", voice.URL)) for code in (402, 403, 429, 500))):
        murf.answer = answer
        assert web.get(f"{url}/voice/0").status_code == 503
    assert web.post(url, json={"text": "tomorrow evening"}).status_code == 200


def test_listening_is_limited(web, murf):  # noqa: F811
    url = chat(web)
    assert [web.get(f"{url}/voice/0").status_code for _ in range(31)] == [200] * 30 + [429]
    assert len(murf.asked) == 30


def test_one_chat_cannot_use_up_the_day_for_everyone(web, murf, monkeypatch):  # noqa: F811
    url, other = chat(web), main.agent.start({**NDR, "awb": "V2", "ndr_id": "V2"})[0]["id"]
    real = main.agent.store.take_turn
    monkeypatch.setattr(main.agent.store, "take_turn", lambda name, *a: 0 if name == "voice" else real(name, *a))  # as if spread over the day
    assert [web.get(f"{url}/voice/0").status_code for _ in range(41)] == [200] * 40 + [429]
    assert web.get(f"/api/chat/{other}/voice/0").status_code == 200
