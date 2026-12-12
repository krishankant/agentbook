"""Rate limits (chapter 26)."""

from kestrel.limits import TokenBucket, client_ip


def test_bucket_allows_burst_then_waits():
    t = [0.0]
    b = TokenBucket(rate_per_min=6, burst=3, clock=lambda: t[0])
    assert [b.take("ana") for _ in range(3)] == [0, 0, 0]  # the burst
    wait = b.take("ana")
    assert 9.9 < wait <= 10.0  # 6 a minute = one every 10 s


def test_bucket_refills():
    t = [0.0]
    b = TokenBucket(rate_per_min=6, burst=3, clock=lambda: t[0])
    for _ in range(3):
        b.take("ana")
    t[0] = 10.0
    assert b.take("ana") == 0 and b.take("ana") > 0
    t[0] = 1000.0
    assert [b.take("ana") for _ in range(4)][:3] == [0, 0, 0]  # refills only up to the burst


def test_buckets_are_per_key():
    b = TokenBucket(rate_per_min=6, burst=1, clock=lambda: 0.0)
    assert b.take("ana") == 0 and b.take("ben") == 0 and b.take("ana") > 0


def test_bucket_forgets_idle_keys():
    t = [0.0]
    b = TokenBucket(rate_per_min=6, burst=3, clock=lambda: t[0])
    for i in range(1000):
        b.take(f"ip-{i}")
    t[0] = 3600.0
    b.take("new")
    assert len(b._buckets) < 10  # full buckets are dropped: memory doesn't grow with every visitor


def test_ip_from_last_forwarded_hop():
    # the client can write anything into X-Forwarded-For; Google's front end appends the address it saw
    assert client_ip("6.6.6.6, 203.0.113.7", "169.254.1.1") == "203.0.113.7"
    assert client_ip("203.0.113.7", "169.254.1.1") == "203.0.113.7"
    assert client_ip(None, "127.0.0.1") == "127.0.0.1"
    assert client_ip("  ", "127.0.0.1") == "127.0.0.1"
