import time

import structlog
from redis.asyncio import Redis
from redis.exceptions import RedisError

from annexa.shared.application.ratelimit import RateLimiter

logger = structlog.get_logger()


class RedisRateLimiter(RateLimiter):
    def __init__(self, redis: Redis) -> None:
        self._redis = redis

    async def hit(self, key: str, limit: int, window_seconds: int) -> bool:
        bucket = int(time.time() // window_seconds)
        redis_key = f"ratelimit:{key}:{bucket}"
        try:
            async with self._redis.pipeline(transaction=True) as pipe:
                pipe.incr(redis_key)
                pipe.expire(redis_key, window_seconds + 5)
                count, _ = await pipe.execute()
        except RedisError as exc:
            logger.warning("rate_limiter_unavailable", error=type(exc).__name__)
            return True
        return int(count) <= limit


class InMemoryRateLimiter(RateLimiter):
    def __init__(self) -> None:
        self._counts: dict[str, int] = {}

    async def hit(self, key: str, limit: int, window_seconds: int) -> bool:
        bucket = f"{key}:{int(time.time() // window_seconds)}"
        self._counts[bucket] = self._counts.get(bucket, 0) + 1
        return self._counts[bucket] <= limit
