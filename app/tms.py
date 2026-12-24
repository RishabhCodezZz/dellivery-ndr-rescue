"""Messenger: the only file that talks to Dellivery's TMS.

It goes slowly (30 requests a minute per key), tries again when the TMS fails, and
sends every save with a fixed "unique number" so a repeat can never book twice.
"""
import hashlib
import os
import random
import threading
import time
import uuid
from collections import defaultdict, deque

import httpx

DEMO_NAME = "Demo Customer"
LIMIT, WINDOW = 28, 60.0  # the TMS allows 30; keep 2 spare for clock differences
_http = httpx.Client(timeout=10)
_calls: dict[str, deque] = defaultdict(deque)
_lock = threading.Lock()
_pincodes: dict[str, bool] = {}


def _count_here(name: str, limit: int, window: float) -> float:
    """Count one request if there is room. Gives 0, or how many seconds to wait."""
    with _lock:
        q, now = _calls[name], time.monotonic()
        while q and now - q[0] >= window:
            q.popleft()
        if len(q) < limit:
            q.append(now)
            return 0.0
        return window - (now - q[0])


count = _count_here  # the website puts the database's counter here, so that all its copies count together


class TmsUnavailable(Exception):
    """The TMS kept failing until we ran out of time. A save may or may not have landed."""


class TmsRejected(Exception):
    """The TMS understood and said no, for example BAD_DATE. Trying again won't help."""

    def __init__(self, status: int, code: str, message: str):
        super().__init__(f"{status} {code}: {message}")
        self.status, self.code = status, code


class Tms:
    def __init__(self, key: str, base_url: str | None = None, http=None, patience: float = 75):
        self.key = key
        self.base = (base_url or os.environ["TMS_BASE_URL"]).rstrip("/")
        self.http = http or _http
        self.patience = patience  # most seconds one request may take, retries included

    def _take_turn(self, deadline: float, spare: int):
        name = "tms:" + hashlib.sha256(self.key.encode()).hexdigest()[:16]  # the key itself is not written down again
        while wait := count(name, LIMIT - spare, WINDOW):
            wait += 0.05
            if time.monotonic() + wait > deadline:
                raise TmsUnavailable("no request allowance left")
            time.sleep(wait)

    def _call(self, method: str, path: str, body=None, idem: str | None = None, spare: int = 0, params=None, need: str = ""):
        if method == "POST" and not idem:
            raise ValueError("every save needs an idempotency key")
        headers = {"Authorization": f"Bearer {self.key}"}
        if idem:
            headers["Idempotency-Key"] = idem
        deadline, pause = time.monotonic() + self.patience, 0.4
        while True:
            self._take_turn(deadline, spare)
            wait = pause * random.uniform(0.7, 1.3)
            try:
                r = self.http.request(method, self.base + path, json=body, params=params, headers=headers)
                if r.status_code < 300:
                    out = r.json()
                    if need and not (isinstance(out, dict) and need in out):
                        raise ValueError("incomplete answer")
                    return out
                if r.status_code == 429:
                    wait = float(r.headers.get("Retry-After") or 5) + 0.5
                elif r.status_code < 500:
                    try:
                        err = r.json()["error"]
                    except (ValueError, KeyError, TypeError):
                        err = {}
                    raise TmsRejected(r.status_code, err.get("code", "UNKNOWN"), err.get("message", ""))
                why = f"HTTP {r.status_code}"
            except (httpx.TransportError, ValueError) as e:  # lost, late or garbled reply
                why = type(e).__name__
            if time.monotonic() + wait > deadline:
                raise TmsUnavailable(why)
            time.sleep(wait)
            pause = min(pause * 2, 8)

    # reading
    def ndr(self, awb: str) -> dict | None:
        rows = self._call("GET", "/v1/ndr", params={"awb": awb}, need="data")["data"]
        return rows[0] if rows else None

    def ndr_page(self, page: int, spare: int = 10) -> dict:
        """One page of open cases. `spare` leaves requests free so saves never wait for this."""
        return self._call("GET", "/v1/ndr", params={"status": "open", "page": page, "per_page": 50}, spare=spare, need="data")

    def shipment(self, awb: str) -> dict:
        return self._call("GET", f"/v1/shipments/{awb}", need="opted_out")

    def serviceable(self, pincode: str) -> bool:
        if pincode not in _pincodes:
            _pincodes[pincode] = bool(self._call("GET", f"/v1/pincodes/{pincode}", need="serviceable")["serviceable"])
        return _pincodes[pincode]

    # setting up
    def webhook(self, url: str):
        self._call("POST", "/v1/webhooks", body={"url": url}, idem=f"webhook-{uuid.uuid4().hex}")

    def new_test_case(self, reason: str, language: str) -> dict:
        body = {"reason_code": reason, "language": language, "customer_name": DEMO_NAME}
        return self._call("POST", "/v1/sandbox/ndr", body=body, idem=f"demo-{uuid.uuid4().hex}")

    # saving
    def write(self, awb: str, action: str, body: dict, idem: str) -> dict:
        """action: reattempt, address, payment-mode, rto or opt-out."""
        return self._call("POST", f"/v1/shipments/{awb}/{action}", body=body, idem=idem)
