from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from functools import partial

from fastapi import FastAPI

from documind.infrastructure.llm import open_generator
from documind.infrastructure.object_storage import S3ObjectStorage
from documind.infrastructure.probes import open_probes
from documind.infrastructure.runtime import repository
from documind.infrastructure.settings import LLMSettings, Settings
from documind.presentation.advanced_rag import router as advanced_rag_router
from documind.presentation.documents import router as documents_router
from documind.presentation.generation import router as generation_router
from documind.presentation.health import router
from documind.presentation.http import install_http


def create_app() -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        settings = Settings()
        async with open_probes(settings) as probes:
            await repository().migrate()
            await S3ObjectStorage.from_env().ensure_bucket()
            app.state.probes = probes
            app.state.timeout = settings.probe_timeout_seconds
            yield

    app = FastAPI(title="DocuMind AI", version="0.1.0", lifespan=lifespan)
    install_http(app)
    app.include_router(router)
    app.include_router(documents_router)
    app.include_router(advanced_rag_router)
    config = LLMSettings()
    if config.app_env == "development" and config.dev_generation_enabled:
        app.state.open_generator = partial(open_generator, config)
        app.include_router(generation_router)
    return app
