"""FastAPI 앱. 실행: uv run uvicorn registry.api.app:app --host 127.0.0.1 --reload

구현체 조립은 context.build_backend 한 곳이다(REGISTRY_BACKEND=gold면 데모 백엔드). 앱과 라우트에는 분기가 없다.
앱이 시작될 때 실행기의 작업 스레드를 띄우고, 끝날 때 남은 작업을 마친 뒤 연결을 닫는다.
대기열은 조립(Backend.make_queue)이 정한다(CR-009 G21). 실행기를 띄우기 전에 시작 정리(context.clean_up_at_start)를 한다:
메모리 큐(SQLite 운영 DB·데모)는 재시작하면 사라지므로 남은 온톨로지 제안 작업(queued·running)을 failed(server_restarted)로
정리하고(CR-003 E36), 영속 큐(PostgreSQL 운영 DB)는 남은 작업 행을 다음 꺼내기가 잇고 작업 행이 없는 제안·api_action만 정리한다(G26).
실행기 프로세스는 하나라는 전제다.

uvicorn은 workers 1로만 띄운다(기본값). 시작 정리(fail_stale)는 '다른 실행기가 없다'를 전제로 queued·running을 모두 failed로
바꾸고, 실행기(작업 스레드 하나·메모리 대기열)도 프로세스 하나에만 있다. workers를 늘리면 한 프로세스의 시작이 다른 프로세스가
돌리는 제안을 failed로 만들고, 같은 검토 건의 작업이 두 대기열로 갈린다.

작업 스레드 수는 settings.yaml api.runner_workers다(CR-008). 같은 검토 건의 작업은 직렬이다(대기열이 지킨다). 그래프·체크포인터는
실행기가 시작할 때 한 번 열고, 열기에 실패하면 앱 시작이 실패한다(조립을 닫고 예외를 그대로 올린다).
"""

from __future__ import annotations

import logging
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import replace

from fastapi import APIRouter, Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from registry.api import routes_documents, routes_drafts, routes_ontology, routes_parts, routes_proposals
from registry.api import routes_history  # CR-004 A-20
from registry.api import routes_queue  # CR-004 A-21
from registry.api import routes_batches  # CR-006 A-26~A-28
from registry.api import routes_chat  # KAN-110 A-38
from registry.api import routes_proposal_review  # CR-010 A-33~A-35
from registry.api import auth_guard, routes_auth  # KAN-124
from registry.api import auto_propose  # KAN-88
from registry.api.auto_start import AutoStarter  # KAN-96
from registry.api.body_limit import BodyLimitMiddleware
from registry.api.chat_source import ApiChatReadSource  # KAN-110
from registry.api.deps import ApiServices
from registry.api.errors import install_error_handlers
from registry.api.gates import ConcurrencyGate
from registry.api.guards import RequestGuardMiddleware, body_routes
from registry.api.runner import Runner
from registry.auth import AccountFileError, AuthService  # KAN-124
from registry.stores.auth_store import SqlSessionStore  # KAN-124
from registry.stores.ops_repo import OpsRepo, SqlOpsRepo  # KAN-124
from registry.chat.executor import ChatExecutor  # KAN-110
from registry.config import Settings, get_settings
from registry.context import Backend, account_source, build_backend, clean_up_at_start, require
from registry.contracts import CONTRACT_VERSION, Health

log = logging.getLogger(__name__)

DEV_ORIGINS = ["http://localhost:5173", "http://127.0.0.1:5173"]


def _with_chat(services: ApiServices, backend: Backend) -> ApiServices:
    """챗봇(KAN-110, PRD-chatbot 9절)을 만들어 붙인다. chat_settings.enabled가 아니거나 조립에 챗봇 모델이 없으면 그대로 돌려준다
    (A-38은 503 CHAT_DISABLED). 읽기 통로는 챗봇을 붙이기 전의 services 위에 만든다(읽기에 필요한 것은 모두 거기 있다).
    서비스를 만들지 못하면 앱 시작이 실패한다(조용히 끄지 않는다). 실행기는 파이프라인 Runner와 따로 둔 전용 스레드 풀이다."""
    conf, llm = backend.chat_settings, backend.chat_llm
    if conf is None or not conf.enabled or llm is None:
        return services
    from registry.chat.factory import build_chat_service  # V가 만든 조립 함수. 켜졌을 때만 부른다

    chat = build_chat_service(source=ApiChatReadSource(services), llm=llm, settings=conf)
    return replace(services, chat=chat, chat_executor=ChatExecutor(conf.executor))


def _build_auth(settings: Settings, ops: OpsRepo) -> AuthService:
    """KAN-124. 계정 원천은 context.account_source(운영 DB 또는 데모의 계정 파일), 세션은 운영 DB 표 auth_session이다.
    운영 DB는 늘 SqlOpsRepo다(운영·데모·테스트 모두 context가 조립한다)."""
    sql_ops = ops if isinstance(ops, SqlOpsRepo) else None
    sessions = SqlSessionStore(require(sql_ops, "ops(SqlOpsRepo)"), settings.auth, clock=time.time)
    return AuthService(settings.auth, account_source(settings, sql_ops), sessions)


def _check_accounts(auth: AuthService) -> None:
    """KAN-124. 시작할 때 계정 원천을 한 번 읽어 본다. 없거나 틀려도 시작은 계속한다(로그인이 모두 실패할 뿐 닫힌 쪽이다)."""
    try:
        if not auth.accounts.accounts():
            log.warning("로그인 계정이 없다. `uv run registry auth add-user 이름`으로 만든다(%s)", auth.accounts.describe())
    except AccountFileError:
        log.exception("계정 원천을 읽지 못했다. 고칠 때까지 아무도 로그인하지 못한다(%s)", auth.accounts.describe())


@asynccontextmanager
async def _lifespan(app: FastAPI) -> AsyncIterator[None]:
    if getattr(app.state, "services", None) is not None:  # 테스트가 넣은 의존성은 테스트가 닫는다
        yield
        return
    settings = get_settings()
    backend = build_backend(settings, server=True)  # 서버 풀·registry-api(CR-009 G10)
    try:
        queue = backend.make_queue(settings.api.max_queue)  # CR-009 G21
        clean_up_at_start(backend, queue)  # G26: 메모리 큐는 fail_stale, 영속 큐는 작업 행 없는 것만
    except Exception:
        log.exception("시작 정리를 하지 못했다")
        backend.close()
        raise
    runner = Runner(backend.ctx, backend.open_graph, max_queue=settings.api.max_queue, proposals=backend.proposals,
                    workers=settings.api.runner_workers, queue=queue)
    services = ApiServices(ctx=backend.ctx, runner=runner, settings=settings, proposals=backend.proposals,
                           ontology_versions=backend.ontology_versions,
                           download_gate=ConcurrencyGate(settings.api.max_concurrent_downloads),
                           batch_gate=ConcurrencyGate(settings.upload.batch.max_concurrent),
                           search_gate=ConcurrencyGate(settings.part_search.max_concurrent),  # B2-FIX-B
                           proposal_graphs=backend.proposal_graphs,  # CR-010
                           auth=_build_auth(settings, backend.ctx.ops),  # KAN-124
                           login_gate=ConcurrencyGate(settings.auth.max_concurrent_logins))
    _check_accounts(services.auth)  # type: ignore[arg-type]  # 바로 위에서 만들었다
    try:
        services = _with_chat(services, backend)  # KAN-110. 실행기를 띄우기 전에 만든다(실패하면 아직 닫을 실행기가 없다)
    except Exception:
        log.exception("챗봇을 조립하지 못했다")
        backend.close()
        raise
    # KAN-88. 실행기를 시작하기 전에 건다: 시작 직후 회수된 작업이 검토 대기로 끝나도 알림을 놓치지 않고,
    # 작업 스레드가 듣는 함수 목록을 도는 동안 목록이 바뀌지 않는다. 설정 ontology_proposal.auto_request가 거짓이면 걸지 않는다
    auto_propose.install(services)
    try:
        runner.start()
    except Exception:  # 그래프 열기 실패(CR-008 D8): 조용히 넘기지 않는다
        log.exception("실행기를 시작하지 못했다(그래프·체크포인터 열기 실패)")
        backend.close()
        raise
    app.state.services = services
    starter = AutoStarter(app.state.services, settings.api.auto_start) if settings.api.auto_start.enabled else None
    if starter is not None:
        runner.subscribe(starter.wake)
        starter.start()
    try:
        yield
    finally:
        if starter is not None:
            starter.close()  # 실행기보다 먼저(닫힌 대기열에 넣지 않게)
        if services.chat_executor is not None:
            services.chat_executor.close()  # Runner.close()보다 먼저(도는 질문이 운영 DB를 읽는 중일 수 있다)
        runner.close()
        backend.close()
        app.state.services = None


def create_app(services: ApiServices | None = None) -> FastAPI:
    # strict_content_type: Content-Type 없는 본문을 JSON으로 읽지 않는다(FastAPI 0.162 기본값이지만 BUG-006 전제라 적어 둔다)
    app = FastAPI(title="parts-registry API", version=CONTRACT_VERSION, docs_url="/docs", lifespan=_lifespan,
                  strict_content_type=True)
    app.state.services = services
    app.add_middleware(CORSMiddleware, allow_origins=DEV_ORIGINS, allow_methods=["*"], allow_headers=["*"])
    app.add_middleware(BodyLimitMiddleware)  # CR-006 H44. 경로별 본문 상한(settings api.body_limit)을 요청 때 읽는다
    # KAN-124. 본문을 읽기 전에 /api/v1의 로그인을 확인한다(FastAPI는 본문을 의존성보다 먼저 읽는다). 요청 출처 검사 바로 안쪽에서 돈다
    app.add_middleware(auth_guard.LoginRequiredMiddleware)
    install_error_handlers(app)

    @app.get("/api/health", response_model=Health, tags=["health"])
    async def health() -> Health:
        return Health()

    # KAN-124. /api/v1 전체가 로그인을 요구한다(새 경로도 저절로). 로그인 API는 /api/auth, /api/health는 공개
    app.include_router(routes_auth.router)
    v1 = APIRouter(prefix="/api/v1", dependencies=[Depends(auth_guard.require_user)])
    for module in (routes_documents, routes_drafts, routes_parts, routes_proposals, routes_ontology):
        v1.include_router(module.router)
    v1.include_router(routes_history.router)  # CR-004 A-20
    v1.include_router(routes_queue.router)  # CR-004 A-21
    v1.include_router(routes_batches.router)  # CR-006 A-26~A-28
    v1.include_router(routes_proposal_review.router)  # CR-010 A-33~A-35
    v1.include_router(routes_chat.router)  # KAN-110 A-38
    app.include_router(v1)
    # BUG-006. Host·Origin·Content-Type 검사(settings api.request_guard). 라우트를 모두 붙인 뒤에 본문 경로 표를 만들어 넘기고
    # (표를 만들지 못하면 앱 생성이 실패한다), 마지막에 붙여 가장 바깥에서 돈다(거부된 요청은 본문 상한·CORS·앱에 닿지 않는다)
    app.add_middleware(RequestGuardMiddleware, routes=body_routes(app.routes))
    return app


app = create_app()
