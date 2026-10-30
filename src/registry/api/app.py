"""FastAPI 앱. 실행: uv run uvicorn registry.api.app:app --host 127.0.0.1 --reload

구현체 조립은 context.build_backend 한 곳이다(REGISTRY_BACKEND=gold면 데모 백엔드). 앱과 라우트에는 분기가 없다.
앱이 시작될 때 실행기의 작업 스레드를 띄우고, 끝날 때 남은 작업을 마친 뒤 연결을 닫는다.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from registry.api import routes_documents, routes_drafts, routes_parts
from registry.api.deps import ApiServices
from registry.api.errors import install_error_handlers
from registry.api.runner import Runner
from registry.config import get_settings
from registry.context import build_backend
from registry.contracts import CONTRACT_VERSION, Health

DEV_ORIGINS = ["http://localhost:5173", "http://127.0.0.1:5173"]


@asynccontextmanager
async def _lifespan(app: FastAPI) -> AsyncIterator[None]:
    if getattr(app.state, "services", None) is not None:  # 테스트가 넣은 의존성은 테스트가 닫는다
        yield
        return
    settings = get_settings()
    backend = build_backend(settings)
    runner = Runner(backend.ctx, backend.open_graph, max_queue=settings.api.max_queue)
    runner.start()
    app.state.services = ApiServices(ctx=backend.ctx, runner=runner, settings=settings, upload_dir=backend.upload_dir)
    try:
        yield
    finally:
        runner.close()
        backend.close()
        app.state.services = None


def create_app(services: ApiServices | None = None) -> FastAPI:
    app = FastAPI(title="parts-registry API", version=CONTRACT_VERSION, docs_url="/docs", lifespan=_lifespan)
    app.state.services = services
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
