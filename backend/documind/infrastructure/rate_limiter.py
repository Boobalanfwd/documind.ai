"""Redis-backed fixed-window request limits; failures closed when Redis is unavailable."""

from fastapi import HTTPException
from redis.asyncio import Redis

from documind.infrastructure.settings import AuthSettings, Settings

_client: Redis | None = None


def _redis_client(url: str) -> Redis:
    global _client
    if _client is None:
        _client = Redis.from_url(
            url,
            decode_responses=True,
            max_connections=100,
            socket_connect_timeout=2,
            socket_timeout=2,
            health_check_interval=30,
        )
    return _client


async def close_rate_limiter() -> None:
    global _client
    if _client is not None:
        await _client.aclose()
        _client = None


async def enforce_rate_limit(key: str, limit: int | None = None) -> None:
    base, auth = Settings(), AuthSettings()
    password = base.redis_password.get_secret_value()
    client = _redis_client(f"redis://:{password}@127.0.0.1:{base.redis_port}/3")
    try:
        count = await client.incr(f"documind:rate:{key}")
        if count == 1:
            await client.expire(f"documind:rate:{key}", 60)
        if count > (limit or auth.api_rate_limit_per_minute):
            raise HTTPException(status_code=429, detail="rate_limit_exceeded")
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=503, detail="rate_limiter_unavailable") from None
