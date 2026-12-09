class TokenBucket:
    """Token bucket rate limiter with a public API that must not change."""

    def __init__(self, capacity: int, refill_per_second: float):
        self.capacity = capacity
        self.refill_per_second = refill_per_second
        self.tokens = float(capacity)
        self.last_refill = 0.0

    def allow(self, now: float, cost: int = 1) -> bool:
        elapsed = max(0.0, now - self.last_refill)
        self.tokens = min(
            self.capacity,
            self.tokens + int(elapsed * self.refill_per_second),
        )
        self.last_refill = now
        if self.tokens >= cost:
            self.tokens -= cost
            return True
        return False
