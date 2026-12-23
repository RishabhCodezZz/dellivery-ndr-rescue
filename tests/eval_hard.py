"""How well each AI model reads 16 hard messages that are not in the samples. Needs GROQ_API_KEY.

Run:  python -m tests.eval_hard     (about 2 minutes on Groq's free plan, uses 16 messages of each model's daily 100)
"""
import sys,os,time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
sys.stdout.reconfigure(encoding='utf8')
from dotenv import load_dotenv; load_dotenv('.env', override=True)
from app import understand as u
from app.agent import pick_date,IST
NOW=datetime(2026,12,23,10,0,tzinfo=IST); Q='ask_when'; C='please confirm reattempt 2026-12-24 evening, yes or no?'; W='ask_want_it'
T=[("shaadi mein gaya hua hoon, Saturday ko wapas aaunga, tab dopahar mein de dena",Q,'reschedule','26','afternoon'),
("Can the rider come once my kids are back from school, like 4:30 tomorrow?",Q,'reschedule','24','evening'),
("QR code bhej do bhaiya, cash ka jhanjhat khatam",Q,'prepaid',0,0),
("ab toh maine dukaan se le liya, rehne do",W,'return',0,0),
("thoda rate adjust karoge toh rakh lunga",W,'discount',0,0),
("roz roz tang karte ho, sharam nahi aati",Q,'abuse',0,0),
("please take me off this chat list",Q,'opt_out',0,0),
("मैं बाहर हूँ, 26 तारीख को सवेरे ले लूँगा",Q,'reschedule','26','morning'),
("इसे मेरी बीवी ने बिना पूछे मंगाया, मुझे नहीं लेना",W,'return',0,0),
("इस नंबर पर दोबारा संपर्क न करें",Q,'opt_out',0,0),
("இரண்டு நாள் கழித்து மதியத்துக்கு மேல் வாங்க",Q,'reschedule','25','afternoon'),
("கையில் காசு இல்ல, ஜிபே பண்ணலாமா",Q,'prepaid',0,0),
("en veetukaaranga vaangitaanga, enakku theva illa",W,'return',0,0),
("actually morning would suit me better",C,'reschedule',None,'morning'),
("haan par ek din baad",C,'reschedule','25',None),
("is my parcel damaged? who is speaking",Q,'order_question',0,0)]
def ok(m,t):
    if t[2] not in m.intents: return False
    if t[2]!='reschedule': return True
    d=pick_date(m.day,m.slot,NOW)[0].strftime('%d') if m.day else None
    return (t[3] is None or d==t[3]) and (t[4] is None or m.slot==t[4])
def run(model):
    good,bad,sec=0,[],[]
    for i,t in enumerate(T):
        for _ in range(5):
            u._resting.pop(model,None); s=time.time()
            m=u.ask_ai(t[0],f"today is Wednesday 23 December; our last question: {t[1]}",models=(model,))
            if m: break
            if "refused" in u.ai_state["last"]: sys.exit("Groq refused the key")
            time.sleep(min(20,max(1,u._resting.get(model,0)-time.monotonic()))+.5)
        sec.append(time.time()-s)
        if m and ok(m,t): good+=1
        else: bad.append((t[0],m and (sorted(m.intents),m.day,m.slot)))
    return model,good,bad,sum(sec)/len(sec)
print('rules',sum(ok(u.by_rules(t[0]),t) for t in T),'of',len(T))
with ThreadPoolExecutor(3) as ex:
    for m,g,b,s in ex.map(run,u._MODELS): print('\n##',m,g,'of',len(T),'avg %.1fs'%s,*b,sep='\n   ')
