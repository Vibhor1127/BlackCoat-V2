"""Versioned HTTP API."""

from dataclasses import asdict
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, status
from pydantic import BaseModel, Field

from .config import Settings, get_settings
from .guard import BlackCoatGuard, DataCategory, Operation
from .research import research

router = APIRouter()
SettingsDependency = Annotated[Settings, Depends(get_settings)]
DevelopmentHeader = Annotated[str | None, Header(alias="X-BlackCoat-Dev-Access")]


class ResearchRequest(BaseModel):
    query: str = Field(min_length=8, max_length=2000)
    data_category: DataCategory = DataCategory.SYNTHETIC


def require_development_access(
    settings: SettingsDependency,
    x_blackcoat_dev_access: DevelopmentHeader = None,
) -> None:
    if settings.environment == "production":
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Development research route is disabled in production",
        )
    if x_blackcoat_dev_access != "synthetic-research-only":
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "Development access header required",
        )


@router.get("/health")
def health(settings: SettingsDependency) -> dict[str, str | bool]:
    return {
        "status": "ok",
        "service": settings.app_name,
        "ai_enabled": settings.ai_enabled,
    }


@router.post("/research", dependencies=[Depends(require_development_access)])
def run_research(payload: ResearchRequest) -> dict[str, object]:
    guard = BlackCoatGuard().decide(
        Operation.LOCAL_RESEARCH,
        payload.data_category,
    )
    if not guard.allowed:
        raise HTTPException(status.HTTP_403_FORBIDDEN, guard.reason)
    result = research(payload.query)
    return {**asdict(result), "guard": asdict(guard)}
