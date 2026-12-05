"""PostgreSQL document lifecycle repository and transactional outbox."""

from __future__ import annotations

import builtins
from collections.abc import Mapping
from pathlib import Path
from typing import Any
from uuid import UUID

import psycopg
from psycopg.rows import dict_row

from documind.application.documents import DocumentStatus


class DocumentRepository:
    def __init__(self, conninfo: str):
        self.conninfo = conninfo

    async def migrate(self) -> None:
        async with await psycopg.AsyncConnection.connect(self.conninfo) as connection:
            for migration in sorted(Path(__file__).with_name("migrations").glob("*.sql")):
                await connection.execute(migration.read_text())
            from documind.infrastructure.settings import DocumentSettings

            await connection.execute(
                "UPDATE documents SET workspace_id=%s WHERE workspace_id='default'",
                (DocumentSettings().document_workspace_id,),
            )

    async def reserve(self, record: Mapping[str, Any]) -> tuple[dict[str, Any], bool]:
        query = """
            INSERT INTO documents(
                id, owner_id, workspace_id, filename, media_type, byte_size, sha256,
                object_key, status
            ) VALUES (
                %(id)s, %(owner_id)s, %(workspace_id)s, %(filename)s, %(media_type)s, %(byte_size)s,
                %(sha256)s, %(object_key)s, 'UPLOADED'
            ) ON CONFLICT(owner_id, sha256) DO NOTHING RETURNING *
        """
        async with await psycopg.AsyncConnection.connect(
            self.conninfo, row_factory=dict_row
        ) as connection:
            row = await (await connection.execute(query, dict(record))).fetchone()
            created = row is not None
            if row is None:
                row = await (
                    await connection.execute(
                        "SELECT * FROM documents WHERE owner_id=%s AND sha256=%s",
                        (record["owner_id"], record["sha256"]),
                    )
                ).fetchone()
            if row is None:
                raise RuntimeError("document reservation disappeared")
            return dict(row), created

    async def queue(self, document_id: UUID, owner_id: str) -> dict[str, Any]:
        async with await psycopg.AsyncConnection.connect(
            self.conninfo, row_factory=dict_row
        ) as connection:
            async with connection.transaction():
                row = await (
                    await connection.execute(
                        """UPDATE documents SET status='QUEUED', progress=0, error_code=NULL,
                        updated_at=now() WHERE id=%s AND owner_id=%s
                        AND status IN ('UPLOADED','FAILED') RETURNING *""",
                        (document_id, owner_id),
                    )
                ).fetchone()
                if row is None:
                    row = await (
                        await connection.execute(
                            "SELECT * FROM documents WHERE id=%s AND owner_id=%s",
                            (document_id, owner_id),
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
                return dict(row)

    async def get(self, document_id: UUID, owner_id: str) -> dict[str, Any] | None:
        async with await psycopg.AsyncConnection.connect(
            self.conninfo, row_factory=dict_row
        ) as connection:
            row = await (
                await connection.execute(
                    "SELECT * FROM documents WHERE id=%s AND owner_id=%s", (document_id, owner_id)
                )
            ).fetchone()
            return dict(row) if row else None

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
                return dict(row)
            row = await (
                await connection.execute(
                    "SELECT * FROM documents WHERE id=%s AND generation=%s AND status='INDEXED'",
                    (document_id, generation),
                )
            ).fetchone()
            return dict(row) if row else None

    async def list(self, owner_id: str) -> builtins.list[dict[str, Any]]:
        async with await psycopg.AsyncConnection.connect(
            self.conninfo, row_factory=dict_row
        ) as connection:
            rows = await (
                await connection.execute(
                    "SELECT * FROM documents WHERE owner_id=%s ORDER BY created_at DESC",
                    (owner_id,),
                )
            ).fetchall()
            return [dict(row) for row in rows]

    async def progress(
        self,
        document_id: UUID,
        generation: int,
        status: DocumentStatus,
        progress: int,
        **extra: Any,
    ) -> bool:
        async with await psycopg.AsyncConnection.connect(self.conninfo) as connection:
            cursor = await connection.execute(
                """UPDATE documents SET status=%s, progress=%s,
                parser_name=COALESCE(%s,parser_name), chunk_count=COALESCE(%s,chunk_count),
                error_code=%s, updated_at=now() WHERE id=%s AND generation=%s
                AND status <> 'DELETING'""",
                (
                    status.value,
                    progress,
                    extra.get("parser_name"),
                    extra.get("chunk_count"),
                    extra.get("error_code"),
                    document_id,
                    generation,
                ),
            )
            return cursor.rowcount == 1

    async def retry(self, document_id: UUID, owner_id: str) -> dict[str, Any]:
        async with await psycopg.AsyncConnection.connect(
            self.conninfo, row_factory=dict_row
        ) as connection:
            async with connection.transaction():
                row = await (
                    await connection.execute(
                        """UPDATE documents SET generation=generation+1, status='QUEUED',
                        progress=0, error_code=NULL, updated_at=now() WHERE id=%s AND owner_id=%s
                        AND status IN ('FAILED','INDEXED') RETURNING *""",
                        (document_id, owner_id),
                    )
                ).fetchone()
                if row is None:
                    raise KeyError("document_not_retryable")
                await connection.execute(
                    "INSERT INTO ingestion_outbox(document_id,generation) VALUES (%s,%s)",
                    (document_id, row["generation"]),
                )
                return dict(row)

    async def mark_deleting(self, document_id: UUID, owner_id: str) -> dict[str, Any]:
        async with await psycopg.AsyncConnection.connect(
            self.conninfo, row_factory=dict_row
        ) as connection:
            row = await (
                await connection.execute(
                    """UPDATE documents SET status='DELETING',updated_at=now()
                    WHERE id=%s AND owner_id=%s AND status <> 'DELETING' RETURNING *""",
                    (document_id, owner_id),
                )
            ).fetchone()
            if row is None:
                row = await (
                    await connection.execute(
                        "SELECT * FROM documents WHERE id=%s AND owner_id=%s",
                        (document_id, owner_id),
                    )
                ).fetchone()
            if row is None:
                raise KeyError("document_not_found")
            return dict(row)

    async def claim_outbox(self, limit: int = 100) -> builtins.list[dict[str, Any]]:
        async with await psycopg.AsyncConnection.connect(
            self.conninfo, row_factory=dict_row
        ) as connection:
            async with connection.transaction():
                rows = await (
                    await connection.execute(
                        """SELECT o.document_id,o.generation FROM ingestion_outbox o
                        JOIN documents d ON d.id=o.document_id WHERE o.dispatched_at IS NULL
                        AND d.status='QUEUED' ORDER BY o.id FOR UPDATE OF o SKIP LOCKED LIMIT %s""",
                        (limit,),
                    )
                ).fetchall()
                return [dict(row) for row in rows]

    async def claim_deletions(self, limit: int = 100) -> builtins.list[dict[str, Any]]:
        async with await psycopg.AsyncConnection.connect(
            self.conninfo, row_factory=dict_row
        ) as connection:
            rows = await (
                await connection.execute(
                    "SELECT id FROM documents WHERE status='DELETING' ORDER BY updated_at LIMIT %s",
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
                    """SELECT id AS document_id,generation FROM documents
                    WHERE status IN ('EXTRACTING','CHUNKING','EMBEDDING','INDEXING')
                    AND updated_at < now() - interval '20 minutes'
                    ORDER BY updated_at LIMIT %s""",
                    (limit,),
                )
            ).fetchall()
            return [dict(row) for row in rows]

    async def mark_dispatched(self, document_id: UUID, generation: int) -> None:
        async with await psycopg.AsyncConnection.connect(self.conninfo) as connection:
            await connection.execute(
                """UPDATE ingestion_outbox SET dispatched_at=now()
                WHERE document_id=%s AND generation=%s""",
                (document_id, generation),
            )

    async def delete_record(self, document_id: UUID, owner_id: str) -> None:
        async with await psycopg.AsyncConnection.connect(self.conninfo) as connection:
            await connection.execute(
                "DELETE FROM documents WHERE id=%s AND owner_id=%s", (document_id, owner_id)
            )
