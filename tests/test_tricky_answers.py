"""Answers we used to get wrong: "I never refused", landmarks, and stops in people's own words."""
import pytest

from app.replies import T
from app.understand import Meaning, understand
from tests.test_agent import Chat, no_ai  # noqa: F401


def read_by_ai(monkeypatch, *intents):
    monkeypatch.setattr("app.understand.ask_ai", lambda *a, **k: Meaning(set(intents), source="ai"))


# ---------- "I never refused", "nobody came" ----------

NOT_REFUSED = ["I never refused it, the guard sent your man away", "I did not refuse anything!", "who refused? I was at home all day", "maine mana nahi kiya tha", "maine kab mana kiya, main ghar pe tha",
               "मैंने मना नहीं किया", "मैंने कब मना किया", "நான் மறுக்கவில்லை", "naan vendam nu sollala",
               "nobody came to my house", "your courier never came", "the delivery boy didn't even come", "koi aaya hi nahi", "courier wala nahi aaya", "कोई नहीं आया", "डिलीवरी वाला नहीं आया", "யாரும் வரவில்லை", "yaarum varala"]


@pytest.mark.parametrize("label", ["no", "abuse", "unclear"])
@pytest.mark.parametrize("text", NOT_REFUSED)
def test_a_wrong_refusal_is_never_a_return_or_a_goodbye(monkeypatch, text, label):
    read_by_ai(monkeypatch, label)
    c = Chat("CUSTOMER_REFUSED")
    out = c.say(text)
    assert any(T["mix_up"][lang] in out and T["ask_when"][lang] in out for lang in T["mix_up"]), out
    c.say("ok")
    assert not c.tms.writes and c.status == "open"


@pytest.mark.parametrize("text", [
    "rubbish! I was home all day today", "liars, we were waiting the whole day for this", "your man wrote refused but nobody rang the bell", "the rider never knocked", "joke of a company, he just marked it as refused and ran", "your rider wrote that I refused, total lie", "cheats, he put me down as refused", "we were sitting inside, shame on you", "jhooth, main ghar pe hi tha", "main pura din intezaar kar rahi thi", "ghanti bhi nahi bajayi usne",
    "झूठ है, मैं घर पर ही थी", "मैं पूरा दिन इंतज़ार कर रहा था", "poi, naan veetla dhan irundhen", "yaarum bell adikkala", "பொய், நான் வீட்ல தான் இருந்தேன்", "யாரும் பெல் அடிக்கல"])
@pytest.mark.parametrize("label", ["abuse", "unclear"])
def test_i_was_at_home_gets_no_goodbye(monkeypatch, text, label):
    read_by_ai(monkeypatch, label)
    c = Chat("CUSTOMER_REFUSED")
    out = c.say(text)
    assert any(T["mix_up"][lang] in out and T["ask_when"][lang] in out for lang in T["mix_up"]), out
    assert c.status == "open"


@pytest.mark.parametrize("text", ["I was not at home", "main ghar pe nahi tha", "मैं घर पर नहीं था", "naan veetla illa", "I will be home tomorrow", "I was home but I had no cash, can I pay online", "I said I refused it", "I wrote refused on the box", "you people are useless"])
def test_not_being_at_home_is_no_wrong_refusal(text):
    assert not understand(text)[0].denies


def test_a_wrong_refusal_with_a_day_goes_straight_to_the_day():
    c = Chat("CUSTOMER_REFUSED")
    assert "Thursday, 24 December, morning" in c.say("I never refused! Come tomorrow morning")
    c.say("yes")
    assert c.booked == [("24", "morning")]


def test_not_refused_but_a_return_in_the_same_breath_is_asked():
    c = Chat("CUSTOMER_REFUSED")
    assert c.say("I never refused, the guard told him to take it back") == T["new_day_or_return"]["en"]
    c.say("ok")
    assert not c.tms.writes


@pytest.mark.parametrize("text", ["nobody came, so cancel it", "koi nahi aaya, ab mujhe nahi chahiye", "I don't want it"])
def test_a_clear_return_stays_a_return(text):
    c = Chat("CUSTOMER_REFUSED")
    c.say(text)
    c.say("yes")
    assert [w[0] for w in c.tms.writes] == ["rto"]


def test_never_refused_after_a_return_does_not_promise_a_delivery():
    c = Chat("CUSTOMER_REFUSED")
    c.say("return it", "yes")
    assert T["mix_up"]["en"] not in c.say("I never refused it")


def test_the_day_nobody_came_is_not_the_day_to_come():
    c = Chat()
    assert "When should we come?" in c.say("nobody came today")
    assert "Friday, 25 December, evening" in c.say("nobody came today, come on friday evening")


def test_nobody_came_keeps_the_open_question():
    c = Chat("ADDRESS_ISSUE")
    assert c.say("nobody came").endswith(T["ask_address"]["en"])
    assert T["mix_up"]["en"] in c.say("come tomorrow evening", "nobody came yesterday") and "Is this correct?" in c.say("nobody came yesterday")


def test_nobody_came_and_a_wish_for_a_person(monkeypatch):
    read_by_ai(monkeypatch, "human")
    c = Chat("CUSTOMER_REFUSED")
    c.say("nobody came, let me talk to your manager")
    assert c.status == "staff"


@pytest.mark.parametrize("text", ["the otp never came", "payment link nahi aaya", "wo link aaya hi nahi", "koi message nahi aaya", "कोई मैसेज नहीं आया", "no", "I refused it", "maine mana kiya tha"])
def test_other_things_that_did_not_come_are_no_wrong_refusal(text):
    assert not understand(text)[0].denies


# ---------- landmarks ----------

@pytest.mark.parametrize("text, landmark", [
    ("Flat 8, Lake Road, behind the old cinema, 400021", "behind the old cinema"), ("Flat 8, Lake Road, opposite City Mall, 400021", "opposite City Mall"), ("Flat 8, Lake Road, opp. City Mall, 400021", "opp. City Mall"),
    ("Flat 8, Lake Road, near City Mall, 400021", "City Mall"), ("Flat 8, Lake Road, next to City Mall, 400021", "City Mall"),
    ("Flat 8, Lake Road, landmark behind City Mall, 400021", "behind City Mall"),
    ("Flat 8, Lake Road, City Mall ke piche, 400021", "City Mall ke piche"), ("Flat 8, Lake Road, City Mall ke saamne, 400021", "City Mall ke saamne"), ("Flat 8, Lake Road, City Mall ke paas, 400021", "City Mall"),
    ("Flat 8, Lake Road, City Mall ke upar, 400021", "City Mall ke upar"),
    ("मकान 8, गांधी नगर, डाकघर के ठीक सामने, 400021", "डाकघर के ठीक सामने"), ("मकान 8, गांधी नगर, डाकघर के पास, 400021", "डाकघर"),
    ("வீடு 8, காந்தி நகர், பள்ளி எதிரில், 600020", "பள்ளி எதிரில்"), ("வீடு 8, காந்தி நகர், பள்ளி பின்னாடி, 600020", "பள்ளி பின்னாடி"), ("வீடு 8, காந்தி நகர், பள்ளி பக்கத்துல, 600020", "பள்ளி"),
    ("8, Gandhi Nagar, school pakkathula, 600020", "school"), ("8, Gandhi Nagar, school pinnadi, 600020", "school pinnadi"), ("8, Gandhi Nagar, school ku pinnadi dhan, 600020", "school ku pinnadi"), ("வீடு 8, காந்தி நகர், பள்ளி எதிரில் தான், 600020", "பள்ளி எதிரில்"),
    ("Flat 8, Lake Road. City Mall ke peeche, 400021", "City Mall ke peeche"), ("Flat 8, Lake Road, St. Mary School ke paas, 400021", "St. Mary School"),
])
def test_the_landmark_keeps_the_side_it_is_on(text, landmark):
    found = understand(text)[0].address
    assert found["landmark"] == landmark and landmark.split()[-1] not in found["line1"]


@pytest.mark.parametrize("text", ["come next week", "next friday please", "close the order", "it is nearby", "nearby", "nearest shop has it"])
def test_words_that_only_start_like_near_are_no_landmark(text):
    assert not understand(text)[0].address
    assert not understand("Flat 8, Lake Road, 400021. " + text)[0].address.get("landmark")


@pytest.mark.parametrize("text", ["Flat 8, Lake Road, 400021, no landmark", "Flat 8, Lake Road, 400021. There is no landmark.", "Flat 8, Lake Road, 400021, koi landmark nahi hai",
                                  "फ्लैट 8, गांधी नगर, 400021, कोई लैंडमार्क नहीं है", "பிளாட் 8, காந்தி நகர், 400021, அடையாளம் எதுவும் இல்லை"])
def test_no_landmark_said_with_the_address(text):
    c = Chat("ADDRESS_ISSUE")
    c.say(text)
    c.say("yes")
    (action, body), = c.tms.writes
    assert (action, body["landmark"], body["pincode"]) == ("address", "-", "400021") and "8" in body["line1"] and "landmark" not in body["line1"].lower()


@pytest.mark.parametrize("text", ["nothing famous around here, just houses", "nothing special nearby", "kuch khaas nahi hai yahan", "कुछ खास नहीं है यहाँ", "inga onnum illa", "இங்க எதுவும் இல்ல", "no landmark", "there is no landmark here", "koi landmark nahi", "कोई लैंडमार्क नहीं है"])
def test_no_landmark_as_the_answer(text):
    c = Chat("ADDRESS_ISSUE")
    c.say("Flat 8, Lake Road, 400021", text, "yes")
    assert c.tms.writes[0][1]["landmark"] == "-"


@pytest.mark.parametrize("text", ["yes that is correct, save it", "ji ab theek hai, save kar do", "bilkul sahi address hai", "जी बिल्कुल सही है, सेव कर दो", "हाँ यही पता है", "சரியா இருக்கு, சேவ் பண்ணுங்க", "aama correct dhan, save pannunga"])
def test_a_yes_is_not_a_landmark(text):
    c = Chat("ADDRESS_ISSUE")
    c.say("Flat 8, Lake Road, 400021")
    out = c.say(text)
    assert any(out == T["ask_landmark"][lang] for lang in T["ask_landmark"]), out


@pytest.mark.parametrize("text", ["yes that is correct, save it", "ji ab theek hai, save kar do", "bilkul sahi address hai", "जी बिल्कुल सही है, सेव कर दो", "हाँ यही पता है", "சரியா இருக்கு, சேவ் பண்ணுங்க", "aama correct dhan, save pannunga"])
def test_the_same_yes_saves_the_address_we_read_out(text):
    c = Chat("ADDRESS_ISSUE")
    c.say("Flat 8, Lake Road, near City Mall, 400021", text)
    assert [w[0] for w in c.tms.writes] == ["address"]


@pytest.mark.parametrize("text", ["ab address sahi karo", "address theek kar do", "correct this address", "is this address correct", "sahi nahi hai", "पता सही कर दो", "अब पता ठीक कर दीजिए", "address correct pannunga", "அட்ரஸ் சரி பண்ணுங்க", "அட்ரஸ் கரெக்ட் பண்ணுங்க"])
def test_a_wish_to_correct_the_address_saves_nothing(text):
    c = Chat("ADDRESS_ISSUE")
    c.say("Flat 8, Lake Road, near City Mall, 400021", text)
    assert not c.tms.writes


@pytest.mark.parametrize("text", ["Sahi Bazaar", "Perfect Bakery", "Correct Tailors", "SBI ATM", "Nothing Phone Store", "Save Life Hospital"])
def test_a_name_with_a_yes_word_is_a_landmark(text):
    c = Chat("ADDRESS_ISSUE")
    c.say("Flat 8, Lake Road, 400021", text, "yes")
    assert c.tms.writes[0][1]["landmark"] == text


def test_we_do_not_ask_for_a_landmark_for_ever():
    c = Chat("ADDRESS_ISSUE")
    c.say("Flat 8, Lake Road, 400021", "yes")
    assert "Is this correct?" in c.say("yes")
    assert not c.tms.writes
    c.say("yes")
    assert c.tms.writes[0][1]["landmark"] == "-"


def test_only_yes_after_a_skipped_landmark_still_reaches_a_person():
    c = Chat("ADDRESS_ISSUE")
    c.say("Flat 8, Lake Road", "yes", "yes")
    assert c.status == "open" and c.say("yes") == T["ask_pincode"]["en"]
    c.say("yes")
    assert c.status == "staff" and not c.tms.writes


def test_only_yes_to_the_question_for_an_address_goes_to_a_person():
    c = Chat("ADDRESS_ISSUE")
    c.say("yes")
    assert c.status == "open"
    c.say("yes")
    assert c.status == "staff"


def test_a_yes_before_each_part_of_the_address_is_no_reason_for_a_person():
    c = Chat("ADDRESS_ISSUE")
    c.say("ok", "Flat 8, Lake Road, near City Mall", "ok")
    assert c.status == "open"
    c.say("400021", "yes")
    assert c.tms.writes[0][1]["pincode"] == "400021"


# ---------- STOP ----------

@pytest.mark.parametrize("text", [
    "please take my number off your list", "never write to me again", "please don't write to me", "don't write to us anymore, thanks", "don't ever write to me again", "mera number apni list se nikal do", "is number pe koi message nahi aana chahiye", "band karo ye message bhejna",
    "मेरा नंबर अपनी लिस्ट से हटा दो", "हमारा नंबर हटा दीजिए", "आगे से कोई मेसेज नहीं आना चाहिए", "enakku message ethuvum anuppa vendam", "ini message anupadheenga", "inime endha thagavalum enakku vara koodadhu", "இனிமே எந்த தகவலும் எனக்கு வரக்கூடாது", "en number unga list la irundhu eduthudunga",
    "இனி எந்த மெசேஜும் அனுப்ப கூடாது", "ஒரு மெசேஜ் கூட வரக்கூடாது", "என் நம்பரை உங்க லிஸ்ட்ல இருந்து எடுத்துடுங்க"])
def test_a_stop_in_own_words_does_not_need_the_ai(text):
    c = Chat()
    c.say(text)
    assert [w[0] for w in c.tms.writes] == ["opt-out"] and c.status == "opted_out"


@pytest.mark.parametrize("text", [
    "stop sending parcels to my previous flat", "don't write to me, call me instead", "never write to me in Hindi, use English", "don't write to me at night", "stop sending the parcel to the wrong flat", "stop sending your delivery boy at noon", "stop sending him at night, come in the morning", "courier ka message nahi aana ajeeb hai", "कूरियर का मैसेज नहीं आना अजीब है", "I take my number off the door when I travel", "mera purana number hata do, naya number likho",
    "मेरा पुराना नंबर हटा दो, नया नंबर लिखो", "koi message nahi aaya", "कोई मेसेज नहीं आया", "எந்த மெசேஜும் வரல", "I will write to you again", "price list se hata diya kya", "message aana chahiye tha", "parcel anuppadheenga", "thagaval varala", "parcel late ah vara koodadhu"])
def test_these_are_no_stop(text):
    assert "opt_out" not in understand(text)[0].intents


@pytest.mark.parametrize("text", ["stop sending me these messages about my order", "stop sending", "stop sending me things", "stop sending texts to my address"])
def test_these_still_are_a_stop(text):
    assert understand(text)[0].intents == {"opt_out"}


# ---------- the first message ----------

@pytest.mark.parametrize("lang", T["hello"])
def test_the_first_message_tells_how_to_stop(lang):
    first, = Chat("ADDRESS_ISSUE", lang=lang).first
    assert "STOP" in first and first.endswith(T["stop_hint"][lang])
