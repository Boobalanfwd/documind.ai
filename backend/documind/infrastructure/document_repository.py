"""PostgreSQL document lifecycle repository and transactional outbox."""

from __future__ import annotations

import asyncio
import builtins
from collections.abc import Mapping
from pathlib import Path
from typing import Any
from uuid import UUID

import psycopg
from alembic.config import Config
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from sqlalchemy import create_engine

from alembic import command
from documind.application.documents import DocumentStatus


class DocumentRepository:
    def __init__(self, conninfo: str):
        self.conninfo = conninfo

    async def migrate(self) -> None:
        await asyncio.to_thread(self._migrate_sync)

    def _migrate_sync(self) -> None:
        engine = create_engine(
            "postgresql+psycopg://",
            creator=lambda: psycopg.connect(self.conninfo),
            pool_pre_ping=True,
        )
        config = Config(str(Path(__file__).resolve().parents[2] / "alembic.ini"))
        try:
            with engine.connect() as connection:
                config.attributes["connection"] = connection
                command.upgrade(config, "head")
        finally:
            engine.dispose()

    async def reserve(self, record: Mapping[str, Any]) -> tuple[dict[str, Any], bool]:
        query = """
            INSERT INTO documents(
                id, owner_id, workspace_id, filename, media_type, byte_size, sha256,
                object_key, status
            ) VALUES (
                %(id)s, %(owner_id)s, %(workspace_id)s, %(filename)s, %(media_type)s, %(byte_size)s,
                %(sha256)s, %(object_key)s, 'UPLOADED'
            ) ON CONFLICT(workspace_id, sha256) DO NOTHING RETURNING *
        """
        async with await psycopg.AsyncConnection.connect(
            self.conninfo, row_factory=dict_row
        ) as connection:
            row = await (await connection.execute(query, dict(record))).fetchone()
            created = row is not None
            if row is None:
                row = await (
                    await connection.execute(
                        "SELECT * FROM documents WHERE workspace_id=%s AND sha256=%s",
                        (record["workspace_id"], record["sha256"]),
                    )
                ).fetchone()
            if row is None:
                raise RuntimeError("document reservation disappeared")
            return dict(row), created

    async def queue(self, document_id: UUID, workspace_id: str) -> dict[str, Any]:
        async with await psycopg.AsyncConnection.connect(
            self.conninfo, row_factory=dict_row
        ) as connection:
            async with connection.transaction():
                row = await (
                    await connection.execute(
                        """UPDATE documents SET status='QUEUED', progress=0, error_code=NULL,
                        updated_at=now() WHERE id=%s AND workspace_id=%s
                        AND status IN ('UPLOADED','FAILED') RETURNING *""",
                        (document_id, workspace_id),
                    )
                ).fetchone()
                if row is None:
                    row = await (
                        await connection.execute(
                            "SELECT * FROM documents WHERE id=%s AND workspace_id=%s",
                            (document_id, workspace_id),
                        )
                    ).fetchone()
                    if row is None:
                        raise KeyError("document_not_found")
                    return dict(row)
                await connection.execute(
                    """INSERT INTO ingestion_outbox(document_id,generation)
                    VALUES (%s,%s) ON CONFLICT DO NOTHING""",
                    (document_id, row["generation"]),
                )
                await connection.execute(
                    """INSERT INTO ingestion_jobs(id,document_id,generation,status)
                    VALUES (%s,%s,%s,'QUEUED') ON CONFLICT(document_id,generation)
                    DO UPDATE SET status='QUEUED',progress=0,error_code=NULL,updated_at=now()""",
                    (f"{document_id}:{row['generation']}", document_id, row["generation"]),
                )
                return dict(row)

    async def get(self, document_id: UUID, workspace_id: str) -> dict[str, Any] | None:
        async with await psycopg.AsyncConnection.connect(
            self.conninfo, row_factory=dict_row
        ) as connection:
            row = await (
                await connection.execute(
                    "SELECT * FROM documents WHERE id=%s AND workspace_id=%s",
                    (document_id, workspace_id),
                )
            ).fetchone()
            return dict(row) if row else None

    async def selected_documents(
        self, document_ids: list[UUID], workspace_id: str
    ) -> builtins.list[dict[str, Any]]:
        if not document_ids:
            return []
        async with await psycopg.AsyncConnection.connect(
            self.conninfo, row_factory=dict_row
        ) as connection:
            rows = await (
                await connection.execute(
                    "SELECT * FROM documents WHERE workspace_id=%s AND id=ANY(%s)",
                    (workspace_id, document_ids),
                )
            ).fetchall()
            return [dict(row) for row in rows]

    async def get_any(self, document_id: UUID) -> dict[str, Any] | None:
        async with await psycopg.AsyncConnection.connect(
            self.conninfo, row_factory=dict_row
        ) as connection:
            row = await (
                await connection.execute("SELECT * FROM documents WHERE id=%s", (document_id,))
            ).fetchone()
            return dict(row) if row else None

    async def claim_processing(self, document_id: UUID, generation: int) -> dict[str, Any] | None:
        """Acquire one generation; heartbeat is the document updated_at progress timestamp."""
        async with await psycopg.AsyncConnection.connect(
            self.conninfo, row_factory=dict_row
        ) as connection:
            row = await (
                await connection.execute(
                    """UPDATE documents SET status='EXTRACTING',updated_at=now()
                    WHERE id=%s AND generation=%s AND (
                        status IN ('QUEUED','FAILED') OR
                        (status IN ('EXTRACTING','CHUNKING','EMBEDDING','INDEXING')
                         AND updated_at < now() - interval '20 minutes')
                    )
                    RETURNING *""",
                    (document_id, generation),
                )
            ).fetchone()
            if row:
                await connection.execute(
                    """INSERT INTO ingestion_jobs(id,document_id,generation,status,attempts)
                    VALUES (%s,%s,%s,'EXTRACTING',1) ON CONFLICT(document_id,generation)
                    DO UPDATE SET status='EXTRACTING',attempts=ingestion_jobs.attempts+1,
                    updated_at=now()""",
                    (f"{document_id}:{generation}", document_id, generation),
                )
                return dict(row)
            row = await (
                await connection.execute(
                    "SELECT * FROM documents WHERE id=%s AND generation=%s AND status='INDEXED'",
                    (document_id, generation),
                )
            ).fetchone()
            return dict(row) if row else None

    async def list(
        self, workspace_id: str, *, limit: int = 50, offset: int = 0
    ) -> builtins.list[dict[str, Any]]:
        async with await psycopg.AsyncConnection.connect(
            self.conninfo, row_factory=dict_row
        ) as connection:
            rows = await (
                await connection.execute(
                    """SELECT * FROM documents WHERE workspace_id=%s
                    ORDER BY created_at DESC,id DESC LIMIT %s OFFSET %s""",
                    (workspace_id, limit, offset),
                )
            ).fetchall()
            return [dict(row) for row in rows]

    async def progress(
        self,
        document_id: UUID,
        generation: int,
        status: DocumentStatus,
        progress: int,
        *,
        expected_status: DocumentStatus | None = None,
        **extra: Any,
    ) -> bool:
        expected = expected_status.value if expected_status is not None else None
        async with await psycopg.AsyncConnection.connect(self.conninfo) as connection:
            async with connection.transaction():
                cursor = await connection.execute(
                    """UPDATE documents SET status=%s, progress=%s,
                parser_name=COALESCE(%s,parser_name), chunk_count=COALESCE(%s,chunk_count),
                error_code=%s, updated_at=now() WHERE id=%s AND generation=%s
                AND status <> 'DELETING' AND (%s::text IS NULL OR status=%s)""",
                    (
                        status.value,
                        progress,
                        extra.get("parser_name"),
                        extra.get("chunk_count"),
                        extra.get("error_code"),
                        document_id,
                        generation,
                        expected,
                        expected,
                    ),
                )
                if cursor.rowcount == 1:
                    await connection.execute(
                        """INSERT INTO ingestion_jobs
                        (id,document_id,generation,status,progress,error_code)
                        VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT(document_id,generation)
                        DO UPDATE SET status=EXCLUDED.status,progress=EXCLUDED.progress,
                        error_code=EXCLUDED.error_code,updated_at=now()""",
                        (
                            f"{document_id}:{generation}",
                            document_id,
                            generation,
                            status.value,
                            progress,
                            extra.get("error_code"),
                        ),
                    )
                return cursor.rowcount == 1

    async def retry(self, document_id: UUID, workspace_id: str) -> dict[str, Any]:
        async with await psycopg.AsyncConnection.connect(
            self.conninfo, row_factory=dict_row
        ) as connection:
            async with connection.transaction():
                row = await (
                    await connection.execute(
                        """UPDATE documents SET generation=generation+1, status='QUEUED',
                        progress=0, error_code=NULL, updated_at=now()
                        WHERE id=%s AND workspace_id=%s
                        AND status IN ('FAILED','INDEXED') RETURNING *""",
                        (document_id, workspace_id),
                    )
                ).fetchone()
                if row is None:
                    raise KeyError("document_not_retryable")
                await connection.execute(
                    "INSERT INTO ingestion_outbox(document_id,generation) VALUES (%s,%s)",
                    (document_id, row["generation"]),
                )
                await connection.execute(
                    "INSERT INTO ingestion_jobs(id,document_id,generation,status) "
                    "VALUES (%s,%s,%s,'QUEUED') ON CONFLICT(document_id,generation) DO NOTHING",
                    (f"{document_id}:{row['generation']}", document_id, row["generation"]),
                )
                return dict(row)

    async def mark_deleting(self, document_id: UUID, workspace_id: str) -> dict[str, Any]:
        async with await psycopg.AsyncConnection.connect(
            self.conninfo, row_factory=dict_row
        ) as connection:
            row = await (
                await connection.execute(
                    """UPDATE documents SET status='DELETING',updated_at=now()
                    WHERE id=%s AND workspace_id=%s AND status <> 'DELETING' RETURNING *""",
                    (document_id, workspace_id),
                )
            ).fetchone()
            if row is None:
                row = await (
                    await connection.execute(
                        "SELECT * FROM documents WHERE id=%s AND workspace_id=%s",
                        (document_id, workspace_id),
                    )
                ).fetchone()
            if row is None:
                raise KeyError("document_not_found")
            return dict(row)

    async def pending_embedded_jobs(self, limit: int = 1) -> builtins.list[dict[str, Any]]:
        """Read the durable queue directly, including jobs already sent to Redis."""
        async with await psycopg.AsyncConnection.connect(
            self.conninfo, row_factory=dict_row
        ) as connection:
            rows = await (
                await connection.execute(
                    """SELECT id AS document_id,generation,workspace_id FROM documents
                    WHERE status='QUEUED' OR (
                        status IN ('EXTRACTING','CHUNKING','EMBEDDING','INDEXING')
                        AND updated_at < now() - interval '20 minutes')
                    ORDER BY updated_at LIMIT %s""",
                    (limit,),
                )
            ).fetchall()
            return [dict(row) for row in rows]

    async def claim_outbox(self, limit: int = 100) -> builtins.list[dict[str, Any]]:
        async with await psycopg.AsyncConnection.connect(
            self.conninfo, row_factory=dict_row
        ) as connection:
            async with connection.transaction():
                rows = await (
                    await connection.execute(
                        """SELECT o.document_id,o.generation,d.workspace_id FROM ingestion_outbox o
                        JOIN documents d ON d.id=o.document_id AND d.generation=o.generation
                        WHERE d.status='QUEUED'
                        AND (o.dispatched_at IS NULL
                             OR o.dispatched_at < now() - interval '5 minutes')
                        ORDER BY o.dispatched_at NULLS FIRST, o.id LIMIT %s
                        FOR UPDATE OF o SKIP LOCKED""",
                        (limit,),
                    )
                ).fetchall()
                return [dict(row) for row in rows]

    async def recover_stale_uploads(self, limit: int = 100) -> builtins.list[dict[str, Any]]:
        """Queue uploads whose process died after storing the object but before queueing it."""
        async with await psycopg.AsyncConnection.connect(
            self.conninfo, row_factory=dict_row
        ) as connection:
            async with connection.transaction():
                rows = await (
                    await connection.execute(
                        """SELECT id,generation,workspace_id FROM documents
                        WHERE status='UPLOADED' AND updated_at < now() - interval '2 minutes'
                        ORDER BY updated_at LIMIT %s FOR UPDATE SKIP LOCKED""",
                        (limit,),
                    )
                ).fetchall()
                for row in rows:
                    await connection.execute(
                        "UPDATE documents SET status='QUEUED',progress=0,updated_at=now() "
                        "WHERE id=%s",
                        (row["id"],),
                    )
                    await connection.execute(
                        """INSERT INTO ingestion_outbox(document_id,generation)
                        VALUES (%s,%s) ON CONFLICT DO NOTHING""",
                        (row["id"], row["generation"]),
                    )
                    await connection.execute(
                        """INSERT INTO ingestion_jobs(id,document_id,generation,status)
                        VALUES (%s,%s,%s,'QUEUED') ON CONFLICT(document_id,generation)
                        DO UPDATE SET status='QUEUED',progress=0,error_code=NULL,
                        updated_at=now()""",
                        (f"{row['id']}:{row['generation']}", row["id"], row["generation"]),
                    )
                return [dict(row) for row in rows]

    async def claim_deletions(self, limit: int = 100) -> builtins.list[dict[str, Any]]:
        async with await psycopg.AsyncConnection.connect(
            self.conninfo, row_factory=dict_row
        ) as connection:
            rows = await (
                await connection.execute(
                    "SELECT id,workspace_id FROM documents WHERE status='DELETING' "
                    "ORDER BY updated_at LIMIT %s",
                    (limit,),
                )
            ).fetchall()
            return [dict(row) for row in rows]

    async def claim_stale_processing(self, limit: int = 100) -> builtins.list[dict[str, Any]]:
        async with await psycopg.AsyncConnection.connect(
            self.conninfo, row_factory=dict_row
        ) as connection:
            rows = await (
                await connection.execute(
                    """SELECT id AS document_id,generation,workspace_id FROM documents
                    WHERE status IN ('EXTRACTING','CHUNKING','EMBEDDING','INDEXING')
                    AND updated_at < now() - interval '20 minutes'
                    ORDER BY updated_at LIMIT %s""",
                    (limit,),
                )
            ).fetchall()
            return [dict(row) for row in rows]

    async def mark_dispatched(
        self, document_id: UUID, generation: int, task_id: str | None = None
    ) -> None:
        async with await psycopg.AsyncConnection.connect(self.conninfo) as connection:
            await connection.execute(
                """UPDATE ingestion_outbox SET dispatched_at=now()
                WHERE document_id=%s AND generation=%s""",
                (document_id, generation),
            )
            await connection.execute(
                "UPDATE ingestion_jobs SET celery_task_id=COALESCE(%s,celery_task_id),"
                "updated_at=now() "
                "WHERE document_id=%s AND generation=%s",
                (task_id, document_id, generation),
            )

    async def store_indexed_chunks(
        self,
        row: Mapping[str, Any],
        parser_name: str,
        chunks: builtins.list[tuple[str, int, str, Mapping[str, Any], str | None]],
    ) -> None:
        document_id, generation = row["id"], int(row["generation"])
        async with await psycopg.AsyncConnection.connect(self.conninfo) as connection:
            async with connection.transaction():
                await connection.execute(
                    """INSERT INTO document_versions
                    (id,document_id,generation,sha256,object_key,parser_name,chunk_count)
                    VALUES (%s,%s,%s,%s,%s,%s,%s)
                    ON CONFLICT(document_id,generation) DO UPDATE SET
                    parser_name=EXCLUDED.parser_name,chunk_count=EXCLUDED.chunk_count""",
                    (
                        f"{document_id}:{generation}",
                        document_id,
                        generation,
                        str(row["sha256"]).strip(),
                        row["object_key"],
                        parser_name,
                        len(chunks),
                    ),
                )
                await connection.execute(
                    "DELETE FROM document_chunks WHERE document_id=%s AND generation=%s",
                    (document_id, generation),
                )
                for chunk_id, ordinal, content, metadata, vector_id in chunks:
                    await connection.execute(
                        """INSERT INTO document_chunks
                        (id,document_id,generation,ordinal,content,source_metadata,vector_id)
                        VALUES (%s,%s,%s,%s,%s,%s,%s)""",
                        (
                            chunk_id,
                            document_id,
                            generation,
                            ordinal,
                            content,
                            Jsonb(dict(metadata)),
                            vector_id,
                        ),
                    )

    async def get_job(self, document_id: UUID, workspace_id: str) -> dict[str, Any] | None:
        async with await psycopg.AsyncConnection.connect(
            self.conninfo, row_factory=dict_row
        ) as connection:
            row = await (
                await connection.execute(
                    """SELECT j.* FROM ingestion_jobs j JOIN documents d ON d.id=j.document_id
                    WHERE j.document_id=%s AND d.workspace_id=%s
                    ORDER BY j.generation DESC LIMIT 1""",
                    (document_id, workspace_id),
                )
            ).fetchone()
            return dict(row) if row else None

    async def delete_generation_metadata(self, document_id: UUID, generation: int) -> None:
        async with await psycopg.AsyncConnection.connect(self.conninfo) as connection:
            await connection.execute(
                "DELETE FROM document_versions WHERE document_id=%s AND generation=%s",
                (document_id, generation),
            )

    async def delete_record(self, document_id: UUID, owner_id: str) -> None:
        async with await psycopg.AsyncConnection.connect(self.conninfo) as connection:
            async with connection.transaction():
                await connection.execute(
                    "DELETE FROM ingestion_outbox WHERE document_id=%s", (document_id,)
                )
                await connection.execute(
                    "DELETE FROM ingestion_jobs WHERE document_id=%s", (document_id,)
                )
                await connection.execute(
                    "DELETE FROM documents WHERE id=%s AND owner_id=%s",
                    (document_id, owner_id),
                )
