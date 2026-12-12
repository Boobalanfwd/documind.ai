"""Registration, login, access-token, and rotating refresh-token APIs."""

# FastAPI dependency declarations intentionally evaluate Depends at definition time.
# ruff: noqa: B008

import re
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import psycopg
from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, ConfigDict, Field, StrictStr

from documind.application.security import (
    create_access_token,
    generate_refresh_token,
    hash_password,
    hash_refresh_token,
    verify_password,
)
from documind.infrastructure.rate_limiter import enforce_rate_limit
from documind.infrastructure.runtime import application_repository
from documind.infrastructure.settings import AuthSettings
from documind.presentation.dependencies import current_user

router = APIRouter(prefix="/api/v1/auth", tags=["authentication"])
_EMAIL = re.compile(r"^[^\s@]{1,64}@[^\s@.]+(?:\.[^\s@.]+)+$")
_DUMMY_PASSWORD_HASH = (
    "scrypt$32768$8$1$YWFhYWFhYWFhYWFhYWFhYQ$YWFhYWFhYWFhYWFhYWFhYWFhYWFhYWFhYWFhYWFhYWE"
)


class Credentials(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    email: StrictStr = Field(min_length=3, max_length=254)
    password: StrictStr = Field(min_length=12, max_length=256)


class RefreshRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    refresh_token: StrictStr = Field(min_length=32, max_length=256)


class TokenPair(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int
    user: dict[str, Any]
    workspace: dict[str, Any] | None = None


async def _throttle(request: Request, action: str) -> None:
    host = request.client.host if request.client else "unknown"
    await enforce_rate_limit(f"auth:{action}:{host}", AuthSettings().auth_rate_limit_per_minute)


def _email(value: str) -> str:
    normalized = value.strip().casefold()
    if not _EMAIL.fullmatch(normalized):
        raise HTTPException(status_code=422, detail="invalid_email")
    return normalized


async def _token_pair(
    user: dict[str, Any], *, family_id: str | None = None, workspace: dict[str, Any] | None = None
) -> TokenPair:
    settings = AuthSettings()
    refresh = generate_refresh_token()
    now = datetime.now(UTC)
    days = settings.auth_refresh_token_days
    await application_repository().save_refresh(
        token_id=str(uuid4()),
        family_id=family_id or str(uuid4()),
        user_id=str(user["id"]),
        token_hash=hash_refresh_token(refresh),
        expires_at=now + timedelta(days=days),
    )
    minutes = settings.auth_access_token_minutes
    access = create_access_token(
        str(user["id"]), settings.auth_secret_key.get_secret_value(), minutes * 60
    )
    public_user = {key: user[key] for key in ("id", "email", "is_active") if key in user}
    return TokenPair(
        access_token=access,
        refresh_token=refresh,
        expires_in=minutes * 60,
        user=public_user,
        workspace=workspace,
    )


@router.post("/register", status_code=status.HTTP_201_CREATED, response_model=TokenPair)
async def register(request: Request, credentials: Credentials) -> TokenPair:
    await _throttle(request, "register")
    try:
        user, workspace = await application_repository().register(
            _email(credentials.email), hash_password(credentials.password)
        )
    except psycopg.errors.UniqueViolation:
        raise HTTPException(status_code=409, detail="email_already_registered") from None
    return await _token_pair(user, workspace=workspace)


@router.post("/login", response_model=TokenPair)
async def login(request: Request, credentials: Credentials) -> TokenPair:
    await _throttle(request, "login")
    user = await application_repository().user_by_email(_email(credentials.email))
    encoded = str(user["password_hash"]) if user else _DUMMY_PASSWORD_HASH
    password_matches = verify_password(credentials.password, encoded)
    if not user or not user["is_active"] or not password_matches:
        raise HTTPException(status_code=401, detail="invalid_credentials")
    return await _token_pair(user)


@router.post("/refresh", response_model=TokenPair)
async def refresh(request: Request, payload: RefreshRequest) -> TokenPair:
    await _throttle(request, "refresh")
    old_hash = hash_refresh_token(payload.refresh_token)
    next_token = generate_refresh_token()
    token_id = str(uuid4())
    settings = AuthSettings()
    rotated = await application_repository().rotate_refresh(
        old_hash,
        token_id=token_id,
        token_hash=hash_refresh_token(next_token),
        expires_at=datetime.now(UTC) + timedelta(days=settings.auth_refresh_token_days),
    )
    if rotated is None:
        raise HTTPException(status_code=401, detail="invalid_refresh_token")
    access_lifetime = settings.auth_access_token_minutes * 60
    return TokenPair(
        access_token=create_access_token(
            rotated["id"], settings.auth_secret_key.get_secret_value(), access_lifetime
        ),
        refresh_token=next_token,
        expires_in=access_lifetime,
        user={"id": rotated["id"], "email": rotated["email"], "is_active": True},
    )


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    payload: RefreshRequest,
    user: dict[str, Any] = Depends(current_user),
) -> None:
    await application_repository().revoke_refresh(
        hash_refresh_token(payload.refresh_token), str(user["id"])
    )


@router.get("/session")
async def session(user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    public_user = {key: user[key] for key in ("id", "email", "is_active") if key in user}
    workspaces = await application_repository().list_workspaces(str(user["id"]))
    return {"user": public_user, "workspaces": workspaces}


@router.get("/me")
async def me(user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    return {key: user[key] for key in ("id", "email", "is_active", "created_at") if key in user}
