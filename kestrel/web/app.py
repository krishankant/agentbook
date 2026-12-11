"""The web service: the same agent, behind HTTP (chapter 23).

One request is one turn of a conversation. The reply streams back as
server-sent events: first the session id, then one event per tool step, then
the answer, then "done". Each event is one line of JSON, so nothing the model
writes (a newline, "data:", HTML) can start a new event or become markup.
"""

from __future__ import annotations

import json
import logging
import queue
import re
import secrets
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel

from kestrel.config import Settings, load_settings, make_model
from kestrel.knowledge.citations import check_citations, retrieved_ids, strip_citations
from kestrel.knowledge.keyword import Retriever
from kestrel.models.base import ChatModel, ModelUnavailable
from kestrel.resilience import RetryingModel
from kestrel.storage import SessionCorrupt, SQLiteStore, Store
from kestrel.types import ToolCall, ToolResult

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

UNAVAILABLE = "Sorry — the assistant is unavailable right now. Please try again in a few minutes."
FAILED = "Sorry — something went wrong on our side. Please try again."
UNFINISHED = "Sorry — I couldn't finish that. Please try again, or ask for a person."
TOO_LONG = "This conversation is getting long. Please start a new conversation."
CORRUPT = "This conversation can't be opened. Please start a new conversation."

log = logging.getLogger("kestrel.web")


class ChatIn(BaseModel):
    session_id: str | None = None
    message: str


def create_app(settings: Settings | None = None, model_factory: Callable[[], ChatModel] | None = None,
               store: Store | None = None, clock: Callable[[], float] = time.monotonic) -> FastAPI:
    from kestrel.cli import build_agent, make_retriever  # the CLI's wiring, shared

    settings = settings or load_settings()
    store = store or SQLiteStore(settings.db_path)
    # One RetryingModel per request: its deadline covers every retry in that request.
    model_factory = model_factory or (lambda: RetryingModel(make_model(settings), deadline=REQUEST_SECONDS))
    app = FastAPI(title="Kestrel", docs_url=None, redoc_url=None, openapi_url=None)

    retriever: list[Retriever] = []
    lock = threading.Lock()

    def shared_retriever() -> Retriever:
        """Built on first use and kept: loading the embedding models takes seconds."""
        with lock:
            if not retriever:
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

    @app.get("/healthz")
    def healthz() -> dict:
        return {"ok": True, "version": settings.version, "prompt": PROMPT}

    @app.post("/chat")
    def chat(body: ChatIn) -> StreamingResponse:
        if len(body.message) > MAX_MESSAGE:
            raise HTTPException(413, f"A message can be at most {MAX_MESSAGE} characters.")
        if not body.message.strip():
            raise HTTPException(422, "The message is empty.")
        session_id = body.session_id or "s-" + secrets.token_hex(8)
        if not SESSION_ID.match(session_id):
            raise HTTPException(422, "That is not a session id.")

        def turn(emit: Callable[[dict], None]) -> None:
            try:
                history = store.load_session(session_id)
            except SessionCorrupt:
                log.exception("session %s cannot be read", session_id)
                emit({"type": "error", "text": CORRUPT})
                emit({"type": "done", "stopped": "corrupt"})
                return
            if sum(1 for m in history if m.role == "user" and m.text) >= MAX_TURNS:
                emit({"type": "error", "text": TOO_LONG})
                emit({"type": "done", "stopped": "too_long"})
                return

            names: dict[str, str] = {}  # tool call id -> tool name, to label each result

            def on_step(kind: str, data: object) -> None:
                # The tool's name only: its arguments and results can hold order ids and emails.
                if kind == "call" and isinstance(data, ToolCall):
                    names[data.id] = data.name
                    emit({"type": "step", "kind": "call", "tool": data.name})
                elif kind == "result" and isinstance(data, ToolResult):
                    emit({"type": "step", "kind": "result", "tool": names.get(data.tool_call_id, "")})

            agent = build_agent(model_factory(), store, session_id, settings=settings,
                                retriever=shared_retriever(), on_step=on_step)
            agent.max_seconds = REQUEST_SECONDS
            agent.clock = clock
            try:
                result = agent.run(body.message, history)
            except ModelUnavailable:
                log.exception("model unavailable")  # the setup problem goes to the operator's log
                emit({"type": "error", "text": UNAVAILABLE})
                emit({"type": "done", "stopped": "unavailable"})
                return
            store.save_session(session_id, result.messages)  # saved even if the customer has left
            text = result.text
            check = check_citations(text, retrieved_ids(result.messages))
            if check.unknown:  # never show a citation to a passage nobody retrieved
                text = strip_citations(text, check.unknown)
            emit({"type": "answer", "text": text or UNFINISHED,
                  "citations": [c for c in check.cited if c not in check.unknown]})
            emit({"type": "done", "stopped": result.stopped})

        return StreamingResponse(_stream(session_id, turn), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-store"})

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
