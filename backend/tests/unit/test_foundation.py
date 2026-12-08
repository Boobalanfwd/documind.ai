import asyncio
from secrets import token_hex

import pytest
from pydantic import SecretStr, ValidationError

from documind.application.health import check_services
from documind.infrastructure.settings import Settings


def test_failed_and_stalled_probes_do_not_hide_success():
    async def successful():
        pass

    async def broken():
        raise ConnectionError("driver detail")

    async def stalled():
        await asyncio.Event().wait()

    result = asyncio.run(check_services({"up": successful, "down": broken, "slow": stalled}, 0.05))
    assert {item.name: item.available for item in result} == {
        "up": True,
        "down": False,
        "slow": False,
    }


def test_invalid_config_hides_values(monkeypatch):
    secret = token_hex(16)
    monkeypatch.setenv("POSTGRES_PASSWORD", secret)
    monkeypatch.setenv("REDIS_PORT", "65536")
    with pytest.raises(ValidationError) as exc:
        Settings()
    assert "redis_port" in str(exc.value)
    assert secret not in str(exc.value)


def test_managed_connections_do_not_require_local_credentials():
    database = "postgresql://documind@db.example.invalid/app?sslmode=require"
    redis = "rediss://cache.example.invalid:6379/0"
    settings = Settings(
        _env_file=None,
        database_url=SecretStr(database),
        redis_url=SecretStr(redis),
        qdrant_url="https://vectors.example.invalid",
        qdrant_api_key=SecretStr("fixture-key"),
    )
    assert settings.postgres_conninfo() == database
    assert settings.redis_connection_url(3) == redis
    assert settings.postgres_password is None
    assert settings.redis_password is None


def test_https_redis_endpoint_fails_with_actionable_configuration_error():
    with pytest.raises(ValidationError, match="REDIS_URL must use redis:// or rediss://"):
        Settings(
            _env_file=None,
            database_url=SecretStr("postgresql://db.example.invalid/app"),
            redis_url=SecretStr("https://cache.example.invalid"),
            qdrant_api_key=SecretStr("fixture-key"),
        )


def test_probes_can_progress_concurrently():
    async def exercise():
        started = asyncio.Event()

        async def waits_for_peer():
            await started.wait()

        async def releases_peer():
            started.set()

        checks = await check_services({"first": waits_for_peer, "second": releases_peer}, 1)
        assert all(item.available for item in checks)

    asyncio.run(exercise())
