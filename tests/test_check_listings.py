import importlib.util
from pathlib import Path

_spec = importlib.util.spec_from_file_location(
    "check_listings", Path(__file__).resolve().parents[1] / "tools" / "check_listings.py")
check_listings = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(check_listings)

MD = '''text
```python title="kestrel/a.py"
def f():
    return 1
```
more
```json
{"untitled": true}
```
'''


def test_extracts_titled_blocks_only():
    assert check_listings.titled_blocks(MD) == [("kestrel/a.py", "def f():\n    return 1")]


def test_block_matches_when_contained_in_file():
    assert check_listings.mismatch("x = 0\ndef f():\n    return 1\n", "def f():\n    return 1") is None


def test_block_mismatch_reports_first_differing_line():
    problem = check_listings.mismatch("def f():\n    return 2\n", "def f():\n    return 1")
    assert problem == "diverges at listing line 2: '    return 1'"


def test_block_mismatch_when_nothing_matches():
    assert check_listings.mismatch("x = 1\n", "def g():\n    pass") == "first line not found in file: 'def g():'"
