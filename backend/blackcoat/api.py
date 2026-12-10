"""Versioned HTTP API."""

from dataclasses import asdict

from fastapi import APIRouter, Depends, Header, HTTPException, status
from pydantic import BaseModel, Field

from .config import Settings, get_settings
from .guard import BlackCoatGuard, DataCategory, Operation
from .research import research

router = APIRouter()


class ResearchRequest(BaseModel):
    query: str = Field(min_length=8, max_length=2000)
    data_category: DataCategory = DataCategory.SYNTHETIC


def require_development_access(
    x_blackcoat_dev_access: str | None = Header(default=None),
    settings: Settings = Depends(get_settings),
) -> None:
    if settings.environment == "production":
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Development research route is disabled in production")
    if x_blackcoat_dev_access != "synthetic-research-only":
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Development access header required")


@router.get("/health")
def health(settings: Settings = Depends(get_settings)) -> dict[str, str | bool]:
    return {"status": "ok", "service": settings.app_name, "ai_enabled": settings.ai_enabled}


@router.post("/research", dependencies=[Depends(require_development_access)])
def run_research(payload: ResearchRequest) -> dict[str, object]:
    guard = BlackCoatGuard().decide(Operation.LOCAL_RESEARCH, payload.data_category)
    if not guard.allowed:
        raise HTTPException(status.HTTP_403_FORBIDDEN, guard.reason)
    result = research(payload.query)
    return {**asdict(result), "guard": asdict(guard)}
