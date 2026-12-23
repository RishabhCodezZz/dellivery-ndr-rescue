"""Every sentence the agent can send, written in advance in four languages.

The AI never writes to customers, so it can never promise a refund, a discount or free delivery.
"""
import os
from datetime import date

T = {
    # first messages, one per failure reason
    "hello": {
        "en": "Hello from Dellivery. We could not deliver your {brand} order ({item}).",
        "hinglish": "Namaste, Dellivery se. Aapka {brand} order ({item}) deliver nahi ho paya.",
        "hi": "नमस्ते, डेलिवरी (Dellivery) से। आपका {brand} ऑर्डर ({item}) डिलीवर नहीं हो पाया।",
        "ta": "வணக்கம், Dellivery இலிருந்து. உங்கள் {brand} ஆர்டரை ({item}) டெலிவரி செய்ய முடியவில்லை.",
    },
    "ask_when": {
        "en": "When should we come? Please tell us the day (within 3 days, not Sunday) and the time: morning, afternoon or evening.",
        "hinglish": "Hum kab aayein? Din (3 din ke andar, Sunday nahi) aur samay batayein: subah, dopahar ya shaam.",
        "hi": "हम कब आएँ? कृपया दिन (3 दिन के अंदर, रविवार नहीं) और समय बताएँ: सुबह, दोपहर या शाम।",
        "ta": "நாங்கள் எப்போது வரலாம்? நாள் (3 நாட்களுக்குள், ஞாயிறு தவிர) மற்றும் நேரம் சொல்லுங்கள்: காலை, மதியம் அல்லது மாலை.",
    },
    "ask_address": {
        "en": "The courier could not find your address. Please send the house number and street, a landmark, and the 6-digit pincode.",
        "hinglish": "Courier ko aapka address nahi mila. Ghar ka number aur gali, ek landmark, aur 6 ank ka pincode bhejein.",
        "hi": "कूरियर को आपका पता नहीं मिला। कृपया मकान नंबर और गली, एक लैंडमार्क और 6 अंकों का पिनकोड भेजें।",
        "ta": "கூரியரால் உங்கள் முகவரியைக் கண்டுபிடிக்க முடியவில்லை. வீட்டு எண் மற்றும் தெரு, ஒரு அடையாளம் (landmark), 6 இலக்க பின்கோடு அனுப்புங்கள்.",
    },
    "ask_pay_online": {
        "en": "Cash was not ready at the door. Would you like to pay online instead?",
        "hinglish": "Delivery ke samay cash ready nahi tha. Kya aap online pay karna chahenge?",
        "hi": "डिलीवरी के समय नकद तैयार नहीं था। क्या आप ऑनलाइन भुगतान करना चाहेंगे?",
        "ta": "டெலிவரி நேரத்தில் பணம் தயாராக இல்லை. ஆன்லைனில் பணம் செலுத்த விரும்புகிறீர்களா?",
    },
    "ask_want_it": {
        "en": "Do you still want this order?",
        "hinglish": "Kya aapko yeh order abhi bhi chahiye?",
        "hi": "क्या आपको यह ऑर्डर अभी भी चाहिए?",
        "ta": "இந்த ஆர்டர் உங்களுக்கு இன்னும் வேண்டுமா?",
    },
    # asking for what is missing
    "ask_slot": {
        "en": "What time on {day}: morning, afternoon or evening?",
        "hinglish": "{day} ko kis samay aayein: subah, dopahar ya shaam?",
        "hi": "{day} को किस समय आएँ: सुबह, दोपहर या शाम?",
        "ta": "{day} அன்று எந்த நேரம்: காலை, மதியம் அல்லது மாலை?",
    },
    "ask_line1": {
        "en": "Please send your house or flat number with the street or area name.",
        "hinglish": "Apna ghar ya flat number aur gali/area ka naam bhejein.",
        "hi": "कृपया अपना मकान या फ्लैट नंबर और गली/इलाके का नाम भेजें।",
        "ta": "உங்கள் வீடு அல்லது பிளாட் எண்ணையும் தெரு/பகுதியின் பெயரையும் அனுப்புங்கள்.",
    },
    "no_number": {
        "en": "I could not find a house or flat number in your message. The courier needs it to reach you.",
        "hinglish": "Aapke message mein ghar ya flat number nahi mila. Courier ko pahunchne ke liye woh chahiye.",
        "hi": "आपके मैसेज में मकान या फ्लैट नंबर नहीं मिला। कूरियर को पहुँचने के लिए वह चाहिए।",
        "ta": "உங்கள் செய்தியில் வீடு அல்லது பிளாட் எண் இல்லை. கூரியர் வந்து சேர அது தேவை.",
    },
    "ask_landmark": {
        "en": "Please send a landmark near your home, such as a shop, school or temple.",
        "hinglish": "Ghar ke paas ka ek landmark batayein, jaise dukaan, school ya mandir.",
        "hi": "कृपया घर के पास का एक लैंडमार्क बताएँ, जैसे दुकान, स्कूल या मंदिर।",
        "ta": "உங்கள் வீட்டின் அருகில் உள்ள ஒரு அடையாளத்தைச் சொல்லுங்கள், உதாரணமாக கடை, பள்ளி அல்லது கோவில்.",
    },
    "ask_pincode": {
        "en": "Please send your 6-digit pincode.",
        "hinglish": "Apna 6 ank ka pincode bhejein.",
        "hi": "कृपया अपना 6 अंकों का पिनकोड भेजें।",
        "ta": "உங்கள் 6 இலக்க பின்கோடை அனுப்புங்கள்.",
    },
    "bad_pincode": {
        "en": "The pincode {pincode} does not look right. A pincode has 6 digits. Please send the correct one.",
        "hinglish": "Pincode {pincode} sahi nahi lag raha. Pincode 6 ank ka hota hai. Sahi pincode bhejein.",
        "hi": "पिनकोड {pincode} सही नहीं लग रहा। पिनकोड 6 अंकों का होता है। कृपया सही पिनकोड भेजें।",
        "ta": "பின்கோடு {pincode} சரியாக இல்லை. பின்கோடு 6 இலக்கங்கள் கொண்டது. சரியான பின்கோடை அனுப்புங்கள்.",
    },
    "unserved_pincode": {
        "en": "We do not deliver to pincode {pincode}. Please check it, or send another address where we can deliver.",
        "hinglish": "Pincode {pincode} par hum deliver nahi karte. Ek baar check karein, ya koi doosra address bhejein.",
        "hi": "पिनकोड {pincode} पर हम डिलीवरी नहीं करते। कृपया जाँच लें, या कोई दूसरा पता भेजें।",
        "ta": "பின்கோடு {pincode} பகுதிக்கு நாங்கள் டெலிவரி செய்வதில்லை. சரிபார்க்கவும், அல்லது வேறு முகவரியை அனுப்புங்கள்.",
    },
    # one question that needs one yes
    "item_reattempt": {
        "en": "Delivery on {day}, {slot}.",
        "hinglish": "Delivery: {day}, {slot}.",
        "hi": "डिलीवरी: {day}, {slot}।",
        "ta": "டெலிவரி: {day}, {slot}.",
    },
    "item_address": {
        "en": "New address: {line1}, landmark {landmark}, {city} {pincode}.",
        "hinglish": "Naya address: {line1}, landmark {landmark}, {city} {pincode}.",
        "hi": "नया पता: {line1}, लैंडमार्क {landmark}, {city} {pincode}।",
        "ta": "புதிய முகவரி: {line1}, அடையாளம் {landmark}, {city} {pincode}.",
    },
    "item_payment-mode": {
        "en": "Switch this order from cash to online payment.",
        "hinglish": "Is order ko cash se online payment mein badalna hai.",
        "hi": "इस ऑर्डर को नकद से ऑनलाइन भुगतान में बदलना है।",
        "ta": "இந்த ஆர்டரைப் பணத்திலிருந்து ஆன்லைன் கட்டணமாக மாற்ற வேண்டும்.",
    },
    "item_rto": {
        "en": "We will cancel the delivery and return this parcel to {brand}.",
        "hinglish": "Hum delivery cancel karke parcel {brand} ko wapas bhej denge.",
        "hi": "हम डिलीवरी रद्द करके पार्सल {brand} को वापस भेज देंगे।",
        "ta": "டெலிவரியை ரத்து செய்து பார்சலை {brand} க்கு திருப்பி அனுப்புவோம்.",
    },
    "is_this_right": {
        "en": "Is this correct? (Yes / No)",
        "hinglish": "Kya yeh sahi hai? (Haan / Nahi)",
        "hi": "क्या यह सही है? (हाँ / नहीं)",
        "ta": "இது சரியா? (ஆம் / இல்லை)",
    },
    # said before the question when we had to change what they asked for
    "no_sunday": {
        "en": "We do not deliver on Sundays. The nearest day we can offer is:",
        "hinglish": "Sunday ko delivery nahi hoti. Sabse paas ka din yeh hai:",
        "hi": "रविवार को डिलीवरी नहीं होती। सबसे पास का दिन यह है:",
        "ta": "ஞாயிற்றுக்கிழமை டெலிவரி இல்லை. அருகிலுள்ள நாள் இது:",
    },
    "too_far": {
        "en": "We can only book from today up to 3 days ahead. The closest day we can offer is:",
        "hinglish": "Hum aaj se 3 din aage tak hi book kar sakte hain. Sabse paas ka din yeh hai:",
        "hi": "हम आज से 3 दिन आगे तक ही बुक कर सकते हैं। सबसे पास का दिन यह है:",
        "ta": "இன்றிலிருந்து 3 நாட்கள் வரை மட்டுமே பதிவு செய்ய முடியும். அருகிலுள்ள நாள் இது:",
    },
    "no_exact_hour": {
        "en": "We cannot promise an exact hour, only morning, afternoon or evening.",
        "hinglish": "Hum pakka ghanta nahi de sakte, sirf subah, dopahar ya shaam.",
        "hi": "हम पक्का घंटा नहीं दे सकते, सिर्फ़ सुबह, दोपहर या शाम।",
        "ta": "சரியான மணி நேரத்தை உறுதியளிக்க முடியாது, காலை, மதியம் அல்லது மாலை மட்டுமே.",
    },
    "too_late_today": {
        "en": "That time has already passed today. The next one we can offer is:",
        "hinglish": "Aaj woh samay nikal chuka hai. Agla samay yeh hai:",
        "hi": "आज वह समय निकल चुका है। अगला समय यह है:",
        "ta": "இன்று அந்த நேரம் கடந்துவிட்டது. அடுத்த நேரம் இது:",
    },
    # saved in the TMS
    "done_reattempt": {
        "en": "Done. Your delivery is booked for {day}, {slot}. Thank you!",
        "hinglish": "Ho gaya. Aapki delivery {day}, {slot} ke liye book hai. Dhanyavaad!",
        "hi": "हो गया। आपकी डिलीवरी {day}, {slot} के लिए बुक है। धन्यवाद!",
        "ta": "முடிந்தது. உங்கள் டெலிவரி {day}, {slot} க்கு பதிவு செய்யப்பட்டது. நன்றி!",
    },
    "done_address": {
        "en": "Done. Your address is updated.",
        "hinglish": "Ho gaya. Aapka address update ho gaya hai.",
        "hi": "हो गया। आपका पता अपडेट हो गया है।",
        "ta": "முடிந்தது. உங்கள் முகவரி புதுப்பிக்கப்பட்டது.",
    },
    "done_payment-mode": {
        "en": "Done. Your order is switched to online payment. You will get the payment link from Dellivery.",
        "hinglish": "Ho gaya. Order online payment par badal diya hai. Payment link aapko Dellivery se milega.",
        "hi": "हो गया। ऑर्डर ऑनलाइन भुगतान पर बदल दिया है। भुगतान लिंक आपको Dellivery से मिलेगा।",
        "ta": "முடிந்தது. ஆர்டர் ஆன்லைன் கட்டணத்துக்கு மாற்றப்பட்டது. கட்டண இணைப்பு Dellivery இலிருந்து வரும்.",
    },
    "done_rto": {
        "en": "Done. The delivery is cancelled and the parcel will go back to {brand}. Thank you.",
        "hinglish": "Ho gaya. Delivery cancel ho gayi hai aur parcel {brand} ko wapas jayega. Dhanyavaad.",
        "hi": "हो गया। डिलीवरी रद्द हो गई है और पार्सल {brand} को वापस जाएगा। धन्यवाद।",
        "ta": "முடிந்தது. டெலிவரி ரத்து செய்யப்பட்டது, பார்சல் {brand} க்கு திரும்பச் செல்லும். நன்றி.",
    },
    "done_opt-out": {
        "en": "Understood. We will not message you again.",
        "hinglish": "Theek hai. Ab hum aapko message nahi karenge.",
        "hi": "ठीक है। अब हम आपको मैसेज नहीं करेंगे।",
        "ta": "சரி. இனி உங்களுக்கு செய்தி அனுப்ப மாட்டோம்.",
    },
    "save_delayed": {
        "en": "We have noted this, but our system is slow right now. We will keep trying, and our team will check it.",
        "hinglish": "Humne note kar liya hai, lekin system abhi dheema hai. Hum koshish karte rahenge aur hamari team check karegi.",
        "hi": "हमने नोट कर लिया है, लेकिन सिस्टम अभी धीमा है। हम कोशिश करते रहेंगे और हमारी टीम जाँच करेगी।",
        "ta": "குறித்துக்கொண்டோம், ஆனால் எங்கள் சிஸ்டம் இப்போது மெதுவாக உள்ளது. தொடர்ந்து முயற்சிப்போம், எங்கள் குழு சரிபார்க்கும்.",
    },
    "all_set": {
        "en": "Everything is already saved. Thank you!",
        "hinglish": "Sab kuch pehle se save hai. Dhanyavaad!",
        "hi": "सब कुछ पहले से सेव है। धन्यवाद!",
        "ta": "எல்லாம் ஏற்கனவே சேமிக்கப்பட்டுள்ளது. நன்றி!",
    },
    "booked": {
        "en": "Your delivery is booked for {day}, {slot}. We cannot give an exact hour. To change it, just send a new day or time.",
        "hinglish": "Aapki delivery {day}, {slot} ke liye book hai. Hum pakka ghanta nahi bata sakte. Badalna ho toh naya din ya samay bhejein.",
        "hi": "आपकी डिलीवरी {day}, {slot} के लिए बुक है। हम पक्का घंटा नहीं बता सकते। बदलना हो तो नया दिन या समय भेजें।",
        "ta": "உங்கள் டெலிவரி {day}, {slot} க்கு பதிவாகியுள்ளது. சரியான மணி நேரத்தைச் சொல்ல முடியாது. மாற்ற வேண்டுமென்றால் புதிய நாள் அல்லது நேரத்தை அனுப்புங்கள்.",
    },
    # other directions
    "no_discount": {
        "en": "Sorry, we cannot offer discounts or refunds here.",
        "hinglish": "Maaf kijiye, hum yahan discount ya refund nahi de sakte.",
        "hi": "माफ़ कीजिए, हम यहाँ छूट या रिफंड नहीं दे सकते।",
        "ta": "மன்னிக்கவும், இங்கே தள்ளுபடி அல்லது பணத்தைத் திரும்ப வழங்க முடியாது.",
    },
    "new_day_or_return": {
        "en": "We can deliver it again on a new day, or return it. Which do you prefer?",
        "hinglish": "Hum ise naye din par dobara la sakte hain, ya wapas bhej sakte hain. Aap kya chahenge?",
        "hi": "हम इसे नए दिन पर दोबारा ला सकते हैं, या वापस भेज सकते हैं। आप क्या चाहेंगे?",
        "ta": "வேறு நாளில் மீண்டும் கொண்டு வரலாம், அல்லது திருப்பி அனுப்பலாம். உங்களுக்கு எது வேண்டும்?",
    },
    "off_topic": {
        "en": "Sorry, I can only help with your {brand} delivery.",
        "hinglish": "Maaf kijiye, main sirf aapki {brand} delivery mein madad kar sakta hoon.",
        "hi": "माफ़ कीजिए, मैं सिर्फ़ आपकी {brand} डिलीवरी में मदद कर सकता हूँ।",
        "ta": "மன்னிக்கவும், உங்கள் {brand} டெலிவரி பற்றி மட்டுமே உதவ முடியும்.",
    },
    "order_info": {
        "en": "This is Dellivery, about your {brand} order: {item}, amount ₹{amount}.",
        "hinglish": "Yeh Dellivery hai, aapke {brand} order ke baare mein: {item}, amount ₹{amount}.",
        "hi": "यह Dellivery है, आपके {brand} ऑर्डर के बारे में: {item}, राशि ₹{amount}।",
        "ta": "இது Dellivery, உங்கள் {brand} ஆர்டர் பற்றி: {item}, தொகை ₹{amount}.",
    },
    "goodbye": {
        "en": "We are sorry for the trouble. If you need help later, please contact our team: {contact}. Goodbye.",
        "hinglish": "Pareshani ke liye maaf kijiye. Baad mein madad chahiye ho toh hamari team se sampark karein: {contact}. Namaste.",
        "hi": "परेशानी के लिए माफ़ कीजिए। बाद में मदद चाहिए हो तो हमारी टीम से संपर्क करें: {contact}। नमस्ते।",
        "ta": "சிரமத்திற்கு மன்னிக்கவும். பின்னர் உதவி தேவைப்பட்டால் எங்கள் குழுவைத் தொடர்பு கொள்ளுங்கள்: {contact}. நன்றி.",
    },
    "handover": {
        "en": "A person from our team will look at this. You can also contact them: {contact}.",
        "hinglish": "Hamari team ka ek vyakti ise dekhega. Aap unse yahan bhi sampark kar sakte hain: {contact}.",
        "hi": "हमारी टीम का एक व्यक्ति इसे देखेगा। आप उनसे यहाँ भी संपर्क कर सकते हैं: {contact}।",
        "ta": "எங்கள் குழுவில் ஒருவர் இதைப் பார்ப்பார். அவர்களைத் தொடர்பு கொள்ள: {contact}.",
    },
    "what_to_change": {
        "en": "Okay. What should we change?",
        "hinglish": "Theek hai. Kya badalna hai?",
        "hi": "ठीक है। क्या बदलना है?",
        "ta": "சரி. எதை மாற்ற வேண்டும்?",
    },
    "not_clear": {
        "en": "Sorry, I did not understand.",
        "hinglish": "Maaf kijiye, main samajh nahi paya.",
        "hi": "माफ़ कीजिए, मैं समझ नहीं पाया।",
        "ta": "மன்னிக்கவும், எனக்குப் புரியவில்லை.",
    },
    "reminder": {
        "en": "A reminder about your {brand} delivery.",
        "hinglish": "Aapki {brand} delivery ke baare mein ek reminder.",
        "hi": "आपकी {brand} डिलीवरी के बारे में एक रिमाइंडर।",
        "ta": "உங்கள் {brand} டெலிவரி பற்றிய நினைவூட்டல்.",
    },
}

SLOT = {
    "morning": {"en": "morning", "hinglish": "subah", "hi": "सुबह", "ta": "காலை"},
    "afternoon": {"en": "afternoon", "hinglish": "dopahar", "hi": "दोपहर", "ta": "மதியம்"},
    "evening": {"en": "evening", "hinglish": "shaam", "hi": "शाम", "ta": "மாலை"},
}
_DAY = {
    "en": ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"],
    "hi": ["सोमवार", "मंगलवार", "बुधवार", "गुरुवार", "शुक्रवार", "शनिवार", "रविवार"],
    "ta": ["திங்கள்", "செவ்வாய்", "புதன்", "வியாழன்", "வெள்ளி", "சனி", "ஞாயிறு"],
}
_MONTH = {
    "en": "January February March April May June July August September October November December".split(),
    "hi": "जनवरी फ़रवरी मार्च अप्रैल मई जून जुलाई अगस्त सितंबर अक्टूबर नवंबर दिसंबर".split(),
    "ta": "ஜனவரி பிப்ரவரி மார்ச் ஏப்ரல் மே ஜூன் ஜூலை ஆகஸ்ட் செப்டம்பர் அக்டோபர் நவம்பர் டிசம்பர்".split(),
}


def day_name(iso: str, lang: str) -> str:
    d, k = date.fromisoformat(iso), lang if lang in _DAY else "en"
    return f"{_DAY[k][d.weekday()]}, {d.day} {_MONTH[k][d.month - 1]}"


def say(key: str, lang: str, **values) -> str:
    if "date" in values:
        values["day"] = day_name(values["date"], lang)
    if values.get("slot"):
        values["slot"] = SLOT[values["slot"]][lang]
    values.setdefault("contact", os.getenv("OPS_CONTACT") or "ndr-desk@dellivery.example")
    return T[key][lang].format(**values)
