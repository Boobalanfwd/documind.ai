"""Persisted conversations, messages and user feedback APIs."""

# FastAPI dependency declarations intentionally evaluate Depends at definition time.
# ruff: noqa: B008

from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field, StrictStr

from documind.infrastructure.runtime import application_repository
from documind.presentation.advanced_rag import ConversationQuestion, answer_in_workspace
from documind.presentation.dependencies import current_user, workspace_context

router = APIRouter(prefix="/api/v1/conversations", tags=["conversations"])
feedback_router = APIRouter(prefix="/api/v1/messages", tags=["feedback"])


class ConversationInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    title: StrictStr = Field(default="New conversation", min_length=1, max_length=160)


class FeedbackInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    rating: Literal[-1, 1]
    comment: StrictStr | None = Field(default=None, max_length=2000)


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_conversation(
    payload: ConversationInput,
    user: dict[str, Any] = Depends(current_user),
    workspace_id: str = Depends(workspace_context),
) -> dict[str, Any]:
    return await application_repository().create_conversation(
        str(user["id"]), workspace_id, payload.title.strip()
    )


@router.get("")
async def list_conversations(
    user: dict[str, Any] = Depends(current_user),
    workspace_id: str = Depends(workspace_context),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    items = await application_repository().list_conversations(
        str(user["id"]), workspace_id, limit=limit, offset=offset
    )
    return {"items": items, "limit": limit, "offset": offset}


@router.get("/{conversation_id}")
async def get_conversation(
    conversation_id: UUID,
    user: dict[str, Any] = Depends(current_user),
    workspace_id: str = Depends(workspace_context),
) -> dict[str, Any]:
    repo = application_repository()
    conversation = await repo.get_conversation(str(conversation_id), str(user["id"]), workspace_id)
    if conversation is None:
        raise HTTPException(status_code=404, detail="conversation_not_found")
    conversation["messages"] = await repo.conversation_messages(str(conversation_id), limit=100)
    return conversation


@router.delete("/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_conversation(
    conversation_id: UUID,
    user: dict[str, Any] = Depends(current_user),
    workspace_id: str = Depends(workspace_context),
) -> None:
    deleted = await application_repository().delete_conversation(
        str(conversation_id), str(user["id"]), workspace_id
    )
    if not deleted:
        raise HTTPException(status_code=404, detail="conversation_not_found")


@router.post("/{conversation_id}/messages", status_code=status.HTTP_201_CREATED)
async def create_message(
    conversation_id: UUID,
    payload: ConversationQuestion,
    user: dict[str, Any] = Depends(current_user),
    workspace_id: str = Depends(workspace_context),
) -> dict[str, object]:
    return await answer_in_workspace(
        payload.question,
        payload.document_ids,
        user_id=str(user["id"]),
        workspace_id=workspace_id,
        conversation_id=str(conversation_id),
    )


@feedback_router.post("/{message_id}/feedback", status_code=status.HTTP_204_NO_CONTENT)
async def message_feedback(
    message_id: UUID,
    payload: FeedbackInput,
    user: dict[str, Any] = Depends(current_user),
    workspace_id: str = Depends(workspace_context),
) -> None:
    created = await application_repository().feedback(
        str(user["id"]), str(message_id), payload.rating, payload.comment
    )
    if not created:
        raise HTTPException(status_code=404, detail="message_not_found")
