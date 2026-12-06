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
