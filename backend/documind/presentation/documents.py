"""Authenticated document upload, status, download, retry, and delete endpoints."""

# FastAPI dependency declarations intentionally evaluate Depends at definition time.
# ruff: noqa: B008

import asyncio
import json
import os
from collections.abc import AsyncIterator
from typing import Any
from urllib.parse import quote
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from fastapi.responses import Response, StreamingResponse

from documind.application.documents import (
    DocumentError,
    DocumentStatus,
    validate_declared_media_type,
    validate_upload,
)
from documind.infrastructure.ingestion_tasks import delete_document, ingest_document
from documind.infrastructure.malware_scanner import MalwareScanError, scan_upload
from documind.infrastructure.object_storage import S3ObjectStorage
from documind.infrastructure.rate_limiter import enforce_rate_limit
from documind.infrastructure.runtime import application_repository, repository
from documind.infrastructure.settings import AuthSettings, DocumentSettings, EmbeddingSettings
from documind.presentation.dependencies import current_user, workspace_context

router = APIRouter(prefix="/api/v1/documents", tags=["documents"])


def _public(row: dict[str, Any]) -> dict[str, Any]:
    return {
        key: (value.isoformat() if hasattr(value, "isoformat") else value)
        for key, value in row.items()
        if key not in {"object_key", "owner_id"}
    }


@router.post("", status_code=status.HTTP_202_ACCEPTED)
async def upload_document(
    file: UploadFile = File(...),  # noqa: B008
    user: dict[str, Any] = Depends(current_user),
    workspace_id: str = Depends(workspace_context),
) -> dict[str, Any]:
    await enforce_rate_limit(f"upload:{user['id']}", AuthSettings().upload_rate_limit_per_minute)
    settings = DocumentSettings()
    embedding_settings = EmbeddingSettings()
    key = (
        embedding_settings.gemini_api_key
        if embedding_settings.embedding_provider == "gemini"
        else embedding_settings.openai_api_key
    )
    if embedding_settings.embedding_provider != "model2vec" and (
        key is None or not key.get_secret_value().strip()
    ):
        raise HTTPException(status_code=503, detail="embedding_provider_not_configured")
    content = await file.read(settings.document_max_upload_bytes + 1)
    try:
        validated = validate_upload(
            content, file.filename or "", max_bytes=settings.document_max_upload_bytes
        )
        validate_declared_media_type(validated.extension, file.content_type)
    except DocumentError as exc:
        raise HTTPException(
            status_code=415
            if exc.code
            in {
                "unsupported_file_type",
                "file_signature_mismatch",
                "declared_media_type_mismatch",
            }
            else 413,
            detail=exc.code,
        ) from None
    try:
        await scan_upload(content, settings)
    except MalwareScanError as exc:
        raise HTTPException(
            status_code=422 if str(exc) == "malware_detected" else 503,
            detail=str(exc),
        ) from None
    repo = repository()
    doc_id = uuid4()
    row, created = await repo.reserve(
        {
            "id": doc_id,
            "owner_id": str(user["id"]),
            "workspace_id": workspace_id,
            "filename": validated.filename,
            "media_type": validated.media_type,
            "byte_size": validated.size_bytes,
            "sha256": validated.sha256,
            "object_key": f"{workspace_id}/{doc_id}/{validated.sha256}",
        }
    )
    if created or row["status"] in {DocumentStatus.UPLOADED.value, DocumentStatus.FAILED.value}:
        storage = S3ObjectStorage.from_env()
        try:
            await storage.put(str(row["object_key"]), content, validated.media_type)
        except DocumentError as exc:
            await repo.progress(
                row["id"],
                int(row["generation"]),
                DocumentStatus.FAILED,
                0,
                error_code=exc.code,
            )
            raise HTTPException(status_code=503, detail=exc.code) from None
        row = await repo.queue(row["id"], workspace_id)
    if (
        row["status"] == DocumentStatus.QUEUED.value
        and os.getenv("DOCUMIND_EMBEDDED_JOBS") != "1"
    ):
        try:
            task = ingest_document.delay(str(row["id"]), int(row["generation"]), workspace_id)
            await repo.mark_dispatched(row["id"], int(row["generation"]), task.id)
        except Exception:
            # Durable outbox stays pending for the periodic dispatcher.
            pass
    await application_repository().record_audit(
        str(user["id"]), workspace_id, "document.uploaded", "document", str(row["id"])
    )
    return _public(row)


@router.get("")
async def list_documents(
    workspace_id: str = Depends(workspace_context),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    rows = await repository().list(workspace_id, limit=limit, offset=offset)
    return {"items": [_public(row) for row in rows], "limit": limit, "offset": offset}


@router.get("/{document_id}")
async def get_document(
    document_id: UUID, workspace_id: str = Depends(workspace_context)
) -> dict[str, Any]:
    row = await repository().get(document_id, workspace_id)
    if row is None:
        raise HTTPException(status_code=404, detail="document_not_found")
    return _public(row)


@router.get("/{document_id}/download")
async def download_document(
    document_id: UUID, workspace_id: str = Depends(workspace_context)
) -> Response:
    row = await repository().get(document_id, workspace_id)
    if row is None or row["status"] == DocumentStatus.DELETING.value:
        raise HTTPException(status_code=404, detail="document_not_found")
    content = await S3ObjectStorage.from_env().get(str(row["object_key"]))
    filename = quote(str(row["filename"]))
    return Response(
        content,
        media_type=str(row["media_type"]),
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{filename}",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.post("/{document_id}/retry", status_code=status.HTTP_202_ACCEPTED)
async def retry_document(
    document_id: UUID,
    user: dict[str, Any] = Depends(current_user),
    workspace_id: str = Depends(workspace_context),
) -> dict[str, Any]:
    await _require_document_manager(document_id, workspace_id, user)
    try:
        row = await repository().retry(document_id, workspace_id)
    except KeyError as exc:
        raise HTTPException(
            status_code=409 if str(exc) == "'document_not_retryable'" else 404,
            detail=str(exc).strip("'"),
        ) from None
    if os.getenv("DOCUMIND_EMBEDDED_JOBS") != "1":
        try:
            task = ingest_document.delay(str(document_id), int(row["generation"]), workspace_id)
            await repository().mark_dispatched(document_id, int(row["generation"]), task.id)
        except Exception:
            pass
    await application_repository().record_audit(
        str(user["id"]), workspace_id, "document.retried", "document", str(document_id)
    )
    return _public(row)


@router.delete("/{document_id}", status_code=status.HTTP_202_ACCEPTED)
async def delete_document_endpoint(
    document_id: UUID,
    user: dict[str, Any] = Depends(current_user),
    workspace_id: str = Depends(workspace_context),
) -> dict[str, Any]:
    await _require_document_manager(document_id, workspace_id, user)
    try:
        row = await repository().mark_deleting(document_id, workspace_id)
    except KeyError:
        raise HTTPException(status_code=404, detail="document_not_found") from None
    if os.getenv("DOCUMIND_EMBEDDED_JOBS") != "1":
        try:
            delete_document.delay(str(document_id), workspace_id)
        except Exception:
            # The periodic dispatcher will redispatch the durable DELETING state.
            pass
    await application_repository().record_audit(
        str(user["id"]), workspace_id, "document.deletion_requested", "document", str(document_id)
    )
    return _public(row)


async def _require_document_manager(
    document_id: UUID, workspace_id: str, user: dict[str, Any]
) -> None:
    row = await repository().get(document_id, workspace_id)
    if row is None:
        raise HTTPException(status_code=404, detail="document_not_found")
    role = await application_repository().member_role(str(user["id"]), workspace_id)
    if str(row["owner_id"]) != str(user["id"]) and role not in {"owner", "admin"}:
        raise HTTPException(status_code=403, detail="document_owner_or_admin_required")


@router.get("/{document_id}/events")
async def document_progress_events(
    document_id: UUID, workspace_id: str = Depends(workspace_context)
) -> StreamingResponse:
    row = await repository().get(document_id, workspace_id)
    if row is None:
        raise HTTPException(status_code=404, detail="document_not_found")

    async def events() -> AsyncIterator[str]:
        terminal = {"INDEXED", "FAILED"}
        for _ in range(240):
            current = await repository().get(document_id, workspace_id)
            if current is None:
                yield "event: deleted\ndata: {}\n\n"
                return
            payload = json.dumps(
                {
                    "document_id": str(document_id),
                    "status": current["status"],
                    "progress": current["progress"],
                    "error_code": current["error_code"],
                }
            )
            yield f"event: progress\ndata: {payload}\n\n"
            if current["status"] in terminal:
                return
            await asyncio.sleep(1)

    return StreamingResponse(
        events(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"}
    )


@router.get("/{document_id}/progress")
async def ingestion_progress(
    document_id: UUID, workspace_id: str = Depends(workspace_context)
) -> dict[str, Any]:
    job = await repository().get_job(document_id, workspace_id)
    if job is None:
        raise HTTPException(status_code=404, detail="ingestion_job_not_found")
    return {
        key: (value.isoformat() if hasattr(value, "isoformat") else value)
        for key, value in job.items()
    }
