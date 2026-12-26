"""Every sentence the agent can send, written in advance in four languages.

The AI never writes to customers, so it can never promise a refund, a discount or free delivery.
"""
import os
from datetime import date, timedelta

T = {
    # the first message is hello + why it failed (why_...) + one of these questions + stop_hint
    "hello": {
        "en": "Hi, Dellivery here. Your {brand} order ({item}) is still with us.",
        "hinglish": "Namaste, Dellivery se. Aapka {brand} order ({item}) abhi hamare paas hai.",
        "hi": "नमस्ते, Dellivery से। आपका {brand} ऑर्डर ({item}) अभी हमारे पास है।",
        "ta": "வணக்கம், Dellivery இலிருந்து பேசுகிறோம். உங்கள் {brand} ஆர்டர் ({item}) இன்னும் எங்களிடம் உள்ளது.",
    },
    "stop_hint": {
        "en": "(Send STOP and we won't message again.)",
        "hinglish": "(STOP bhejein toh hum dobara message nahi karenge.)",
        "hi": "(STOP भेजें तो हम दोबारा मैसेज नहीं करेंगे।)",
        "ta": "(STOP என்று அனுப்பினால் மீண்டும் செய்தி அனுப்ப மாட்டோம்.)",
    },
    "mix_up": {  # after "I never refused it" or "nobody came"
        "en": "Sorry for the mix-up. We would like to bring it to you.",
        "hinglish": "Is gadbad ke liye maaf kijiye. Hum parcel aap tak pahunchana chahte hain.",
        "hi": "इस गड़बड़ के लिए माफ़ कीजिए। हम पार्सल आप तक पहुँचाना चाहते हैं।",
        "ta": "இந்தக் குழப்பத்திற்கு மன்னிக்கவும். பார்சலை உங்களிடம் கொண்டு வர விரும்புகிறோம்.",
    },
    "ask_when": {
        "en": "When should we come? Any of the next 3 days is fine except Sunday, in the morning, afternoon or evening.",
        "hinglish": "Hum kab aayein? Agle 3 din mein Sunday chhodkar koi bhi din chalega: subah, dopahar ya shaam.",
        "hi": "हम कब आएँ? अगले 3 दिनों में रविवार छोड़कर कोई भी दिन चलेगा: सुबह, दोपहर या शाम।",
        "ta": "நாங்கள் எப்போது வரலாம்? அடுத்த 3 நாட்களில் ஞாயிறு தவிர எந்த நாளும் வரலாம்: காலை, மதியம் அல்லது மாலை.",
    },
    "ask_address": {
        "en": "What's your house number and street, a landmark nearby, and the 6-digit pincode?",
        "hinglish": "Sahi address bhej dein: ghar ka number aur gali, paas ka ek landmark, aur 6 ank ka pincode.",
        "hi": "कृपया सही पता भेज दें: मकान नंबर और गली, पास का एक लैंडमार्क, और 6 अंकों का पिनकोड।",
        "ta": "சரியான முகவரியை அனுப்புங்கள்: வீட்டு எண் மற்றும் தெரு, அருகில் உள்ள ஒரு அடையாளம் (landmark), 6 இலக்க பின்கோடு.",
    },
    "ask_pay_online": {
        "en": "Would you like to pay online instead? If yes, we'll send you a payment link.",
        "hinglish": "Kya aap online pay karna chahenge? Haan kahenge toh hum payment link bhej denge.",
        "hi": "क्या आप ऑनलाइन भुगतान करना चाहेंगे? हाँ कहेंगे तो हम भुगतान लिंक भेज देंगे।",
        "ta": "ஆன்லைனில் பணம் செலுத்த விரும்புகிறீர்களா? ஆம் என்றால் கட்டண இணைப்பை அனுப்புவோம்.",
    },
    "ask_want_it": {
        "en": "Do you still want this order? If not, we can send it back.",
        "hinglish": "Kya aapko yeh order abhi bhi chahiye? Nahi chahiye toh hum ise wapas bhej denge.",
        "hi": "क्या आपको यह ऑर्डर अभी भी चाहिए? नहीं चाहिए तो हम इसे वापस भेज देंगे।",
        "ta": "இந்த ஆர்டர் உங்களுக்கு இன்னும் வேண்டுமா? வேண்டாம் என்றால் திருப்பி அனுப்பிவிடுவோம்.",
    },
    # asking for what is missing
    "ask_slot": {
        "en": "What time suits you on {day}: morning, afternoon or evening?",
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
    "ask_street": {
        "en": "And what is the street or area name?",
        "hinglish": "Aur gali ya area ka naam kya hai?",
        "hi": "और गली या इलाके का नाम क्या है?",
        "ta": "தெரு அல்லது பகுதியின் பெயர் என்ன?",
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
    "spoken_address": {  # read aloud instead of the sentence above, so the address stays with us
        "en": "New address: the one shown on your screen.",
        "hinglish": "Naya address: jo aapki screen par dikh raha hai.",
        "hi": "नया पता: जो आपकी स्क्रीन पर दिख रहा है।",
        "ta": "புதிய முகவரி: உங்கள் திரையில் காட்டப்பட்டுள்ளது.",
    },
    "same_street": {
        "en": "same house and street as on your order",
        "hinglish": "ghar aur gali wahi jo order mein hai",
        "hi": "मकान और गली वही जो ऑर्डर में है",
        "ta": "வீடும் தெருவும் உங்கள் ஆர்டரில் உள்ளதே",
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
        "en": "Done. Your delivery is booked for {day}, {slot}. Thank you.",
        "hinglish": "Ho gaya. Aapki delivery {day}, {slot} ke liye book hai. Dhanyavaad.",
        "hi": "हो गया। आपकी डिलीवरी {day}, {slot} के लिए बुक है। धन्यवाद।",
        "ta": "முடிந்தது. உங்கள் டெலிவரி {day}, {slot} க்கு பதிவு செய்யப்பட்டது. நன்றி.",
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
        "en": "We've noted this, but our system is slow right now. We'll keep trying, and our team will check it too.",
        "hinglish": "Humne note kar liya hai, lekin system abhi dheema hai. Hum koshish karte rahenge aur hamari team check karegi.",
        "hi": "हमने नोट कर लिया है, लेकिन सिस्टम अभी धीमा है। हम कोशिश करते रहेंगे और हमारी टीम जाँच करेगी।",
        "ta": "குறித்துக்கொண்டோம், ஆனால் எங்கள் சிஸ்டம் இப்போது மெதுவாக உள்ளது. தொடர்ந்து முயற்சிப்போம், எங்கள் குழு சரிபார்க்கும்.",
    },
    "newer_chat": {
        "en": "There is a newer chat about this parcel. Please open the link in our newest message.",
        "hinglish": "Is parcel ke baare mein ek nayi chat hai. Kripya hamare sabse naye message ka link kholein.",
        "hi": "इस पार्सल के बारे में एक नई चैट है। कृपया हमारे सबसे नए संदेश का लिंक खोलें।",
        "ta": "இந்த பார்சல் பற்றி புதிய உரையாடல் உள்ளது. எங்கள் புதிய செய்தியில் உள்ள இணைப்பைத் திறக்கவும்.",
    },
    "still_saving": {
        "en": "Your last request is still being saved. We will message you here when it is done, and then you can change it.",
        "hinglish": "Aapki pichhli request abhi save ho rahi hai. Ho jaane par hum yahin message karenge, phir aap use badal sakte hain.",
        "hi": "आपका पिछला अनुरोध अभी सेव हो रहा है। हो जाने पर हम यहीं संदेश भेजेंगे, फिर आप उसे बदल सकते हैं।",
        "ta": "உங்கள் முந்தைய கோரிக்கை இன்னும் சேமிக்கப்படுகிறது. முடிந்ததும் இங்கே செய்தி அனுப்புவோம், பிறகு நீங்கள் மாற்றலாம்.",
    },
    "all_set": {
        "en": "Everything is saved, so there's nothing more to do. Thank you.",
        "hinglish": "Sab kuch save ho gaya hai, ab aapko kuch nahi karna hai. Dhanyavaad.",
        "hi": "सब कुछ सेव हो गया है, अब आपको कुछ नहीं करना है। धन्यवाद।",
        "ta": "எல்லாம் சேமிக்கப்பட்டுவிட்டது, நீங்கள் வேறு எதுவும் செய்ய வேண்டியதில்லை. நன்றி.",
    },
    "booked": {
        "en": "Your delivery is booked for {day}, {slot}. We can't give an exact hour. If you need to change it, just send a new day or time here.",
        "hinglish": "Aapki delivery {day}, {slot} ke liye book hai. Hum pakka ghanta nahi bata sakte. Badalna ho toh naya din ya samay bhejein.",
        "hi": "आपकी डिलीवरी {day}, {slot} के लिए बुक है। हम पक्का घंटा नहीं बता सकते। बदलना हो तो नया दिन या समय भेजें।",
        "ta": "உங்கள் டெலிவரி {day}, {slot} க்கு பதிவாகியுள்ளது. சரியான மணி நேரத்தைச் சொல்ல முடியாது. மாற்ற வேண்டுமென்றால் புதிய நாள் அல்லது நேரத்தை அனுப்புங்கள்.",
    },
    # answers to questions
    "not_booked": {
        "en": "No new delivery is booked yet.",
        "hinglish": "Abhi koi nayi delivery book nahi hai.",
        "hi": "अभी कोई नई डिलीवरी बुक नहीं है।",
        "ta": "புதிய டெலிவரி இன்னும் பதிவாகவில்லை.",
    },
    "pay_cash": {
        "en": "Our record says this order is cash on delivery and not paid yet. Please keep ₹{amount} ready.",
        "hinglish": "Hamare record mein yeh order cash on delivery hai, abhi paid nahi hai. ₹{amount} taiyaar rakhein.",
        "hi": "हमारे रिकॉर्ड में यह ऑर्डर कैश ऑन डिलीवरी है, अभी भुगतान नहीं हुआ है। कृपया ₹{amount} तैयार रखें।",
        "ta": "எங்கள் பதிவில் இது கேஷ் ஆன் டெலிவரி, இன்னும் பணம் செலுத்தப்படவில்லை. ₹{amount} தயாராக வைத்திருங்கள்.",
    },
    "or_online": {
        "en": "If you would rather pay online, just tell us.",
        "hinglish": "Online pay karna ho toh bata dein.",
        "hi": "ऑनलाइन भुगतान करना हो तो बता दें।",
        "ta": "ஆன்லைனில் செலுத்த விரும்பினால் சொல்லுங்கள்.",
    },
    "pay_after_yes": {
        "en": "The amount is ₹{amount}. Dellivery sends the payment link after you say yes.",
        "hinglish": "Amount ₹{amount} hai. Aapke haan kehne ke baad Dellivery payment link bhejega.",
        "hi": "राशि ₹{amount} है। आपके हाँ कहने के बाद Dellivery भुगतान लिंक भेजेगा।",
        "ta": "தொகை ₹{amount}. நீங்கள் ஆம் சொன்ன பிறகு Dellivery கட்டண இணைப்பை அனுப்பும்.",
    },
    "pay_link": {
        "en": "This order is set to online payment, amount ₹{amount}. You will get the payment link from Dellivery.",
        "hinglish": "Yeh order online payment par hai, amount ₹{amount}. Payment link aapko Dellivery se milega.",
        "hi": "यह ऑर्डर ऑनलाइन भुगतान पर है, राशि ₹{amount}। भुगतान लिंक आपको Dellivery से मिलेगा।",
        "ta": "இந்த ஆர்டர் ஆன்லைன் கட்டணத்தில் உள்ளது, தொகை ₹{amount}. கட்டண இணைப்பு Dellivery இலிருந்து வரும்.",
    },
    "pay_paid": {
        "en": "Our record says this order is already paid. There is nothing to pay at the door.",
        "hinglish": "Hamare record mein yeh order paid hai. Delivery par kuch nahi dena hai.",
        "hi": "हमारे रिकॉर्ड में इस ऑर्डर का भुगतान हो चुका है। डिलीवरी पर कुछ नहीं देना है।",
        "ta": "எங்கள் பதிவில் இந்த ஆர்டருக்கு பணம் செலுத்தப்பட்டுள்ளது. டெலிவரியின் போது எதுவும் செலுத்த வேண்டாம்.",
    },
    "pay_returned": {
        "en": "This parcel is going back to {brand}, so there is nothing to pay to the courier.",
        "hinglish": "Yeh parcel {brand} ko wapas ja raha hai, isliye courier ko kuch nahi dena hai.",
        "hi": "यह पार्सल {brand} को वापस जा रहा है, इसलिए कूरियर को कुछ नहीं देना है।",
        "ta": "இந்த பார்சல் {brand} க்கு திரும்பச் செல்கிறது, எனவே கூரியருக்கு எதுவும் செலுத்த வேண்டாம்.",
    },
    "why_CUSTOMER_NOT_REACHABLE": {
        "en": "The courier couldn't reach you by phone or at the door.",
        "hinglish": "Courier aapse phone par ya ghar par mil nahi paya.",
        "hi": "कूरियर आपसे फ़ोन पर या घर पर मिल नहीं पाया।",
        "ta": "கூரியரால் உங்களை தொலைபேசியிலோ வீட்டிலோ தொடர்பு கொள்ள முடியவில்லை.",
    },
    "why_FUTURE_DELIVERY_REQUESTED": {
        "en": "The courier told us you asked for a later delivery.",
        "hinglish": "Courier ne likha hai ki aapne baad mein aane ko kaha tha.",
        "hi": "कूरियर ने लिखा है कि आपने बाद में आने को कहा था।",
        "ta": "பிறகு வரச் சொன்னதாக கூரியர் குறிப்பிட்டுள்ளார்.",
    },
    "why_ADDRESS_ISSUE": {
        "en": "Our courier couldn't find your door.",
        "hinglish": "Hamare courier ko aapka ghar nahi mila.",
        "hi": "हमारे कूरियर को आपका घर नहीं मिला।",
        "ta": "எங்கள் கூரியரால் உங்கள் வீட்டைக் கண்டுபிடிக்க முடியவில்லை.",
    },
    "why_COD_NOT_READY": {
        "en": "The courier told us the cash wasn't ready at the door.",
        "hinglish": "Courier ne likha hai ki delivery ke samay cash ready nahi tha.",
        "hi": "कूरियर ने लिखा है कि डिलीवरी के समय नकद तैयार नहीं था।",
        "ta": "டெலிவரி நேரத்தில் பணம் தயாராக இல்லை என்று கூரியர் குறிப்பிட்டுள்ளார்.",
    },
    "why_CUSTOMER_REFUSED": {
        "en": "The courier told us the parcel was refused at the door.",
        "hinglish": "Courier ne likha hai ki parcel lene se mana kar diya gaya tha.",
        "hi": "कूरियर ने लिखा है कि पार्सल लेने से मना कर दिया गया था।",
        "ta": "பார்சலை வாங்க மறுத்ததாக கூரியர் குறிப்பிட்டுள்ளார்.",
    },
    "address_old": {
        "en": "The courier will use the address on your order. We do not show it here, for your privacy. If it needs a change, send the full correct address.",
        "hinglish": "Courier aapke order wale address par aayega. Privacy ke liye hum use yahan nahi dikhate. Badalna ho toh poora sahi address bhejein.",
        "hi": "कूरियर आपके ऑर्डर वाले पते पर आएगा। गोपनीयता के लिए हम उसे यहाँ नहीं दिखाते। बदलना हो तो पूरा सही पता भेजें।",
        "ta": "உங்கள் ஆர்டரில் உள்ள முகவரிக்கே கூரியர் வருவார். தனியுரிமைக்காக அதை இங்கே காட்டுவதில்லை. மாற்ற வேண்டுமென்றால் முழு சரியான முகவரியை அனுப்புங்கள்.",
    },
    "address_new": {
        "en": "The courier will use the new address you gave us in this chat.",
        "hinglish": "Courier us naye address par aayega jo aapne is chat mein diya hai.",
        "hi": "कूरियर उस नए पते पर आएगा जो आपने इस चैट में दिया है।",
        "ta": "இந்த உரையாடலில் நீங்கள் கொடுத்த புதிய முகவரிக்கு கூரியர் வருவார்.",
    },
    "can_change": {
        "en": "You can choose any day from today to 3 days ahead, except Sunday, in the morning, afternoon or evening. To change it, just send the new day or time here.",
        "hinglish": "Aaj se 3 din aage tak koi bhi din chun sakte hain, Sunday chhodkar: subah, dopahar ya shaam. Badalna ho toh naya din ya samay yahan bhejein.",
        "hi": "आज से 3 दिन आगे तक कोई भी दिन चुन सकते हैं, रविवार छोड़कर: सुबह, दोपहर या शाम। बदलना हो तो नया दिन या समय यहाँ भेजें।",
        "ta": "இன்றிலிருந்து 3 நாட்களுக்குள், ஞாயிறு தவிர, எந்த நாளையும் தேர்ந்தெடுக்கலாம்: காலை, மதியம் அல்லது மாலை. மாற்ற வேண்டுமென்றால் புதிய நாள் அல்லது நேரத்தை இங்கே அனுப்புங்கள்.",
    },
    "do_not_know": {
        "en": "Sorry, I don't have that information, but our team can help: {contact}.",
        "hinglish": "Maaf kijiye, iski jaankari mere paas nahi hai. Hamari team madad kar sakti hai: {contact}.",
        "hi": "माफ़ कीजिए, इसकी जानकारी मेरे पास नहीं है। हमारी टीम मदद कर सकती है: {contact}।",
        "ta": "மன்னிக்கவும், அந்தத் தகவல் என்னிடம் இல்லை. எங்கள் குழு உதவும்: {contact}.",
    },
    # other directions
    "no_discount": {
        "en": "Sorry, we cannot offer discounts or refunds here.",
        "hinglish": "Maaf kijiye, hum yahan discount ya refund nahi de sakte.",
        "hi": "माफ़ कीजिए, हम यहाँ छूट या रिफंड नहीं दे सकते।",
        "ta": "மன்னிக்கவும், இங்கே தள்ளுபடி அல்லது பணத்தைத் திரும்ப வழங்க முடியாது.",
    },
    "new_day_or_return": {
        "en": "We can bring it again on another day, or send it back. Which would you like?",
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
        "en": "We're sorry for the trouble. If you need help later, you can reach our team here: {contact}. Goodbye.",
        "hinglish": "Pareshani ke liye maaf kijiye. Baad mein madad chahiye ho toh hamari team se sampark karein: {contact}. Namaste.",
        "hi": "परेशानी के लिए माफ़ कीजिए। बाद में मदद चाहिए हो तो हमारी टीम से संपर्क करें: {contact}। नमस्ते।",
        "ta": "சிரமத்திற்கு மன்னிக்கவும். பின்னர் உதவி தேவைப்பட்டால் எங்கள் குழுவைத் தொடர்பு கொள்ளுங்கள்: {contact}. நன்றி.",
    },
    "handover": {
        "en": "Someone from our team will look into this. You can also reach them here: {contact}.",
        "hinglish": "Hamari team se koi ise dekhega. Aap unse yahan bhi baat kar sakte hain: {contact}.",
        "hi": "हमारी टीम से कोई इसे देखेगा। आप उनसे यहाँ भी संपर्क कर सकते हैं: {contact}।",
        "ta": "எங்கள் குழுவில் ஒருவர் இதைப் பார்ப்பார். அவர்களைத் தொடர்பு கொள்ள: {contact}.",
    },
    "what_to_change": {
        "en": "What should we change: the day, the time, the address or the payment?",
        "hinglish": "Kya badalna hai: din, samay, address ya payment?",
        "hi": "क्या बदलना है: दिन, समय, पता या भुगतान?",
        "ta": "எதை மாற்ற வேண்டும்: நாள், நேரம், முகவரி அல்லது கட்டணம்?",
    },
    "okay": {
        "en": "Okay.",
        "hinglish": "Theek hai.",
        "hi": "ठीक है।",
        "ta": "சரி.",
    },
    # small talk
    "talk_hello": {
        "en": "Hello!",
        "hinglish": "Namaste!",
        "hi": "नमस्ते!",
        "ta": "வணக்கம்!",
    },
    "talk_how": {
        "en": "All good here, thanks for asking!",
        "hinglish": "Sab badhiya, poochne ke liye shukriya!",
        "hi": "सब बढ़िया, पूछने के लिए शुक्रिया!",
        "ta": "நன்றாக இருக்கிறோம், கேட்டதற்கு நன்றி!",
    },
    "talk_thanks": {
        "en": "You're welcome!",
        "hinglish": "Koi baat nahi.",
        "hi": "कोई बात नहीं।",
        "ta": "மகிழ்ச்சி.",
    },
    "talk_bye": {
        "en": "Thank you for your time.",
        "hinglish": "Aapke samay ke liye dhanyavaad.",
        "hi": "आपके समय के लिए धन्यवाद।",
        "ta": "உங்கள் நேரத்திற்கு நன்றி.",
    },
    "talk_nothing": {
        "en": "Okay, we will keep it as it is.",
        "hinglish": "Theek hai, sab waisa hi rahega.",
        "hi": "ठीक है, सब वैसा ही रहेगा।",
        "ta": "சரி, எல்லாம் அப்படியே இருக்கும்.",
    },
    "talk_what": {  # also the answer to "what can you do?" and "are you a robot?"
        "en": "I am Dellivery's automatic assistant. I can change the delivery day, time, address or payment, or return the parcel. For anything else, our team can help: {contact}.",
        "hinglish": "Main Dellivery ka automatic assistant hoon. Main delivery ka din, samay, address ya payment badal sakta hoon, ya parcel wapas bhej sakta hoon. Baaki baaton ke liye hamari team: {contact}.",
        "hi": "मैं Dellivery का ऑटोमैटिक असिस्टेंट हूँ। मैं डिलीवरी का दिन, समय, पता या भुगतान बदल सकता हूँ, या पार्सल वापस भेज सकता हूँ। बाकी बातों के लिए हमारी टीम: {contact}।",
        "ta": "நான் Dellivery இன் தானியங்கி உதவியாளர். டெலிவரி நாள், நேரம், முகவரி அல்லது கட்டணத்தை மாற்றலாம், அல்லது பார்சலைத் திருப்பி அனுப்பலாம். மற்றவற்றுக்கு எங்கள் குழு உதவும்: {contact}.",
    },
    "not_clear": {
        "en": "Sorry, I didn't understand that.",
        "hinglish": "Maaf kijiye, main samajh nahi paya.",
        "hi": "माफ़ कीजिए, मैं समझ नहीं पाया।",
        "ta": "மன்னிக்கவும், எனக்குப் புரியவில்லை.",
    },
    "reminder": {
        "en": "Hi again, we're just checking about your {brand} order.",
        "hinglish": "Namaste, aapke {brand} order ke baare mein ek baar phir pooch rahe hain.",
        "hi": "नमस्ते, आपके {brand} ऑर्डर के बारे में एक बार फिर पूछ रहे हैं।",
        "ta": "வணக்கம், உங்கள் {brand} ஆர்டர் பற்றி மீண்டும் ஒருமுறை கேட்கிறோம்.",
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


# Ready-made answers a customer can tap. They are sent as normal messages, so the word rules must understand each one.
TAP = {
    "yes": {"en": "Yes", "hinglish": "Haan", "hi": "हाँ", "ta": "ஆம்"},
    "no": {"en": "No", "hinglish": "Nahi", "hi": "नहीं", "ta": "இல்லை"},
    "return": {"en": "Return it", "hinglish": "Wapas le jao", "hi": "वापस ले जाओ", "ta": "திருப்பி அனுப்புங்கள்"},
}
_NEAR = {  # today, tomorrow, the day after
    "en": ["Today", "Tomorrow"], "hinglish": ["Aaj", "Kal", "Parso"], "hi": ["आज", "कल", "परसों"], "ta": ["இன்று", "நாளை", "நாளை மறுநாள்"],
}


def tap_day(d: date, today: date, lang: str) -> str:
    ahead = (d - today).days
    return _NEAR[lang][ahead] if ahead < len(_NEAR[lang]) else _DAY[lang if lang in _DAY else "en"][d.weekday()]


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


def example_day(today: date) -> date:
    """The day the first-page examples book: the day after tomorrow, or tomorrow if that is a Sunday."""
    return next(d for d in (today + timedelta(days=i) for i in (2, 1)) if d.weekday() != 6)


def example(reason: str, lang: str, today: date) -> list[list[str]]:
    """A short chat for the first page. Our lines are the real sentences; a test plays it against the real agent."""
    day = example_day(today)
    brand, booking = "Wakefit", {"date": day.isoformat(), "slot": "evening"}
    yes, no, right = TAP["yes"][lang], TAP["no"][lang], say("is_this_right", lang)
    when, evening = tap_day(day, today, lang), SLOT["evening"][lang]
    home = {"line1": "B-204, Shanti Nagar", "landmark": "SBI Bank", "city": "Pune", "pincode": "411001"}
    book = [["agent", f"{say('item_reattempt', lang, **booking)} {right}"], ["customer", yes], ["agent", say("done_reattempt", lang, **booking)]]
    ask, *rest = {
        "CUSTOMER_NOT_REACHABLE": ["ask_when", ["customer", f"{when} {evening}"], *book],
        "ADDRESS_ISSUE": ["ask_address", ["customer", "B-204, Shanti Nagar, landmark SBI Bank, 411001"],
                          ["agent", f"{say('item_address', lang, **home)} {right}"], ["customer", yes], ["agent", f"{say('done_address', lang)} {say('ask_when', lang)}"]],
        "COD_NOT_READY": ["ask_pay_online", ["customer", yes], ["agent", f"{say('done_payment-mode', lang)} {say('ask_when', lang)}"]],
        "FUTURE_DELIVERY_REQUESTED": ["ask_when", ["customer", when], ["agent", say("ask_slot", lang, **booking)], ["customer", evening], *book],
        "CUSTOMER_REFUSED": ["ask_want_it", ["customer", no], ["agent", f"{say('item_rto', lang, brand=brand)} {right}"], ["customer", yes],
                             ["agent", say("done_rto", lang, brand=brand)]],
    }[reason]
    return [["agent", f"{say('hello', lang, brand=brand, item='Pillow')} {say(f'why_{reason}', lang)} {say(ask, lang)} {say('stop_hint', lang)}"], *rest]
