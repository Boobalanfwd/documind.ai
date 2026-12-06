import asyncio
import json
from unittest.mock import AsyncMock
from uuid import UUID

import httpx
import pytest

from documind.main import create_app


def test_health_failure_and_error_contracts(capfd):
    async def exercise():
        app = create_app()
        ok = AsyncMock(return_value=None)
        app.state.probes = {"test": ok}
        app.state.timeout = 1

        @app.get("/test/bug")
        async def bug():
            raise RuntimeError("sensitive diagnostic")

        @app.get("/test/validate")
        async def validate(value: int):
            return value

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            live = await client.get("/api/v1/health/live")
            assert live.json() == {"status": "alive"}
            assert live.headers["X-Content-Type-Options"] == "nosniff"
            assert live.headers["X-Frame-Options"] == "DENY"
            assert live.headers["Cache-Control"] == "no-store"
            ok.assert_not_awaited()
            assert (await client.get("/api/v1/health/ready")).json() == {
                "status": "ready",
                "services": {"test": True},
            }
            ok.side_effect = ConnectionError("sensitive diagnostic")
            degraded = await client.get("/api/v1/health/ready")
            assert degraded.status_code == 503
            assert degraded.json()["services"] == {"test": False}
            assert (await client.get("/api/v1/health/live")).status_code == 200
            for path, status, code in [
                ("/missing", 404, "not_found"),
                ("/test/validate?value=private-query", 422, "invalid_request"),
                ("/test/bug", 500, "internal_error"),
            ]:
                response = await client.get(path)
                request_id = response.headers["X-Request-ID"]
                assert UUID(request_id).version == 4
                assert response.status_code == status
                assert response.json() == {"error": {"code": code, "request_id": request_id}}
            return request_id

    request_id = asyncio.run(exercise())
    records = capfd.readouterr().err
    assert "sensitive diagnostic" not in records and "private-query" not in records
    record = json.loads(records.splitlines()[-1])
    assert record["request_id"] == request_id
    assert record["status"] == 500


@pytest.mark.live
def test_configured_infrastructure_is_ready():
    async def run():
        app = create_app()
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client,
        ):
            response = await client.get("/api/v1/health/ready")
            assert response.status_code == 200, response.text
            assert response.json()["services"] == dict.fromkeys(
                ["postgres", "redis", "qdrant", "minio"], True
            )

    asyncio.run(run())
