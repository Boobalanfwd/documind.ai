import asyncio
from collections.abc import Awaitable, Callable, Mapping

from documind.domain.health import ServiceHealth

type Probe = Callable[[], Awaitable[None]]


async def check_services(
    probes: Mapping[str, Probe], deadline_seconds: float
) -> list[ServiceHealth]:
    async def check(name: str, probe: Probe) -> ServiceHealth:
        try:
            async with asyncio.timeout(deadline_seconds):
                await probe()
        except Exception:
            # Driver errors may carry credentials or private network details.
            return ServiceHealth(name, False)
        return ServiceHealth(name, True)

    return await asyncio.gather(*(check(name, probe) for name, probe in probes.items()))
