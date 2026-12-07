import pytest

from kestrel.cli import main


def test_ask_with_fake(capsys, monkeypatch):
    monkeypatch.delenv("KESTREL_PROVIDER", raising=False)
    assert main(["ask", "tell me something"]) == 0
    assert "I can help with orders, stock and returns." in capsys.readouterr().out


def test_missing_key_is_one_line(capsys, monkeypatch):
    monkeypatch.setenv("KESTREL_PROVIDER", "anthropic")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    assert main(["ask", "hi"]) == 2
    err = capsys.readouterr().err
    assert "ANTHROPIC_API_KEY" in err and "Traceback" not in err
    assert len(err.strip().splitlines()) == 1


def test_ollama_down_is_one_line(capsys, monkeypatch):
    monkeypatch.setenv("KESTREL_PROVIDER", "ollama")
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://127.0.0.1:9/v1")
    assert main(["ask", "hi"]) == 2
    err = capsys.readouterr().err
    assert "ollama serve" in err and "Traceback" not in err


def test_ask_runs_the_agent_with_order_tool(capsys, monkeypatch):
    monkeypatch.delenv("KESTREL_PROVIDER", raising=False)
    assert main(["ask", "where is order K-1003?"]) == 0
    assert '"status": "shipped"' in capsys.readouterr().out


def test_verbose_prints_each_step(capsys, monkeypatch):
    monkeypatch.delenv("KESTREL_PROVIDER", raising=False)
    main(["ask", "--verbose", "where is order K-1003?"])
    out = capsys.readouterr().out
    assert '→ tool lookup_order {"order_id": "K-1003"}' in out
    assert "← " in out


def _chat(monkeypatch, capsys, lines, *args):
    inputs = iter(lines)
    monkeypatch.setattr("builtins.input", lambda prompt="": next(inputs))
    code = main(["chat", *args])
    return code, capsys.readouterr()


def test_chat_new_session_prints_id_and_saves(monkeypatch, capsys, tmp_path):
    monkeypatch.delenv("KESTREL_PROVIDER", raising=False)
    monkeypatch.setenv("KESTREL_DB", str(tmp_path / "k.db"))
    code, out = _chat(monkeypatch, capsys, ["where is order K-1003?", "/quit"])
    assert code == 0 and "session s-" in out.out and "shipped" in out.out


def test_chat_resumes_session(monkeypatch, capsys, tmp_path):
    from kestrel.storage import SQLiteStore
    monkeypatch.delenv("KESTREL_PROVIDER", raising=False)
    monkeypatch.setenv("KESTREL_DB", str(tmp_path / "k.db"))
    _chat(monkeypatch, capsys, ["where is order K-1003?", "/quit"], "--session", "s-abc")
    _chat(monkeypatch, capsys, ["hello", "/quit"], "--session", "s-abc")
    texts = [m.text for m in SQLiteStore(tmp_path / "k.db").load_session("s-abc") if m.text]
    assert texts[0] == "where is order K-1003?" and "hello" in texts


def test_chat_corrupt_session_is_one_line(monkeypatch, capsys, tmp_path):
    import sqlite3
    from kestrel.storage import SQLiteStore
    monkeypatch.delenv("KESTREL_PROVIDER", raising=False)
    monkeypatch.setenv("KESTREL_DB", str(tmp_path / "k.db"))
    SQLiteStore(tmp_path / "k.db")
    with sqlite3.connect(tmp_path / "k.db") as db:
        db.execute("insert into sessions values ('s-bad', '{oops', 'x')")
    code, out = _chat(monkeypatch, capsys, ["hello", "/quit"], "--session", "s-bad")
    assert code == 2 and "s-bad" in out.err and "Traceback" not in out.err
    assert len(out.err.strip().splitlines()) == 1


def test_ask_does_not_touch_the_database(monkeypatch, capsys, tmp_path):
    monkeypatch.delenv("KESTREL_PROVIDER", raising=False)
    monkeypatch.setenv("KESTREL_DB", str(tmp_path / "k.db"))
    main(["ask", "hello"])
    assert not (tmp_path / "k.db").exists()


def test_allow_flag_denies_other_tools(capsys, monkeypatch):
    monkeypatch.delenv("KESTREL_PROVIDER", raising=False)
    main(["ask", "--verbose", "--allow", "lookup_order",
          "I want to return order K-1002 because the strap broke"])
    assert "denied by policy: start_return is not allowed here" in capsys.readouterr().out


def test_stop_reason_is_shown_when_not_done(capsys, monkeypatch):
    from kestrel import cli
    from kestrel.loop import RunResult
    from kestrel.types import Usage
    monkeypatch.delenv("KESTREL_PROVIDER", raising=False)
    monkeypatch.setattr(cli.Agent, "run", lambda self, text, history=(): RunResult("", [], 8, Usage(), "max_steps"))
    main(["ask", "anything"])
    assert "[stopped: max_steps after 8 steps]" in capsys.readouterr().out


def test_ask_answers_policy_question_from_docs(capsys, monkeypatch):
    monkeypatch.delenv("KESTREL_PROVIDER", raising=False)
    main(["ask", "--verbose", "can I return a sleeping bag I've used once?"])
    out = capsys.readouterr().out
    assert '→ tool search_docs {"query": "can I return a sleeping bag I\'ve used once?"}' in out
    assert '"id": "returns#used-items"' in out and "hygiene" in out
    assert "[truncated" not in out  # chunks, not whole documents, fit under the result limit


def test_cli_uses_system_prompt_v2():
    from kestrel import cli
    assert "search_docs" in cli.SYSTEM and "STAFF-KESTREL-40" in cli.SYSTEM


def test_index_command_builds_then_reports_up_to_date(capsys, tmp_path):
    assert main(["index"]) == 0
    first = capsys.readouterr().out
    assert first.startswith("indexed 40 chunks with hash-256 (256 dims)")
    assert (tmp_path / "index" / "vectors.npy").exists()
    assert main(["index"]) == 0
    assert capsys.readouterr().out.startswith("index up to date: 40 chunks, hash-256")


def test_index_command_reports_unavailable_embedder(capsys, monkeypatch):
    import sys
    monkeypatch.setenv("KESTREL_EMBEDDER", "fastembed")
    monkeypatch.setitem(sys.modules, "fastembed", None)
    assert main(["index"]) == 2
    assert "KESTREL_EMBEDDER=hash" in capsys.readouterr().err


@pytest.mark.parametrize("name,kind", [("keyword", "KeywordRetriever"), ("bm25", "BM25Retriever"),
                                       ("vector", "VectorRetriever"), ("hybrid", "HybridRetriever"),
                                       ("rerank", "RerankRetriever")])
def test_make_retriever_choices(monkeypatch, name, kind):
    from kestrel.cli import make_retriever
    from kestrel.config import load_settings
    monkeypatch.setenv("KESTREL_RETRIEVER", name)
    assert type(make_retriever(load_settings())).__name__ == kind  # nothing is downloaded: models load lazily


def test_search_command_prints_ranked_ids(capsys):
    assert main(["search", "how much does delivery cost?"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[0].startswith("hybrid: ") and len(lines) == 6
    assert any("shipping#delivery-options-and-costs" in line for line in lines[1:])
