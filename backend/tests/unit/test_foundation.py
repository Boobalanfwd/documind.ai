import asyncio
from secrets import token_hex

import pytest
from pydantic import ValidationError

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
