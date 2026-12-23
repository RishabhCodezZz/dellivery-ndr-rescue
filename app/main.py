"""The website: receives messages and sends back replies."""
import logging
import os
import threading
from contextlib import asynccontextmanager

from dotenv import load_dotenv

load_dotenv()

from fastapi import FastAPI, HTTPException  # noqa: E402
from pydantic import BaseModel, Field  # noqa: E402

from .agent import Agent  # noqa: E402
from .db import Store, connect  # noqa: E402
from .tms import Tms, TmsRejected, TmsUnavailable  # noqa: E402

logging.basicConfig(level=logging.INFO)
logging.getLogger("httpx").setLevel(logging.WARNING)

agent = Agent(Store(connect()))


@asynccontextmanager
async def alarm_clock(_app):
    """Every 20 seconds: retry unsaved fixes, send reminders, hand silent customers to staff."""
    stop = threading.Event()

    def run():
        while not stop.wait(20):
            try:
                agent.tick_all()
            except Exception:
                logging.getLogger("ndr").exception("alarm clock")

    threading.Thread(target=run, daemon=True).start()
    yield
    stop.set()


app = FastAPI(title="Dellivery NDR Rescue", lifespan=alarm_clock)


@app.get("/health")
def health():
    return {"ok": True}


class StartChat(BaseModel):
    awb: str = Field(min_length=1, max_length=64, pattern=r"^[\w-]+$")
    tms_api_key: str = Field(min_length=1, max_length=200)


class ChatMessage(BaseModel):
    text: str = Field(max_length=4000)


def _shape(texts: list[str]) -> list[dict]:
    return [{"text": t} for t in texts]


if os.getenv("EVAL_HOOKS") == "1":  # the judges' automated tests; off unless switched on

    @app.post("/api/eval/conversations")
    def eval_start(body: StartChat):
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
    def eval_message(cid: str, body: ChatMessage):
        conv = agent.store.get(cid)
        if not conv or conv["source"] != "eval":
            raise HTTPException(404, "No such conversation")
        return {"messages": _shape(agent.receive(cid, body.text))}
