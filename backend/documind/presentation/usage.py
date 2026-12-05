"""Workspace-scoped, content-free RAG usage aggregates."""

# ruff: noqa: B008

from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from documind.infrastructure.runtime import application_repository
from documind.presentation.dependencies import current_user, workspace_context

router = APIRouter(prefix="/api/v1/usage", tags=["usage"])


@router.get("")
async def get_usage(
    user: dict[str, Any] = Depends(current_user),
    workspace_id: str = Depends(workspace_context),
) -> dict[str, Any]:
    result = await application_repository().workspace_usage(str(user["id"]), workspace_id)
    if result is None:
        raise HTTPException(status_code=404, detail="workspace_not_found")
    return result
