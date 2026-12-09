import asyncio
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from functools import partial

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from documind.infrastructure.llm import open_generator
from documind.infrastructure.object_storage import S3ObjectStorage
from documind.infrastructure.probes import open_probes
from documind.infrastructure.rate_limiter import close_rate_limiter
from documind.infrastructure.runtime import repository
from documind.infrastructure.settings import AuthSettings, DocumentSettings, LLMSettings, Settings
from documind.presentation.advanced_rag import router as advanced_rag_router
from documind.presentation.auth import router as auth_router
from documind.presentation.conversations import feedback_router
from documind.presentation.conversations import router as conversations_router
from documind.presentation.documents import router as documents_router
from documind.presentation.generation import router as generation_router
from documind.presentation.health import router
from documind.presentation.http import install_http
from documind.presentation.usage import router as usage_router
from documind.presentation.workspaces import router as workspaces_router


def create_app() -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        settings = Settings()
        AuthSettings().validate_production_secret()
        DocumentSettings()
        async with open_probes(settings) as probes:
            await repository().migrate()
            await S3ObjectStorage.from_env().ensure_bucket()
            app.state.probes = probes
            app.state.timeout = settings.probe_timeout_seconds
            stop = asyncio.Event()
            jobs = None
            if os.getenv("DOCUMIND_EMBEDDED_JOBS") == "1":
                from documind.infrastructure.embedded_jobs import run_embedded_jobs

                jobs = asyncio.create_task(run_embedded_jobs(stop))
            try:
                yield
            finally:
                stop.set()
                if jobs is not None:
                    await jobs
                await close_rate_limiter()

    auth_settings = AuthSettings()
    app = FastAPI(
        title="DocuMind AI",
        version="0.8.0",
        description=(
            "Workspace-isolated document ingestion, conversational RAG, and source citations. "
            "Authenticated endpoints require a Bearer access token and X-Workspace-ID."
        ),
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=auth_settings.cors_allowed_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Workspace-ID", "Last-Event-ID"],
        expose_headers=["X-Request-ID"],
    )
    install_http(app)
    app.include_router(router)
    app.include_router(documents_router)
    app.include_router(advanced_rag_router)
    app.include_router(auth_router)
    app.include_router(workspaces_router)
    app.include_router(conversations_router)
    app.include_router(feedback_router)
    app.include_router(usage_router)
    config = LLMSettings()
    if config.app_env == "development" and config.dev_generation_enabled:
        app.state.open_generator = partial(open_generator, config)
        app.include_router(generation_router)
    return app
