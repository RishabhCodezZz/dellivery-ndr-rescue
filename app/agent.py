"""Decision maker: follows Dellivery's rules and decides what happens next.

The message reader says what the customer means. This file decides whether it is allowed,
asks for one yes, and only then saves to the TMS.
"""
import logging
import os
import re
import time
from datetime import date, datetime, timedelta, timezone

from . import tms as tms_api
from .db import Store, messages
from .replies import SLOT, TAP, day_name, say, tap_day
from .understand import WEEKDAYS, Meaning, by_rules, clean, understand

log = logging.getLogger("ndr")
IST = timezone(timedelta(hours=5, minutes=30))  # India has no clock changes
SLOT_ENDS = {"morning": 12, "afternoon": 16, "evening": 21}  # hour after which "today" no longer works
OPENERS = {  # failure reason -> first question
    "CUSTOMER_NOT_REACHABLE": "ask_when", "FUTURE_DELIVERY_REQUESTED": "ask_when", "ADDRESS_ISSUE": "ask_address",
    "COD_NOT_READY": "ask_pay_online", "CUSTOMER_REFUSED": "ask_want_it",
}
EXPECTING = {"ask_address": "address", "ask_line1": "line1", "ask_street": "line1", "ask_landmark": "landmark", "ask_pincode": "pincode"}
CITY_LANG = {"Chennai": "ta", "Coimbatore": "ta", "Bengaluru": "en", "Hyderabad": "en", "Pune": "en"}  # anywhere else: Hindi
PIN_CITY = {"110": "Delhi", "226": "Lucknow", "302": "Jaipur", "400": "Mumbai", "411": "Pune", "500": "Hyderabad",
            "560": "Bengaluru", "600": "Chennai", "641": "Coimbatore", "800": "Patna"}
ONLY_A_NUMBER = re.compile(r"(?:(?:flat|house|door|plot|h|makaa?n|मकान|घर|फ्लैट|வீடு|வீட்டு|கதவு|பிளாட்)\W*)?(?:(?:no|number|नंबर|எண்)\W*)?\w{0,2}-?\d{1,4}(?:/\d{1,3})?\w?", re.I)  # "Flat 9": which street?
NOT_KNOWN = re.compile(r"\b(?:don'?t|do not) know|\bno (?:street|name)|(?:pata|maloom) (?:nahi|nahin|nhi)|(?:nahi|nahin|nhi) (?:pata|maloom|hai)|(?:पता|मालूम) नहीं|नहीं (?:पता|मालूम|है)|தெரிய(?:வில்லை|ல|ாது)|இல்லை", re.I)
REMIND_AFTER = timedelta(minutes=float(os.getenv("REMIND_AFTER_MINUTES") or 60))


def pick_date(day: str, slot: str | None, now: datetime) -> tuple[date, str | None, str | None]:
    """Turn "parso evening" into a date the TMS accepts. Returns date, slot and what we had to change."""
    today, why = now.date(), None
    last = today + timedelta(days=3)
    offsets = {"today": 0, "tomorrow": 1, "day_after_tomorrow": 2, "in_3_days": 3, "later_than_3_days": 99}
    if day in offsets:
        d = today + timedelta(days=offsets[day])
    elif day in WEEKDAYS:
        d = today + timedelta(days=(WEEKDAYS.index(day) - today.weekday()) % 7)
    else:  # "date:25": the next 25th from today
        n = int(day.split(":")[1])
        d = next((x for x in (today + timedelta(days=i) for i in range(62)) if x.day == n), today + timedelta(days=99))
    if d > last:
        d, why = last, "too_far"
    if d == today and (now.hour >= SLOT_ENDS["evening"] if slot in (None, "any") else now.hour >= SLOT_ENDS[slot]):
        d, why = today + timedelta(days=1), "too_late_today"
    if d.weekday() == 6:
        why = "too_far" if why == "too_far" else "no_sunday"
        d = d + timedelta(days=1) if d < last else d - timedelta(days=1)
    if slot == "any":
        slot = next(s for s, end in SLOT_ENDS.items() if d != today or now.hour < end)
    return d, slot, why


class Agent:
    def __init__(self, store: Store, tms_for=None, clock=None):
        self.store = store
        # A save that already failed once gets a short try: it comes round again in 20 seconds, and others are waiting behind it.
        self.tms_for = tms_for or (lambda conv: tms_api.Tms(conv["tms_key"] or os.environ["TMS_API_KEY"], patience=5 if any(j.get("late") for j in conv["state"]["outbox"]) else 75))
        self.clock = clock or (lambda: datetime.now(IST))

    # ---------- entry points ----------

    def start(self, ndr: dict, source: str = "pilot", tms_key: str = "", stopped: bool = False) -> tuple[dict, list[str]]:
        who = ndr.get("customer") or {}
        lang = who.get("preferred_language")
        if lang not in ("en", "hinglish", "hi", "ta"):
            lang = CITY_LANG.get((ndr.get("address") or {}).get("city"), "hi")
        state = {"lang": lang, "asked": OPENERS.get(ndr.get("reason_code"), "ask_when"), "pending": [], "draft": {},
                 "outbox": [], "booked": None, "done": [], "seq": 0, "confused": 0, "refused_pins": 0, "reminded": False}
        if source == "pilot":
            for old in self.store.older(ndr["awb"]):
                self._replace(old)
        # Looked up after closing the older chats: a STOP may have come in meanwhile.
        # The TMS test tool gives every parcel the same phone number, so for the judges' chats only the parcel counts.
        blocked = stopped or self.store.opted_out(ndr["awb"], (who.get("phone") or "") if source == "pilot" else "")
        conv = self.store.create(ndr, state, source, tms_key, self.clock(), "opted_out" if blocked else "open")
        self._event(conv, "delivery_failed", f"{ndr.get('reason_code')}, attempt {ndr.get('attempt_no')}")
        if blocked:
            self._event(conv, "not_contacted", "customer opted out earlier")
            return conv, []
        return conv, self._open(conv)

    def _open(self, conv: dict) -> list[str]:
        why = [self._say(conv, f"why_{conv['ndr']['reason_code']}")] if conv["ndr"].get("reason_code") in OPENERS else []
        return self._send(conv, [" ".join([self._say(conv, "hello"), *why, self._question(conv), self._say(conv, "stop_hint")])])

    def _replace(self, cid: str):
        """The parcel failed again and has a new chat. The old one must not book, remind or count as rescued any more."""
        with self.store.lock(cid):
            conv = self.store.get(cid)
            if conv["status"] == "opted_out":
                return
            conv["state"].update(replaced=True, pending=[], draft={}, outbox=[], asked=None, booked=None)
            conv["status"] = "closed"
            self._event(conv, "closed", "the parcel failed again, there is a newer chat")
            self.store.save(conv, self.clock())

    def _stopped(self, conv: dict) -> bool:
        """A STOP counts for the customer: also for their other parcels, and for chats already open."""
        if conv["status"] != "opted_out" and self.store.opted_out(conv["awb"], conv["phone"] if conv["source"] == "pilot" else ""):
            conv["status"] = "opted_out"
            conv["state"].update(pending=[], draft={}, asked=None)
            self._event(conv, "opted_out", "in another chat")
            self.store.save(conv, self.clock())
        return conv["status"] == "opted_out"

    def receive(self, cid: str, text: str) -> list[str]:
        with self.store.lock(cid):
            conv = self.store.get(cid)
            self._stopped(conv)
            self.store.add_message(cid, "customer", text, self.clock())
            s, ndr = conv["state"], conv["ndr"]
            wants_stop = conv["status"] == "human" and "opt_out" in by_rules(clean(text)).intents
            if conv["status"] in ("opted_out", "human") and not wants_stop:
                self._event(conv, "message_received", "agent stays silent")
                self.store.save(conv, self.clock())
                return []
            if conv["status"] == "no_reply":
                conv["status"] = "open"
            confirming_address = any(p["action"] == "address" for p in s["pending"])
            meaning, _ = understand(text, context=self._context(conv), expecting=EXPECTING.get(s["asked"]) or ("address" if confirming_address else None),
                                         name=(ndr.get("customer") or {}).get("name"))
            self._event(conv, "message_received", f"{meaning.talk or '+'.join(sorted(meaning.intents))} (read by {meaning.source})", meaning.cost_usd)
            log.info("conversation %s: %s", cid, sorted(meaning.intents))  # never the words: a detail we failed to hide would stay in the log
            s["lang"] = meaning.lang or s["lang"]
            if s.get("replaced") and "opt_out" not in meaning.intents:
                return self._send(conv, [self._say(conv, "newer_chat")])
            settled = []
            if s["outbox"] and "opt_out" not in meaning.intents:  # finish the last decision before taking a new one, or it could be booked twice
                settled = self._settle(conv)
                if s["outbox"]:
                    if person := meaning.intents & {"human", "wrong_number"}:
                        s["person"] = "wrong number" if "wrong_number" in person else "asked for a person"
                    return self._send(conv, [self._say(conv, "still_saving"), self._say(conv, "handover") if person else ""])
            return self._send(conv, list(dict.fromkeys([*settled, *self._decide(conv, meaning)])))

    def tick(self, cid: str) -> list[str]:
        """Called by the alarm clock: retry unsaved work, remind once, then hand over to staff."""
        with self.store.lock(cid):
            conv = self.store.get(cid)
            s = conv["state"]
            self._stopped(conv)
            if s["outbox"]:
                if conv["status"] in ("opted_out", "human"):  # save it, but say nothing
                    self._flush(conv)
                    self.store.save(conv, self.clock())
                    return []
                news = self._settle(conv)
                if s["outbox"]:
                    self.store.save(conv, conv["updated_at"])  # nothing new, so the staff list keeps showing the real waiting time
                    return []
                return self._send(conv, news)
            last = (self.store.rows(messages, cid) or [{}])[-1]
            if conv["status"] != "open":
                return []
            if not last:  # the site was stopped just before our first message
                return self._open(conv)
            if last["sender"] != "agent":  # or before we could answer
                self._to_staff(conv, "our reply did not go out")
                self.store.save(conv, self.clock())
                return []
            sent = last["at"] if last["at"].tzinfo else last["at"].replace(tzinfo=IST)
            if self.clock() - sent < REMIND_AFTER:
                return []
            if s["reminded"]:
                conv["status"] = "no_reply"
                self._event(conv, "handed_to_staff", "no reply after one reminder")
                self.store.save(conv, self.clock())
                return []
            s["reminded"] = True
            self._event(conv, "reminder_sent", "")
            return self._send(conv, [" ".join([self._say(conv, "reminder"), *self._move_passed(conv), self._question(conv)])])

    def tick_all(self, until: float = float("inf")):
        """until: when to stop (time.monotonic). What is left comes round next time."""
        for cid in self.store.due(self.clock() - REMIND_AFTER):
            if time.monotonic() > until:
                return
            try:
                self.tick(cid)
            except Exception:  # one broken conversation must not stop the clock for the others
                log.exception("tick failed for %s", cid)

    # ---------- picking up new failed deliveries ----------

    def contact(self, ndr: dict, demo: bool = False, stopped: bool = False) -> str:
        """Start our own chat for a failed delivery, once. Returns the conversation id."""
        if demo or (ndr.get("customer") or {}).get("name") == tms_api.DEMO_NAME:  # the feed can bring us a demo parcel first. Every test parcel has the same phone number, so one demo STOP must not silence later demos
            ndr = {**ndr, "customer": {**ndr["customer"], "phone": ""}}
        with self.store.lock("starting"):
            return self.store.by_ndr(ndr["ndr_id"]) or self.start(ndr, stopped=stopped)[0]["id"]

    def reuse_demo(self, reason: str, language: str) -> str | None:
        """A new practice chat on an old demo parcel, for when the TMS cannot make a new one."""
        with self.store.lock("starting"):
            ndr = self.store.idle_parcel(tms_api.DEMO_NAME, reason, self.clock() - timedelta(hours=1))
            if not ndr:
                return None
            if ndr["reason_code"] != reason:  # the courier's remark is about the old reason
                ndr.update(reason_code=reason, courier_remark="")
            return self.start({**ndr, "customer": {**ndr["customer"], "preferred_language": language}})[0]["id"]

    def poll(self, api: tms_api.Tms, until: float = float("inf")) -> int:
        """Look for new failed deliveries. The TMS adds new ones to the last page, so after the first full
        read we only ask for the last two: closing old cases can push a new one back a page.
        Every 60th time we read everything again, in case something slipped through.
        The page is kept in the database: a new copy of the site, or one that ran out of time, goes on from there."""
        found, polls = 0, int(self.store.fact("feed_polls") or 0) + 1
        self.store.set_fact("feed_polls", str(polls))
        at = 1 if polls % 60 == 0 else max(1, int(self.store.fact("feed_page") or 1) - 1)
        caught_up = self.store.remembers("feed_read")
        while True:
            self.store.set_fact("feed_page", str(at))
            if time.monotonic() > until:
                return found
            page = api.ndr_page(at)
            if not page["data"] and at > 1:  # cases were closed and the list got shorter
                at = max(1, min(at - 1, -(-page["total"] // 50)))
                continue
            for ndr in page["data"]:
                if time.monotonic() > until:
                    return found
                if not self.store.by_ndr(ndr["ndr_id"]):
                    # Someone may have told the desk to stop. The feed doesn't show that, so look at the parcel.
                    # shortcut: skipped until the whole feed was read once, because 2,000 lookups would take over an hour
                    try:
                        stopped = caught_up and api.shipment(ndr["awb"])["opted_out"]
                    except tms_api.TmsRejected as e:  # one odd parcel must not hold up the others. We look again next time
                        log.warning("skipped %s for now: %s", ndr["awb"], e)
                        continue
                    try:
                        self.contact(ndr, stopped=stopped)
                        found += 1
                    except Exception:  # one broken case must not hold up all the ones after it
                        log.exception("could not start a chat for %s", ndr.get("awb"))
            if not page["next_page"]:
                self.store.remember("feed_read")
                if found:
                    log.info("%d new failed deliveries contacted", found)
                return found
            at = page["next_page"]

    # ---------- staff ----------

    def staff(self, cid: str, action: str, text: str = "", day: str = "", slot: str = "") -> str | None:
        """What a person can do from the staff screen. Returns a problem in plain words, or None."""
        with self.store.lock(cid):
            conv = self.store.get(cid)
            s = conv["state"]
            if self._stopped(conv):
                return "This customer said STOP. We must not message them again."
            if s.get("replaced"):
                return "This parcel failed again and has a newer chat. Please use that one."
            if action == "takeover":
                s.update(pending=[], draft={}, asked=None)
                conv["status"] = "human"
                self._event(conv, "staff_took_over", "")
            elif conv["status"] != "human":
                return "Take over the chat first."
            elif action == "release":
                finished = "returned" if s["done"][-1:] == ["rto"] else "resolved" if s["booked"] else None
                conv["status"] = finished or "open"
                s.update(confused=0, no_number=0, stuck=0, refused_pins=0)  # a fresh start: asking for a person must work again
                self._event(conv, "handed_back_to_agent", "")
                if not finished and not s["outbox"]:  # nothing is agreed yet, so the customer must hear from us
                    s["asked"] = "ask_when" if s["done"] else OPENERS.get(conv["ndr"].get("reason_code"), "ask_when")
                    self._send(conv, [self._question(conv)])
            elif action == "message":
                self.store.add_message(cid, "staff", text, self.clock())
                self._event(conv, "staff_message", "")
            else:  # book or return
                if s["outbox"]:
                    return "An earlier save is still waiting for the TMS. Please try again in a minute."
                if action == "book" and s["booked"] == {"date": day, "slot": slot}:
                    return "That day and time is already booked."
                if action == "return" and s["done"][-1:] == ["rto"]:
                    return "This parcel is already being returned."
                now = self.clock()
                if action == "book" and day == now.date().isoformat() and now.hour >= SLOT_ENDS[slot]:
                    return "That time has already passed today. Choose a later one."
                self._queue(conv, *(("reattempt", {"date": day, "slot": slot}) if action == "book" else ("rto", {"reason": "Confirmed by staff"})), by="staff")
                if problem := self._flush(conv):
                    self.store.save(conv, self.clock())
                    return {None: "The TMS is not answering. We will keep trying.", "BAD_DATE": "Choose a day from today to 3 days ahead, not a Sunday."
                            }.get(problem["code"], f"The TMS refused this: {problem['code']}")
            self.store.save(conv, self.clock())
            return None

    # ---------- deciding ----------

    def _decide(self, conv: dict, m: Meaning) -> list[str]:
        s, wants = conv["state"], set(m.intents)
        if "opt_out" in wants:
            s.update(pending=[], draft={}, asked=None)
            conv["status"] = "opted_out"
            if s["outbox"]:  # the TMS takes nothing after a STOP, and nothing may delay it
                self._event(conv, "not_saved", ", ".join(j["action"] for j in s["outbox"]) + ": customer said STOP first. An earlier try may have reached the TMS")
                s["outbox"] = []
            self._queue(conv, "opt-out", {})
            self._flush(conv)
            return [self._say(conv, "done_opt-out")]

        if m.bare_no and s["asked"] == "ask_pay_online":  # no to paying online, not to the parcel
            wants = {"no"}
        elif m.bare_no and [p["action"] for p in s["pending"]] == ["rto"]:  # "vendam" to "we return it, correct?" can mean either
            wants = {"unclear"}

        returning = [p["action"] for p in s["pending"]] == ["rto"]
        fixing = bool(wants & {"reschedule", "address", "prepaid", "return", "pay_cash"} or m.day or m.slot or m.address or m.address_ok)

        if m.denies and "rto" not in s["done"] and not fixing and not wants & {"human", "wrong_number"} and (returning or s["asked"] == "ask_want_it" or "yes" not in wants):
            s["confused"] = 0  # "I never refused", "nobody came": no return, and no goodbye however angry
            sorry = [self._say(conv, "mix_up")]
            return self._ask(conv, "ask_when", sorry) if returning or s["asked"] == "ask_want_it" else [" ".join([*sorry, self._question(conv)])]

        if "yes" in wants and s["pending"] and wants & {"abuse", "human"} and not fixing:  # "Yes. Worst service": the yes counts
            out = self._yes(conv, [])
            return [*out, self._to_staff(conv, "asked for a person")] if "human" in wants else out
        answered = wants & {"yes", "no"} and s["asked"] == "ask_want_it"
        if "abuse" in wants and not fixing and not answered:
            already = conv["status"] == "closed"
            s.update(pending=[], asked=None)
            conv["status"] = "closed"
            self._event(conv, "closed", "ended politely after abuse")
            return [] if already else [self._say(conv, "goodbye")]
        if wants & {"human", "wrong_number"} and not fixing:
            return [self._to_staff(conv, "wrong number" if "wrong_number" in wants else "asked for a person")]

        if m.talk == "nothing":
            small = not returning and s["asked"] not in ("ask_pay_online", "ask_want_it")  # there "no thanks" is a plain no, and "nothing" could mean either
        else:
            small = m.talk and not (wants & {"yes", "no"} and (s["pending"] or s["asked"] in ("ask_pay_online", "ask_want_it")))  # "ok thanks" can be a yes
        if small:
            return self._small_talk(conv, m.talk)
        if not fixing and wants != {"unclear"}:
            s["confused"] = 0  # a person is only needed when we fail twice in a row

        first = [self._say(conv, "mix_up")] if m.denies and "return" not in wants and "rto" not in s["done"] else []
        if "discount" in wants:
            first.append(self._say(conv, "no_discount"))
        if "off_topic" in wants:
            first.append(self._say(conv, "off_topic"))
        if "order_question" in wants:
            first += self._answers(conv, m.asks)

        if "return" in wants:
            if m.day or m.slot or m.denies:  # "return it, or come tomorrow", "I never refused, he took it back": do not guess
                return self._ask(conv, "new_day_or_return", first)
            if "rto" in s["done"] and not s["booked"]:
                return [self._say(conv, "all_set")]
            if [p["action"] for p in s["pending"]] == ["rto"] and "no" not in wants:
                return self._yes(conv, first)  # "yes, take it back", or simply insisting
            return self._confirm(conv, [{"action": "rto", "body": {"reason": "Customer does not want the order"}}], first)
        if fixing:
            return self._collect(conv, m, wants, first)
        if "yes" in wants:
            return self._yes(conv, first)
        if "no" in wants:
            return self._no(conv, first)
        if "discount" in wants and not s["pending"] and not s["booked"]:
            return self._ask(conv, "new_day_or_return", first)
        if self._settled(conv):  # "what should we change?" is no longer open
            s["asked"] = None
        if wants == {"order_question"} and s["done"] and not s["pending"] and s["asked"] is None:
            return [" ".join(first)]  # all is settled: answer what they asked and nothing else
        if first:
            return [" ".join([*first, self._question(conv)])]
        s["confused"] += 1
        if s["confused"] == 2:
            return [self._to_staff(conv, "not understood twice")]
        return [f"{self._say(conv, 'not_clear')} {self._question(conv)}"]

    def _settled(self, conv: dict) -> bool:
        """A delivery or a return is saved, and we are not in the middle of changing it."""
        s = conv["state"]
        return bool(s["booked"] or s["done"][-1:] == ["rto"]) and not s["pending"] and s["asked"] in (None, "what_to_change")

    def _small_talk(self, conv: dict, kind: str) -> list[str]:
        """Answer hello, "how are you", thanks, bye, "nothing" and "what?", then go on where we were."""
        s = conv["state"]
        s["confused"] = 0
        if kind == "nothing":
            if not (s["booked"] or s["done"][-1:] == ["rto"]) or s["asked"] == "ask_landmark":
                return self._no(conv, [])
            s.update(asked=None, pending=[], draft={})  # they gave up a change: what was saved stays
        settled = self._settled(conv)
        if settled:
            s["asked"] = None
        rest = "" if settled and kind in ("how", "thanks", "bye") else self._question(conv)
        return [f"{self._say(conv, f'talk_{kind}')} {rest}".strip()]

    def _collect(self, conv: dict, m: Meaning, wants: set, first: list[str]) -> list[str]:
        """Add what they told us to what we already know, then ask for what is missing or for one yes."""
        s, ndr = conv["state"], conv["ndr"]
        d, before = s["draft"], s["pending"]
        if m.address:
            s["stuck"] = 0
        if m.address_ok:
            if any(p["action"] == "address" for p in before):
                wants.add("yes")  # we just read an address out to them
            elif {**d.get("address", {}), **m.address}.keys() != {"landmark"}:  # the one we had is right: stop asking
                d.pop("address", None)
                wants.discard("address")
        was, asking = (d.get("date"), d.get("slot")), s["asked"] in EXPECTING
        if wants <= {"address", "no"} and "address" in wants and not m.address and s["asked"] in EXPECTING:  # "my address is wrong", again and again
            s["confused"] += 1
            if s["confused"] == 2:
                return [self._to_staff(conv, "address not given")]
        else:
            s["confused"] = 0
        agreed = "yes" in wants and s["asked"] == "ask_pay_online" and "pay_cash" not in wants  # "yes, tomorrow evening"
        if ("prepaid" in wants or agreed) and "payment-mode" not in s["done"]:
            d["prepaid"] = True
        if "pay_cash" in wants:
            d.pop("prepaid", None)

        if m.day or m.slot:
            slot = m.slot or d.get("slot")
            known = d.get("date") or (s["booked"] or {}).get("date")
            if m.day:
                when, slot, why = pick_date(m.day, slot, self.clock())
            elif known:  # "make it evening instead" keeps the day
                known = date.fromisoformat(known)
                when, slot, why = pick_date("today" if known < self.clock().date() else f"date:{known.day}", slot, self.clock())
            else:
                when, why = None, None
            if slot != "any" and slot:
                d["slot"] = slot
            if when:
                d["date"] = when.isoformat()
            if why:
                first.append(self._say(conv, why))
            if m.exact_hour:
                first.append(self._say(conv, "no_exact_hour"))

        if "address" in wants or m.address or d.get("address"):  # an address begun earlier is finished first
            a = d.setdefault("address", {})
            new = m.address
            if s.get("address") and new and "line1" not in new:  # one part of the address we saved earlier was wrong
                for part, value in s["address"].items():
                    a.setdefault(part, value)
            if "line1" in new and "line1" in a and len(new["line1"]) < 12 and not any(c.isdigit() for c in a["line1"]):
                new["line1"] = f"{new['line1']}, {a['line1']}"  # "14" completes "Kamaraj Nagar"
            elif "line1" in new and s["asked"] == "ask_street" and NOT_KNOWN.search(new["line1"]):
                del new["line1"]
            elif "line1" in new and ONLY_A_NUMBER.fullmatch(a.get("line1", "")) and (s["asked"] == "ask_street" or not any(c.isdigit() for c in new["line1"])):
                if a["line1"].lower() not in new["line1"].lower() and not re.match(ONLY_A_NUMBER.pattern + r"(?!\w)", new["line1"], re.I):  # else they sent all of it again
                    new["line1"] = f"{a['line1']}, {new['line1']}"  # "Kamaraj Nagar" completes "14"
            elif ONLY_A_NUMBER.fullmatch(new.get("line1", "")) and re.match(r"[^,]*\d[^,]*, ", a.get("line1", "")):
                new["line1"] += ", " + a["line1"].split(", ", 1)[1]  # "no, flat 4" keeps the street
            a.update(new)
            remark = (ndr.get("courier_remark") or "").lower()
            if a.get("pincode") and "line1" not in a and "house number" not in remark:
                a["line1"] = ndr["address"]["line1"]  # only the pincode was wrong
            if a.keys() == {"landmark"} and (m.address_ok or "landmark" in remark):  # only the landmark was missing
                a.update(line1=ndr["address"]["line1"], pincode=ndr["address"]["pincode"])
            if ask := self._check_address(conv, a, first):
                if asking and not m.address and was == (d.get("date"), d.get("slot")):  # nothing new, and the same question again
                    s["stuck"] = s.get("stuck", 0) + 1
                    if s["stuck"] == 2:
                        return [self._to_staff(conv, "address not given")]
                return ask

        actions = []
        if d.get("address"):
            a = d["address"]
            city = PIN_CITY.get(a["pincode"][:3]) or ndr["address"]["city"]
            actions.append({"action": "address", "body": {"line1": a["line1"], "landmark": a["landmark"], "city": city, "pincode": a["pincode"]}})
        if d.get("prepaid"):
            actions.append({"action": "payment-mode", "body": {"mode": "prepaid"}})
        if d.get("date") and d.get("slot"):
            actions.append({"action": "reattempt", "body": {"date": d["date"], "slot": d["slot"]}})
        if actions and actions == before and "yes" in wants:
            return self._yes(conv, first)  # "yes, tomorrow evening"
        if actions == [{"action": "reattempt", "body": s["booked"]}]:
            s.update(pending=[], draft={}, asked=None)
            return [self._say(conv, "done_reattempt", **s["booked"])]
        if actions:
            return self._confirm(conv, actions, first)
        if d.get("date"):
            return self._ask(conv, "ask_slot", first)
        if s["booked"]:  # "time?" after booking: tell them what is booked instead of starting again
            s.update(pending=[], asked=None)
            return [" ".join([*first, self._question(conv)])]
        return self._ask(conv, "ask_when", first)

    def _check_address(self, conv: dict, a: dict, first: list[str]) -> list[str] | None:
        """Ask for the first thing wrong with the address, or None when it is complete."""
        s, pin = conv["state"], a.get("pincode")
        if pin and (len(pin) != 6 or pin[0] == "0"):
            a.pop("pincode")
            s.update(asked="ask_pincode", pending=[])
            return [" ".join([*first, self._say(conv, "bad_pincode", pincode=pin)])]
        if pin:
            try:
                served = self.tms_for(conv).serviceable(pin)
            except (tms_api.TmsUnavailable, tms_api.TmsRejected):
                served = True  # could not check now; the TMS checks again when we save
            if not served:
                return [" ".join([*first, self._unserved(conv, a)])]
        has_number = any(c.isdigit() for c in a.get("line1", ""))
        missing = [q for q, ok in (("ask_line1", has_number), ("ask_landmark", a.get("landmark")), ("ask_pincode", pin)) if not ok]
        if len(missing) == 3:
            return self._ask(conv, "ask_address", first)
        if ONLY_A_NUMBER.fullmatch(a.get("line1", "")) and not s.get("street_asked"):
            s["street_asked"] = True
            return self._ask(conv, "ask_street", first)
        if missing[:1] == ["ask_line1"] == [s["asked"]]:  # they answered, but still without a house number
            s["no_number"] = s.get("no_number", 0) + 1
            if s["no_number"] == 2:
                return [self._to_staff(conv, "no house number")]
            first.append(self._say(conv, "no_number"))
        return self._ask(conv, missing[0], first) if missing else None

    def _unserved(self, conv: dict, a: dict) -> str:
        s, pin = conv["state"], a.pop("pincode")
        s.update(asked="ask_pincode", pending=[])
        s["refused_pins"] += 1
        if s["refused_pins"] == 2:
            conv["status"] = "staff"
            self._event(conv, "handed_to_staff", "pincode not served, twice")
        return self._say(conv, "unserved_pincode", pincode=pin)

    def _passed(self, body: dict) -> bool:
        day, now = date.fromisoformat(body["date"]), self.clock()
        return day < now.date() or day == now.date() and now.hour >= SLOT_ENDS[body["slot"]]

    def _move_passed(self, conv: dict) -> list[str]:
        """The time we asked them to confirm may be over by now. Then offer the next one, and say so."""
        for p in conv["state"]["pending"]:
            if p["action"] == "reattempt" and self._passed(p["body"]):
                when, _, why = pick_date("today", p["body"]["slot"], self.clock())
                p["body"]["date"] = conv["state"]["draft"]["date"] = when.isoformat()
                return [self._say(conv, why or "too_late_today")]
        return []

    def _yes(self, conv: dict, first: list[str]) -> list[str]:
        s = conv["state"]
        if moved := self._move_passed(conv):
            return [" ".join([*first, *moved, self._question(conv)])]
        if s["pending"]:
            return [" ".join([*first, *self._save_all(conv)])]
        if s["asked"] == "ask_pay_online":  # our question already was the confirmation
            s["pending"] = [{"action": "payment-mode", "body": {"mode": "prepaid"}}]
            return [" ".join([*first, *self._save_all(conv)])]
        if s["asked"] is None and s["done"]:
            return [self._say(conv, "all_set")]
        if s["asked"] in EXPECTING:
            s["stuck"] = s.get("stuck", 0) + 1
            if s["stuck"] == 2:  # "yes" again and again: go on without a landmark or street, but not without the rest
                if s["asked"] not in ("ask_landmark", "ask_street"):
                    return [self._to_staff(conv, "address not given")]
                out = self._no(conv, first)
                s["stuck"] = 0  # the next question gets its own two tries
                return out
        if s["asked"] in EXPECTING or s["asked"] == "ask_slot" or s["asked"] == "what_to_change" and self._settled(conv):
            return [" ".join([*first, self._question(conv)])]
        return self._ask(conv, "ask_when", first)

    def _no(self, conv: dict, first: list[str]) -> list[str]:
        s = conv["state"]
        if s["pending"]:
            was = [p["action"] for p in s["pending"]]
            s.update(pending=[], draft={})
            key = "ask_when" if was == ["rto"] else "ask_address" if "address" in was else "what_to_change"
            return self._ask(conv, key, [*first, self._say(conv, "okay")] if key == "what_to_change" else first)
        if s["asked"] == "ask_want_it":
            return self._confirm(conv, [{"action": "rto", "body": {"reason": "Customer does not want the order"}}], first)
        if s["asked"] == "ask_pay_online":
            return self._ask(conv, "ask_when", first)
        if s["asked"] == "what_to_change" and self._settled(conv):
            return self._small_talk(conv, "nothing")
        if s["asked"] is None and s["done"]:
            return self._ask(conv, "what_to_change", [*first, self._say(conv, "okay")])
        if s["asked"] == "ask_street":  # we asked once, that is enough
            return self._collect(conv, Meaning(), {"address"}, first)
        if s["asked"] == "ask_landmark":  # there is no landmark: take the address without one
            s["draft"].setdefault("address", {})["landmark"] = "-"
            return self._collect(conv, Meaning(), {"address"}, first)
        return self._ask(conv, "new_day_or_return", first)

    # ---------- asking ----------

    def _ask(self, conv: dict, key: str, first: list[str], pending: list[dict] = ()) -> list[str]:
        conv["state"].update(asked=key, pending=list(pending))
        if conv["status"] == "closed":
            conv["status"] = "open"
        return [" ".join([*first, self._question(conv)])]

    def _confirm(self, conv: dict, actions: list[dict], first: list[str]) -> list[str]:
        return self._ask(conv, "confirm", first, actions)

    def _shown(self, conv: dict, body: dict) -> dict:
        """The street from our records is saved but never shown: we don't know who has the link."""
        line1, ours = body.get("line1", ""), (conv["ndr"].get("address") or {}).get("line1")
        if ours and (line1 == ours or line1.endswith(f", {ours}")):
            return {**body, "line1": line1.removesuffix(ours) + self._say(conv, "same_street")}
        return body

    def _question(self, conv: dict) -> str:
        """The question that is open right now, so we can always repeat it."""
        s = conv["state"]
        if s["pending"]:
            return " ".join([*(self._say(conv, f"item_{p['action']}", **self._shown(conv, p["body"])) for p in s["pending"]), self._say(conv, "is_this_right")])
        if s["asked"] not in (None, "confirm"):
            return self._say(conv, s["asked"], **({"date": s["draft"]["date"]} if s["asked"] == "ask_slot" else {}))
        if s["booked"]:
            return self._say(conv, "booked", **s["booked"])
        return self._say(conv, "done_rto" if s["done"][-1:] == ["rto"] else "all_set" if s["done"] else "ask_when")

    def _answers(self, conv: dict, asks: set) -> list[str]:
        """Answer the question they really asked, using only facts we have."""
        s, ndr, out = conv["state"], conv["ndr"], []
        returned = s["done"][-1:] == ["rto"]
        if "booking" in asks:
            out.append(self._say(conv, "booked", **s["booked"]) if s["booked"] else self._say(conv, "done_rto" if returned else "not_booked"))
        if "change" in asks:
            out.append(self._say(conv, "can_change"))
        if "payment" in asks:
            mode = ndr.get("payment_mode") or "COD"
            switching = any(p["action"] == "payment-mode" for p in s["pending"])
            out.append(self._say(conv, "pay_returned" if returned else "pay_after_yes" if switching else "pay_link" if "payment-mode" in s["done"] or mode == "PREPAID_PENDING"
                                 else "pay_cash" if mode == "COD" else "pay_paid"))
            if out[-1] == self._say(conv, "pay_cash") and s["asked"] is None:
                out.append(self._say(conv, "or_online"))
        if "reason" in asks:
            out.append(self._say(conv, f"why_{ndr['reason_code']}" if ndr.get("reason_code") in OPENERS else "do_not_know"))
        if "address" in asks:
            out.append(self._say(conv, "address_new" if "address" in s["done"] else "address_old"))
        if "help" in asks:
            out.append(self._say(conv, "talk_what"))
        if "other" in asks:
            out.append(self._say(conv, "do_not_know"))
        if "order" in asks or not out:
            out.append(self._say(conv, "order_info"))
            if s["booked"] and "booking" not in asks:  # "what did I order?" and "what did I book?" are easily confused
                out.append(self._say(conv, "booked", **s["booked"]))
        return out

    def choices(self, conv: dict) -> list[str]:
        """Ready-made answers to the question that is open now, for the chat page's buttons."""
        s, now = conv["state"], self.clock()
        lang, key = s["lang"], s["asked"]
        if conv["status"] in ("opted_out", "human"):
            return []
        yes_no = [TAP["yes"][lang], TAP["no"][lang]]
        if s["pending"] or key in ("ask_pay_online", "ask_want_it"):
            return yes_no
        if key == "ask_slot":
            today = s["draft"]["date"] == now.date().isoformat()
            return [SLOT[slot][lang].capitalize() for slot, end in SLOT_ENDS.items() if not today or now.hour < end]
        if key in ("ask_when", "new_day_or_return"):
            days = [d for d in (now.date() + timedelta(days=i) for i in range(4)) if d.weekday() != 6]
            if now.hour >= SLOT_ENDS["evening"] and days[0] == now.date():
                days = days[1:]
            taps = [tap_day(d, now.date(), lang) for d in days]
            return taps + [TAP["return"][lang]] if key == "new_day_or_return" else taps
        return []

    def booking(self, conv: dict) -> dict | None:
        """What is booked, in the customer's language, for the card at the top of the chat."""
        b, lang = conv["state"]["booked"], conv["state"]["lang"]
        return b and {"date": b["date"], "day": day_name(b["date"], lang), "slot": SLOT[b["slot"]][lang]}

    def _to_staff(self, conv: dict, why: str) -> str:
        conv["status"] = "staff"
        self._event(conv, "handed_to_staff", why)
        return self._say(conv, "handover")

    # ---------- saving ----------

    def _queue(self, conv: dict, action: str, body: dict, by: str = "customer"):
        """Write the save down, with its unique number, BEFORE sending it. A retry then always reuses the number.

        Every decision gets a new number: the TMS answers a repeated number with the old result, even for a new day.
        """
        s = conv["state"]
        s["seq"] += 1
        s["outbox"].append({"action": action, "body": body, "key": f"{conv['id']}-{s['seq']}", "by": by})
        self.store.save(conv, self.clock())

    def _flush(self, conv: dict) -> dict | None:
        """Send waiting saves in order. Returns None when all are saved, else the entry that is stuck or refused."""
        s, api = conv["state"], self.tms_for(conv)
        while s["outbox"]:
            job = s["outbox"][0]
            if job["action"] == "reattempt" and self._passed(job["body"]):  # it waited too long for the TMS
                s["outbox"] = []
                self._event(conv, "not_saved", f"{job['body']['date']} {job['body']['slot']}: that time has passed")
                return {**job, "code": "BAD_DATE"}
            again = job["action"] == "reattempt" and job["body"] == s["booked"]  # the TMS would take it twice, and send the courier twice
            try:
                if not again:
                    api.write(conv["awb"], job["action"], job["body"], job["key"])
            except tms_api.TmsUnavailable as e:
                if not job.get("late"):  # we try every 20 seconds: one line in the timeline is enough
                    self._event(conv, "tms_unavailable", f"{job['action']}: {e}. Will try again")
                job["late"] = True
                return {**job, "code": None}
            except tms_api.TmsRejected as e:
                s["outbox"] = []  # the rest was agreed as one package, so it is not saved either
                self._event(conv, "tms_refused", f"{job['action']}: {e.code}")
                return {**job, "code": e.code}
            s["outbox"].pop(0)
            s["done"].append(job["action"])
            if job["action"] == "address":
                s["address"] = {k: v for k, v in job["body"].items() if k != "city"}
            if job["action"] == "reattempt":
                s["booked"] = job["body"]
            if job["action"] == "rto":
                s["booked"] = None
            detail = f"{job['body']['date']} {job['body']['slot']}" if job["action"] == "reattempt" else ""
            if job.get("by") == "staff":
                detail = f"{detail}, by staff".lstrip(", ")
            if not again:
                self._event(conv, {"reattempt": "reattempt_booked", "address": "address_updated", "payment-mode": "switched_to_online_payment",
                                   "rto": "return_confirmed", "opt-out": "opted_out"}[job["action"]], detail)
            finished = "returned" if job["action"] == "rto" else "resolved" if s["booked"] else None
            if finished and job["action"] != "opt-out":
                conv["resolved_at"] = conv["resolved_at"] or self.clock()
            if conv["status"] not in ("opted_out", "human"):
                conv["status"] = finished or "open"  # a new address or payment alone brings no courier: a day is still needed
            self.store.save(conv, self.clock())
        return None

    def _save_all(self, conv: dict) -> list[str]:
        s = conv["state"]
        jobs, s["pending"], s["asked"] = s["pending"], [], None
        for j in jobs:
            self._queue(conv, j["action"], j["body"])
        out = self._settle(conv)
        return [*out, self._say(conv, "save_delayed")] if s["outbox"] else out

    def _settle(self, conv: dict) -> list[str]:
        """Send what is waiting. Returns what to tell the customer; anything still in the outbox could not be saved yet."""
        s = conv["state"]
        jobs, had = list(s["outbox"]), len(s["done"])
        problem = self._flush(conv)
        saved = s["done"][had:]
        out = self._after_saving(conv, jobs, saved, problem)
        if not s["outbox"] and (why := s.pop("person", None)) and conv["status"] not in ("opted_out", "human", "staff"):
            conv["status"] = "staff"  # they asked while the save was waiting
            self._event(conv, "handed_to_staff", why)
        return out

    def _after_saving(self, conv: dict, jobs: list[dict], saved: list[str], problem: dict | None) -> list[str]:
        s = conv["state"]
        out = [self._say(conv, f"done_{j['action']}", **(j["body"] if j["action"] == "reattempt" else {})) for j in jobs if j["action"] in saved]
        if problem and problem["code"] is None:
            conv["status"] = "staff"
            return out
        if problem:
            if problem["code"] == "OPTED_OUT":
                conv["status"] = "opted_out"
                return []
            conv["status"] = "open"
            if problem["code"] == "NOT_SERVICEABLE":
                return [*out, self._unserved(conv, s["draft"].setdefault("address", {k: v for k, v in problem["body"].items() if k != "city"}))]
            if problem["code"] in ("BAD_DATE", "BAD_SLOT"):
                s["draft"].pop("date", None), s["draft"].pop("slot", None)
                return [*out, *self._ask(conv, "ask_when", [])]
            return [*out, self._to_staff(conv, f"TMS refused {problem['action']}: {problem['code']}")]
        half_day = {k: s["draft"][k] for k in ("date",) if k in s["draft"] and not {"reattempt", "rto"} & set(saved)}
        s["draft"] = half_day
        if half_day:
            return [*out, *self._ask(conv, "ask_slot", [])]
        if not s["booked"] and "rto" not in saved:  # the fix is saved; the courier still needs a day
            return [*out, *self._ask(conv, "ask_when", [])]
        return out

    # ---------- small helpers ----------

    def _say(self, conv: dict, key: str, **values) -> str:
        ndr = conv["ndr"]
        item = ", ".join(i["name"] for i in ndr.get("items") or []) or "parcel"
        return say(key, conv["state"]["lang"], **{"brand": ndr.get("brand", ""), "item": item, "amount": ndr.get("cod_amount", ""), **values})

    def _context(self, conv: dict) -> str:
        s = conv["state"]
        waiting = [f"{p['action']} {p['body'].get('date', '')} {p['body'].get('slot', '')}".strip() for p in s["pending"]]
        return (f"delivery failed because {conv['ndr'].get('reason_code')}; today is {self.clock():%A %d %B}; our last question: "
                + (f"please confirm {', '.join(waiting)}, yes or no?" if waiting else str(s["asked"] or "none, everything is saved"))
                + (f"; already booked: {s['booked']['date']} {s['booked']['slot']}" if s["booked"] else ""))

    def _event(self, conv: dict, kind: str, detail: str, cost_usd: float = 0.0):
        self.store.add_event(conv, kind, detail, self.clock(), cost_usd)

    def _send(self, conv: dict, texts: list[str]) -> list[str]:
        texts = [t for t in texts if t]
        for t in texts:
            self.store.add_message(conv["id"], "agent", t, self.clock())
        self.store.save(conv, self.clock())
        return texts
