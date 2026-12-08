from limiter import TokenBucket


def test_burst_then_deny():
    bucket = TokenBucket(3, 1)
    assert bucket.allow(0) is True
    assert bucket.allow(0) is True
    assert bucket.allow(0) is True
    assert bucket.allow(0) is False


def test_fractional_refill():
    bucket = TokenBucket(1, 1)
    assert bucket.allow(0) is True
    assert bucket.allow(0.5) is False
    assert bucket.allow(1.0) is True


def test_idle_cap():
    bucket = TokenBucket(2, 10)
    assert bucket.allow(0) is True
    assert bucket.allow(0) is True
    assert bucket.allow(0) is False
    assert bucket.allow(100) is True
    assert bucket.allow(100) is True
    assert bucket.allow(100) is False
