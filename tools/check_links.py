"""Check every external link in the book.

Usage: python tools/check_links.py book/

Prints `OK <n> links` when every http(s) link answers, or one
`BROKEN <status> <url> (<file>)` line per failure and exits 1.
"""

from __future__ import annotations

import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

_URL = re.compile(r"https?://[^\s<>\"'`\]]+")
_TRAILING = ").,;:!?"
_UA = "agentbook-linkcheck"
# addresses that only exist on the reader's machine, or are reserved for examples
_SKIP_HOST = re.compile(r"^https?://(localhost|127\.0\.0\.1|0\.0\.0\.0|[^/:]+\.example)([:/]|$)")
# The book's own Cloud Run service (and its tagged addresses): recorded in outputs as evidence, and torn
# down at the end of chapter 30, so it answers 404 by design.
_OWN_SERVICE = re.compile(r"^https?://([a-z0-9-]+---)?kestrel-[a-z0-9]+-[a-z]{2}\.a\.run\.app([:/]|$)")
_TIMEOUT = 15


def extract_links(markdown: str) -> list[str]:
    """Return the http(s) URLs in a Markdown text, de-duplicated, in order."""
    seen: list[str] = []
    for match in _URL.finditer(markdown):
        url = match.group(0).rstrip(_TRAILING)
        # an inline link's URL ends at its closing parenthesis
        if "](" in markdown[max(0, match.start() - 2) : match.start()]:
            url = url.split(")")[0]
        if _SKIP_HOST.match(url) or _OWN_SERVICE.match(url) or "{" in url.split("/")[2]:  # reserved hosts; code templates like https://{host}
            continue
        if url not in seen:
            seen.append(url)
    return seen


def _status(url: str) -> int | str:
    for method in ("HEAD", "GET"):
        req = urllib.request.Request(url, method=method, headers={"User-Agent": _UA})
        try:
            with urllib.request.urlopen(req, timeout=_TIMEOUT) as resp:
                return resp.status
        except urllib.error.HTTPError as exc:
            if method == "HEAD" and exc.code in (403, 405, 429):
                continue
            return exc.code
        except Exception as exc:  # network errors are reported, not raised
            return type(exc).__name__
    return "unreachable"


def main(argv: list[str]) -> int:
    root = Path(argv[1] if len(argv) > 1 else "book")
    links: dict[str, Path] = {}
    for md in sorted(root.rglob("*.md")):
        for url in extract_links(md.read_text(encoding="utf-8")):
            links.setdefault(url, md)
    broken = 0
    for url, md in links.items():
        status = _status(url)
        if not (isinstance(status, int) and status < 400):
            broken += 1
            print(f"BROKEN {status} {url} ({md})")
    if broken:
        return 1
    print(f"OK {len(links)} links")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
