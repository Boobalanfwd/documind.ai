"""PostgreSQL repositories for identity, workspaces, chats, citations and audit data."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb


class ApplicationRepository:
    def __init__(self, conninfo: str):
        self.conninfo = conninfo

    async def record_audit(
        self,
        user_id: str | None,
        workspace_id: str | None,
        action: str,
        resource_type: str | None = None,
        resource_id: str | None = None,
        details: Mapping[str, Any] | None = None,
    ) -> None:
        async with await psycopg.AsyncConnection.connect(self.conninfo) as connection:
            await connection.execute(
                """INSERT INTO audit_logs
                (id,user_id,workspace_id,action,resource_type,resource_id,details)
                VALUES (%s,%s,%s,%s,%s,%s,%s)""",
                (
                    str(uuid4()),
                    user_id,
                    workspace_id,
                    action,
                    resource_type,
                    resource_id,
                    Jsonb(dict(details or {})),
                ),
            )

    async def register(
        self, email: str, password_hash: str
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        user_id, workspace_id = str(uuid4()), str(uuid4())
        async with await psycopg.AsyncConnection.connect(
            self.conninfo, row_factory=dict_row
        ) as connection:
            async with connection.transaction():
                user = await (
                    await connection.execute(
                        "INSERT INTO users(id,email,password_hash) VALUES (%s,%s,%s) "
                        "RETURNING id,email,is_active,created_at",
                        (user_id, email, password_hash),
                    )
                ).fetchone()
                workspace = await (
                    await connection.execute(
                        "INSERT INTO workspaces(id,name,created_by) VALUES (%s,%s,%s) RETURNING *",
                        (workspace_id, "My workspace", user_id),
                    )
                ).fetchone()
                await connection.execute(
                    "INSERT INTO workspace_members(workspace_id,user_id,role) "
                    "VALUES (%s,%s,'owner')",
                    (workspace_id, user_id),
                )
                await self._audit(
                    connection, user_id, workspace_id, "user.registered", "user", user_id
                )
        if user is None or workspace is None:
            raise RuntimeError("registration_failed")
        return dict(user), dict(workspace)

    async def user_by_email(self, email: str) -> dict[str, Any] | None:
        async with await psycopg.AsyncConnection.connect(
            self.conninfo, row_factory=dict_row
        ) as connection:
            row = await (
                await connection.execute(
                    "SELECT id,email,password_hash,is_active,created_at FROM users WHERE email=%s",
                    (email,),
                )
            ).fetchone()
            return dict(row) if row else None

    async def user_by_id(self, user_id: str) -> dict[str, Any] | None:
        async with await psycopg.AsyncConnection.connect(
            self.conninfo, row_factory=dict_row
        ) as connection:
            row = await (
                await connection.execute(
                    "SELECT id,email,is_active,created_at FROM users WHERE id=%s", (user_id,)
                )
            ).fetchone()
            return dict(row) if row else None

    async def save_refresh(
        self,
        *,
        token_id: str,
        family_id: str,
        user_id: str,
        token_hash: str,
        expires_at: datetime,
    ) -> None:
        async with await psycopg.AsyncConnection.connect(self.conninfo) as connection:
            await connection.execute(
                """INSERT INTO refresh_tokens(id,user_id,token_hash,family_id,expires_at)
                VALUES (%s,%s,%s,%s,%s)""",
                (token_id, user_id, token_hash, family_id, expires_at),
            )

    async def rotate_refresh(
        self,
        old_hash: str,
        *,
        token_id: str,
        token_hash: str,
        expires_at: datetime,
    ) -> dict[str, Any] | None:
        async with await psycopg.AsyncConnection.connect(
            self.conninfo, row_factory=dict_row
        ) as connection:
            async with connection.transaction():
                row = await (
                    await connection.execute(
                        """SELECT r.*,u.is_active,u.email FROM refresh_tokens r
                        JOIN users u ON u.id=r.user_id WHERE r.token_hash=%s FOR UPDATE OF r""",
                        (old_hash,),
                    )
                ).fetchone()
                if row is None:
                    return None
                now = datetime.now(UTC)
                if row["revoked_at"] is not None:
                    # Reuse of a rotated token revokes the entire family.
                    await connection.execute(
                        "UPDATE refresh_tokens SET revoked_at=COALESCE(revoked_at,now()) "
                        "WHERE family_id=%s",
                        (row["family_id"],),
                    )
                    return None
                if row["expires_at"] <= now or not row["is_active"]:
                    await connection.execute(
                        "UPDATE refresh_tokens SET revoked_at=now() WHERE id=%s", (row["id"],)
                    )
                    return None
                await connection.execute(
                    "UPDATE refresh_tokens SET revoked_at=now(),replaced_by=%s WHERE id=%s",
                    (token_id, row["id"]),
                )
                await connection.execute(
                    """INSERT INTO refresh_tokens(id,user_id,token_hash,family_id,expires_at)
                    VALUES (%s,%s,%s,%s,%s)""",
                    (token_id, row["user_id"], token_hash, row["family_id"], expires_at),
                )
                return {"id": str(row["user_id"]), "email": row["email"]}

    async def revoke_refresh(self, token_hash: str, user_id: str) -> None:
        async with await psycopg.AsyncConnection.connect(self.conninfo) as connection:
            await connection.execute(
                "UPDATE refresh_tokens SET revoked_at=COALESCE(revoked_at,now()) "
                "WHERE token_hash=%s AND user_id=%s",
                (token_hash, user_id),
            )

    async def list_workspaces(self, user_id: str) -> list[dict[str, Any]]:
        async with await psycopg.AsyncConnection.connect(
            self.conninfo, row_factory=dict_row
        ) as connection:
            rows = await (
                await connection.execute(
                    """SELECT w.id,w.name,w.created_by,w.created_at,m.role
                    FROM workspaces w JOIN workspace_members m ON m.workspace_id=w.id
                    WHERE m.user_id=%s ORDER BY w.created_at DESC,w.id""",
                    (user_id,),
                )
            ).fetchall()
            return [dict(row) for row in rows]

    async def get_workspace(self, user_id: str, workspace_id: str) -> dict[str, Any] | None:
        async with await psycopg.AsyncConnection.connect(
            self.conninfo, row_factory=dict_row
        ) as connection:
            row = await (
                await connection.execute(
                    """SELECT w.id,w.name,w.created_by,w.created_at,m.role
                    FROM workspaces w JOIN workspace_members m ON m.workspace_id=w.id
                    WHERE m.user_id=%s AND w.id=%s""",
                    (user_id, workspace_id),
                )
            ).fetchone()
            return dict(row) if row else None

    async def create_workspace(self, user_id: str, name: str) -> dict[str, Any]:
        workspace_id = str(uuid4())
        async with await psycopg.AsyncConnection.connect(
            self.conninfo, row_factory=dict_row
        ) as connection:
            async with connection.transaction():
                row = await (
                    await connection.execute(
                        "INSERT INTO workspaces(id,name,created_by) VALUES (%s,%s,%s) RETURNING *",
                        (workspace_id, name, user_id),
                    )
                ).fetchone()
                await connection.execute(
                    "INSERT INTO workspace_members(workspace_id,user_id,role) "
                    "VALUES (%s,%s,'owner')",
                    (workspace_id, user_id),
                )
                await self._audit(
                    connection,
                    user_id,
                    workspace_id,
                    "workspace.created",
                    "workspace",
                    workspace_id,
                )
        if row is None:
            raise RuntimeError("workspace_create_failed")
        return dict(row)

    async def add_member(self, actor_id: str, workspace_id: str, email: str, role: str) -> None:
        async with await psycopg.AsyncConnection.connect(self.conninfo) as connection:
            async with connection.transaction():
                actor = await (
                    await connection.execute(
                        "SELECT role FROM workspace_members WHERE workspace_id=%s AND user_id=%s",
                        (workspace_id, actor_id),
                    )
                ).fetchone()
                if actor is None or actor[0] not in {"owner", "admin"}:
                    raise PermissionError("workspace_admin_required")
                user = await (
                    await connection.execute("SELECT id FROM users WHERE email=%s", (email,))
                ).fetchone()
                if user is None:
                    raise KeyError("user_not_found")
                await connection.execute(
                    """INSERT INTO workspace_members(workspace_id,user_id,role) VALUES (%s,%s,%s)
                    ON CONFLICT(workspace_id,user_id) DO UPDATE SET role=EXCLUDED.role""",
                    (workspace_id, user[0], role),
                )
                await self._audit(
                    connection, actor_id, workspace_id, "workspace.member_changed", "user", user[0]
                )

    async def member_role(self, user_id: str, workspace_id: str) -> str | None:
        async with await psycopg.AsyncConnection.connect(self.conninfo) as connection:
            row = await (
                await connection.execute(
                    "SELECT role FROM workspace_members WHERE user_id=%s AND workspace_id=%s",
                    (user_id, workspace_id),
                )
            ).fetchone()
            return str(row[0]) if row else None

    async def create_conversation(
        self, user_id: str, workspace_id: str, title: str
    ) -> dict[str, Any]:
        conversation_id = str(uuid4())
        async with await psycopg.AsyncConnection.connect(
            self.conninfo, row_factory=dict_row
        ) as connection:
            row = await (
                await connection.execute(
                    """INSERT INTO conversations(id,user_id,workspace_id,title) VALUES (%s,%s,%s,%s)
                    RETURNING *""",
                    (conversation_id, user_id, workspace_id, title),
                )
            ).fetchone()
            if row is None:
                raise RuntimeError("conversation_create_failed")
            return dict(row)

    async def get_conversation(
        self, conversation_id: str, user_id: str, workspace_id: str
    ) -> dict[str, Any] | None:
        async with await psycopg.AsyncConnection.connect(
            self.conninfo, row_factory=dict_row
        ) as connection:
            row = await (
                await connection.execute(
                    """SELECT * FROM conversations WHERE id=%s AND user_id=%s
                    AND workspace_id=%s""",
                    (conversation_id, user_id, workspace_id),
                )
            ).fetchone()
            return dict(row) if row else None

    async def delete_conversation(
        self, conversation_id: str, user_id: str, workspace_id: str
    ) -> bool:
        async with await psycopg.AsyncConnection.connect(self.conninfo) as connection:
            async with connection.transaction():
                cursor = await connection.execute(
                    """DELETE FROM conversations WHERE id=%s AND user_id=%s
                    AND workspace_id=%s""",
                    (conversation_id, user_id, workspace_id),
                )
                if cursor.rowcount != 1:
                    return False
                await self._audit(
                    connection, user_id, workspace_id, "conversation.deleted", "conversation",
                    conversation_id,
                )
                return True

    async def list_conversations(
        self, user_id: str, workspace_id: str, *, limit: int = 50, offset: int = 0
    ) -> list[dict[str, Any]]:
        async with await psycopg.AsyncConnection.connect(
            self.conninfo, row_factory=dict_row
        ) as connection:
            rows = await (
                await connection.execute(
                    """SELECT * FROM conversations WHERE user_id=%s AND workspace_id=%s
                    ORDER BY updated_at DESC,id DESC LIMIT %s OFFSET %s""",
                    (user_id, workspace_id, limit, offset),
                )
            ).fetchall()
            return [dict(row) for row in rows]

    async def conversation_messages(
        self, conversation_id: str, limit: int = 12
    ) -> list[dict[str, Any]]:
        async with await psycopg.AsyncConnection.connect(
            self.conninfo, row_factory=dict_row
        ) as connection:
            rows = await (
                await connection.execute(
                    """SELECT m.id,m.role,m.content,m.status,m.created_at,
                    COALESCE(json_agg(json_build_object('citation_id',c.id,
                    'document_id',c.document_id,'chunk_id',c.chunk_id))
                    FILTER (WHERE c.id IS NOT NULL),'[]'::json) AS citations
                    FROM messages m LEFT JOIN message_citations c ON c.message_id=m.id
                    WHERE m.conversation_id=%s GROUP BY m.id
                    ORDER BY m.created_at DESC,m.id DESC LIMIT %s""",
                    (conversation_id, limit),
                )
            ).fetchall()
            return [dict(row) for row in reversed(rows)]

    async def save_answer(
        self,
        *,
        user_id: str,
        workspace_id: str,
        conversation_id: str,
        question: str,
        answer: str,
        status: str,
        citations: list[Mapping[str, Any]],
        duration_ms: int,
        metrics: Mapping[str, Any] | None = None,
    ) -> str:
        message_id = str(uuid4())
        async with await psycopg.AsyncConnection.connect(self.conninfo) as connection:
            async with connection.transaction():
                await connection.execute(
                    "INSERT INTO messages(id,conversation_id,role,content) "
                    "VALUES (%s,%s,'user',%s)",
                    (str(uuid4()), conversation_id, question),
                )
                await connection.execute(
                    "INSERT INTO messages(id,conversation_id,role,content,status) "
                    "VALUES (%s,%s,'assistant',%s,%s)",
                    (message_id, conversation_id, answer, status),
                )
                for citation in citations:
                    await connection.execute(
                        """INSERT INTO message_citations
                        (id,message_id,document_id,chunk_id,source_metadata)
                        VALUES (%s,%s,%s,%s,%s)""",
                        (
                            citation["citation_id"],
                            message_id,
                            citation["document_id"],
                            citation["chunk_id"],
                            Jsonb(dict(citation)),
                        ),
                    )
                await connection.execute(
                    "UPDATE conversations SET updated_at=now() WHERE id=%s", (conversation_id,)
                )
                await self._audit(
                    connection, user_id, workspace_id, "rag.answer.created", "message", message_id
                )
                await connection.execute(
                    """INSERT INTO usage_logs
                    (id,user_id,workspace_id,conversation_id,operation,duration_ms,
                    input_tokens,output_tokens,embedding_tokens,estimated_cost_usd,
                    retrieval_ms,reranking_ms,generation_ms,validation_ms)
                    VALUES (%s,%s,%s,%s,'rag.answer',%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                    (
                        str(uuid4()),
                        user_id,
                        workspace_id,
                        conversation_id,
                        duration_ms,
                        (metrics or {}).get("input_tokens"),
                        (metrics or {}).get("output_tokens"),
                        (metrics or {}).get("embedding_tokens"),
                        (metrics or {}).get("estimated_cost_usd"),
                        (metrics or {}).get("retrieval_ms"),
                        (metrics or {}).get("reranking_ms"),
                        (metrics or {}).get("generation_ms"),
                        (metrics or {}).get("validation_ms"),
                    ),
                )
        return message_id

    async def citation(
        self, citation_id: str, user_id: str, workspace_id: str
    ) -> dict[str, Any] | None:
        async with await psycopg.AsyncConnection.connect(
            self.conninfo, row_factory=dict_row
        ) as connection:
            row = await (
                await connection.execute(
                    """SELECT c.id,c.message_id,c.document_id,c.chunk_id,c.source_metadata,
                    d.filename,dc.source_metadata AS chunk_metadata,dc.content
                    FROM message_citations c JOIN documents d ON d.id=c.document_id
                    JOIN document_chunks dc ON dc.document_id=c.document_id AND dc.id=c.chunk_id
                    JOIN messages m ON m.id=c.message_id
                    JOIN conversations v ON v.id=m.conversation_id
                    JOIN workspace_members wm ON wm.workspace_id=v.workspace_id AND wm.user_id=%s
                    WHERE c.id=%s AND v.workspace_id=%s""",
                    (user_id, citation_id, workspace_id),
                )
            ).fetchone()
            return dict(row) if row else None

    async def feedback(
        self, user_id: str, message_id: str, rating: int, comment: str | None
    ) -> bool:
        async with await psycopg.AsyncConnection.connect(self.conninfo) as connection:
            cursor = await connection.execute(
                """INSERT INTO user_feedback(id,user_id,message_id,rating,comment)
                SELECT %s,%s,m.id,%s,%s FROM messages m
                JOIN conversations c ON c.id=m.conversation_id
                JOIN workspace_members wm ON wm.workspace_id=c.workspace_id AND wm.user_id=%s
                WHERE m.id=%s AND m.role='assistant'
                ON CONFLICT(user_id,message_id) DO UPDATE SET
                rating=EXCLUDED.rating,comment=EXCLUDED.comment""",
                (str(uuid4()), user_id, rating, comment, user_id, message_id),
            )
            return cursor.rowcount == 1

    async def workspace_usage(self, user_id: str, workspace_id: str) -> dict[str, Any] | None:
        """Return aggregates only after verifying current workspace membership."""
        async with await psycopg.AsyncConnection.connect(
            self.conninfo, row_factory=dict_row
        ) as connection:
            row = await (
                await connection.execute(
                    """SELECT count(u.id)::integer AS request_count,
                    coalesce(sum(u.input_tokens),0)::bigint AS input_tokens,
                    coalesce(sum(u.output_tokens),0)::bigint AS output_tokens,
                    coalesce(sum(u.embedding_tokens),0)::bigint AS embedding_tokens,
                    CASE WHEN bool_and(u.estimated_cost_usd IS NOT NULL)
                    THEN sum(u.estimated_cost_usd) ELSE NULL END AS estimated_cost_usd,
                    percentile_cont(0.50) WITHIN GROUP (ORDER BY u.duration_ms) AS p50_latency_ms,
                    percentile_cont(0.95) WITHIN GROUP (ORDER BY u.duration_ms) AS p95_latency_ms,
                    percentile_cont(0.99) WITHIN GROUP (ORDER BY u.duration_ms) AS p99_latency_ms
                    FROM usage_logs u WHERE u.workspace_id=%s
                    HAVING EXISTS (SELECT 1 FROM workspace_members
                    WHERE user_id=%s AND workspace_id=%s)""",
                    (workspace_id, user_id, workspace_id),
                )
            ).fetchone()
            if row is None:
                return None
            return dict(row)

    async def record_usage(
        self,
        user_id: str,
        workspace_id: str,
        duration_ms: int,
        metrics: Mapping[str, Any],
    ) -> None:
        async with await psycopg.AsyncConnection.connect(self.conninfo) as connection:
            await connection.execute(
                """INSERT INTO usage_logs
                (id,user_id,workspace_id,operation,duration_ms,input_tokens,output_tokens,
                embedding_tokens,estimated_cost_usd,retrieval_ms,reranking_ms,generation_ms,
                validation_ms)
                VALUES (%s,%s,%s,'rag.answer',%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                (
                    str(uuid4()),
                    user_id,
                    workspace_id,
                    duration_ms,
                    metrics.get("input_tokens"),
                    metrics.get("output_tokens"),
                    metrics.get("embedding_tokens"),
                    metrics.get("estimated_cost_usd"),
                    metrics.get("retrieval_ms"),
                    metrics.get("reranking_ms"),
                    metrics.get("generation_ms"),
                    metrics.get("validation_ms"),
                ),
            )

    @staticmethod
    async def _audit(
        connection: psycopg.AsyncConnection[Any],
        user_id: str,
        workspace_id: str,
        action: str,
        resource_type: str,
        resource_id: str,
    ) -> None:
        await connection.execute(
            """INSERT INTO audit_logs(id,user_id,workspace_id,action,resource_type,resource_id)
            VALUES (%s,%s,%s,%s,%s,%s)""",
            (str(uuid4()), user_id, workspace_id, action, resource_type, resource_id),
        )
