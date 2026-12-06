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
