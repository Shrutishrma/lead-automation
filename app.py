import argparse
import json
import os
import re
import secrets
import sqlite3
import tempfile
import time
from collections import defaultdict, deque
from pathlib import Path
from threading import Lock
from typing import Literal
from uuid import UUID

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, Field

import crm
from qualify import PROMPTS, NormalizedEvent, load_dotenv, redact_text
from workflow import process_due, process_event

load_dotenv()
PROMPT_VERSION = os.getenv("LEAD_PROMPT_VERSION", "v3")
if PROMPT_VERSION not in PROMPTS:
    raise RuntimeError("LEAD_PROMPT_VERSION must be v1, v2 or v3")


def public_demo():
    return os.getenv("LEAD_PUBLIC_DEMO") == "1"


# A public deployment serves no API explorer.
app = FastAPI(title="Prewise Lead Automation", **({"docs_url": None, "redoc_url": None, "openapi_url": None} if public_demo() else {}))

MAX_BODY_BYTES = 16_384
SESSION_DIR = Path(tempfile.gettempdir()) / "prewise-demo"
SESSION_SECONDS = 3600
SYNTHETIC_EMAIL = re.compile(r"@(?:[\w-]+\.)*(?:test|example|example\.(?:com|org|net))$", re.I)
recent_requests = defaultdict(deque)  # In memory: the free deployment is a single process.
rate_lock = Lock()


@app.middleware("http")
async def limit_body(request, call_next):
    length = request.headers.get("content-length", "")
    if request.method == "POST" and not (length.isdigit() and int(length) <= MAX_BODY_BYTES):
        return JSONResponse({"detail": "Request body is missing its length or is too large"}, 413)
    return await call_next(request)


class ContactPayload(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    email: str | None = Field(default=None, max_length=254)
    phone: str | None = Field(default=None, max_length=40)


class InstagramPayload(ContactPayload):
    event_id: str = Field(min_length=1, max_length=160)
    sender_id: str | None = Field(default=None, max_length=180)
    message: str = Field(min_length=1, max_length=4000)
    kind: Literal["dm", "comment", "lead_form"] = "dm"


class WebsitePayload(ContactPayload):
    submission_id: str = Field(min_length=1, max_length=160)
    visitor_id: str | None = Field(default=None, max_length=180)
    enquiry: str = Field(min_length=1, max_length=4000)


def normalize_instagram(payload):
    return NormalizedEvent(
        source="instagram", event_id=payload.event_id, source_identity=payload.sender_id,
        message=payload.message, kind=payload.kind, email=payload.email, phone=payload.phone,
    )


def normalize_website(payload):
    return NormalizedEvent(
        source="website", event_id=payload.submission_id, source_identity=payload.visitor_id,
        message=payload.enquiry, email=payload.email, phone=payload.phone,
    )


def local_demo(request):
    """Lead details are for a demo opened on this machine. Production needs authentication."""
    return os.getenv("LEAD_DEMO_MODE") == "1" and request.client is not None and request.client.host in {"127.0.0.1", "::1"}


def check_rate(visitor):
    """Protect the model key: per visitor and overall per minute, and overall per day."""
    now = time.monotonic()
    limits = [(f"visitor:{visitor}", 8, 60), ("minute", 12, 60), ("day", int(os.getenv("LEAD_DAILY_LIMIT", "200")), 86400)]
    with rate_lock:
        for key, maximum, seconds in limits:
            log = recent_requests[key]
            while log and log[0] <= now - seconds:
                log.popleft()
            if len(log) >= maximum:
                raise HTTPException(429, "Demo request limit reached. Try again later.", headers={"Retry-After": str(seconds)})
        for key, _, _ in limits:
            recent_requests[key].append(now)


def session_db(session):
    """Each browser session gets its own temporary database, so visitors never share leads."""
    try:
        name = UUID(session).hex
    except ValueError:
        raise HTTPException(422, "X-Demo-Session must be a UUID") from None
    SESSION_DIR.mkdir(exist_ok=True)
    for old in SESSION_DIR.glob("*.db*"):
        if time.time() - old.stat().st_mtime > SESSION_SECONDS:
            old.unlink(missing_ok=True)
    return str(SESSION_DIR / f"{name}.db")


def authorize_webhook(x_webhook_secret: str | None = Header(default=None)):
    expected = os.getenv("LEAD_WEBHOOK_SECRET")
    if not expected and not public_demo():
        return
    if not expected or not secrets.compare_digest((x_webhook_secret or "").encode(), expected.encode()):
        raise HTTPException(401, "Webhook secret required")


def demo_qualification(qualification):
    qualification = qualification or {}
    return {
        field: value for field, value in qualification.items() if field not in {"email", "phone", "evidence", "name"}
    } | {"evidence": {
        field: redact_text(excerpt) for field, excerpt in qualification.get("evidence", {}).items()
        if field not in {"email", "phone", "name"}
    }}


def handle(event, include_qualification=False, db_path=None, *, demo_chat=False):
    if event.event_id.casefold().startswith("internal:"):
        raise HTTPException(422, "Reserved event ID")
    try:
        result = process_event(
            event, db_path=db_path or os.getenv("LEAD_DB_PATH", "lead.db"),
            prompt_version=PROMPT_VERSION, demo_chat=demo_chat,
        )
    except crm.EventConflict:
        raise HTTPException(409, "Event ID already used with a different payload") from None
    except (crm.EventBusy, crm.StorageUnavailable):
        raise HTTPException(503, "Event could not finish. Replay the same event ID.", headers={"Retry-After": "5"}) from None
    response = {key: result[key] for key in ("lead_id", "status", "decision", "actions", "usage", "duplicate")}
    if include_qualification:
        response["qualification"] = demo_qualification(result["qualification"])
    return response


@app.get("/health")
def health():
    return {"status": "ok", "model_configured": bool(os.getenv("GEMINI_API_KEY"))}


def require_demo(request: Request):
    if not (public_demo() or local_demo(request)):
        raise HTTPException(404)


@app.get("/", include_in_schema=False, dependencies=[Depends(require_demo)])
@app.get("/demo", include_in_schema=False, dependencies=[Depends(require_demo)])
def demo():
    return FileResponse(Path(__file__).with_name("demo.html"))


def handle_demo(event, request, session):
    if public_demo():
        if event.email and not SYNTHETIC_EMAIL.search(event.email):
            raise HTTPException(422, "Use a synthetic email ending in .test or example.com")
        if len(event.message) > 1000:
            raise HTTPException(422, "Demo messages are limited to 1000 characters")
    db_path = session_db(session)
    forwarded = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
    check_rate(forwarded or (request.client.host if request.client else "unknown"))
    return handle(event, True, db_path, demo_chat=True)


@app.get("/demo/history/{source}/{identity}", dependencies=[Depends(require_demo)])
def demo_history(source: Literal["instagram", "website"], identity: str, request: Request,
                 x_demo_session: str = Header()):
    try:
        history = crm.conversation(session_db(x_demo_session), source, identity)
    except sqlite3.Error:
        raise HTTPException(503, "Conversation history is temporarily unavailable") from None
    if history is None:
        raise HTTPException(404, "No conversation found in this session")
    qualification = history["qualification"] or {}
    if local_demo(request) and qualification.get("name"):
        history["lead_name"] = qualification["name"]
    history["qualification"] = demo_qualification(qualification)
    return JSONResponse(history, headers={"Cache-Control": "no-store"})


@app.post("/demo/instagram", dependencies=[Depends(require_demo)])
def instagram_demo(payload: InstagramPayload, request: Request, x_demo_session: str = Header()):
    return handle_demo(normalize_instagram(payload), request, x_demo_session)


@app.post("/demo/website", dependencies=[Depends(require_demo)])
def website_demo(payload: WebsitePayload, request: Request, x_demo_session: str = Header()):
    return handle_demo(normalize_website(payload), request, x_demo_session)


@app.post("/webhooks/instagram", dependencies=[Depends(authorize_webhook)])
def instagram_webhook(payload: InstagramPayload, request: Request, include_qualification: bool = False):
    return handle(normalize_instagram(payload), include_qualification and local_demo(request))


@app.post("/webhooks/website", dependencies=[Depends(authorize_webhook)])
def website_webhook(payload: WebsitePayload, request: Request, include_qualification: bool = False):
    return handle(normalize_website(payload), include_qualification and local_demo(request))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Process due lead clarification work")
    parser.add_argument("command", choices=["process-due"])
    parser.add_argument("--db", default=os.getenv("LEAD_DB_PATH", "lead.db"))
    parser.add_argument("--prompt-version", choices=PROMPTS, default=PROMPT_VERSION)
    args = parser.parse_args()
    print(json.dumps(process_due(db_path=args.db, prompt_version=args.prompt_version)))
