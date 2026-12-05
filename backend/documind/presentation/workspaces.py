"""Workspace management, membership, and tenant-scoped authorization APIs."""

# FastAPI dependency declarations intentionally evaluate Depends at definition time.
# ruff: noqa: B008

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictStr

from documind.infrastructure.runtime import application_repository
from documind.presentation.dependencies import current_user

router = APIRouter(prefix="/api/v1/workspaces", tags=["workspaces"])


class WorkspaceInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    name: StrictStr = Field(min_length=1, max_length=120)


class MemberInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    email: StrictStr = Field(min_length=3, max_length=254)
    role: Literal["admin", "member"] = "member"


@router.get("")
async def list_workspaces(user: dict[str, Any] = Depends(current_user)) -> list[dict[str, Any]]:
    return await application_repository().list_workspaces(str(user["id"]))


@router.post("", status_code=201)
async def create_workspace(
    payload: WorkspaceInput, user: dict[str, Any] = Depends(current_user)
) -> dict[str, Any]:
    return await application_repository().create_workspace(str(user["id"]), payload.name.strip())


@router.post("/{workspace_id}/members", status_code=204)
async def add_member(
    workspace_id: str,
    payload: MemberInput,
    user: dict[str, Any] = Depends(current_user),
) -> None:
    try:
        await application_repository().add_member(
            str(user["id"]), workspace_id, payload.email.strip().casefold(), payload.role
        )
    except PermissionError:
        raise HTTPException(status_code=403, detail="workspace_admin_required") from None
    except KeyError:
        raise HTTPException(status_code=404, detail="user_not_found") from None


@router.get("/{workspace_id}")
async def get_workspace(
    workspace_id: str, user: dict[str, Any] = Depends(current_user)
) -> dict[str, Any]:
    row = await application_repository().get_workspace(str(user["id"]), workspace_id)
    if row is None:
        raise HTTPException(status_code=404, detail="workspace_not_found")
    return row
