from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
import psycopg
from redis.asyncio import Redis

from documind.application.health import Probe
from documind.infrastructure.object_storage import S3ObjectStorage
from documind.infrastructure.settings import DocumentSettings, Settings


@asynccontextmanager
async def open_probes(settings: Settings) -> AsyncIterator[dict[str, Probe]]:
    host = "127.0.0.1"
    documents = DocumentSettings()
    storage = (
        S3ObjectStorage.from_env(documents) if documents.object_access_key_id is not None else None
    )
    qdrant_endpoint = (
        str(settings.qdrant_url).rstrip("/")
        if settings.qdrant_url
        else f"http://{host}:{settings.qdrant_port}"
    )
    async with (
        httpx.AsyncClient(trust_env=False, timeout=settings.probe_timeout_seconds) as http,
        Redis.from_url(settings.redis_connection_url(0)) as redis,
    ):

        async def postgres() -> None:
            async with await psycopg.AsyncConnection.connect(
                settings.postgres_conninfo()
            ) as connection:
                await connection.execute("SELECT 1")

        async def ping_redis() -> None:
            await redis.ping()

        async def qdrant() -> None:
            response = await http.get(
                f"{qdrant_endpoint}/collections",
                headers={"api-key": settings.qdrant_api_key.get_secret_value()},
            )
            response.raise_for_status()

        async def minio() -> None:
            if storage is not None:
                await storage.check_bucket()
                return
            response = await http.get(f"http://{host}:{settings.minio_port}/minio/health/ready")
            response.raise_for_status()

        yield {"postgres": postgres, "qdrant": qdrant, "redis": ping_redis, "minio": minio}
