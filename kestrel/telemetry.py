"""Traces and structured logs (chapter 27).

A trace is the story of one request: a tree of timed steps (spans). Kestrel's tree is
`http /chat` → `agent.run` → `chat {model}` and `execute_tool {name}` (and `guard.output`),
named and labelled with OpenTelemetry's conventions for generative AI.

A log line is one JSON object on stdout, which Cloud Run sends to Cloud Logging. Each carries
the trace id, so a log line leads to its trace and back.

Neither ever records what a customer wrote, what a tool was asked or returned, or an email:
spans get counts, names and timings, and log lines keep only the fields in ALLOWED_FIELDS.
"""

from __future__ import annotations

import json
import sys

from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, ConsoleSpanExporter, SimpleSpanProcessor, SpanExporter

ALLOWED_FIELDS = frozenset({"event", "session_hash", "stopped", "steps", "tokens_in", "tokens_out", "cost_usd",
                            "guard", "citations_ok", "latency_ms", "status", "rating"})
_project = ""  # set by setup_telemetry: the Google Cloud project, for the trace field


def setup_telemetry(settings, exporter: SpanExporter | None = None) -> trace.Tracer:
    """A tracer for this app. KESTREL_TRACE: off (spans are made, sent nowhere), console, or gcp."""
    global _project
    _project = settings.gcp_project or ""
    provider = TracerProvider()
    if exporter is not None:  # tests
        provider.add_span_processor(SimpleSpanProcessor(exporter))
    elif settings.trace == "console":
        provider.add_span_processor(SimpleSpanProcessor(ConsoleSpanExporter()))
    elif settings.trace == "gcp":
        from opentelemetry.exporter.cloud_trace import CloudTraceSpanExporter

        # Batched: spans are sent in the background, not while the customer waits.
        provider.add_span_processor(BatchSpanProcessor(CloudTraceSpanExporter(project_id=_project or None)))
    tracer = provider.get_tracer("kestrel")
    tracer._kestrel_provider = provider  # for exporters() and for flushing
    return tracer


def exporters(tracer: trace.Tracer) -> list[str]:
    """The names of the exporters a tracer sends spans to (for tests and the health check)."""
    provider = getattr(tracer, "_kestrel_provider", None)
    if provider is None:
        return []
    processors = provider._active_span_processor._span_processors
    return [type(p.span_exporter).__name__ for p in processors if hasattr(p, "span_exporter")]


def log_event(event: str, severity: str = "INFO", **fields) -> None:
    """One JSON log line: the allowed fields only, plus the current trace, for Cloud Logging."""
    line = {"severity": severity, "event": event}
    line.update({k: v for k, v in fields.items() if k in ALLOWED_FIELDS})
    context = trace.get_current_span().get_span_context()
    if context.is_valid:
        line["logging.googleapis.com/trace"] = f"projects/{_project}/traces/{context.trace_id:032x}"
        line["logging.googleapis.com/spanId"] = f"{context.span_id:016x}"
    print(json.dumps(line), file=sys.stdout, flush=True)
