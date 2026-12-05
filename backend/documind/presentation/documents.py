"""Authenticated document upload, status, download, retry, and delete endpoints."""

import secrets
from typing import Any
from urllib.parse import quote
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, File, Header, HTTPException, UploadFile, status
from fastapi.responses import Response

from documind.application.documents import DocumentError, DocumentStatus, validate_upload
from documind.infrastructure.ingestion_tasks import delete_document, ingest_document
from documind.infrastructure.object_storage import S3ObjectStorage
from documind.infrastructure.runtime import repository
from documind.infrastructure.settings import DocumentSettings

router = APIRouter(prefix="/api/v1/documents", tags=["documents"])


def _authorize(authorization: str | None = Header(default=None)) -> str:
    settings = DocumentSettings()
    supplied = authorization.removeprefix("Bearer ") if authorization else ""
    expected = settings.document_api_key.get_secret_value()
    if not secrets.compare_digest(supplied, expected):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="unauthorized")
    if settings.app_env == "production" and expected == "local-only-change-me":
        raise HTTPException(status_code=503, detail="document authentication is not configured")
    return settings.document_owner_id


def _public(row: dict[str, Any]) -> dict[str, Any]:
    return {
        key: (value.isoformat() if hasattr(value, "isoformat") else value)
        for key, value in row.items()
        if key not in {"object_key", "owner_id"}
    }


@router.post("", status_code=status.HTTP_202_ACCEPTED)
async def upload_document(
    file: UploadFile = File(...),  # noqa: B008
    owner_id: str = Depends(_authorize),  # noqa: B008
) -> dict[str, Any]:
    settings = DocumentSettings()
    content = await file.read(settings.document_max_upload_bytes + 1)
    try:
        validated = validate_upload(
            content, file.filename or "", max_bytes=settings.document_max_upload_bytes
        )
    except DocumentError as exc:
        raise HTTPException(
            status_code=415
            if exc.code in {"unsupported_file_type", "file_signature_mismatch"}
            else 413,
            detail=exc.code,
        ) from None
    repo = repository()
    doc_id = uuid4()
    row, created = await repo.reserve(
        {
            "id": doc_id,
            "owner_id": owner_id,
            "workspace_id": settings.document_workspace_id,
            "filename": validated.filename,
            "media_type": validated.media_type,
            "byte_size": validated.size_bytes,
            "sha256": validated.sha256,
            "object_key": f"{owner_id}/{doc_id}/{validated.sha256}",
        }
    )
    if created or row["status"] == DocumentStatus.UPLOADED.value:
        storage = S3ObjectStorage.from_env()
        await storage.put(str(row["object_key"]), content, validated.media_type)
        row = await repo.queue(row["id"], owner_id)
    if row["status"] == DocumentStatus.QUEUED.value:
        try:
            ingest_document.delay(str(row["id"]), int(row["generation"]))
            await repo.mark_dispatched(row["id"], int(row["generation"]))
        except Exception:
            # Durable outbox stays pending for the periodic dispatcher.
            pass
    return _public(row)


@router.get("")
async def list_documents(owner_id: str = Depends(_authorize)) -> list[dict[str, Any]]:
    return [_public(row) for row in await repository().list(owner_id)]


@router.get("/{document_id}")
async def get_document(document_id: UUID, owner_id: str = Depends(_authorize)) -> dict[str, Any]:
    row = await repository().get(document_id, owner_id)
    if row is None:
        raise HTTPException(status_code=404, detail="document_not_found")
    return _public(row)


@router.get("/{document_id}/download")
async def download_document(document_id: UUID, owner_id: str = Depends(_authorize)) -> Response:
    row = await repository().get(document_id, owner_id)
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
async def retry_document(document_id: UUID, owner_id: str = Depends(_authorize)) -> dict[str, Any]:
    try:
        row = await repository().retry(document_id, owner_id)
    except KeyError as exc:
        raise HTTPException(
            status_code=409 if str(exc) == "'document_not_retryable'" else 404,
            detail=str(exc).strip("'"),
        ) from None
    try:
        ingest_document.delay(str(document_id), int(row["generation"]))
        await repository().mark_dispatched(document_id, int(row["generation"]))
    except Exception:
        pass
    return _public(row)


@router.delete("/{document_id}", status_code=status.HTTP_202_ACCEPTED)
async def delete_document_endpoint(
    document_id: UUID, owner_id: str = Depends(_authorize)
) -> dict[str, Any]:
    try:
        row = await repository().mark_deleting(document_id, owner_id)
    except KeyError:
        raise HTTPException(status_code=404, detail="document_not_found") from None
    try:
        delete_document.delay(str(document_id))
    except Exception:
        # The periodic dispatcher will redispatch the durable DELETING state.
        pass
    return _public(row)
