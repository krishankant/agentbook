"""The Dockerfile and .dockerignore, checked as text (chapter 24). Docker itself isn't needed to run these."""

from pathlib import Path

ROOT = Path(__file__).parent.parent


def _instructions() -> list[str]:
    lines, current = [], ""
    for raw in (ROOT / "Dockerfile").read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        current += line.rstrip("\\").strip() + " "
        if not line.endswith("\\"):
            lines.append(current.strip())
            current = ""
    return lines


def test_dockerfile_pins_its_base_images():
    froms = [i for i in _instructions() if i.startswith("FROM ") or i.startswith("COPY --from=")]
    assert any(i.startswith("FROM python:3.12-slim") for i in froms)
    uv = next(i for i in froms if "astral-sh/uv" in i)
    assert ":latest" not in uv and "astral-sh/uv:0." in uv


def test_dockerfile_builds_index_and_runs_nonroot():
    steps = _instructions()
    runs = " ".join(i for i in steps if i.startswith("RUN "))
    assert "uv sync --frozen --no-dev" in runs
    assert "kestrel index" in runs                       # the search index is built into the image
    assert "CrossEncoderReranker" in runs                # and the reranker downloaded, so no start-up download
    users = [i for i in steps if i.startswith("USER ")]
    assert users and users[-1] not in ("USER root", "USER 0")
    cmd = next(i for i in steps if i.startswith("CMD "))
    assert "serve" in cmd and "0.0.0.0" in cmd and "--port" not in cmd  # the port comes from $PORT


def test_dockerfile_bakes_in_no_secret():
    text = (ROOT / "Dockerfile").read_text()
    for name in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "KESTREL_SESSION_SECRET"):
        assert name not in text


def test_dockerignore_excludes_var_env_git():
    ignored = {l.strip().lstrip("/") for l in (ROOT / ".dockerignore").read_text().splitlines()
               if l.strip() and not l.startswith("#")}
    for needed in (".git", ".env", ".env.*", "var", ".venv", ".fastembed", "evals", "tests", "book", "_site",
                   ".superpowers"):
        assert needed in ignored, needed


def test_env_example_names_every_production_setting_and_no_values():
    lines = [l for l in (ROOT / "deploy" / "env.example").read_text().splitlines() if l and not l.startswith("#")]
    names = {l.split("=", 1)[0] for l in lines}
    assert {"KESTREL_ENV", "KESTREL_PROVIDER", "KESTREL_MODEL", "KESTREL_SESSION_SECRET", "OPENAI_API_KEY"} <= names
    secrets = {"KESTREL_SESSION_SECRET", "OPENAI_API_KEY"}
    assert all(l.split("=", 1)[1] == "" for l in lines if l.split("=", 1)[0] in secrets)


def test_dockerignore_keeps_the_package_code():
    # "evals" unanchored would also drop kestrel/evals in tools that match at any depth
    lines = [l.strip() for l in (ROOT / ".dockerignore").read_text().splitlines() if l.strip() and not l.startswith("#")]
    for name in ("evals", "tests", "tools", "docs", "var"):
        assert f"/{name}" in lines and name not in lines, name


def test_container_starts_without_uv_or_a_writable_home():
    # The first real deploy (chapter 25) failed: `uv run` wanted /home/kestrel/.cache, which didn't exist.
    steps = _instructions()
    cmd = next(i for i in steps if i.startswith("CMD "))
    assert '"/app/.venv/bin/kestrel"' in cmd and '"uv"' not in cmd
    users = " ".join(i for i in steps if "useradd" in i)
    assert "--create-home" in users or "-m " in users
    after_index = steps[[i for i, s in enumerate(steps) if "kestrel index" in s][0]:]
    assert any("HF_HUB_OFFLINE=1" in s for s in after_index if s.startswith("ENV "))  # models are in the image


def test_env_example_names_every_setting_the_deploy_passes():
    import re

    deploy = (ROOT / "deploy" / "lib.sh").read_text()
    passed = set(re.findall(r"[,\"](KESTREL_[A-Z_]+|OPENAI_[A-Z_]+)=", deploy))
    example = {l.split("=", 1)[0] for l in (ROOT / "deploy" / "env.example").read_text().splitlines()
               if l and not l.startswith("#")}
    assert passed and passed <= example, sorted(passed - example)
