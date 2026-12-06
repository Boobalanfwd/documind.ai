"""Workspace-authorized RAG chat and citation APIs."""

# FastAPI dependency declarations intentionally evaluate Depends at definition time.
# ruff: noqa: B008

import json
import time
from collections.abc import AsyncIterator, Mapping, Sequence
from typing import Annotated, Any, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, StrictStr

from documind.application.advanced_retrieval import RetrievalScope
from documind.application.llm import Message
from documind.application.observability import collect_request_metrics
from documind.application.rag import RAGError
from documind.infrastructure.rag import open_advanced_rag
from documind.infrastructure.rate_limiter import enforce_rate_limit
from documind.infrastructure.runtime import application_repository, repository
from documind.infrastructure.settings import (
    AuthSettings,
    EmbeddingSettings,
    LLMSettings,
    RAGSettings,
)
from documind.presentation.dependencies import current_user, workspace_context

router = APIRouter(prefix="/api/v1/rag", tags=["rag"])


class ConversationTurn(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    role: Literal["user", "assistant"]
    content: StrictStr = Field(min_length=1, max_length=6000)


# HTTP JSON represents UUIDs as strings, even when other fields are strict.
RequestUUID = Annotated[UUID, Field(strict=False)]


class QuestionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    question: StrictStr = Field(min_length=1, max_length=6000)
    document_ids: list[RequestUUID] = Field(min_length=1, max_length=20)
    history: list[ConversationTurn] = Field(default_factory=list, max_length=6)
    conversation_id: RequestUUID | None = None


class ConversationQuestion(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    question: StrictStr = Field(min_length=1, max_length=6000)
    document_ids: list[RequestUUID] = Field(min_length=1, max_length=20)


async def answer_in_workspace(
    question: str,
    document_ids: Sequence[UUID],
    *,
    user_id: str,
    workspace_id: str,
    history: Sequence[Message] = (),
    conversation_id: str | None = None,
) -> dict[str, Any]:
    unique_ids = list(dict.fromkeys(document_ids))
    rows = await repository().selected_documents(unique_ids, workspace_id)
    by_id = {UUID(str(row["id"])): row for row in rows}
    if len(by_id) != len(unique_ids):
        raise HTTPException(status_code=404, detail="document_not_found")
    if any(row["status"] != "INDEXED" for row in rows):
        raise HTTPException(status_code=409, detail="document_not_indexed")

    if conversation_id:
        conversation = await application_repository().get_conversation(
            conversation_id, user_id, workspace_id
        )
        if conversation is None:
            raise HTTPException(status_code=404, detail="conversation_not_found")
        stored = await application_repository().conversation_messages(conversation_id, limit=6)
        history = [Message(item["role"], item["content"]) for item in stored]

    document_versions = {str(row["id"]): f"{row['generation']}:{row['sha256']}" for row in rows}
    scope = RetrievalScope(
        workspace_id,
        frozenset(str(identifier) for identifier in unique_ids),
        document_versions=document_versions,
    )
    started = time.monotonic()
    try:
        with collect_request_metrics() as request_metrics:
            async with open_advanced_rag(
                RAGSettings(), EmbeddingSettings(), LLMSettings()
            ) as engine:
                response = await engine.answer(question, scope=scope, history=history)
    except RAGError as exc:
        raise HTTPException(status_code=422, detail=exc.code) from None

    citations: dict[str, dict[str, Any]] = {}
    for citation in response.citations:
        citation_id = str(uuid4()) if conversation_id else None
        citations[citation.chunk_id] = {
            "citation_id": citation_id,
            "chunk_id": citation.chunk_id,
            "document_id": citation.document_id,
            "filename": str(by_id[UUID(citation.document_id)]["filename"]),
            "page_number": citation.page_number,
            "location": citation.location,
            "text": citation.text,
        }

    message_id: str | None = None
    duration_ms = int((time.monotonic() - started) * 1000)
    usage_metrics = {
        "input_tokens": request_metrics.input_tokens,
        "output_tokens": request_metrics.output_tokens,
        "embedding_tokens": request_metrics.embedding_tokens,
        "estimated_cost_usd": (
            request_metrics.estimated_cost_usd if request_metrics.cost_estimate_complete else None
        ),
        "retrieval_ms": request_metrics.stages_ms.get("retrieval"),
        "reranking_ms": request_metrics.stages_ms.get("reranking"),
        "generation_ms": request_metrics.stages_ms.get("generation"),
        "validation_ms": request_metrics.stages_ms.get("claim_validation"),
    }
    if conversation_id:
        persisted_citations: list[Mapping[str, Any]] = [
            {
                **citation,
                "citation_id": citation["citation_id"],
            }
            for citation in citations.values()
        ]
        message_id = await application_repository().save_answer(
            user_id=user_id,
            workspace_id=workspace_id,
            conversation_id=conversation_id,
            question=question,
            answer=response.answer,
            status=response.status.value,
            citations=persisted_citations,
            duration_ms=duration_ms,
            metrics=usage_metrics,
        )
    else:
        await application_repository().record_usage(
            user_id, workspace_id, duration_ms, usage_metrics
        )

    return {
        "answer": response.answer,
        "status": response.status.value,
        "abstained": response.abstained,
        "conversation_id": conversation_id,
        "message_id": message_id,
        "claims": [
            {
                "text": claim.text,
                "citations": [citations[chunk_id] for chunk_id in claim.source_chunk_ids],
            }
            for claim in response.claims
        ],
        "citations": list(citations.values()),
    }


@router.post("/answer")
async def answer_question(
    request: QuestionRequest,
    user: dict[str, Any] = Depends(current_user),
    workspace_id: str = Depends(workspace_context),
) -> dict[str, Any]:
    await enforce_rate_limit(f"rag:{user['id']}", AuthSettings().rag_rate_limit_per_minute)
    history = [Message(turn.role, turn.content) for turn in request.history]
    return await answer_in_workspace(
        request.question,
        request.document_ids,
        user_id=str(user["id"]),
        workspace_id=workspace_id,
        history=history,
        conversation_id=str(request.conversation_id) if request.conversation_id else None,
    )


@router.post("/answer/stream")
async def stream_answer(
    request: QuestionRequest,
    user: dict[str, Any] = Depends(current_user),
    workspace_id: str = Depends(workspace_context),
) -> StreamingResponse:
    """SSE returns only the fully validated answer; no raw model token is streamed."""

    await enforce_rate_limit(f"rag:{user['id']}", AuthSettings().rag_rate_limit_per_minute)
    result = await answer_in_workspace(
        request.question,
        request.document_ids,
        user_id=str(user["id"]),
        workspace_id=workspace_id,
        history=[Message(turn.role, turn.content) for turn in request.history],
        conversation_id=str(request.conversation_id) if request.conversation_id else None,
    )

    async def events() -> AsyncIterator[str]:
        yield f"event: answer\ndata: {json.dumps(result, ensure_ascii=False)}\n\n"

    return StreamingResponse(
        events(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"}
    )


@router.get("/citations/{citation_id}")
async def get_citation(
    citation_id: UUID,
    user: dict[str, Any] = Depends(current_user),
    workspace_id: str = Depends(workspace_context),
) -> dict[str, Any]:
    citation = await application_repository().citation(
        str(citation_id), str(user["id"]), workspace_id
    )
    if citation is None:
        raise HTTPException(status_code=404, detail="citation_not_found")
    return {
        "id": citation["id"],
        "message_id": citation["message_id"],
        "document_id": str(citation["document_id"]),
        "filename": citation["filename"],
        "chunk_id": citation["chunk_id"],
        "text": citation["content"],
        "location": citation["chunk_metadata"],
    }
