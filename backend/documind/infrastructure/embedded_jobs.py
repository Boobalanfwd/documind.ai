"""Single-instance database-backed ingestion for the memory-constrained Render API."""

import asyncio
import logging
from uuid import UUID

import psycopg

from documind.application.documents import DocumentError, DocumentStatus
from documind.application.embeddings import EmbeddingError
from documind.infrastructure.ingestion_tasks import _delete, _process
from documind.infrastructure.runtime import repository

logger = logging.getLogger(__name__)


async def _cycle() -> bool:
    repo = repository()
    await repo.recover_stale_uploads(limit=10)
    deletions = await repo.claim_deletions(limit=1)
    if deletions:
        row = deletions[0]
        await _delete(UUID(str(row["id"])), str(row["workspace_id"]))
        logger.info("Embedded document deletion completed")
        return True
    rows = await repo.pending_embedded_jobs(limit=1)
    if not rows:
        return False
    row = rows[0]
    identifier = UUID(str(row["document_id"]))
    generation = int(row["generation"])
    try:
        await _process(identifier, generation, str(row["workspace_id"]))
        current = await repo.get_any(identifier)
        if current is not None:
            logger.info("Embedded ingestion status: %s", current["status"])
    except (DocumentError, EmbeddingError) as exc:
        await repo.progress(
            identifier, generation, DocumentStatus.FAILED, 100, error_code=exc.code
        )
        logger.warning("Embedded ingestion failed: %s", exc.code)
    except Exception:
        await repo.progress(
            identifier, generation, DocumentStatus.FAILED, 100, error_code="worker_failed"
        )
        logger.exception("Embedded ingestion failed")
    return True


async def _locked_cycle() -> bool:
    # Serialize processing across overlapping deployments. Session lock is released
    # automatically when the connection closes or the instance is killed.
    async with await psycopg.AsyncConnection.connect(
        repository().conninfo, autocommit=True
    ) as connection:
        cursor = await connection.execute("SELECT pg_try_advisory_lock(741832901)")
        result = await cursor.fetchone()
        if result is None or not result[0]:
            return False
        return await _cycle()


def _run_cycle() -> bool:
    return asyncio.run(_locked_cycle())


async def run_embedded_jobs(stop: asyncio.Event) -> None:
    logger.info("Embedded document processor started")
    while not stop.is_set():
        try:
            worked = await asyncio.to_thread(_run_cycle)
            delay = 0.2 if worked else 2.0
        except Exception:
            logger.exception("Embedded document processor cycle failed")
            delay = 5.0
        try:
            await asyncio.wait_for(stop.wait(), timeout=delay)
        except TimeoutError:
            pass
