import os

import pytest


@pytest.fixture(autouse=True)
def _no_outside_settings(monkeypatch):
    """Tests never see the caller's KESTREL_* settings (a shell or CI job may set the provider or replay mode)."""
    for name in [n for n in os.environ if n.startswith("KESTREL_")]:
        monkeypatch.delenv(name)


@pytest.fixture(autouse=True)
def _offline_knowledge(_no_outside_settings, monkeypatch, tmp_path):
    """Every test uses the offline hashing embedder and a throwaway index folder."""
    monkeypatch.setenv("KESTREL_EMBEDDER", "hash")
    monkeypatch.setenv("KESTREL_INDEX_DIR", str(tmp_path / "index"))


@pytest.fixture(autouse=True)
def _throwaway_evals(_no_outside_settings, monkeypatch, tmp_path):
    """Eval runs and recordings made by tests go to a temporary folder, never into evals/."""
    monkeypatch.setenv("KESTREL_EVALS_DIR", str(tmp_path / "evals"))
