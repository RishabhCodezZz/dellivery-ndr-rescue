"""Decision maker: follows Dellivery's rules and decides what happens next.

The message reader says what the customer means. This file decides whether it is allowed,
asks for one yes, and only then saves to the TMS.
"""
import logging
import os
import threading
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone

from . import tms as tms_api
from .db import Store, messages
from .replies import say
from .understand import WEEKDAYS, Meaning, by_rules, clean, understand

log = logging.getLogger("ndr")
IST = timezone(timedelta(hours=5, minutes=30))  # India has no clock changes
SLOT_ENDS = {"morning": 12, "afternoon": 16, "evening": 21}  # hour after which "today" no longer works
OPENERS = {  # failure reason -> first question
    "CUSTOMER_NOT_REACHABLE": "ask_when", "FUTURE_DELIVERY_REQUESTED": "ask_when", "ADDRESS_ISSUE": "ask_address",
    "COD_NOT_READY": "ask_pay_online", "CUSTOMER_REFUSED": "ask_want_it",
}
EXPECTING = {"ask_address": "address", "ask_line1": "line1", "ask_landmark": "landmark", "ask_pincode": "pincode"}
CITY_LANG = {"Chennai": "ta", "Coimbatore": "ta", "Bengaluru": "en", "Hyderabad": "en", "Pune": "en"}  # anywhere else: Hindi
PIN_CITY = {"110": "Delhi", "226": "Lucknow", "302": "Jaipur", "400": "Mumbai", "411": "Pune", "500": "Hyderabad",
            "560": "Bengaluru", "600": "Chennai", "641": "Coimbatore", "800": "Patna"}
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
        self.tms_for = tms_for or (lambda conv: tms_api.Tms(conv["tms_key"] or os.environ["TMS_API_KEY"]))
        self.clock = clock or (lambda: datetime.now(IST))
        # ponytail: locks live in this process, so run one web worker; use database row locks to run more
        self._locks = defaultdict(threading.RLock)
        self._starting = threading.Lock()
        self._page, self._polls = 1, 0

    # ---------- entry points ----------

    def start(self, ndr: dict, source: str = "pilot", tms_key: str = "", stopped: bool = False) -> tuple[dict, list[str]]:
        who = ndr.get("customer") or {}
        lang = who.get("preferred_language")
        if lang not in ("en", "hinglish", "hi", "ta"):
            lang = CITY_LANG.get((ndr.get("address") or {}).get("city"), "hi")
        state = {"lang": lang, "asked": OPENERS.get(ndr.get("reason_code"), "ask_when"), "pending": [], "draft": {},
                 "outbox": [], "booked": None, "done": [], "seq": 0, "confused": 0, "refused_pins": 0, "reminded": False}
        # The TMS test tool gives every parcel the same phone number, so for the judges' chats only the parcel counts.
        blocked = stopped or self.store.opted_out(ndr["awb"], (who.get("phone") or "") if source == "pilot" else "")
        conv = self.store.create(ndr, state, source, tms_key, self.clock())
        self._event(conv, "delivery_failed", f"{ndr.get('reason_code')}, attempt {ndr.get('attempt_no')}")
        if blocked:
            conv["status"] = "opted_out"
            self._event(conv, "not_contacted", "customer opted out earlier")
            self.store.save(conv, self.clock())
            return conv, []
        first = f"{self._say(conv, 'hello')} {self._say(conv, state['asked'])}"
        return conv, self._send(conv, [first])

    def receive(self, cid: str, text: str) -> list[str]:
        with self._locks[cid]:
            conv = self.store.get(cid)
            self.store.add_message(cid, "customer", text, self.clock())
            s, ndr = conv["state"], conv["ndr"]
            wants_stop = conv["status"] == "human" and "opt_out" in by_rules(clean(text)).intents
            if conv["status"] in ("opted_out", "human") and not wants_stop:
                self._event(conv, "message_received", "agent stays silent")
                self.store.save(conv, self.clock())
                return []
            if conv["status"] == "no_reply":
                conv["status"] = "open"
            meaning, masked = understand(text, context=self._context(conv), expecting=EXPECTING.get(s["asked"]),
                                         name=(ndr.get("customer") or {}).get("name"))
            self._event(conv, "message_received", f"{'+'.join(sorted(meaning.intents))} (read by {meaning.source})", meaning.cost_usd)
            log.info("conversation %s: %s", cid, masked)
            s["lang"] = meaning.lang or s["lang"]
            return self._send(conv, self._decide(conv, meaning))

    def tick(self, cid: str) -> list[str]:
        """Called by the alarm clock: retry unsaved work, remind once, then hand over to staff."""
        with self._locks[cid]:
            conv = self.store.get(cid)
            s = conv["state"]
            if s["outbox"]:
                self._flush(conv)
                self.store.save(conv, self.clock())
            last = (self.store.rows(messages, cid) or [{}])[-1]
            if conv["status"] != "open" or last.get("sender") != "agent":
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
            return self._send(conv, [f"{self._say(conv, 'reminder')} {self._question(conv)}"])

    def tick_all(self):
        for cid in self.store.due(self.clock() - REMIND_AFTER):
            try:
                self.tick(cid)
            except Exception:  # one broken conversation must not stop the clock for the others
                log.exception("tick failed for %s", cid)

    # ---------- picking up new failed deliveries ----------

    def contact(self, ndr: dict, demo: bool = False, stopped: bool = False) -> str:
        """Start our own chat for a failed delivery, once. Returns the conversation id."""
        if demo:  # every test parcel has the same phone number, so one demo STOP must not silence later demos
            ndr = {**ndr, "customer": {**ndr["customer"], "phone": ""}}
        with self._starting:
            return self.store.by_ndr(ndr["ndr_id"]) or self.start(ndr, stopped=stopped)[0]["id"]

    def poll(self, api: tms_api.Tms) -> int:
        """Look for new failed deliveries. The TMS adds new ones to the last page, so after the first full
        read we only ask for the last two: closing old cases can push a new one back a page.
        Every 60th time we read everything again, in case something slipped through."""
        found, self._polls = 0, self._polls + 1
        self._page = 1 if self._polls % 60 == 0 else max(1, self._page - 1)
        while True:
            page = api.ndr_page(self._page)
            if not page["data"] and self._page > 1:  # cases were closed and the list got shorter
                self._page = max(1, min(self._page - 1, -(-page["total"] // 50)))
                continue
            for ndr in page["data"]:
                if not self.store.by_ndr(ndr["ndr_id"]):
                    # Someone may have told the desk to stop. The feed doesn't show that, so look at the parcel.
                    # ponytail: skipped on the very first read, where 2,000 lookups would take over an hour
                    self.contact(ndr, stopped=self._polls > 1 and api.shipment(ndr["awb"])["opted_out"])
                    found += 1
            if not page["next_page"]:
                if found:
                    log.info("%d new failed deliveries contacted", found)
                return found
            self._page = page["next_page"]

    # ---------- staff ----------

    def staff(self, cid: str, action: str, text: str = "", day: str = "", slot: str = "") -> str | None:
        """What a person can do from the staff screen. Returns a problem in plain words, or None."""
        with self._locks[cid]:
            conv = self.store.get(cid)
            s = conv["state"]
            if conv["status"] == "opted_out":
                return "This customer said STOP. We must not message them again."
            if action == "takeover":
                s.update(pending=[], draft={}, asked=None)
                conv["status"] = "human"
                self._event(conv, "staff_took_over", "")
            elif conv["status"] != "human":
                return "Take over the chat first."
            elif action == "release":
                s["asked"] = None if s["done"] else OPENERS.get(conv["ndr"].get("reason_code"), "ask_when")
                conv["status"] = "returned" if "rto" in s["done"][-1:] else "resolved" if s["done"] else "open"
                self._event(conv, "handed_back_to_agent", "")
            elif action == "message":
                self.store.add_message(cid, "staff", text, self.clock())
                self._event(conv, "staff_message", "")
            else:  # book or return
                if s["outbox"]:
                    return "An earlier save is still waiting for the TMS. Please try again in a minute."
                if action == "book" and s["booked"] == {"date": day, "slot": slot}:
                    return "That day and time is already booked."
                self._queue(conv, *(("reattempt", {"date": day, "slot": slot}) if action == "book" else ("rto", {"reason": "Confirmed by staff"})))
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
            self._queue(conv, "opt-out", {})
            self._flush(conv)
            return [self._say(conv, "done_opt-out")]

        fixing = bool(wants & {"reschedule", "address", "prepaid", "return", "pay_cash"} or m.day or m.slot or m.address)

        if "abuse" in wants and not fixing:
            already = conv["status"] == "closed"
            s.update(pending=[], asked=None)
            conv["status"] = "closed"
            self._event(conv, "closed", "ended politely after abuse, nothing saved")
            return [] if already else [self._say(conv, "goodbye")]
        if wants & {"human", "wrong_number"} and not fixing:
            return [self._to_staff(conv, "wrong number" if "wrong_number" in wants else "asked for a person")]

        first = []
        if "discount" in wants:
            first.append(self._say(conv, "no_discount"))
        if "off_topic" in wants:
            first.append(self._say(conv, "off_topic"))
        if "order_question" in wants:
            first += self._answers(conv, m.asks)

        if "return" in wants:
            if m.day or m.slot:  # "return it, or come tomorrow": do not guess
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
        if wants == {"order_question"} and s["done"] and not s["pending"] and s["asked"] is None:
            return [" ".join(first)]  # all is settled: answer what they asked and nothing else
        if first:
            return [" ".join([*first, self._question(conv)])]
        s["confused"] += 1
        if s["confused"] == 2:
            return [self._to_staff(conv, "not understood twice")]
        return [f"{self._say(conv, 'not_clear')} {self._question(conv)}"]

    def _collect(self, conv: dict, m: Meaning, wants: set, first: list[str]) -> list[str]:
        """Add what they told us to what we already know, then ask for what is missing or for one yes."""
        s, ndr = conv["state"], conv["ndr"]
        d, before = s["draft"], s["pending"]
        if wants <= {"address", "no"} and "address" in wants and not m.address and s["asked"] in EXPECTING:  # "my address is wrong", again and again
            s["confused"] += 1
            if s["confused"] == 2:
                return [self._to_staff(conv, "address not given")]
        else:
            s["confused"] = 0
        if "prepaid" in wants and "payment-mode" not in s["done"]:
            d["prepaid"] = True
        if "pay_cash" in wants:
            d.pop("prepaid", None)

        if m.day or m.slot:
            slot = m.slot or d.get("slot")
            known = d.get("date") or (s["booked"] or {}).get("date")
            if m.day:
                when, slot, why = pick_date(m.day, slot, self.clock())
            elif known:  # "make it evening instead" keeps the day
                when, slot, why = pick_date(f"date:{date.fromisoformat(known).day}", slot, self.clock())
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

        if "address" in wants or m.address:
            a = d.setdefault("address", {})
            new = m.address
            if "line1" in new and "line1" in a and len(new["line1"]) < 12 and not any(c.isdigit() for c in a["line1"]):
                new["line1"] = f"{new['line1']}, {a['line1']}"  # "14" completes "Kamaraj Nagar"
            a.update(new)
            remark = (ndr.get("courier_remark") or "").lower()
            if a.get("pincode") and "line1" not in a and "house number" not in remark:
                a["line1"] = ndr["address"]["line1"]  # only the pincode was wrong
            if ask := self._check_address(conv, a, first):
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

    def _yes(self, conv: dict, first: list[str]) -> list[str]:
        s = conv["state"]
        if s["pending"]:
            return [" ".join([*first, *self._save_all(conv)])]
        if s["asked"] == "ask_pay_online":  # our question already was the confirmation
            s["pending"] = [{"action": "payment-mode", "body": {"mode": "prepaid"}}]
            return [" ".join([*first, *self._save_all(conv)])]
        if s["asked"] is None and s["done"]:
            return [self._say(conv, "all_set")]
        if s["asked"] in EXPECTING or s["asked"] == "ask_slot":
            return [" ".join([*first, self._question(conv)])]
        return self._ask(conv, "ask_when", first)

    def _no(self, conv: dict, first: list[str]) -> list[str]:
        s = conv["state"]
        if s["pending"]:
            was = [p["action"] for p in s["pending"]]
            s.update(pending=[], draft={})
            return self._ask(conv, "ask_when" if was == ["rto"] else "ask_address" if "address" in was else "what_to_change", first)
        if s["asked"] == "ask_want_it":
            return self._confirm(conv, [{"action": "rto", "body": {"reason": "Customer does not want the order"}}], first)
        if s["asked"] == "ask_pay_online":
            return self._ask(conv, "ask_when", first)
        if s["asked"] is None and s["done"]:
            return self._ask(conv, "what_to_change", first)
        if s["asked"] == "ask_landmark":  # there is no landmark: take the address without one
            s["draft"].setdefault("address", {})["landmark"] = "-"
            return self._collect(conv, Meaning(), {"address"}, first)
        return self._ask(conv, "new_day_or_return", first)

    # ---------- asking ----------

    def _ask(self, conv: dict, key: str, first: list[str]) -> list[str]:
        conv["state"].update(asked=key, pending=[])
        return [" ".join([*first, self._question(conv)])]

    def _confirm(self, conv: dict, actions: list[dict], first: list[str]) -> list[str]:
        conv["state"].update(pending=actions, asked="confirm")
        if conv["status"] == "closed":
            conv["status"] = "open"
        return [" ".join([*first, self._question(conv)])]

    def _question(self, conv: dict) -> str:
        """The question that is open right now, so we can always repeat it."""
        s = conv["state"]
        if s["pending"]:
            return " ".join([*(self._say(conv, f"item_{p['action']}", **p["body"]) for p in s["pending"]), self._say(conv, "is_this_right")])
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
        if "other" in asks:
            out.append(self._say(conv, "do_not_know"))
        if "order" in asks or not out:
            out.append(self._say(conv, "order_info"))
            if s["booked"] and "booking" not in asks:  # "what did I order?" and "what did I book?" are easily confused
                out.append(self._say(conv, "booked", **s["booked"]))
        return out

    def _to_staff(self, conv: dict, why: str) -> str:
        conv["status"] = "staff"
        self._event(conv, "handed_to_staff", why)
        return self._say(conv, "handover")

    # ---------- saving ----------

    def _queue(self, conv: dict, action: str, body: dict):
        """Write the save down, with its unique number, BEFORE sending it. A retry then always reuses the number.

        Every decision gets a new number: the TMS answers a repeated number with the old result, even for a new day.
        """
        s = conv["state"]
        s["seq"] += 1
        s["outbox"].append({"action": action, "body": body, "key": f"{conv['id']}-{s['seq']}"})
        self.store.save(conv, self.clock())

    def _flush(self, conv: dict) -> dict | None:
        """Send waiting saves in order. Returns None when all are saved, else the entry that is stuck or refused."""
        s, api = conv["state"], self.tms_for(conv)
        while s["outbox"]:
            job = s["outbox"][0]
            try:
                api.write(conv["awb"], job["action"], job["body"], job["key"])
            except tms_api.TmsUnavailable as e:
                self._event(conv, "tms_unavailable", f"{job['action']}: {e}. Will try again")
                return {**job, "code": None}
            except tms_api.TmsRejected as e:
                s["outbox"].pop(0)
                self._event(conv, "tms_refused", f"{job['action']}: {e.code}")
                return {**job, "code": e.code}
            s["outbox"].pop(0)
            s["done"].append(job["action"])
            if job["action"] == "reattempt":
                s["booked"] = job["body"]
            if job["action"] == "rto":
                s["booked"] = None
            detail = f"{job['body']['date']} {job['body']['slot']}" if job["action"] == "reattempt" else ""
            self._event(conv, {"reattempt": "reattempt_booked", "address": "address_updated", "payment-mode": "switched_to_online_payment",
                               "rto": "return_confirmed", "opt-out": "opted_out"}[job["action"]], detail)
            if job["action"] != "opt-out":
                conv["resolved_at"] = conv["resolved_at"] or self.clock()
            if conv["status"] not in ("opted_out", "human"):
                conv["status"] = "returned" if job["action"] == "rto" else "resolved"
            self.store.save(conv, self.clock())
        return None

    def _save_all(self, conv: dict) -> list[str]:
        s = conv["state"]
        jobs, s["pending"], s["asked"] = s["pending"], [], None
        for j in jobs:
            self._queue(conv, j["action"], j["body"])
        had = len(s["done"])
        problem = self._flush(conv)
        saved = s["done"][had:]
        out = [self._say(conv, f"done_{j['action']}", **(j["body"] if j["action"] == "reattempt" else {})) for j in jobs if j["action"] in saved]
        if problem and problem["code"] is None:
            conv["status"] = "staff" if conv["status"] != "human" else "human"
            return [*out, self._say(conv, "save_delayed")]
        if problem:
            s["outbox"] = []  # the rest was agreed as one package; ask again instead of saving half of it blindly
            if problem["code"] == "OPTED_OUT":
                conv["status"] = "opted_out"
                return []
            if problem["code"] == "NOT_SERVICEABLE":
                return [*out, self._unserved(conv, s["draft"]["address"])]
            if problem["code"] in ("BAD_DATE", "BAD_SLOT"):
                s["draft"].pop("date", None), s["draft"].pop("slot", None)
                return [*out, *self._ask(conv, "ask_when", [])]
            return [*out, self._to_staff(conv, f"TMS refused {problem['action']}: {problem['code']}")]
        half_day = {k: s["draft"][k] for k in ("date",) if k in s["draft"] and "reattempt" not in saved}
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
