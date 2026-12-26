"""The website: chat page, staff screen, judges' test hooks and the alarm clock."""
import hashlib
import hmac
import logging
import os
import secrets
import threading
import time
from contextlib import asynccontextmanager
from datetime import date as Day, datetime
from pathlib import Path
from typing import Annotated, Literal

from dotenv import load_dotenv

load_dotenv(override=True)  # the project's .env wins over an old key saved in Windows. Online there is no .env

import httpx  # noqa: E402
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request, Response  # noqa: E402
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402
from pydantic import BaseModel, BeforeValidator, Field, StringConstraints  # noqa: E402
from sqlalchemy.exc import DataError  # noqa: E402

from . import tms, understand, voice  # noqa: E402
from .agent import IST, Agent  # noqa: E402
from .db import Store, connect, messages  # noqa: E402
from .replies import T, example, example_day  # noqa: E402
from .tms import Tms, TmsRejected, TmsUnavailable  # noqa: E402

logging.basicConfig(level=logging.INFO)
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger("ndr")

PAGES = Path(__file__).parent / "pages"
agent = Agent(Store(connect()))
OUR_KEY = os.getenv("TMS_API_KEY") or ""
WEBHOOK_PATH = hashlib.sha256(f"webhook:{OUR_KEY}".encode()).hexdigest()[:32]  # only the TMS is told this address
ROUND = 180  # seconds one visit from the timer may work. Vercel stops us at 300, and the last request to the TMS may take 75
tms.count = agent.store.take_turn  # all copies of the site share one request allowance


@asynccontextmanager
async def alarm_clock(_app):
    """On an ordinary computer: work every 20 seconds, and look for new failed deliveries every minute.

    On Vercel nothing runs between visits, so there a timer opens /api/tick instead (see vercel.json)."""
    stop = threading.Event()

    def repeat(seconds, job):
        while not stop.is_set():
            safely(job)
            stop.wait(seconds)

    if not os.getenv("VERCEL"):
        threading.Thread(target=repeat, args=(20, agent.tick_all), daemon=True).start()
        if polling():
            threading.Thread(target=repeat, args=(60, find_new), daemon=True).start()
    yield
    stop.set()


def polling() -> bool:
    return bool(OUR_KEY) and os.getenv("POLL_TMS", "1") == "1"


def safely(job, *args):
    """Background work: a problem is written down, and the next job still gets its turn."""
    try:
        job(*args)
    except (TmsUnavailable, TmsRejected) as e:
        log.warning("TMS problem, trying again later: %s", e)
    except Exception:
        log.exception("background job failed")


def look(until: float = float("inf")):
    """Read new failed deliveries, one copy of the site at a time. Whoever is busy looks again if we ask meanwhile."""
    store = agent.store
    store.set_fact("look", "yes")
    while store.fact("look") == "yes" and time.monotonic() < until:
        with store.lock("feed", wait=False) as ours:
            if not ours:
                return
            store.set_fact("look", "no")
            agent.poll(Tms(OUR_KEY), until)


def register_webhook():
    """Tell the TMS once where to report new failed deliveries. If it fails, the timer still finds them."""
    site = os.getenv("PUBLIC_URL") or os.getenv("RENDER_EXTERNAL_URL") or os.getenv("VERCEL_PROJECT_PRODUCTION_URL")
    if not site:
        return
    url = f"{site if '://' in site else 'https://' + site}".rstrip("/") + f"/webhooks/tms/{WEBHOOK_PATH}"
    with agent.store.lock("webhook", wait=False) as ours:
        if ours and agent.store.fact("webhook") != url:
            Tms(OUR_KEY, patience=20).webhook(url)
            agent.store.set_fact("webhook", url)


def find_new(until: float = float("inf")):
    safely(register_webhook)
    look(until)


app = FastAPI(title="Dellivery NDR Rescue", lifespan=alarm_clock, docs_url=None, redoc_url=None, openapi_url=None)


@app.middleware("http")
async def safe_headers(request, call_next):
    response = await call_next(request)
    response.headers.update({
        "Content-Security-Policy": "default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; frame-ancestors 'none'",
        "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer",
        # Fonts never change, so phones keep them. Styles are re-checked each time. Chats and staff data are never kept.
        "Cache-Control": "public, max-age=31536000" if request.url.path.endswith(".woff2") else "no-cache" if request.url.path.startswith("/static/") else "no-store"})
    return response


@app.exception_handler(DataError)
async def odd_input(_request, _error):
    """A web address with characters or numbers the database cannot hold."""
    return JSONResponse({"detail": "That is not valid."}, 400)


# Half an emoji or a NUL character cannot be stored. Cleaned, not refused, because the message may say STOP
Typed = Annotated[str, BeforeValidator(lambda s: s.encode("utf-8", "replace").decode().replace("\0", "") if isinstance(s, str) else s)]

app.mount("/static", StaticFiles(directory=PAGES / "static"))


@app.get("/health")
def health():
    """What to look at after putting the site online. Names of missing settings only, never what is in them."""
    needed = ["TMS_BASE_URL", "TMS_API_KEY", "GROQ_API_KEY", "STAFF_PASSWORD", "EVAL_HOOKS", *(["CRON_SECRET"] if os.getenv("VERCEL") else [])]
    return {"ok": True, "ai": understand.ai_state["last"] if os.getenv("GROQ_API_KEY") else "no key: word rules only",
            "clock": "Vercel timer" if os.getenv("VERCEL") else "own", "missing": [name for name in needed if not os.getenv(name)]}


@app.post("/webhooks/tms/{path}")
def tms_webhook(path: str):
    """The TMS says something is new. We don't trust or need the contents: we just look at the feed right away.

    The work is done before we answer, because Vercel may stop us afterwards."""
    if not secrets.compare_digest(path.encode(), WEBHOOK_PATH.encode()):
        raise HTTPException(404)
    safely(look, time.monotonic() + ROUND)
    return {"ok": True}


@app.get("/api/tick")
def tick(request: Request):
    """The timer's address: one round of retries, reminders and new failed deliveries. Closed unless CRON_SECRET is set."""
    secret = os.getenv("CRON_SECRET")
    if not secret or not secrets.compare_digest(request.headers.get("authorization", "").encode(), f"Bearer {secret}".encode()):
        raise HTTPException(401)
    until = time.monotonic() + ROUND
    safely(agent.tick_all, until)
    if polling():
        safely(find_new, until)
    return {"ok": True}


# ---------- customer chat ----------

class ChatMessage(BaseModel):
    text: Typed = Field(min_length=1, max_length=1000)


def _conversation(cid: str) -> dict:
    conv = agent.store.get(cid)
    if not conv:
        raise HTTPException(404, "No such conversation")
    return conv


def _messages(cid: str) -> list[dict]:
    return [{"sender": m["sender"], "text": m["text"], "at": m["at"].isoformat()} for m in agent.store.rows(messages, cid)]


@app.get("/chat/{cid}")
def chat_page(cid: str):
    return FileResponse(PAGES / "chat.html")


@app.get("/api/chat/{cid}")
def chat_read(cid: str):
    """The long random id in the link is what lets a customer in, so nothing here goes beyond their own chat."""
    conv = _conversation(cid)
    return {"brand": conv["brand"], "reason": conv["reason"], "stopped": conv["status"] == "opted_out", "lang": conv["state"]["lang"], "choices": agent.choices(conv),
            "booked": agent.booking(conv), "messages": _messages(cid), "voice": bool(os.getenv("MURF_API_KEY"))}


@app.post("/api/chat/{cid}")
def chat_send(cid: str, body: ChatMessage):
    conv = _conversation(cid)
    full = sum(m["sender"] == "customer" for m in agent.store.rows(messages, cid)) >= 60
    if full and (conv["status"] == "opted_out" or not understand.asks_to_stop(understand.clean(body.text))):  # a STOP always gets through
        raise HTTPException(429, "This chat is full. Please contact our team.")
    agent.receive(cid, body.text)
    return chat_read(cid)


@app.get("/api/chat/{cid}/voice/{n}")
def chat_voice(cid: str, n: int):
    """Message number n read aloud. Only our own automatic messages, so nobody can make us say, or pay for, other words."""
    conv, said = _conversation(cid), _messages(cid)
    if not os.getenv("MURF_API_KEY") or not 0 <= n < len(said) or said[n]["sender"] != "agent":
        raise HTTPException(404, "Nothing to play")
    day = 24 * 60 * 60
    if agent.store.take_turn(f"voice:{cid}", 40, day) or agent.store.take_turn("voice", 30, 60) or agent.store.take_turn("voice-day", 300, day):  # one chat, then all visitors together: it protects our Murf credit
        raise HTTPException(429, "Too many people are listening just now.")
    try:
        return Response(voice.speech(said[n]["text"], conv["state"]["lang"]), media_type="audio/mpeg")
    except httpx.HTTPError as e:
        log.warning("no voice from Murf: %s", getattr(getattr(e, "response", None), "status_code", type(e).__name__))
        raise HTTPException(503, "The voice is not available just now.")


# ---------- try it as a customer ----------

class Demo(BaseModel):
    reason: Literal["CUSTOMER_NOT_REACHABLE", "ADDRESS_ISSUE", "COD_NOT_READY", "FUTURE_DELIVERY_REQUESTED", "CUSTOMER_REFUSED"]
    language: Literal["en", "hinglish", "hi", "ta"]


@app.get("/")
def home():
    return FileResponse(PAGES / "home.html")


REASONS = Demo.model_fields["reason"].annotation.__args__


@app.get("/api/examples")
def examples():
    today = datetime.now(IST).date()
    return {"day": example_day(today).isoformat(), "chats": {reason: {lang: example(reason, lang, today) for lang in T["hello"]} for reason in REASONS}}


@app.post("/api/demo")
def demo(body: Demo):
    if agent.store.take_turn("demo", 6, 60):  # open to everyone, so keep it from using up our TMS requests
        raise HTTPException(429, "Too many demo chats just now. Please try again in a minute.")
    try:
        ndr = Tms(OUR_KEY, patience=8).new_test_case(body.reason, body.language)
    except (TmsUnavailable, TmsRejected):
        if cid := agent.reuse_demo(body.reason, body.language):
            return {"conversation_id": cid}
        raise HTTPException(503, "The practice TMS is not answering. Please try again.")
    return {"conversation_id": agent.contact(ndr, demo=True)}


# ---------- staff screen ----------

STAY_LOGGED_IN = 12 * 60 * 60  # seconds: one working day


class Login(BaseModel):
    password: Typed = Field(max_length=200)


def _pass_card(until: str) -> str:
    """What the browser keeps after a login: an end time, signed so nobody can make their own. A new password cancels every old one."""
    key = f"{os.getenv('STAFF_PASSWORD')}:{OUR_KEY}".encode()
    return f"{until}.{hmac.new(key, until.encode(), 'sha256').hexdigest()}"


def logged_in(request: Request) -> bool:
    card = request.cookies.get("staff", "")
    until = card.partition(".")[0]
    return bool(os.getenv("STAFF_PASSWORD")) and secrets.compare_digest(card.encode(), _pass_card(until).encode()) and int(until) > time.time()


def staff_only(request: Request):
    if not logged_in(request):
        raise HTTPException(401, "Please log in again.")


@app.get("/login")
def login_page(request: Request):
    return RedirectResponse("/ops", 303) if logged_in(request) else FileResponse(PAGES / "login.html")


@app.post("/api/login")
def login(body: Login, request: Request, response: Response):
    password = os.getenv("STAFF_PASSWORD") or ""
    if agent.store.take_turn("login", 10, 60):  # ponytail: one counter for everyone, so a guesser can also delay staff for a minute. Count per visitor if that happens
        raise HTTPException(429, "Too many wrong tries. Please wait a minute.")
    if not password or not secrets.compare_digest(body.password.encode(), password.encode()):
        raise HTTPException(401, "That password is not right. Please try again.")
    agent.store.forget_turns("login")
    https = request.headers.get("x-forwarded-proto", request.url.scheme) == "https"  # the host speaks https for us
    response.set_cookie("staff", _pass_card(str(int(time.time()) + STAY_LOGGED_IN)), max_age=STAY_LOGGED_IN, httponly=True, samesite="lax", secure=https)
    return {"ok": True}


@app.post("/api/logout")
def logout(response: Response):
    response.delete_cookie("staff")
    return {"ok": True}


ops = APIRouter(dependencies=[Depends(staff_only)])


class StaffAction(BaseModel):
    action: Literal["takeover", "release", "message", "book", "return"]
    text: Typed = Field("", max_length=1000)
    date: Day | None = None
    slot: Literal["", "morning", "afternoon", "evening"] = ""


@app.get("/ops")
def ops_page(request: Request):
    return FileResponse(PAGES / "ops.html") if logged_in(request) else RedirectResponse("/login", 303)


@ops.get("/api/ops/conversations")
def ops_list(source: Literal["pilot", "eval"] = "pilot", status: str = "", reason: str = "", lang: str = "", brand: str = "", search: str = "", offset: int = 0):
    rows = agent.store.search(limit=50, offset=max(0, offset), source=source, status=status, reason=reason, lang=lang, brand=brand, search=search.strip())
    return {"rows": rows, "numbers": agent.store.numbers(source), "brands": agent.store.brands()}


@ops.get("/api/ops/conversations/{cid}")
def ops_read(cid: str):
    conv = _conversation(cid)
    ndr = conv["ndr"]
    return {**{k: conv[k] for k in ("id", "awb", "status", "source", "lang", "reason", "brand", "customer", "phone")},
            "address": ndr.get("address"), "remark": ndr.get("courier_remark"), "attempt": ndr.get("attempt_no"), "amount": ndr.get("cod_amount"),
            "items": [i["name"] for i in ndr.get("items") or []], "booked": conv["state"]["booked"], "waiting": len(conv["state"]["outbox"]),
            "messages": _messages(cid),
            "timeline": [{"kind": e["kind"], "detail": e["detail"], "at": e["at"].isoformat()} for e in agent.store.timeline(conv["awb"])]}


@ops.post("/api/ops/conversations/{cid}")
def ops_act(cid: str, body: StaffAction):
    _conversation(cid)
    if body.action == "message" and not body.text.strip() or body.action == "book" and not (body.date and body.slot):
        raise HTTPException(422, "Something is missing.")
    if problem := agent.staff(cid, body.action, text=body.text.strip(), day=body.date.isoformat() if body.date else "", slot=body.slot):
        raise HTTPException(409, problem)
    return ops_read(cid)


app.include_router(ops)


# ---------- the judges' automated tests: off unless switched on ----------

class EvalStart(BaseModel):
    awb: str = Field(min_length=1, max_length=64, pattern=r"^[\w-]+$")
    tms_api_key: Annotated[str, StringConstraints(strip_whitespace=True, max_length=200, pattern=r"^[\x21-\x7e]+$")]


class EvalMessage(BaseModel):
    text: Typed = Field(max_length=4000)


def _shape(texts: list[str]) -> list[dict]:
    return [{"text": t} for t in texts]


if os.getenv("EVAL_HOOKS") == "1":

    @app.post("/api/eval/conversations")
    def eval_start(body: EvalStart):
        try:
            ndr = Tms(body.tms_api_key).ndr(body.awb)
        except TmsRejected as e:
            raise HTTPException(401 if e.status in (401, 403) else 502, f"TMS refused: {e.code}")
        except TmsUnavailable:
            raise HTTPException(503, "TMS is not answering, please try again")
        if not ndr:
            raise HTTPException(404, "No failed delivery with this AWB")
        conv, texts = agent.start(ndr, source="eval", tms_key=body.tms_api_key)
        return {"conversation_id": conv["id"], "messages": _shape(texts)}

    @app.post("/api/eval/conversations/{cid}/messages")
    def eval_message(cid: str, body: EvalMessage):
        if _conversation(cid)["source"] != "eval":
            raise HTTPException(404, "No such conversation")
        return {"messages": _shape(agent.receive(cid, body.text))}
