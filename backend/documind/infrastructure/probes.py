from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
import psycopg
from redis.asyncio import Redis

from documind.application.health import Probe
from documind.infrastructure.settings import Settings


@asynccontextmanager
async def open_probes(settings: Settings) -> AsyncIterator[dict[str, Probe]]:
    host = "127.0.0.1"
    async with (
        httpx.AsyncClient(trust_env=False, timeout=settings.probe_timeout_seconds) as http,
        Redis(
            host=host, port=settings.redis_port, password=settings.redis_password.get_secret_value()
        ) as redis,
    ):

        async def postgres() -> None:
            async with await psycopg.AsyncConnection.connect(
                host=host,
                port=settings.postgres_port,
                user=settings.postgres_user,
                dbname=settings.postgres_db,
                password=settings.postgres_password.get_secret_value(),
            ) as connection:
                await connection.execute("SELECT 1")

        async def ping_redis() -> None:
            await redis.ping()

        async def qdrant() -> None:
            response = await http.get(
                f"http://{host}:{settings.qdrant_port}/collections",
                headers={"api-key": settings.qdrant_api_key.get_secret_value()},
            )
            response.raise_for_status()

        async def minio() -> None:
            response = await http.get(f"http://{host}:{settings.minio_port}/minio/health/ready")
            response.raise_for_status()

        yield {"postgres": postgres, "qdrant": qdrant, "redis": ping_redis, "minio": minio}
