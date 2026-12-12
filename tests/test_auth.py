from kestrel.storage import SQLiteStore
from kestrel.web.auth import COOKIE_SECONDS, CODE_SECONDS, MAX_ATTEMPTS, Codes, read_cookie, sign

SECRET = b"s" * 32
ANA = "ana.ruiz@mail.example"
KNOWN = {ANA, "ben.okafor@mail.example"}


def test_cookie_roundtrip():
    assert read_cookie(sign(ANA, SECRET, now=1000.0), SECRET, now=1001.0) == ANA


def test_tampered_cookie_rejected():
    value = sign(ANA, SECRET, now=1000.0)
    payload, mac = value.split(".")
    other = sign("ben.okafor@mail.example", SECRET, now=1000.0).split(".")[0]
    assert read_cookie(f"{other}.{mac}", SECRET, now=1001.0) is None      # someone else's name, Ana's signature
    assert read_cookie(f"{payload}.{mac[:-2]}xx", SECRET, now=1001.0) is None
    assert read_cookie(value, b"t" * 32, now=1001.0) is None               # signed with another secret
    for junk in ("", "abc", "a.b.c", ".", "%%%.%%%"):
        assert read_cookie(junk, SECRET, now=1001.0) is None


def test_expired_cookie_rejected():
    value = sign(ANA, SECRET, now=1000.0)
    assert read_cookie(value, SECRET, now=1000.0 + COOKIE_SECONDS - 1) == ANA
    assert read_cookie(value, SECRET, now=1000.0 + COOKIE_SECONDS + 1) is None


class Outbox:
    def __init__(self):
        self.sent = []

    def __call__(self, email, code):
        self.sent.append((email, code))


def _codes(tmp_path, clock):
    outbox = Outbox()
    codes = Codes(SQLiteStore(tmp_path / "k.db"), SECRET, KNOWN, now=lambda: clock[0], outbox=outbox)
    return codes, outbox


def test_code_signs_in_once(tmp_path):
    clock = [1000.0]
    codes, outbox = _codes(tmp_path, clock)
    codes.issue(" Ana.Ruiz@Mail.Example ")
    (email, code), = outbox.sent
    assert email == ANA and len(code) == 6 and code.isdigit()
    assert codes.verify(ANA, code) == ANA
    assert codes.verify(ANA, code) is None  # single use


def test_code_single_use_and_expiry(tmp_path):
    clock = [1000.0]
    codes, outbox = _codes(tmp_path, clock)
    codes.issue(ANA)
    clock[0] += CODE_SECONDS + 1
    assert codes.verify(ANA, outbox.sent[0][1]) is None


def test_code_attempt_limit(tmp_path):
    clock = [1000.0]
    codes, outbox = _codes(tmp_path, clock)
    codes.issue(ANA)
    right = outbox.sent[0][1]
    wrong = "000000" if right != "000000" else "111111"
    for _ in range(MAX_ATTEMPTS):
        assert codes.verify(ANA, wrong) is None
    assert codes.verify(ANA, right) is None  # the 6th try fails even with the right code


def test_new_code_replaces_old(tmp_path):
    clock = [1000.0]
    codes, outbox = _codes(tmp_path, clock)
    codes.issue(ANA)
    codes.issue(ANA)
    first, second = outbox.sent[0][1], outbox.sent[1][1]
    if first != second:
        assert codes.verify(ANA, first) is None
    assert codes.verify(ANA, second) == ANA


def test_unknown_email_looks_like_known(tmp_path):
    clock = [1000.0]
    codes, outbox = _codes(tmp_path, clock)
    assert codes.issue("nobody@mail.example") == codes.issue(ANA)  # same answer either way
    assert [e for e, _ in outbox.sent] == [ANA]                   # but only a customer gets a code
    assert codes.verify("nobody@mail.example", "123456") is None


def test_codes_are_stored_hashed(tmp_path):
    clock = [1000.0]
    codes, outbox = _codes(tmp_path, clock)
    codes.issue(ANA)
    raw = (tmp_path / "k.db").read_bytes()
    assert outbox.sent[0][1].encode() not in raw and ANA.encode() not in raw


def test_reissue_does_not_reset_attempts(tmp_path):
    # Final review: "request a code, guess 5 times, repeat" was unlimited. Wrong guesses now count per
    # email per UTC day, whichever code they were aimed at.
    from kestrel.web.auth import MAX_GUESSES_PER_DAY

    clock = [1_800_000_000.0]
    codes, outbox = _codes(tmp_path, clock)
    wrong = 0
    while wrong < MAX_GUESSES_PER_DAY:
        codes.issue(ANA)
        for _ in range(MAX_ATTEMPTS):
            if wrong < MAX_GUESSES_PER_DAY:
                codes.verify(ANA, "000000" if outbox.sent[-1][1] != "000000" else "111111")
                wrong += 1
    sent_before = len(outbox.sent)
    codes.issue(ANA)
    assert len(outbox.sent) == sent_before            # no new code today: the same answer, silently
    right = outbox.sent[-1][1]
    assert codes.verify(ANA, right) is None            # even a right code, for the rest of the day
    clock[0] += 86_400                                 # tomorrow
    codes.issue(ANA)
    assert codes.verify(ANA, outbox.sent[-1][1]) == ANA
