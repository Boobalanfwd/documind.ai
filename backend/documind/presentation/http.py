import json
import logging
import time
from datetime import UTC, datetime
from http import HTTPStatus
from uuid import uuid4

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException
from starlette.middleware.base import RequestResponseEndpoint

from documind.application.embeddings import EmbeddingError
from documind.application.llm import GenerationError
from documind.application.vectors import VectorStoreError

logger = logging.getLogger("documind.http")


def configure_usage_logging() -> None:
    usage_logger = logging.getLogger("documind.usage")
    if not usage_logger.handlers:
        usage_logger.addHandler(logging.StreamHandler())
    usage_logger.setLevel(logging.INFO)
    usage_logger.propagate = False


def install_http(app: FastAPI) -> None:
    configure_usage_logging()
    if not logger.handlers:
        logger.addHandler(logging.StreamHandler())
    logger.setLevel(logging.INFO)
    logger.propagate = False

    def error(request: Request, status: int, code: str) -> JSONResponse:
        if status >= 500:
            logger.warning(
                "request_failed request_id=%s status=%s code=%s",
                request.state.request_id,
                status,
                code,
            )
        return JSONResponse(
            {"error": {"code": code, "request_id": request.state.request_id}},
            status_code=status,
        )

    @app.exception_handler(EmbeddingError)
    async def embedding_error(request: Request, exc: EmbeddingError) -> Response:
        status = {
            "provider_quota_exhausted": 429,
            "provider_rate_limited": 429,
            "provider_key_missing": 503,
            "provider_unavailable": 503,
            "provider_timeout": 504,
        }.get(exc.code, 502)
        return error(request, status, exc.code)

    @app.exception_handler(VectorStoreError)
    async def vector_error(request: Request, exc: VectorStoreError) -> Response:
        status = 409 if exc.code.startswith("incompatible_") else 503
        return error(request, status, exc.code)

    @app.exception_handler(GenerationError)
    async def generation_error(request: Request, exc: GenerationError) -> Response:
        status = {
            "provider_key_missing": 503,
            "provider_unavailable": 503,
            "provider_rate_limited": 429,
            "provider_timeout": 504,
        }.get(exc.code, 502)
        return error(request, status, exc.code)

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException) -> Response:
        status_code = HTTPStatus(exc.status_code)
        code = (
            status_code.name.lower()
            if not isinstance(exc.detail, str) or exc.detail == status_code.phrase
            else exc.detail
        )
        response = error(request, exc.status_code, code)
        response.headers.update(exc.headers or {})
        return response

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request: Request, exc: RequestValidationError) -> Response:
        return error(request, 422, "invalid_request")

    @app.middleware("http")
    async def correlated(request: Request, call_next: RequestResponseEndpoint) -> Response:
        start = time.monotonic()
        request.state.request_id = uuid4().hex
        error_type = None
        try:
            response = await call_next(request)
        except Exception as exc:
            error_type = type(exc).__name__
            response = error(request, 500, "internal_error")
        response.headers["X-Request-ID"] = request.state.request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        response.headers["Content-Security-Policy"] = "frame-ancestors 'none'; base-uri 'none'"
        if request.url.path.startswith("/api/"):
            response.headers.setdefault("Cache-Control", "no-store")
        route = request.scope.get("route")
        logger.log(
            logging.ERROR if response.status_code >= 500 else logging.INFO,
            json.dumps(
                {
                    "timestamp": datetime.now(UTC).isoformat(),
                    "event": "http_request",
                    "request_id": request.state.request_id,
                    "method": request.method,
                    "route": getattr(route, "path", None),
                    "status": response.status_code,
                    "error_type": error_type,
                    "duration_ms": round((time.monotonic() - start) * 1000, 2),
                }
            ),
        )
        return response
