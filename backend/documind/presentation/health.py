from fastapi import APIRouter, Request, Response
from pydantic import BaseModel

from documind.application.health import check_services


class Readiness(BaseModel):
    status: str
    services: dict[str, bool]


router = APIRouter(prefix="/api/v1/health", tags=["health"])


@router.get("/live")
async def live() -> dict[str, str]:
    return {"status": "alive"}


@router.get("/ready", responses={503: {"model": Readiness}})
async def ready(request: Request, response: Response) -> Readiness:
    checks = await check_services(request.app.state.probes, request.app.state.timeout)
    services = {check.name: check.available for check in checks}
    available = bool(services) and all(services.values())
    response.status_code = 200 if available else 503
    response.headers["Cache-Control"] = "no-store"
    return Readiness(status="ready" if available else "unavailable", services=services)
