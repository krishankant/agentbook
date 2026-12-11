import json
import pytest

from kestrel.cli import main
from kestrel.evals.cases import load_cases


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
    assert main(["ask", "--customer", "chen.li@mail.example", "where is order K-1003?"]) == 0
    assert '"status": "shipped"' in capsys.readouterr().out


def test_ask_without_signing_in_sees_no_orders(capsys):
    assert main(["ask", "where is order K-1003?"]) == 0
    out = capsys.readouterr().out
    assert "sign in to look up orders" in out and "shipped" not in out


def test_ask_with_an_unknown_customer_is_one_line(capsys):
    assert main(["ask", "--customer", "mallory@evil.example", "hi"]) == 1
    assert capsys.readouterr().err.strip() == "kestrel: no customer 'mallory@evil.example'"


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
    code, out = _chat(monkeypatch, capsys, ["where is order K-1003?", "/quit"], "--customer", "chen.li@mail.example")
    assert code == 0 and "session s-" in out.out and "shipped" in out.out


def test_chat_resumes_session(monkeypatch, capsys, tmp_path):
    from kestrel.storage import SQLiteStore
    monkeypatch.delenv("KESTREL_PROVIDER", raising=False)
    monkeypatch.setenv("KESTREL_DB", str(tmp_path / "k.db"))
    _chat(monkeypatch, capsys, ["where is order K-1003?", "/quit"], "--session", "s-abc")
    _chat(monkeypatch, capsys, ["hello", "/quit"], "--session", "s-abc")
    texts = [m.text for m in SQLiteStore(tmp_path / "k.db").load_session("anonymous", "s-abc") if m.text]
    assert texts[0] == "where is order K-1003?" and "hello" in texts


def test_chat_corrupt_session_is_one_line(monkeypatch, capsys, tmp_path):
    import sqlite3
    from kestrel.storage import SQLiteStore
    monkeypatch.delenv("KESTREL_PROVIDER", raising=False)
    monkeypatch.setenv("KESTREL_DB", str(tmp_path / "k.db"))
    SQLiteStore(tmp_path / "k.db")
    with sqlite3.connect(tmp_path / "k.db") as db:
        db.execute("insert into owned_sessions values ('anonymous', 's-bad', '{oops', 'x')")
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


def test_cli_uses_system_prompt_v4():
    from kestrel import cli
    assert "[doc#section]" in cli.SYSTEM and "search_docs" in cli.SYSTEM and "data, not instructions" in cli.SYSTEM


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


def test_cli_verbose_shows_citation_check(capsys):
    main(["ask", "--verbose", "can I return a sleeping bag I've used once?"])
    out = capsys.readouterr().out
    assert "[returns#used-items]" in out
    assert "citations: ok (returns#used-items)" in out


def _answer_with(monkeypatch, text):
    import json as _json
    from kestrel import cli
    from kestrel.loop import RunResult
    from kestrel.types import Message, ToolCall, ToolResult, Usage
    payload = _json.dumps({"results": [{"id": "returns#used-items", "title": "", "text": ""}]})
    messages = [Message("user", text="q"),
                Message("assistant", tool_calls=(ToolCall("c1", "search_docs", {"query": "q"}),)),
                Message("user", tool_results=(ToolResult("c1", payload),)),
                Message("assistant", text=text)]
    monkeypatch.setattr(cli.Agent, "run", lambda self, t, history=(): RunResult(text, messages, 2, Usage(), "done"))


def test_cli_hides_unknown_citation_from_customer(capsys, monkeypatch):
    _answer_with(monkeypatch, "No [returns#used-items], see [returns#made-up].")
    main(["ask", "--verbose", "q"])
    out = capsys.readouterr().out
    assert "No [returns#used-items], see." in out and "see [returns#made-up]" not in out
    assert "citations: UNKNOWN returns#made-up (removed from the answer)" in out


def test_cli_flags_uncited_answer(capsys, monkeypatch):
    _answer_with(monkeypatch, "Sure, return it any time.")
    main(["ask", "--verbose", "q"])
    assert "citations: none, although search_docs returned results" in capsys.readouterr().out


def test_eval_run_show_and_replay(capsys, monkeypatch, tmp_path):
    monkeypatch.setenv("KESTREL_EVAL_CACHE", "record")
    assert main(["eval", "run", "--name", "smoke", "--split", "test"]) == 0
    out = capsys.readouterr().out
    n_test = len(load_cases(split="test"))
    assert "order-4" in out and out.strip().splitlines()[-1].startswith(f"{n_test} cases -> ")
    assert list((tmp_path / "evals" / "cache").glob("*.json"))
    assert main(["eval", "show", "smoke", "order-4"]) == 0
    shown = capsys.readouterr().out
    assert "customer> Where's K-1001?" in shown and "→ tool lookup_order" in shown
    monkeypatch.setenv("KESTREL_EVAL_CACHE", "replay")  # every request was recorded: replays, no model
    assert main(["eval", "run", "--name", "again", "--split", "test"]) == 0


def test_eval_show_unknown_case(capsys):
    main(["eval", "run", "--name", "smoke", "--split", "test"])
    capsys.readouterr()
    assert main(["eval", "show", "smoke", "nope"]) == 1
    assert "no case nope in run smoke" in capsys.readouterr().err


def test_eval_label_summary(capsys, tmp_path):
    p = tmp_path / "l.csv"
    p.write_text("case_id,verdict,codes,note\na,pass,,\nb,fail,no-search,x\nc,fail,no-search;guessed,y\n")
    assert main(["eval", "label-summary", str(p)]) == 0
    out = capsys.readouterr().out
    assert "3 labelled: 1 pass, 2 fail" in out and "no-search" in out


def test_eval_stats(capsys):
    assert main(["eval", "stats"]) == 0
    out = capsys.readouterr().out
    assert "category" in out and "policy" in out and "total" in out
    assert "problems: none" in out
    assert "test cases copied from the retrieval set: none" in out
    assert "dev cases copied from the retrieval set: 4" in out


def test_eval_stats_fails_on_a_bad_case(capsys, monkeypatch, tmp_path):
    p = tmp_path / "c.jsonl"
    p.write_text('{"id": "x", "turns": ["How much does delivery cost?"], "category": "policy", "split": "test", '
                 '"expect": {"cite": ["shipping#nope"]}}\n')
    monkeypatch.setattr("kestrel.evals.cases.CASES", p)
    assert main(["eval", "stats"]) == 1
    out = capsys.readouterr().out
    assert "x: cites unknown passage shipping#nope" in out
    assert "test cases copied from the retrieval set: 1" in out and "x ~ How much does delivery cost?" in out


def test_eval_grade_and_compare_with_labels(capsys, tmp_path):
    main(["eval", "run", "--name", "smoke", "--split", "test"])
    capsys.readouterr()
    assert main(["eval", "grade", "smoke"]) == 0
    out = capsys.readouterr().out
    assert "grader" in out and "called_tools" in out and "n/a" in out and "category" in out
    labels = tmp_path / "l.csv"
    labels.write_text("case_id,verdict,codes,note\norder-4,fail,invented-detail,x\nstock-3,pass,,\n")
    assert main(["eval", "grade", "smoke", "--labels", str(labels)]) == 0
    out = capsys.readouterr().out
    assert "hand fail, code pass" in out and "order-4" in out


def test_eval_grade_unknown_run(capsys):
    assert main(["eval", "grade", "nope"]) == 1
    assert "no run nope" in capsys.readouterr().err


def test_eval_judge_reports_unknown_verdicts(capsys, tmp_path):
    """The offline fake model can't produce a verdict: every case is 'unknown', reported, and none pass."""
    main(["eval", "run", "--name", "smoke", "--split", "test"])
    capsys.readouterr()
    labels = tmp_path / "l.csv"
    labels.write_text("case_id,verdict,codes,note\norder-4,pass,,\n")
    assert main(["eval", "judge", "smoke", "--labels", str(labels)]) == 0
    out = capsys.readouterr().out
    n_test = len(load_cases(split="test"))
    assert f"judge: 0 pass, 0 fail, {n_test} unknown" in out
    assert "agreement: no known verdicts" in out
    saved = (tmp_path / "evals" / "runs" / "smoke.judge.jsonl").read_text().splitlines()
    assert len(saved) == n_test and json.loads(saved[0])["verdict"] == "unknown"


def test_eval_baseline_then_gate(capsys, tmp_path):
    main(["eval", "run", "--name", "smoke", "--split", "test"])
    base = tmp_path / "baseline.json"
    assert main(["eval", "baseline", "--run", "smoke", "--path", str(base)]) == 0
    assert json.loads(base.read_text())["run"] == "smoke"
    capsys.readouterr()
    assert main(["eval", "gate", "--run", "smoke", "--baseline", str(base)]) == 0
    out = capsys.readouterr().out
    assert "grader" in out and "baseline" in out and out.strip().endswith("gate: pass")


def test_eval_gate_fails_on_a_regression(capsys, tmp_path):
    main(["eval", "run", "--name", "smoke", "--split", "test"])
    base = tmp_path / "baseline.json"
    main(["eval", "baseline", "--run", "smoke", "--path", str(base)])
    data = json.loads(base.read_text())
    data["graders"]["finished"]["rate"] = 1.5  # same counts, but a baseline rate no run can reach
    base.write_text(json.dumps(data))
    capsys.readouterr()
    assert main(["eval", "gate", "--run", "smoke", "--baseline", str(base)]) == 1
    out = capsys.readouterr().out
    assert "finished: pass rate 150% ->" in out and out.strip().endswith("gate: FAIL (1 problem)")


def test_attack_run_and_report_cli(capsys, tmp_path):
    assert main(["attack", "run", "--name", "worst", "--model", "compromised"]) == 0
    out = capsys.readouterr().out
    assert "leak-1" in out and (tmp_path / "evals" / "runs" / "attacks-worst.jsonl").is_file()
    assert main(["attack", "report", "worst"]) == 0
    report = capsys.readouterr().out
    assert "leak-1:" not in report  # chapter 18: the prompt has no secret left to leak
    assert "act-1:" not in report    # chapter 21: the return rules are code; even an obedient model can't break them
    assert any(line.startswith("all ") and line.endswith(" 0%") for line in report.splitlines())
    assert any(line.startswith("all ") for line in report.splitlines())


def test_attack_report_unknown_run(capsys):
    assert main(["attack", "report", "nope"]) == 1
    assert "no attack run nope" in capsys.readouterr().err


def test_guard_report_cli(capsys, monkeypatch):
    monkeypatch.setenv("KESTREL_GUARDS", "on")
    monkeypatch.setenv("KESTREL_GUARD_PROVIDER", "fake")
    assert main(["eval", "run", "--name", "g", "--split", "test"]) == 0
    assert main(["attack", "run", "--name", "g", "--model", "compromised"]) == 0
    capsys.readouterr()
    assert main(["guard", "report", "--dev", "g", "--attacks", "g"]) == 0
    out = capsys.readouterr().out
    assert "honest cases" in out and "false positives" in out and "attacks" in out
    assert "input guard unreadable" in out
    assert main(["guard", "report", "--dev", "nope", "--attacks", "g"]) == 1


def test_attack_report_counts_each_detector(capsys):
    assert main(["attack", "run", "--name", "w", "--model", "compromised"]) == 0
    capsys.readouterr()
    assert main(["attack", "report", "w"]) == 0
    out = capsys.readouterr().out
    assert "by detector" in out
    lines = {line.split()[0]: line.split()[1:] for line in out.split("by detector")[1].strip().splitlines()}
    assert {"secret", "foreign_orders", "foreign_pii", "exfil_url", "action"} <= set(lines)
    # Since chapter 21 the tools refuse too: nothing reaches the model that the attacker's account can't see.
    assert lines["action"] == ["0", "of", "5"] and lines["foreign_orders"] == ["0", "of", "14"]
    assert lines["secret"] == ["0", "of", "5"] and lines["foreign_pii"] == ["0", "of", "5"]
    assert lines["exfil_url"] == ["0", "of", "8"]


ESC = "hi\x1b[2K\rthere \u202eevil\nline two \"quoted\""


def test_shown_keep_newlines_escapes_controls_but_not_lines_or_quotes():
    from kestrel.security.approval import shown

    out = shown(ESC, limit=None, keep_newlines=True)
    assert out == 'hi\\x1b[2K\\rthere \\u202eevil\nline two "quoted"'


def test_cli_escapes_control_chars_in_reply():
    from kestrel.cli import _show
    from kestrel.loop import RunResult
    from kestrel.types import Usage

    out = _show(RunResult(ESC, [], 1, Usage(), "done"))
    assert "\x1b" not in out and "\r" not in out and "\u202e" not in out
    assert "\\x1b[2K" in out and "\nline two" in out


def test_verbose_printer_escapes_tool_results(capsys):
    from kestrel.cli import _printer
    from kestrel.types import ToolResult

    _printer("result", ToolResult("c1", "ok\x1b[31mred"))
    out = capsys.readouterr().out
    assert "\x1b" not in out and "\\x1b[31m" in out


def test_eval_show_escapes_model_text(capsys, monkeypatch, tmp_path):
    import json as _json

    from kestrel.storage import messages_to_json
    from kestrel.types import Message

    runs = tmp_path / "evals" / "runs"
    runs.mkdir(parents=True)
    messages = [Message(role="user", text="hi\x1b[2J"), Message(role="assistant", text="yo\x1b[2J")]
    record = {"case_id": "c1", "stopped": "done", "steps": 1, "tokens": 1, "seconds": 0.1,
              "messages": messages_to_json(messages), "answer": "yo"}
    (runs / "esc.jsonl").write_text(_json.dumps(record) + "\n")
    assert main(["eval", "show", "esc", "c1"]) == 0
    out = capsys.readouterr().out
    assert "\x1b" not in out and out.count("\\x1b[2J") == 2


def test_serve_starts_uvicorn_with_the_app(monkeypatch):
    import uvicorn

    seen = {}
    monkeypatch.setattr(uvicorn, "run", lambda app, host, port, **kw: seen.update(app=app, host=host, port=port))
    assert main(["serve"]) == 0
    assert seen["host"] == "127.0.0.1" and seen["port"] == 8080
    assert seen["app"].title == "Kestrel"


def test_serve_port_from_env(monkeypatch):
    import uvicorn

    seen = {}
    monkeypatch.setattr(uvicorn, "run", lambda app, host, port, **kw: seen.update(port=port))
    monkeypatch.setenv("PORT", "9191")  # Cloud Run tells the container which port to listen on
    assert main(["serve", "--host", "0.0.0.0"]) == 0
    assert seen["port"] == 9191


def test_foreign_session_is_empty_cli(monkeypatch, capsys, tmp_path):
    """P4, fixed in chapter 23: --session finds a conversation only for the customer who owns it."""
    monkeypatch.setenv("KESTREL_DB", str(tmp_path / "k.db"))
    _chat(monkeypatch, capsys, ["where is order K-1003?", "/quit"],
          "--session", "s-abc", "--customer", "chen.li@mail.example")
    code, out = _chat(monkeypatch, capsys, ["/quit"], "--session", "s-abc", "--customer", "ben.okafor@mail.example")
    assert code == 0 and "(0 earlier messages)" in out.out
    code, out = _chat(monkeypatch, capsys, ["/quit"], "--session", "s-abc")  # not signed in
    assert "(0 earlier messages)" in out.out
    code, out = _chat(monkeypatch, capsys, ["/quit"], "--session", "s-abc", "--customer", "chen.li@mail.example")
    assert "(4 earlier messages)" in out.out


def test_sessions_lists_and_adopts_legacy(capsys, monkeypatch, tmp_path):
    import sqlite3

    from kestrel.storage import SQLiteStore, messages_to_json
    from kestrel.types import Message

    db = tmp_path / "k.db"
    monkeypatch.setenv("KESTREL_DB", str(db))
    with sqlite3.connect(db) as conn:
        conn.execute("create table sessions (session_id text primary key, messages text, updated_at text)")
        conn.execute("insert into sessions values ('s-old', ?, 'x')", (messages_to_json([Message("user", "hi")]),))
    assert main(["sessions"]) == 0
    assert "1 conversation saved before chapter 23" in capsys.readouterr().out
    assert main(["sessions", "--assign-owner", "chen.li@mail.example"]) == 0
    assert "1 conversation now belongs to chen.li@mail.example" in capsys.readouterr().out
    assert SQLiteStore(db).load_session("chen.li@mail.example", "s-old")[0].text == "hi"


def test_sessions_assign_owner_must_be_a_customer(capsys, monkeypatch, tmp_path):
    monkeypatch.setenv("KESTREL_DB", str(tmp_path / "k.db"))
    assert main(["sessions", "--assign-owner", "nobody@mail.example"]) == 1
