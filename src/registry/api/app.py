"""FastAPI 앱. 실행: uv run uvicorn registry.api.app:app --host 127.0.0.1 --reload"""

from __future__ import annotations

from fastapi import APIRouter, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from registry.api import routes_documents, routes_drafts, routes_parts
from registry.api.errors import install_error_handlers
from registry.contracts import CONTRACT_VERSION, Health

DEV_ORIGINS = ["http://localhost:5173", "http://127.0.0.1:5173"]


def create_app() -> FastAPI:
    app = FastAPI(title="parts-registry API", version=CONTRACT_VERSION, docs_url="/docs")
    app.add_middleware(CORSMiddleware, allow_origins=DEV_ORIGINS, allow_methods=["*"], allow_headers=["*"])
    install_error_handlers(app)

    @app.get("/api/health", response_model=Health, tags=["health"])
    async def health() -> Health:
        return Health()

    v1 = APIRouter(prefix="/api/v1")
    for module in (routes_documents, routes_drafts, routes_parts):
        v1.include_router(module.router)
    app.include_router(v1)
    return app


app = create_app()
