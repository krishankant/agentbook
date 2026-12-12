"""Signing in: a one-time code by email, then a signed cookie (chapter 23).

1. The customer types their email. If it belongs to a customer, a 6-digit code
   is "sent" to it. Here the outbox is a log line; a real shop plugs an email
   service into the same function. The answer is the same whether or not the
   email has an account, so nobody can use the form to test who is a customer.
2. The customer types the code. It works once, for 10 minutes, with 5 tries.
3. The server sets a cookie saying who they are, signed with a secret only the
   server knows, so changing the name inside it breaks the signature.

The code and the email are stored only as hashes: a copy of the database
does not give anyone a working code.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import secrets
from collections.abc import Callable

from kestrel.storage import Store

COOKIE = "kestrel_id"
COOKIE_SECONDS = 7 * 24 * 3600   # a sign-in lasts a week
CODE_SECONDS = 10 * 60           # a code lasts 10 minutes
MAX_ATTEMPTS = 5                 # wrong guesses before a code stops working
MAX_GUESSES_PER_DAY = 20         # wrong guesses per email per UTC day, across every code issued (final review)

log = logging.getLogger("kestrel.outbox")


def sign(subject: str, secret: bytes, now: float, ttl: float = COOKIE_SECONDS) -> str:
    """A cookie value: who, and until when, then a signature over both."""
    payload = _b64(json.dumps({"sub": subject, "exp": int(now + ttl)}, separators=(",", ":")).encode())
    return f"{payload}.{_mac(secret, payload)}"


def read_cookie(value: str, secret: bytes, now: float) -> str | None:
    """Who the cookie says, if the signature is right and it hasn't expired; otherwise None."""
    try:
        payload, mac = value.split(".")
        if not hmac.compare_digest(mac, _mac(secret, payload)):
            return None
        data = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        if not isinstance(data, dict) or not isinstance(data.get("sub"), str) or now > float(data["exp"]):
            return None
        return data["sub"]
    except (ValueError, KeyError, TypeError):
        return None


def log_outbox(email: str, code: str) -> None:
    """The book's stand-in for sending an email: the code goes to the server's log."""
    log.warning("OUTBOX to=%s code=%s", email, code)


class Codes:
    def __init__(self, store: Store, secret: bytes, customers: set[str], now: Callable[[], float],
                 outbox: Callable[[str, str], None] = log_outbox) -> None:
        self.store = store
        self.secret = secret
        self.customers = {c.lower() for c in customers}
        self.now = now
        self.outbox = outbox

    def issue(self, email: str) -> None:
        """Send a code if this is a customer. Returns nothing either way."""
        email = email.strip().lower()
        if email not in self.customers:
            return
        if self._guesses_today(email) >= MAX_GUESSES_PER_DAY:
            return  # no new code until tomorrow; the caller still says "sent", as for anyone
        code = f"{secrets.randbelow(10**6):06d}"
        self.store.put_record("codes", self._key(email), {
            "hash": self._code_hash(email, code), "expires": self.now() + CODE_SECONDS, "attempts": 0})
        self.outbox(email, code)

    def verify(self, email: str, code: str) -> str | None:
        """The customer's email if the code is right; None otherwise. A right code works once."""
        email = email.strip().lower()
        if self._guesses_today(email) >= MAX_GUESSES_PER_DAY:
            return None  # a new code resets a code's 5 attempts, never this
        key = self._key(email)
        record = self.store.get_record("codes", key)
        if record is None:
            return None
        if self.now() > record["expires"] or record["attempts"] >= MAX_ATTEMPTS:
            self.store.delete_record("codes", key)
            return None
        if not hmac.compare_digest(record["hash"], self._code_hash(email, code.strip())):
            self.store.put_record("codes", key, {**record, "attempts": record["attempts"] + 1})
            day = self._day_key(email)
            self.store.put_record("guesses", day, {"n": self._guesses_today(email) + 1})
            return None
        self.store.delete_record("codes", key)
        return email

    def _guesses_today(self, email: str) -> int:
        return (self.store.get_record("guesses", self._day_key(email)) or {}).get("n", 0)

    def _day_key(self, email: str) -> str:
        day = int(self.now() // 86_400)  # the UTC day number
        return f"{self._key(email)}:{day}"

    def _key(self, email: str) -> str:
        return hashlib.sha256(email.encode()).hexdigest()

    def _code_hash(self, email: str, code: str) -> str:
        return _mac(self.secret, f"{email}:{code}")


def _mac(secret: bytes, text: str) -> str:
    return _b64(hmac.new(secret, text.encode(), hashlib.sha256).digest())


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")
