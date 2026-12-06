"""Authenticated request context and workspace authorization dependencies."""

# FastAPI dependency declarations intentionally evaluate Depends at definition time.
# ruff: noqa: B008

from typing import Any

from fastapi import Depends, Header, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from documind.application.security import decode_access_token
from documind.infrastructure.rate_limiter import enforce_rate_limit
from documind.infrastructure.runtime import application_repository
from documind.infrastructure.settings import AuthSettings

bearer = HTTPBearer(auto_error=False)


async def current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
) -> dict[str, Any]:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(status_code=401, detail="authentication_required")
    settings = AuthSettings()
    try:
        principal = decode_access_token(
            credentials.credentials, settings.auth_secret_key.get_secret_value()
        )
    except ValueError:
        raise HTTPException(status_code=401, detail="invalid_access_token") from None
    user = await application_repository().user_by_id(principal.user_id)
    if user is None or not user["is_active"]:
        raise HTTPException(status_code=401, detail="user_inactive")
    await enforce_rate_limit(f"user:{principal.user_id}", AuthSettings().api_rate_limit_per_minute)
    return user


async def workspace_context(
    workspace_id: str = Header(alias="X-Workspace-ID", min_length=1, max_length=80),
    user: dict[str, Any] = Depends(current_user),
) -> str:
    role = await application_repository().member_role(str(user["id"]), workspace_id)
    if role is None:
        raise HTTPException(status_code=404, detail="workspace_not_found")
    return workspace_id
