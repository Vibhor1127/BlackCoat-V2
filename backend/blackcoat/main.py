"""BlackCoat V2 ASGI application factory."""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .admin_ai import router as admin_ai_router
from .api import router as research_router
from .appeal_intelligence import router as appeal_intelligence_router
from .audit import router as audit_router
from .auth import router as auth_router
from .config import get_settings
from .documents import router as documents_router
from .drafting import router as drafting_router
from .drafting_workspace import router as drafting_workspace_router
from .evaluation import router as evaluation_router
from .exports import router as exports_router
from .financial_workspace import router as financial_workspace_router
from .hardening import router as hardening_router
from .hybrid_generation import router as hybrid_generation_router
from .interviews import router as interviews_router
from .investigation import router as investigation_router
from .judgments import router as judgments_router
from .learning import router as learning_router
from .learning_export import router as learning_export_router
from .legal_graph import router as legal_graph_router
from .legal_sources import router as legal_sources_router
from .matter_understanding import router as matter_understanding_router
from .matters import router as matters_router
from .practice import router as practice_router
from .precedents import router as precedents_router
from .reasoning import router as reasoning_router
from .reconciliation import router as reconciliation_router
from .uploads import router as uploads_router
from .workflow import router as workflow_router


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title=settings.app_name,
        version="0.5.0",
        docs_url="/docs" if settings.environment != "production" else None,
        redoc_url=None,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.allowed_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type", "X-BlackCoat-Dev-Access", "X-CSRF-Token"],
    )
    app.include_router(research_router, prefix=settings.api_prefix)
    app.include_router(auth_router, prefix=settings.api_prefix)
    app.include_router(matters_router, prefix=settings.api_prefix)
    app.include_router(documents_router, prefix=settings.api_prefix)
    app.include_router(uploads_router, prefix=settings.api_prefix)
    app.include_router(audit_router, prefix=settings.api_prefix)
    app.include_router(legal_sources_router, prefix=settings.api_prefix)
    app.include_router(practice_router, prefix=settings.api_prefix)
    app.include_router(workflow_router, prefix=settings.api_prefix)
    app.include_router(interviews_router, prefix=settings.api_prefix)
    app.include_router(investigation_router, prefix=settings.api_prefix)
    app.include_router(reasoning_router, prefix=settings.api_prefix)
    app.include_router(reconciliation_router, prefix=settings.api_prefix)
    app.include_router(precedents_router, prefix=settings.api_prefix)
    app.include_router(judgments_router, prefix=settings.api_prefix)
    app.include_router(financial_workspace_router, prefix=settings.api_prefix)
    app.include_router(drafting_router, prefix=settings.api_prefix)
    app.include_router(drafting_workspace_router, prefix=settings.api_prefix)
    app.include_router(admin_ai_router, prefix=settings.api_prefix)
    app.include_router(evaluation_router, prefix=settings.api_prefix)
    app.include_router(exports_router, prefix=settings.api_prefix)
    app.include_router(hardening_router, prefix=settings.api_prefix)
    app.include_router(learning_router, prefix=settings.api_prefix)
    app.include_router(appeal_intelligence_router, prefix=settings.api_prefix)
    app.include_router(matter_understanding_router, prefix=settings.api_prefix)
    app.include_router(hybrid_generation_router, prefix=settings.api_prefix)
    app.include_router(legal_graph_router, prefix=settings.api_prefix)
    app.include_router(learning_export_router, prefix=settings.api_prefix)
    return app


app = create_app()
