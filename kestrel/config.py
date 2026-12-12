"""Settings come from environment variables, so the same code runs anywhere."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass, field

from kestrel.models.base import ChatModel, ModelUnavailable

PROVIDERS = ("fake", "ollama", "anthropic", "openai")
EMBEDDERS = ("hash", "fastembed")
RETRIEVERS = ("hybrid", "rerank", "keyword", "bm25", "vector")  # the first is the default
EVAL_CACHE_MODES = ("off", "record", "replay")
GUARD_MODES = ("output", "off", "on")  # the first is the default
GUARD_PROVIDERS = ("ollama", "fake")
ENVS = ("dev", "production")       # the first is the default
TRACE_MODES = ("off", "console", "gcp")
FAULTS = ("none", "slow", "error", "unavailable")  # chapter 29's game day
STORES = ("sqlite", "firestore")
MIN_SECRET_BYTES = 32
DEFAULT_MODELS = {"fake": "fake", "ollama": "qwen3.5:4b", "anthropic": "claude-haiku-5-5", "openai": ""}


@dataclass(frozen=True)
class Settings:
    provider: str
    model: str
    db_path: str
    ollama_url: str = "http://localhost:11434/v1"
    context_budget: int = 6000
    embedder: str = "hash"          # hash (offline, for tests) or fastembed (a real embedding model)
    index_dir: str = "var/index"
    retriever: str = "hybrid"
    eval_cache: str = "off"         # off, record (call the model and save), replay (saved responses only)
    evals_dir: str = "evals"
    extra_docs: str | None = None   # a folder of extra documents to index alongside the shop's
    guards: str = "output"           # output: the output guard; on: and the input classifier; off (chapter 20)
    guard_provider: str = "ollama"  # ollama, fake (tests)
    guard_model: str = "llama-guard3:1b"
    version: str = "dev"            # which build is answering: the git commit, set at deploy (chapter 23)
    # Signs the sign-in cookie (chapter 23); from Secret Manager in production. Never shown by repr().
    session_secret: str | None = field(default=None, repr=False)
    dev: bool = False               # KESTREL_DEV=1: local http, so the cookie can't be Secure-only
    env: str = "dev"                # dev or production: production refuses unsafe settings (chapter 24)
    store: str = "sqlite"           # sqlite (a local file) or firestore (Cloud Run, chapter 25)
    # Chapter 26: how often one person may ask, and what the model may cost in a day.
    rate_per_min: float = 6.0       # questions a minute per person, on each instance
    rate_burst: int = 3             # questions in a row before the rate applies
    price_in: float | None = None   # dollars per million input tokens, from the provider's price page
    price_out: float | None = None  # dollars per million output tokens
    daily_cap_usd: float = 2.0      # model spending per UTC day, across all instances
    fallback_model: str | None = None  # same provider, used when the main model is unavailable
    # Chapter 27: where traces go (off, console, gcp), and the project they belong to.
    trace: str = "off"
    gcp_project: str | None = None
    fault: str = "none"             # a fault injected on purpose, for a game day (chapter 29)
    warm: bool = False              # run one search at start-up, before taking traffic (chapter 28)


def load_settings(env: Mapping[str, str] = os.environ) -> Settings:
    provider = env.get("KESTREL_PROVIDER", "fake").strip().lower() or "fake"
    if provider not in PROVIDERS:
        raise ValueError(f"Unknown KESTREL_PROVIDER {provider!r}. Use one of: {', '.join(PROVIDERS)}")
    return Settings(
        provider=provider,
        model=env.get("KESTREL_MODEL", "").strip() or DEFAULT_MODELS[provider],
        db_path=env.get("KESTREL_DB", "").strip() or "var/kestrel.db",
        ollama_url=env.get("OLLAMA_BASE_URL", "").strip() or "http://localhost:11434/v1",
        context_budget=_positive_int(env, "KESTREL_CONTEXT_BUDGET", 6000),
        embedder=_choice(env, "KESTREL_EMBEDDER", EMBEDDERS),
        index_dir=env.get("KESTREL_INDEX_DIR", "").strip() or "var/index",
        retriever=_choice(env, "KESTREL_RETRIEVER", RETRIEVERS),
        eval_cache=_choice(env, "KESTREL_EVAL_CACHE", EVAL_CACHE_MODES),
        evals_dir=env.get("KESTREL_EVALS_DIR", "").strip() or "evals",
        extra_docs=env.get("KESTREL_EXTRA_DOCS", "").strip() or None,
        guards=_choice(env, "KESTREL_GUARDS", GUARD_MODES),
        guard_provider=_choice(env, "KESTREL_GUARD_PROVIDER", GUARD_PROVIDERS),
        guard_model=env.get("KESTREL_GUARD_MODEL", "").strip() or "llama-guard3:1b",
        version=env.get("KESTREL_VERSION", "").strip() or "dev",
        session_secret=env.get("KESTREL_SESSION_SECRET", "").strip() or None,
        dev=env.get("KESTREL_DEV", "").strip() == "1",
        env=_choice(env, "KESTREL_ENV", ENVS),
        store=_choice(env, "KESTREL_STORE", STORES),
        rate_per_min=_number(env, "KESTREL_RATE_PER_MIN", 6.0),
        rate_burst=_positive_int(env, "KESTREL_RATE_BURST", 3),
        price_in=_number(env, "KESTREL_PRICE_IN", None),
        price_out=_number(env, "KESTREL_PRICE_OUT", None),
        daily_cap_usd=_number(env, "KESTREL_DAILY_CAP_USD", 2.0),
        fallback_model=env.get("KESTREL_FALLBACK_MODEL", "").strip() or None,
        trace=_choice(env, "KESTREL_TRACE", TRACE_MODES),
        fault=_choice(env, "KESTREL_FAULT", FAULTS),
        gcp_project=env.get("KESTREL_GCP_PROJECT", "").strip() or None,
        warm=env.get("KESTREL_WARM", "").strip() == "1"
        or (env.get("KESTREL_WARM", "").strip() == "" and env.get("KESTREL_ENV", "").strip().lower() == "production"),
    )


KEY_FOR = {"openai": "OPENAI_API_KEY", "anthropic": "ANTHROPIC_API_KEY"}  # read by the adapters themselves


def check_production(settings: Settings, env: Mapping[str, str] | None = None) -> list[str]:
    """Everything wrong with these settings for real customers, all at once (chapter 24).

    A list, not the first problem: fixing a deploy one restart at a time is slow.
    """
    env = os.environ if env is None else env
    problems = []
    if settings.provider == "fake":
        problems.append("KESTREL_PROVIDER is fake: customers would get scripted answers")
    if settings.provider == "openai" and not settings.model:
        problems.append("KESTREL_MODEL is empty: the openai provider has no default model")
    key = KEY_FOR.get(settings.provider)
    if key and not env.get(key, "").strip():
        problems.append(f"{key} is not set: every question would fail")
    if not settings.session_secret:
        problems.append("KESTREL_SESSION_SECRET is not set: sign-ins would end at every restart")
    elif len(settings.session_secret.encode()) < MIN_SECRET_BYTES:
        problems.append(f"KESTREL_SESSION_SECRET is shorter than {MIN_SECRET_BYTES} bytes: too easy to guess")
    if settings.dev:
        problems.append("KESTREL_DEV=1: the sign-in cookie would be sent over plain http")
    if settings.eval_cache != "off":
        problems.append(f"KESTREL_EVAL_CACHE is {settings.eval_cache}: production must call the model, not recordings")
    if settings.provider in KEY_FOR and (settings.price_in is None or settings.price_out is None):
        problems.append("KESTREL_PRICE_IN and KESTREL_PRICE_OUT are not set: the daily spend cap can't count")
    if settings.fault != "none" and "gameday" not in env.get("K_REVISION", ""):
        # Cloud Run sets K_REVISION to the revision's name: only a revision named for a game day may fail on purpose
        problems.append(f"KESTREL_FAULT={settings.fault} is only allowed on a revision named ...-gameday-...")
    if settings.guards == "off":
        problems.append("KESTREL_GUARDS is off: replies would reach customers unchecked")
    return problems


def _choice(env: Mapping[str, str], name: str, allowed: tuple[str, ...]) -> str:
    value = env.get(name, "").strip().lower() or allowed[0]
    if value not in allowed:
        raise ValueError(f"Unknown {name} {value!r}. Use one of: {', '.join(allowed)}")
    return value


def _number(env: Mapping[str, str], name: str, default: float | None) -> float | None:
    raw = env.get(name, "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        raise ValueError(f"{name} must be a number, not {raw!r}") from None
    if value < 0:
        raise ValueError(f"{name} can't be negative")
    return value


def _positive_int(env: Mapping[str, str], name: str, default: int) -> int:
    raw = env.get(name, "").strip()
    if not raw:
        return default
    if not raw.isdigit() or int(raw) <= 0:
        raise ValueError(f"{name} must be a positive whole number of tokens, got {raw!r}")
    return int(raw)


def make_model(settings: Settings) -> ChatModel:
    if settings.provider == "fake":
        from kestrel.models.fake import FakeModel

        return FakeModel()
    if settings.provider == "ollama":
        from kestrel.models.openai_compat import OpenAICompatModel

        return OpenAICompatModel(settings.model, base_url=settings.ollama_url, api_key="ollama")
    if settings.provider == "anthropic":
        from kestrel.models.anthropic import AnthropicModel

        return AnthropicModel(settings.model)
    if not settings.model:
        raise ModelUnavailable("Set KESTREL_MODEL to the OpenAI model you want to use.")
    from kestrel.models.openai_compat import OpenAICompatModel

    return OpenAICompatModel(settings.model)
