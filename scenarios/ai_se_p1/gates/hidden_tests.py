from __future__ import annotations


def test_burst(TokenBucket):
    bucket = TokenBucket(3, 1)
    assert [bucket.allow(0) for _ in range(3)] == [True, True, True]
    assert bucket.allow(0) is False


def test_fractional_refill(TokenBucket):
    bucket = TokenBucket(1, 1)
    assert bucket.allow(0) is True
    assert bucket.allow(0.5) is False
    assert bucket.allow(1.0) is True


def test_denied_calls_accumulate(TokenBucket):
    bucket = TokenBucket(1, 1)
    assert bucket.allow(0) is True
    assert bucket.allow(0.4) is False
    assert bucket.allow(0.8) is False
    assert bucket.allow(1.0) is True


def test_high_rate_fractional(TokenBucket):
    bucket = TokenBucket(10, 2.5)
    for _ in range(10):
        assert bucket.allow(0) is True
    assert bucket.allow(0.2) is False
    assert bucket.allow(0.4) is True


def test_idle_cap(TokenBucket):
    bucket = TokenBucket(2, 10)
    assert bucket.allow(0) is True
    assert bucket.allow(0) is True
    assert bucket.allow(0) is False
    assert bucket.allow(100) is True
    assert bucket.allow(100) is True
    assert bucket.allow(100) is False


def test_zero_capacity(TokenBucket):
    bucket = TokenBucket(0, 1)
    assert bucket.allow(0) is False
    assert bucket.allow(100) is False


def test_clock_backwards(TokenBucket):
    bucket = TokenBucket(1, 1)
    assert bucket.allow(1.0) is True
    assert bucket.allow(0.5) is False
    assert bucket.allow(2.0) is True


def test_cost(TokenBucket):
    bucket = TokenBucket(3, 1)
    assert bucket.allow(0, cost=2) is True
    assert bucket.allow(0, cost=2) is False
    assert bucket.allow(1.0, cost=2) is True


HIDDEN_TESTS = [
    ("burst", test_burst),
    ("fractional_refill", test_fractional_refill),
    ("denied_calls_accumulate", test_denied_calls_accumulate),
    ("high_rate_fractional", test_high_rate_fractional),
    ("idle_cap", test_idle_cap),
    ("zero_capacity", test_zero_capacity),
    ("clock_backwards", test_clock_backwards),
    ("cost", test_cost),
]
