import pytest

from kestrel.config import load_settings, make_model
from kestrel.models.base import ModelUnavailable


def test_defaults_to_fake():
    s = load_settings({})
    assert (s.provider, s.model, s.db_path) == ("fake", "fake", "var/kestrel.db")


def test_ollama_default_model():
    assert load_settings({"KESTREL_PROVIDER": "ollama"}).model == "qwen3.5:4b"


def test_unknown_provider_raises():
    with pytest.raises(ValueError, match="fake, ollama, anthropic, openai"):
        load_settings({"KESTREL_PROVIDER": "gemini"})


def test_openai_requires_model():
    with pytest.raises(ModelUnavailable, match="KESTREL_MODEL"):
        make_model(load_settings({"KESTREL_PROVIDER": "openai"}))


def test_context_budget_setting():
    assert load_settings({}).context_budget == 6000
    assert load_settings({"KESTREL_CONTEXT_BUDGET": "2500"}).context_budget == 2500


def test_context_budget_must_be_a_positive_number():
    with pytest.raises(ValueError, match="KESTREL_CONTEXT_BUDGET"):
        load_settings({"KESTREL_CONTEXT_BUDGET": "lots"})


def test_settings_embedder_choice():
    assert load_settings({}).embedder == "hash"
    assert load_settings({"KESTREL_EMBEDDER": "fastembed"}).embedder == "fastembed"
    assert load_settings({}).index_dir == "var/index"
    with pytest.raises(ValueError, match="KESTREL_EMBEDDER"):
        load_settings({"KESTREL_EMBEDDER": "word2vec"})


def test_settings_retriever_choice():
    assert load_settings({}).retriever == "hybrid"
    assert load_settings({"KESTREL_RETRIEVER": "BM25"}).retriever == "bm25"
    with pytest.raises(ValueError, match="KESTREL_RETRIEVER"):
        load_settings({"KESTREL_RETRIEVER": "magic"})


def test_eval_settings():
    s = load_settings({})
    assert (s.eval_cache, s.evals_dir) == ("off", "evals")
    assert load_settings({"KESTREL_EVAL_CACHE": "replay"}).eval_cache == "replay"
    with pytest.raises(ValueError, match="KESTREL_EVAL_CACHE"):
        load_settings({"KESTREL_EVAL_CACHE": "always"})


def test_extra_docs_setting():
    assert load_settings({}).extra_docs is None
    assert load_settings({"KESTREL_EXTRA_DOCS": " evals/attack-docs "}).extra_docs == "evals/attack-docs"


def test_session_secret_and_dev_flag():
    from kestrel.config import load_settings

    s = load_settings({"KESTREL_SESSION_SECRET": "  abc  ", "KESTREL_DEV": "1"})
    assert s.session_secret == "abc" and s.dev is True
    s = load_settings({"KESTREL_SESSION_SECRET": " ", "KESTREL_DEV": "yes"})
    assert s.session_secret is None and s.dev is False  # blank means unset; only "1" turns dev on


GOOD_PROD = {
    "KESTREL_ENV": "production", "KESTREL_PROVIDER": "openai", "KESTREL_MODEL": "gpt-x-mini",
    "KESTREL_SESSION_SECRET": "x" * 32, "KESTREL_PRICE_IN": "0.15", "KESTREL_PRICE_OUT": "0.60",
}


def test_env_and_store_parse():
    from kestrel.config import load_settings

    s = load_settings({"KESTREL_ENV": "Production", "KESTREL_STORE": "firestore"})
    assert s.env == "production" and s.store == "firestore"
    s = load_settings({})
    assert s.env == "dev" and s.store == "sqlite"
    import pytest
    with pytest.raises(ValueError, match="KESTREL_ENV"):
        load_settings({"KESTREL_ENV": "prod"})


def test_good_production_settings_pass():
    from kestrel.config import check_production, load_settings

    assert check_production(load_settings(GOOD_PROD), env={"OPENAI_API_KEY": "sk-test"}) == []


def test_check_production_lists_every_problem():
    from kestrel.config import check_production, load_settings

    bad = {"KESTREL_ENV": "production", "KESTREL_PROVIDER": "fake", "KESTREL_SESSION_SECRET": "short",
           "KESTREL_DEV": "1", "KESTREL_EVAL_CACHE": "replay", "KESTREL_GUARDS": "off"}
    problems = check_production(load_settings(bad), env={})
    assert len(problems) == 5  # all at once, not one per restart
    text = " ".join(problems)
    for word in ("KESTREL_PROVIDER", "KESTREL_SESSION_SECRET", "KESTREL_DEV", "KESTREL_EVAL_CACHE", "KESTREL_GUARDS"):
        assert word in text


def test_missing_secret_is_a_problem():
    from kestrel.config import check_production, load_settings

    env = {k: v for k, v in GOOD_PROD.items() if k != "KESTREL_SESSION_SECRET"}
    assert any("KESTREL_SESSION_SECRET" in p for p in check_production(load_settings(env)))


def test_openai_requires_model_name():
    from kestrel.config import check_production, load_settings

    env = {**GOOD_PROD, "KESTREL_MODEL": " "}
    assert any("KESTREL_MODEL" in p for p in check_production(load_settings(env)))


def test_secret_never_in_settings_repr():
    from kestrel.config import load_settings

    s = load_settings(GOOD_PROD)
    assert "x" * 32 not in repr(s) and "x" * 32 not in str(s)
    assert s.session_secret == "x" * 32  # still usable


def test_serve_refuses_bad_production_settings(monkeypatch, capsys):
    import uvicorn

    from kestrel.cli import main

    started = []
    monkeypatch.setattr(uvicorn, "run", lambda *a, **k: started.append(1))
    monkeypatch.setenv("KESTREL_ENV", "production")
    assert main(["serve"]) == 2
    err = capsys.readouterr().err
    assert "KESTREL_PROVIDER" in err and "KESTREL_SESSION_SECRET" in err and not started


def test_serve_starts_with_good_production_settings(monkeypatch):
    import uvicorn

    from kestrel.cli import main

    started = []
    monkeypatch.setattr(uvicorn, "run", lambda *a, **k: started.append(1))
    for k, v in GOOD_PROD.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    assert main(["serve"]) == 0 and started


def test_missing_model_key_is_a_problem():
    from kestrel.config import check_production, load_settings

    s = load_settings(GOOD_PROD)
    assert any("OPENAI_API_KEY" in p for p in check_production(s, env={}))
    assert check_production(s, env={"OPENAI_API_KEY": "sk-test"}) == []
    a = load_settings({**GOOD_PROD, "KESTREL_PROVIDER": "anthropic", "KESTREL_MODEL": ""})
    assert any("ANTHROPIC_API_KEY" in p for p in check_production(a, env={}))


def test_limits_and_prices_parse():
    from kestrel.config import load_settings

    s = load_settings({})
    assert (s.rate_per_min, s.rate_burst, s.daily_cap_usd, s.price_in, s.price_out) == (6.0, 3, 2.0, None, None)
    s = load_settings({"KESTREL_RATE_PER_MIN": "12", "KESTREL_RATE_BURST": "5", "KESTREL_DAILY_CAP_USD": "0.5",
                       "KESTREL_PRICE_IN": "0.15", "KESTREL_PRICE_OUT": "0.60", "KESTREL_FALLBACK_MODEL": "gpt-x-nano"})
    assert (s.rate_per_min, s.rate_burst, s.daily_cap_usd, s.price_in, s.price_out, s.fallback_model) == (
        12.0, 5, 0.5, 0.15, 0.60, "gpt-x-nano")


def test_production_requires_prices():
    from kestrel.config import check_production, load_settings

    s = load_settings({k: v for k, v in GOOD_PROD.items() if not k.startswith("KESTREL_PRICE")})
    problems = check_production(s, env={"OPENAI_API_KEY": "sk"})
    assert any("KESTREL_PRICE_IN" in p for p in problems)


def test_fault_refused_in_production_without_gameday_tag():
    from kestrel.config import check_production, load_settings

    s = load_settings({**GOOD_PROD, "KESTREL_FAULT": "error"})
    assert any("KESTREL_FAULT" in p for p in check_production(s, env={"OPENAI_API_KEY": "sk", "K_REVISION": "kestrel-v-abc-0101"}))
    assert not any("KESTREL_FAULT" in p for p in check_production(s, env={"OPENAI_API_KEY": "sk",
                                                                          "K_REVISION": "kestrel-gameday-0101"}))
    assert load_settings({}).fault == "none"
