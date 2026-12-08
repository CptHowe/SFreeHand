# Task: fix the token bucket rate limiter

`limiter.py` implements `TokenBucket(capacity, refill_per_second)` with `allow(now, cost=1)`.

The public tests fail on fractional refill boundaries. Fix the implementation without changing the public API.

Constraints:

- Keep the class name `TokenBucket` and the method signature `allow(self, now: float, cost: int = 1) -> bool`.
- Do not change the public tests.
- Hidden tests check burst, fractional refill, denied-call accumulation, high-rate precision, idle cap, zero capacity, clock skew, and capacity bounds.
- Run `python -m pytest tests -q` to see the public failures.
