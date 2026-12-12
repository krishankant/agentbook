"""The web service: the same agent, behind HTTP (chapter 23).

One request is one turn of a conversation. The reply streams back as
server-sent events: first the session id, then one event per tool step, then
the answer, then "done". Each event is one line of JSON, so nothing the model
writes (a newline, "data:", HTML) can start a new event or become markup.

Who is asking comes from a signed cookie, never from the conversation: a
customer who signed in with an emailed code, or an anonymous visitor with an
identity of their own. Every conversation is stored under that identity.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import queue
import re
import secrets
import threading
import time
from contextlib import asynccontextmanager
from dataclasses import replace
from collections.abc import Callable, Iterator
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, StreamingResponse
from typing import Literal

from pydantic import BaseModel, Field

from kestrel.config import Settings, load_settings, make_model
from kestrel.knowledge.citations import check_citations, retrieved_ids, strip_citations
from kestrel.knowledge.keyword import Retriever
from kestrel.models.base import ChatModel, ModelUnavailable
from kestrel.hooks import Hooks
from opentelemetry.trace import SpanKind

from kestrel.gateway import BudgetExhausted, GatewayModel, Prices, SpendMeter
from kestrel.limits import TokenBucket, client_ip
from kestrel.telemetry import log_event, setup_telemetry
from kestrel.resilience import RetryingModel
from kestrel.security.approval import PendingActions
from kestrel.shop import Shop
from kestrel.storage import SessionCorrupt, Store, open_store
from kestrel.types import ToolCall, ToolResult
from kestrel.web.auth import COOKIE, COOKIE_SECONDS, Codes, log_outbox, read_cookie, sign

HERE = Path(__file__).parent
SESSION_ID = re.compile(r"^s-[0-9a-f]{8,32}$")
MAX_MESSAGE = 4000      # characters in one message
MAX_TURNS = 30          # customer turns in one conversation
REQUEST_SECONDS = 45.0  # the agent's time limit; Cloud Run's request timeout (60 s) is longer
PROMPT = "system@v4"

# The page may load its own script, style and images and talk to its own server. Nothing else:
# no inline script, and no image from another site (an image URL is a way to send data out).
CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self'; "
       "base-uri 'none'; form-action 'self'; frame-ancestors 'none'")

BUDGET = "Sorry — the assistant has reached today's limit. Please try again tomorrow."
UNAVAILABLE = "Sorry — the assistant is unavailable right now. Please try again in a few minutes."
FAILED = "Sorry — something went wrong on our side. Please try again."
UNFINISHED = "Sorry — I couldn't finish that. Please try again, or ask for a person."
TOO_LONG = "This conversation is getting long. Please start a new conversation."
CORRUPT = "This conversation can't be opened. Please start a new conversation."
SENT = "If that email belongs to a Kestrel account, we've sent it a 6-digit code. It works for 10 minutes."
ANON = "anon:"  # the identity prefix of a visitor who hasn't signed in

log = logging.getLogger("kestrel.web")


class ChatIn(BaseModel):
    session_id: str | None = None
    message: str


class FeedbackIn(BaseModel):  # chapter 29: a thumbs up or down on one answer
    session_id: str
    turn: int = Field(ge=0)          # which answer in the conversation, from 0
    rating: Literal["up", "down"]
    note: str | None = Field(default=None, max_length=500)


class EmailIn(BaseModel):
    email: str


class CodeIn(BaseModel):
    email: str
    code: str


def create_app(settings: Settings | None = None, model_factory: Callable[[], ChatModel] | None = None,
               store: Store | None = None, clock: Callable[[], float] = time.monotonic,
               now: Callable[[], float] = time.time,
               outbox: Callable[[str, str], None] = log_outbox, tracer=None) -> FastAPI:
    from kestrel.cli import build_agent, make_retriever  # the CLI's wiring, shared

    settings = settings or load_settings()
    store = store or open_store(settings)
    shop = Shop.load()
    if settings.session_secret:
        secret = settings.session_secret.encode()
    else:  # fine on a laptop; production refuses to start without one (chapter 24)
        log.warning("KESTREL_SESSION_SECRET is not set: using a random one; sign-ins end when the server stops")
        secret = secrets.token_bytes(32)
    codes = Codes(store, secret, {c["email"] for c in shop.customers}, now=now, outbox=outbox)
    pending = PendingActions(store, shop)
    # One RetryingModel per request: its deadline covers every retry in that request.
    model_factory = model_factory or (lambda: RetryingModel(make_model(settings), deadline=REQUEST_SECONDS))
    # Chapter 26: every model call goes through the gateway, which counts what it cost and stops
    # at the daily cap. It sits outside the retries, so the cap is checked once per call.
    meter = SpendMeter(store)
    prices = Prices(settings.price_in or 0.0, settings.price_out or 0.0)
    fallback = (make_model(replace(settings, model=settings.fallback_model))
                if settings.fallback_model else None)
    raw_model_factory = model_factory
    if settings.fault != "none":  # chapter 29's game day; production allows it only on a gameday revision
        from kestrel.ops.faults import FaultyModel

        unfaulty = raw_model_factory
        raw_model_factory = lambda: FaultyModel(unfaulty(), settings.fault)  # noqa: E731
    model_factory = lambda: GatewayModel(raw_model_factory(), meter, prices,  # noqa: E731
                                         settings.daily_cap_usd, fallback=fallback)
    bucket = TokenBucket(settings.rate_per_min, settings.rate_burst, clock)
    auth_bucket = TokenBucket(settings.rate_per_min, settings.rate_burst, clock)  # sign-in has its own budget

    def limit_sign_in(request: Request) -> None:
        """Final review: guessing codes, or flooding the outbox, costs one address its turn like chatting does."""
        ip = client_ip(request.headers.get("x-forwarded-for"), request.client.host if request.client else "")
        wait = auth_bucket.take("ip:" + ip)
        if wait:
            log_event("rate_limited", severity="WARNING", status=429)
            raise HTTPException(429, "Too many sign-in attempts. Please wait a moment.",
                                headers={"Retry-After": str(math.ceil(wait))})
    tracer = tracer or setup_telemetry(settings)  # chapter 27: KESTREL_TRACE=off sends spans nowhere
    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        # Chapter 28: warm the instance before it takes traffic. Building the retriever is quick;
        # the models load on the first search (chapter 27's cold trace), so run one search here.
        # Uvicorn opens the port only after this, and Cloud Run waits for the port.
        if settings.warm:
            with tracer.start_as_current_span("warm"):
                shared_retriever().search("returns policy", k=1)
                model_factory()  # chapter 29: imports the provider's library, which the first chat paid for
        yield

    app = FastAPI(title="Kestrel", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)

    retriever: list[Retriever] = []
    lock = threading.Lock()

    def shared_retriever() -> Retriever:
        """Built on first use and kept: loading the embedding models takes seconds."""
        with lock:
            if not retriever:
                # A span of its own: on a new instance this load is most of the first answer's wait.
                with tracer.start_as_current_span("retriever.load"):
                    retriever.append(make_retriever(settings))
            return retriever[0]

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers["Content-Security-Policy"] = CSP
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        return response

    @app.get("/")
    def page() -> FileResponse:
        return FileResponse(HERE / "page.html", media_type="text/html")

    @app.get("/page.js")
    def page_js() -> FileResponse:
        return FileResponse(HERE / "page.js", media_type="text/javascript")

    @app.get("/page.css")
    def page_css() -> FileResponse:
        return FileResponse(HERE / "page.css", media_type="text/css")

    def set_identity(response: Response, subject: str) -> None:
        response.set_cookie(COOKIE, sign(subject, secret, now()), max_age=COOKIE_SECONDS, httponly=True,
                            samesite="lax", secure=not settings.dev, path="/")

    def identity(request: Request, response: Response | None = None) -> str:
        """Who is asking: from the signed cookie. No cookie: a new anonymous identity (set on `response`).
        A cookie that is forged, changed or expired is refused, never treated as anyone."""
        raw = request.cookies.get(COOKIE)
        if raw is None:
            subject = ANON + secrets.token_hex(12)
            if response is not None:
                set_identity(response, subject)
            return subject
        subject = read_cookie(raw, secret, now())
        if subject is None:
            raise HTTPException(401, "Your sign-in has expired. Please sign in again.",
                                headers={"Set-Cookie": f"{COOKIE}=; Max-Age=0; Path=/"})
        return subject

    def customer_of(subject: str) -> str | None:
        return None if subject.startswith(ANON) else subject

    def checked_session(session_id: str) -> str:
        if not SESSION_ID.match(session_id):
            raise HTTPException(422, "That is not a session id.")
        return session_id

    @app.post("/auth/start")
    def auth_start(body: EmailIn, request: Request) -> dict:
        limit_sign_in(request)
        codes.issue(body.email)  # the same answer whether or not the email has an account
        return {"message": SENT}

    @app.post("/auth/verify")
    def auth_verify(body: CodeIn, response: Response, request: Request) -> dict:
        limit_sign_in(request)
        email = codes.verify(body.email, body.code)
        if email is None:
            raise HTTPException(401, "That code is wrong or has expired. Ask for a new one.")
        set_identity(response, email)
        return {"email": email}

    @app.post("/auth/logout")
    def auth_logout(response: Response) -> dict:
        response.delete_cookie(COOKIE, path="/")
        return {"ok": True}

    @app.get("/me")
    def me(request: Request) -> dict:
        raw = request.cookies.get(COOKIE)
        subject = read_cookie(raw, secret, now()) if raw else None
        return {"email": customer_of(subject) if subject else None}

    @app.get("/history")
    def history(session_id: str, request: Request) -> dict:
        """The conversation's text, for the page to redraw. Someone else's id gives an empty list."""
        owner = identity(request)
        messages = store.load_session(owner, checked_session(session_id))
        return {"messages": [{"role": m.role, "text": m.text} for m in messages if m.text]}

    @app.post("/actions/{action_id}/confirm")
    def confirm(action_id: str, request: Request) -> dict:
        done = pending.confirm(action_id, identity(request))
        if done is None:  # no such action, or not this customer's: the same answer
            raise HTTPException(404, "No such action.")
        return done

    @app.post("/actions/{action_id}/cancel")
    def cancel(action_id: str, request: Request) -> dict:
        done = pending.cancel(action_id, identity(request))
        if done is None:
            raise HTTPException(404, "No such action.")
        return done

    @app.get("/health")  # Cloud Run answers paths ending in "z" itself, so /healthz never arrives there
    @app.get("/healthz")
    def healthz() -> dict:
        return {"ok": True, "version": settings.version, "prompt": PROMPT, "model": settings.model}

    @app.post("/feedback")
    def feedback(body: FeedbackIn, request: Request) -> dict:
        """A rating for one of your own answers. Anyone else's conversation is simply not found."""
        owner = identity(request)
        session_id = checked_session(body.session_id)
        answers = [m for m in store.load_session(owner, session_id) if m.role == "assistant" and m.text]
        if body.turn >= len(answers):
            raise HTTPException(404, "There's no such answer in your conversation.")
        owner_hash = hashlib.sha256(owner.encode()).hexdigest()[:16]
        store.put_record("feedback", f"{owner_hash}:{session_id}:{body.turn}",
                         {"owner": owner, "session_id": session_id, "turn": body.turn, "rating": body.rating,
                          "note": body.note or "", "at": now()})
        # The note can hold anything the customer typed, so it stays in the store, out of the logs.
        log_event("feedback", session_hash=hashlib.sha256(session_id.encode()).hexdigest()[:16],
                  rating=body.rating, status=200)
        return {"ok": True}

    @app.post("/chat")
    def chat(body: ChatIn, request: Request) -> StreamingResponse:
        if len(body.message) > MAX_MESSAGE:
            raise HTTPException(413, f"A message can be at most {MAX_MESSAGE} characters.")
        if not body.message.strip():
            raise HTTPException(422, "The message is empty.")
        session_id = checked_session(body.session_id or "s-" + secrets.token_hex(8))
        cookie = Response()  # collects a new visitor's cookie before the stream starts
        owner = identity(request, cookie)
        customer = customer_of(owner)
        # Signed-in customers are limited by who they are. A new anonymous cookie costs nothing to
        # get, so anonymous visitors are limited by their address instead.
        key = customer or "ip:" + client_ip(request.headers.get("x-forwarded-for"),
                                             request.client.host if request.client else "")
        wait = bucket.take(key)
        if wait:
            log_event("rate_limited", severity="WARNING", status=429)
            raise HTTPException(429, "You're sending messages too quickly. Please wait a moment.",
                                headers={"Retry-After": str(math.ceil(wait))})

        # Chapter 27: a short, one-way stand-in for the session id, to group a conversation's log
        # lines without putting the id itself (which unlocks the conversation) in the logs.
        session_hash = hashlib.sha256(session_id.encode()).hexdigest()[:16]

        def turn(emit: Callable[[dict], None]) -> None:
            """The whole turn as one trace, ending in one log line about it."""
            started = time.monotonic()
            with tracer.start_as_current_span("http /chat", kind=SpanKind.SERVER,
                                              attributes={"http.route": "/chat",
                                                          "kestrel.session_hash": session_hash}) as span:
                fields = answer(emit)
                span.set_attribute("kestrel.stopped", fields["stopped"])
                log_event("chat", severity="INFO" if fields["stopped"] == "done" else "WARNING",
                          session_hash=session_hash, status=200,
                          latency_ms=round((time.monotonic() - started) * 1000), **fields)

        def answer(emit: Callable[[dict], None]) -> dict:
            try:
                with tracer.start_as_current_span("store.load_session"):
                    history = store.load_session(owner, session_id)
            except SessionCorrupt:
                log.exception("session %s cannot be read", session_id)
                emit({"type": "error", "text": CORRUPT})
                emit({"type": "done", "stopped": "corrupt"})
                return {"stopped": "corrupt"}
            if sum(1 for m in history if m.role == "user" and m.text) >= MAX_TURNS:
                emit({"type": "error", "text": TOO_LONG})
                emit({"type": "done", "stopped": "too_long"})
                return {"stopped": "too_long"}

            names: dict[str, str] = {}  # tool call id -> tool name, to label each result

            def on_step(kind: str, data: object) -> None:
                # The tool's name only: its arguments and results can hold order ids and emails.
                if kind == "call" and isinstance(data, ToolCall):
                    names[data.id] = data.name
                    emit({"type": "step", "kind": "call", "tool": data.name})
                elif kind == "result" and isinstance(data, ToolResult):
                    emit({"type": "step", "kind": "result", "tool": names.get(data.tool_call_id, "")})

            hooks = Hooks()
            hooks.before_tool.append(pending.hook(owner, customer, session_id, emit))
            with tracer.start_as_current_span("agent.build"):  # chapter 29: 1.9 s on a fresh instance
                agent = build_agent(model_factory(), store, session_id, hooks=hooks, settings=settings,
                                    customer=customer, retriever=shared_retriever(), on_step=on_step)
            agent.max_seconds = REQUEST_SECONDS
            agent.clock = clock
            agent.tracer = tracer
            try:
                result = agent.run(body.message, history)
            except BudgetExhausted:  # the chat log line says stopped=budget, at WARNING
                emit({"type": "error", "text": BUDGET})
                emit({"type": "done", "stopped": "budget"})
                return {"stopped": "budget"}
            except ModelUnavailable:
                log.exception("model unavailable")  # the setup problem goes to the operator's log
                emit({"type": "error", "text": UNAVAILABLE})
                emit({"type": "done", "stopped": "unavailable"})
                return {"stopped": "unavailable"}
            with tracer.start_as_current_span("store.save_session"):
                store.save_session(owner, session_id, result.messages)  # saved even if the customer has left
            if result.guard:  # chapter 29: an answer the guard had to change is worth a person's look
                turn = sum(1 for m in result.messages if m.role == "assistant" and m.text) - 1
                owner_hash = hashlib.sha256(owner.encode()).hexdigest()[:16]
                store.put_record("flagged", f"{owner_hash}:{session_id}:{max(turn, 0)}",
                                 {"owner": owner, "session_id": session_id, "turn": max(turn, 0), "at": now(),
                                  "kinds": sorted({g.split()[1] for g in result.guard if len(g.split()) > 1})})
            text = result.text
            check = check_citations(text, retrieved_ids(result.messages))
            if check.unknown:  # never show a citation to a passage nobody retrieved
                text = strip_citations(text, check.unknown)
            emit({"type": "answer", "text": text or UNFINISHED,
                  "citations": [c for c in check.cited if c not in check.unknown]})
            emit({"type": "done", "stopped": result.stopped})
            return {"stopped": result.stopped, "steps": result.steps,
                    "tokens_in": result.usage.input_tokens, "tokens_out": result.usage.output_tokens,
                    "cost_usd": round(prices.cost(result.usage), 6), "guard": len(result.guard),
                    "citations_ok": not check.unknown}

        response = StreamingResponse(_stream(session_id, turn), media_type="text/event-stream",
                                     headers={"Cache-Control": "no-store"})
        for value in cookie.headers.getlist("set-cookie"):
            response.headers.append("set-cookie", value)
        return response

    return app


def _stream(session_id: str, turn: Callable[[Callable[[dict], None]], None]) -> Iterator[str]:
    """Run the turn in a worker thread and pass on its events as they happen."""
    events: queue.Queue[dict | None] = queue.Queue()

    def work() -> None:
        try:
            turn(events.put)
        except Exception:
            log.exception("turn failed")
            events.put({"type": "error", "text": FAILED})
            events.put({"type": "done", "stopped": "error"})
        finally:
            events.put(None)

    # The worker is not tied to this connection: if the customer closes the page,
    # the turn still finishes and the conversation is still saved.
    threading.Thread(target=work, daemon=True).start()
    yield _sse({"type": "session", "id": session_id})
    while (event := events.get()) is not None:
        yield _sse(event)


def _sse(event: dict) -> str:
    return f"data: {json.dumps(event)}\n\n"
