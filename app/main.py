"""The website: chat page, staff screen, judges' test hooks and the alarm clock."""
import hashlib
import logging
import os
import secrets
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv

load_dotenv(override=True)  # the project's .env wins over an old key saved in Windows. On Render there is no .env

from fastapi import APIRouter, Depends, FastAPI, HTTPException  # noqa: E402
from fastapi.responses import FileResponse  # noqa: E402
from fastapi.security import HTTPBasic, HTTPBasicCredentials  # noqa: E402
from pydantic import BaseModel, Field  # noqa: E402

from . import understand  # noqa: E402
from .agent import Agent  # noqa: E402
from .db import Store, connect, events, messages  # noqa: E402
from .tms import Tms, TmsRejected, TmsUnavailable  # noqa: E402

logging.basicConfig(level=logging.INFO)
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger("ndr")

PAGES = Path(__file__).parent / "pages"
agent = Agent(Store(connect()))
OUR_KEY = os.getenv("TMS_API_KEY") or ""
WEBHOOK_PATH = hashlib.sha256(f"webhook:{OUR_KEY}".encode()).hexdigest()[:32]  # only the TMS is told this address
look_now = threading.Event()


@asynccontextmanager
async def alarm_clock(_app):
    """Every 20 seconds: retry unsaved fixes and send reminders. Every minute: look for new failed deliveries."""
    stop = threading.Event()

    def repeat(seconds, job, wake=None):
        while not stop.is_set():
            try:
                job()
            except (TmsUnavailable, TmsRejected) as e:
                log.warning("TMS problem, trying again later: %s", e)
            except Exception:
                log.exception("background job failed")
            if wake:
                wake.wait(seconds)
                wake.clear()
            else:
                stop.wait(seconds)

    threading.Thread(target=repeat, args=(20, agent.tick_all), daemon=True).start()
    if OUR_KEY and os.getenv("POLL_TMS", "1") == "1":
        api = Tms(OUR_KEY)
        if site := os.getenv("PUBLIC_URL") or os.getenv("RENDER_EXTERNAL_URL"):
            threading.Thread(target=register_webhook, args=(api, f"{site.rstrip('/')}/webhooks/tms/{WEBHOOK_PATH}"), daemon=True).start()
        threading.Thread(target=repeat, args=(60, lambda: agent.poll(api), look_now), daemon=True).start()
    yield
    stop.set()
    look_now.set()


def register_webhook(api: Tms, url: str):
    try:
        api.webhook(url)
    except (TmsUnavailable, TmsRejected) as e:
        log.warning("webhook not registered, polling still works: %s", e)


app = FastAPI(title="Dellivery NDR Rescue", lifespan=alarm_clock, docs_url=None, redoc_url=None, openapi_url=None)


@app.middleware("http")
async def safe_headers(request, call_next):
    response = await call_next(request)
    response.headers.update({
        "Content-Security-Policy": "default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; frame-ancestors 'none'",
        "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", "Cache-Control": "no-store"})
    return response


@app.get("/health")
def health():
    return {"ok": True, "ai": understand.ai_state["last"] if os.getenv("GROQ_API_KEY") else "no key: word rules only"}


@app.post("/webhooks/tms/{path}")
def tms_webhook(path: str):
    """The TMS says something is new. We don't trust or need the contents: we just look at the feed right away."""
    if not secrets.compare_digest(path.encode(), WEBHOOK_PATH.encode()):
        raise HTTPException(404)
    look_now.set()
    return {"ok": True}


# ---------- customer chat ----------

class ChatMessage(BaseModel):
    text: str = Field(min_length=1, max_length=1000)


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
    return {"brand": conv["brand"], "stopped": conv["status"] == "opted_out", "messages": _messages(cid)}


@app.post("/api/chat/{cid}")
def chat_send(cid: str, body: ChatMessage):
    _conversation(cid)
    if sum(m["sender"] == "customer" for m in agent.store.rows(messages, cid)) >= 60:
        raise HTTPException(429, "This chat is full. Please contact our team.")
    agent.receive(cid, body.text)
    return chat_read(cid)


# ---------- try it as a customer ----------

class Demo(BaseModel):
    reason: Literal["CUSTOMER_NOT_REACHABLE", "ADDRESS_ISSUE", "COD_NOT_READY", "FUTURE_DELIVERY_REQUESTED", "CUSTOMER_REFUSED"]
    language: Literal["en", "hinglish", "hi", "ta"]


_demos: list[float] = []


@app.get("/")
def home():
    return FileResponse(PAGES / "home.html")


@app.post("/api/demo")
def demo(body: Demo):
    now = time.monotonic()
    _demos[:] = [t for t in _demos if now - t < 60]
    if len(_demos) >= 6:  # open to everyone, so keep it from using up our TMS requests
        raise HTTPException(429, "Too many demo chats just now. Please try again in a minute.")
    _demos.append(now)
    try:
        ndr = Tms(OUR_KEY, patience=20).new_test_case(body.reason, body.language)
    except (TmsUnavailable, TmsRejected):
        raise HTTPException(503, "The practice TMS is not answering. Please try again.")
    return {"conversation_id": agent.contact(ndr, demo=True)}


# ---------- staff screen ----------

_basic = HTTPBasic()


def staff_only(who: HTTPBasicCredentials = Depends(_basic)):
    password = os.getenv("STAFF_PASSWORD") or ""
    if not password or not secrets.compare_digest(who.password.encode(), password.encode()):
        raise HTTPException(401, "Wrong password", {"WWW-Authenticate": "Basic"})


ops = APIRouter(dependencies=[Depends(staff_only)])


class StaffAction(BaseModel):
    action: Literal["takeover", "release", "message", "book", "return"]
    text: str = Field("", max_length=1000)
    date: str = Field("", pattern=r"^(\d{4}-\d\d-\d\d)?$")
    slot: Literal["", "morning", "afternoon", "evening"] = ""


@ops.get("/ops")
def ops_page():
    return FileResponse(PAGES / "ops.html")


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
            "timeline": [{"kind": e["kind"], "detail": e["detail"], "at": e["at"].isoformat()} for e in agent.store.rows(events, cid)]}


@ops.post("/api/ops/conversations/{cid}")
def ops_act(cid: str, body: StaffAction):
    _conversation(cid)
    if body.action == "message" and not body.text.strip() or body.action == "book" and not (body.date and body.slot):
        raise HTTPException(422, "Something is missing.")
    if problem := agent.staff(cid, body.action, text=body.text.strip(), day=body.date, slot=body.slot):
        raise HTTPException(409, problem)
    return ops_read(cid)


app.include_router(ops)


# ---------- the judges' automated tests: off unless switched on ----------

class EvalStart(BaseModel):
    awb: str = Field(min_length=1, max_length=64, pattern=r"^[\w-]+$")
    tms_api_key: str = Field(min_length=1, max_length=200)


class EvalMessage(BaseModel):
    text: str = Field(max_length=4000)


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
