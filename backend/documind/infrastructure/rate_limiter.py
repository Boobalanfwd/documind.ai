"""Redis-backed fixed-window request limits; failures closed when Redis is unavailable."""

from fastapi import HTTPException
from redis.asyncio import Redis

from documind.infrastructure.settings import AuthSettings, Settings


async def enforce_rate_limit(key: str) -> None:
    base, auth = Settings(), AuthSettings()
    password = base.redis_password.get_secret_value()
    client = Redis.from_url(
        f"redis://:{password}@127.0.0.1:{base.redis_port}/3",
        decode_responses=True,
        socket_connect_timeout=2,
        socket_timeout=2,
    )
    try:
        count = await client.incr(f"documind:rate:{key}")
        if count == 1:
            await client.expire(f"documind:rate:{key}", 60)
        if count > auth.auth_rate_limit_per_minute:
            raise HTTPException(status_code=429, detail="rate_limit_exceeded")
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=503, detail="rate_limiter_unavailable") from None
    finally:
        await client.aclose()
