"""Plays the 300 sample conversations and compares what we save with the right answer.

Run:  python -m tests.eval_samples          (uses the AI if GROQ_API_KEY is set)
      python -m tests.eval_samples --rules  (backup rules only)
"""
import json
import os
import sys
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path

from dotenv import load_dotenv

from app.agent import IST, REMIND_AFTER, Agent
from app.db import Store, connect, events
from app.understand import find_lang
from tests.fake_tms import FakeTms

SAMPLES = Path(__file__).parent.parent / "pilot-pack/extracted/sample_conversations.jsonl"
NOW = datetime(2026, 12, 21, 9, 0, tzinfo=IST)  # a pretend Monday, so "day after tomorrow" is never a Sunday


def play(sample: dict, store: Store) -> tuple[list[str], list[tuple], float, list[str]]:
    """Returns what went wrong (empty = pass), what was saved, the AI cost and who read each message."""
    clock, tms, gold = [NOW], FakeTms(NOW.date()), sample["gold"]
    agent = Agent(store, tms_for=lambda conv: tms, clock=lambda: clock[0])
    ndr = {"awb": sample["conversation_id"], "brand": sample["brand"], "reason_code": sample["reason_code"], "attempt_no": 1,
           "courier_remark": "", "cod_amount": 499, "items": [{"name": "Kurta"}], "customer": {"name": "Kavya Sharma", "phone": "9000000000", "preferred_language": None},
           "address": {"line1": "108, Civil Lines", "city": sample["city"], "pincode": "400013"}}
    conv, sent = agent.start(ndr, source="eval")
    replies = [sent]
    for turn in sample["customer_turns"]:
        replies.append(agent.receive(conv["id"], turn))
    ticks = 0
    if not sample["customer_turns"]:
        for _ in range(4):
            clock[0] += REMIND_AFTER + timedelta(minutes=1)
            ticks += len(agent.tick(conv["id"]))
    status, wrong = store.get(conv["id"])["status"], []
    want = {
        "reattempt": lambda: [("reattempt", {"date": (NOW.date() + timedelta(days=gold["day_offset"])).isoformat(), "slot": gold["slot"]})],
        "address_update": lambda: [("address", {"line1": gold["line1"], "landmark": gold["landmark"], "city": sample["city"], "pincode": gold["pincode"]})],
        "prepaid": lambda: [("payment-mode", {"mode": "prepaid"})],
        "rto": lambda: [("rto", {"reason": "Customer does not want the order"})],
        "opt_out": lambda: [("opt-out", {})],
    }.get(gold["action"], lambda: [])()
    if tms.writes != want:
        wrong.append(f"saved {tms.writes}, wanted {want}")
    if gold["action"] == "no_reply" and (ticks != 1 or status != "no_reply"):
        wrong.append(f"{ticks} reminders, ended as {status}")
    if gold["action"] == "opt_out" and (status != "opted_out" or agent.receive(conv["id"], "hello?")):
        wrong.append("still talking after STOP")
    if gold["action"] == "close_politely" and (status != "closed" or "ndr-desk" not in replies[-1][0]):
        wrong.append("did not end politely")
    if gold.get("must_reject_pincode") and gold["must_reject_pincode"] not in replies[1][0]:
        wrong.append("bad pincode not refused")
    first_reply = replies[1][0] if len(replies) > 1 else ""
    if first_reply and sample["customer_turns"][0] != "STOP" and find_lang(first_reply) != sample["language"]:
        wrong.append(f"replied in {find_lang(first_reply)}: {first_reply}")
    log = store.rows(events, conv["id"])
    read_by = ["ai" if "by ai" in e["detail"] else "rules" for e in log if e["kind"] == "message_received" and "read by" in e["detail"]]
    return wrong, tms.writes, sum(e["cost_usd"] for e in log), read_by


def main() -> int:
    if "--rules" in sys.argv:
        os.environ.pop("GROQ_API_KEY", None)
    else:
        load_dotenv(".env", override=True)
    sys.stdout.reconfigure(encoding="utf-8")
    samples = [json.loads(line) for line in SAMPLES.open(encoding="utf-8")]
    store, right, total, cost, rescued, readers = Store(connect("sqlite://")), Counter(), Counter(), 0.0, 0, Counter()
    for sample in samples:
        wrong, writes, usd, read_by = play(sample, store)
        readers.update(read_by)
        action = sample["gold"]["action"]
        total[action] += 1
        right[action] += not wrong
        cost += usd
        rescued += any(w[0] in ("reattempt", "address", "payment-mode") for w in writes)
        if wrong:
            print(sample["conversation_id"], sample["customer_turns"], *wrong, sep="\n    ")
    for action in total:
        print(f"{action:16}{right[action]:4} / {total[action]}")
    print(f"{'all':16}{right.total():4} / {total.total()}   AI cost ${cost:.4f}, ${cost / max(rescued, 1):.6f} per rescued shipment")
    print(f"messages read by: {dict(readers)}")  # if the AI is on but it is never listed here, it is failing
    return right.total() != total.total()


if __name__ == "__main__":
    sys.exit(main())
