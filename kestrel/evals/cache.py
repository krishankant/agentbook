"""Record model responses once, replay them for free.

Evaluating an agent means running the same conversations many times: after
every prompt edit, in CI, while writing a grader. A live model makes that slow,
costly and slightly different each time. CachingModel stores each response
under a hash of everything that went into the request; replaying the same
request returns the stored response without calling the model.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict
from pathlib import Path

from kestrel.models.base import ChatModel, ModelUnavailable
from kestrel.storage import messages_from_json, messages_to_json
from kestrel.types import Message, ModelResponse, ToolSpec, Usage

MODES = ("off", "record", "replay")


def cache_key(model_name: str, system: str, messages: list[Message], tools: list[ToolSpec]) -> str:
    """Changes if anything the model would see changes: model, system prompt, conversation or tools."""
    payload = json.dumps({
        "model": model_name,
        "system": system,
        "messages": json.loads(messages_to_json(list(messages))),
        "tools": [asdict(t) for t in tools],
    }, sort_keys=True)
    return hashlib.sha256(payload.encode()).hexdigest()


class CachingModel:
    def __init__(self, inner: ChatModel, folder: str | Path, mode: str = "off") -> None:
        if mode not in MODES:
            raise ValueError(f"Unknown cache mode {mode!r}. Use one of: {', '.join(MODES)}")
        self.inner = inner
        self.name = inner.name
        self.folder = Path(folder)
        self.mode = mode

    def complete(self, system: str, messages: list[Message], tools: list[ToolSpec]) -> ModelResponse:
        if self.mode == "off":
            return self.inner.complete(system, messages, tools)
        path = self.folder / f"{cache_key(self.name, system, messages, tools)}.json"
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            message = messages_from_json(data["message"], path.name)[0]
            return ModelResponse(message, data["stop_reason"], Usage(**data["usage"]))
        if self.mode == "replay":
            raise ModelUnavailable(
                f"No recorded response for this request ({path.name[:12]}...). Something the model sees has "
                "changed since the recording; re-record with KESTREL_EVAL_CACHE=record and a live model."
            )
        response = self.inner.complete(system, messages, tools)
        self.folder.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({
            "model": self.name,
            "message": messages_to_json([response.message]),
            "stop_reason": response.stop_reason,
            "usage": asdict(response.usage),
        }, indent=1), encoding="utf-8")
        return response
