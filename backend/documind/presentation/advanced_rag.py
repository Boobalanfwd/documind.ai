"""Authorized conversational RAG endpoint over selected documents in one workspace."""

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictStr

from documind.application.advanced_retrieval import RetrievalScope
from documind.application.llm import Message
from documind.application.rag import RAGError
from documind.infrastructure.rag import open_advanced_rag
from documind.infrastructure.runtime import repository
from documind.infrastructure.settings import (
    DocumentSettings,
    EmbeddingSettings,
    LLMSettings,
    RAGSettings,
)
from documind.presentation.documents import _authorize

router = APIRouter(prefix="/api/v1/rag", tags=["rag"])


class ConversationTurn(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    role: Literal["user", "assistant"]
    content: StrictStr = Field(min_length=1, max_length=6000)


class QuestionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    question: StrictStr = Field(min_length=1, max_length=6000)
    document_ids: list[UUID] = Field(min_length=1, max_length=20)
    history: list[ConversationTurn] = Field(default_factory=list, max_length=6)


@router.post("/answer")
async def answer_question(
    request: QuestionRequest,
    owner_id: str = Depends(_authorize),
) -> dict[str, object]:
    documents = await repository().list(owner_id)
    by_id = {UUID(str(row["id"])): row for row in documents}
    workspace_id = DocumentSettings().document_workspace_id
    selected = []
    for document_id in dict.fromkeys(request.document_ids):
        row = by_id.get(document_id)
        if row is None or row.get("workspace_id") != workspace_id:
            raise HTTPException(status_code=404, detail="document_not_found")
        if row.get("status") != "INDEXED":
            raise HTTPException(status_code=409, detail="document_not_indexed")
        selected.append(str(document_id))

    scope = RetrievalScope(workspace_id, frozenset(selected))
    history = [Message(turn.role, turn.content) for turn in request.history]
    try:
        async with open_advanced_rag(RAGSettings(), EmbeddingSettings(), LLMSettings()) as engine:
            response = await engine.answer(request.question, scope=scope, history=history)
    except RAGError as exc:
        raise HTTPException(status_code=422, detail=exc.code) from None
    citations = {
        citation.chunk_id: {
            "chunk_id": citation.chunk_id,
            "document_id": citation.document_id,
            "filename": str(by_id[UUID(citation.document_id)]["filename"]),
            "page_number": citation.page_number,
            "location": citation.location,
            "text": citation.text,
        }
        for citation in response.citations
    }
    return {
        "answer": response.answer,
        "status": response.status.value,
        "abstained": response.abstained,
        "claims": [
            {
                "text": claim.text,
                "citations": [citations[chunk_id] for chunk_id in claim.source_chunk_ids],
            }
            for claim in response.claims
        ],
        "citations": list(citations.values()),
    }
