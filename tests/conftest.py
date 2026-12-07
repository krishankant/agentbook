import pytest


@pytest.fixture(autouse=True)
def _offline_knowledge(monkeypatch, tmp_path):
    """Every test uses the offline hashing embedder and a throwaway index folder."""
    monkeypatch.setenv("KESTREL_EMBEDDER", "hash")
    monkeypatch.setenv("KESTREL_INDEX_DIR", str(tmp_path / "index"))
