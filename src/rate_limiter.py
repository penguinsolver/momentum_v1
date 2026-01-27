"""Rate limiter for Polymarket API calls."""
import asyncio
import time
from dataclasses import dataclass, field
from typing import Dict
import logging

logger = logging.getLogger(__name__)


@dataclass
class TokenBucket:
    """Token bucket rate limiter."""
    rate: float  # tokens per second
    capacity: float  # maximum tokens
    tokens: float = field(default=0.0)
    last_update: float = field(default_factory=time.time)
    
    def __post_init__(self):
        self.tokens = self.capacity
    
    def _refill(self) -> None:
        """Refill tokens based on time elapsed."""
        now = time.time()
        elapsed = now - self.last_update
        self.tokens = min(self.capacity, self.tokens + elapsed * self.rate)
        self.last_update = now
    
    def try_acquire(self, tokens: float = 1.0) -> bool:
        """Try to acquire tokens without blocking."""
        self._refill()
        if self.tokens >= tokens:
            self.tokens -= tokens
            return True
        return False
    
    async def acquire(self, tokens: float = 1.0) -> None:
        """Acquire tokens, waiting if necessary."""
        while not self.try_acquire(tokens):
            # Calculate wait time
            needed = tokens - self.tokens
            wait_time = needed / self.rate
            await asyncio.sleep(min(wait_time, 0.1))


class RateLimiter:
    """Rate limiter for different API endpoints.
    
    Limits are set conservatively, well under Polymarket's actual limits:
    - Order placement: 5/s (actual: 50/s burst)
    - Book queries: 10/s (actual: 150/s)
    - General API: 50/s (actual: 1500/s)
    - Claims: 1/60s (conservative to avoid issues)
    """
    
    def __init__(self):
        self._buckets: Dict[str, TokenBucket] = {
            "order": TokenBucket(rate=5.0, capacity=10.0),
            "book": TokenBucket(rate=10.0, capacity=20.0),
            "general": TokenBucket(rate=50.0, capacity=100.0),
            "claim": TokenBucket(rate=1/60, capacity=1.0),
        }
    
    async def acquire(self, bucket_name: str = "general", tokens: float = 1.0) -> None:
        """Acquire tokens from a specific bucket."""
        if bucket_name not in self._buckets:
            bucket_name = "general"
        await self._buckets[bucket_name].acquire(tokens)
        logger.debug(f"Rate limit acquired: {bucket_name}")
    
    def try_acquire(self, bucket_name: str = "general", tokens: float = 1.0) -> bool:
        """Try to acquire tokens without blocking."""
        if bucket_name not in self._buckets:
            bucket_name = "general"
        return self._buckets[bucket_name].try_acquire(tokens)
    
    def get_status(self) -> dict:
        """Get current rate limiter status."""
        return {
            name: {
                "tokens_available": round(bucket.tokens, 2),
                "capacity": bucket.capacity,
                "rate_per_second": bucket.rate,
            }
            for name, bucket in self._buckets.items()
        }


# Global instance
_rate_limiter: RateLimiter | None = None


def get_rate_limiter() -> RateLimiter:
    """Get the global rate limiter."""
    global _rate_limiter
    if _rate_limiter is None:
        _rate_limiter = RateLimiter()
    return _rate_limiter
