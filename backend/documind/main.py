from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from documind.infrastructure.probes import open_probes
from documind.infrastructure.settings import Settings
from documind.presentation.health import router
from documind.presentation.http import install_http


def create_app() -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        settings = Settings()
        async with open_probes(settings) as probes:
            app.state.probes = probes
            app.state.timeout = settings.probe_timeout_seconds
            yield

    app = FastAPI(title="DocuMind AI", version="0.1.0", lifespan=lifespan)
    install_http(app)
    app.include_router(router)
    return app
