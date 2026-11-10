"""LangGraph Runtime context. 구현체 조립은 이 파일(build_context·build_backend)에서만 한다(PRD 11절).

REGISTRY_BACKEND=gold면 데모 백엔드(PRD 9.2절): InMemoryProductRepo(시드) + GoldLibrary(업로드 파일과 SHA-256이 같은
data/specs 사양서의 .llm.json) + 임시 SQLite 운영 DB + 임시 폴더의 SqliteSaver(CR-008 P13). Neo4j·LLM·네트워크 없이 실제 규칙으로 돈다.
앱과 라우트는 이 선택을 모른다.

reconcile의 운영 도구 읽기(RegistryAudit: 예약·출처 검사)도 제품 저장소를 만드는 같은 자리에서 짝을 맞춰 만든다(Backend.audit). 노드는 쓰지 않으므로
RegistryContext에는 넣지 않는다.
온톨로지 제안 묶음(ProposalDeps: 제안 저장·코드 이력·생성 함수, CR-003)도 같은 자리에서 운영 DB·온톨로지와 짝을 맞춰 만든다(Backend.proposals).
생성 함수는 proposals.service.ProposalService(같은 운영 DB·온톨로지·이력·LLM·settings)다. 참고 문서(reference_docs, 표기 일치
후보 영향 분석)는 넘기지 않는다(2단계). 데모의 LLM은 GoldLibrary라 data/gold에 제안 응답이 없는 문서는 failed(no_prepared_response)다(E30).
웹·실행기는 생성 서비스를 import하지 않고 ProposalDeps.generate로만 받는다(E37). 이 파일이 조립 지점이다.
원본 보관소(CR-006 H3·H4)는 RegistryContext.sources(LocalSourceStore(SOURCE_STORE_DIR))다. 노드는 읽지 않는다(정적 테스트).
보관 위치 검증(check_source_store_dir)은 API·CLI 시작 지점(build_backend, build_context(check_sources=True))에서만 한다.
Studio 노드 경로(_default_context)는 보관소를 쓰지 않으므로 검증하지 않는다(검증 실패로 노드가 죽지 않게). 데모는 임시 폴더를 쓴다.
"""

from __future__ import annotations

import logging
import os
import shutil
import tempfile
import time
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass, field, replace
from pathlib import Path
from functools import lru_cache
from typing import TYPE_CHECKING, Any

from langgraph.runtime import Runtime
from sqlalchemy.engine import make_url

from registry import dburl
from registry.auth import AccountSource, FileAccountStore  # KAN-124
from registry.chat.settings import ChatSettings, load_chat_settings
from registry.config import PROJECT_ROOT, RegisterMode, ReviewMode, Settings, get_settings, node_budget_seconds
from registry.jobs import JobQueue, MemoryJobQueue
from registry.llm.client import LLM, CallBudget, get_chat_model
from registry.ontology.catalog import MemoryOntologyCatalog, Neo4jOntologyCatalog, OntologyCatalog, SnapshotCache
from registry.ontology.compare import OntologyVersionDeps, VersionComparer
from registry.ontology.compiled import CompiledOntology
from registry.ontology.source import FileOntologyHistory, Neo4jOntologyHistory, Neo4jOntologySource, OntologySource
from registry.parsing.base import DocParser, build_parsers
from registry.proposals.graph_types import ProposalGraphBuilder
from registry.proposals.records import OntologyHistory, ProposalDeps
from registry.sources.local import LocalSourceStore
from registry.sources.store import SourceFileStore
from registry.stores.auth_store import SqlAccountStore  # KAN-124
from registry.stores.doc_plan import PLAN_CONFIRMED
from registry.stores.job_store import JobAudit, SqlJobAudit, SqlJobQueue, fail_orphans
from registry.stores.neo4j_client import Neo4jClient
from registry.stores.ops_repo import OpsRepo, SchemaOutdated, SqlOpsRepo
from registry.stores.product_repo import Neo4jProductRepo, ProductRepo
from registry.stores.proposal_store import SqlProposalStore
from registry.stores.registry_audit import InMemoryRegistryAudit, Neo4jRegistryAudit, RegistryAudit

if TYPE_CHECKING:
    from langgraph.checkpoint.postgres import PostgresSaver

    from registry.service import Graph

log = logging.getLogger(__name__)

CHECKPOINTS_PATH = PROJECT_ROOT / "data" / "checkpoints.sqlite"
GOLD_BACKEND = "gold"  # REGISTRY_BACKEND 값. 빈 값이면 운영 백엔드
# 데모 전용 사양서·응답 짝(CR-010 X8): 너트 사양서(tests/fixtures/proposals의 사본)로 제안 → 그래프 → 웹 판단까지 간다.
# gold 평가 입력(data/specs·data/gold)이 아니다
DEMO_PROPOSALS = PROJECT_ROOT / "data" / "demo" / "proposals"
BACKENDS = ("", GOLD_BACKEND)


@dataclass(frozen=True, kw_only=True)
class RegistryContext:
    # 아직 구현되지 않은 의존성은 None이다. 각 Step에서 Protocol 타입과 구현체를 채운다
    ontology: OntologySource | None = None  # 운영은 Neo4jOntologySource, 테스트는 가짜 구현
    products: ProductRepo | None = None  # 운영은 Neo4jProductRepo, 테스트·gold·데모는 InMemoryProductRepo
    ops: OpsRepo | None = None
    parsers: DocParser | None = None  # 확장자별 파서 레지스트리(parsing.base.ParserRegistry)
    llm: LLM | None = None  # 채팅 모델(운영 SettingsChatModel, 테스트·데모 GoldLLM 등)
    llm_budget: CallBudget | None = None  # 실행 한 번의 LLM 호출 상한(llm.max_calls_per_invocation)
    # langgraph dev는 context={}로 RegistryContext()를 만든다. 그래서 모든 필드에 기본값을 두고,
    # settings가 없는 context는 비어 있는 것으로 보고 resolve_context가 기본 context로 바꾼다
    settings: Settings | None = None
    review_mode: ReviewMode = "interrupt"
    register_mode: RegisterMode = "commit"
    # 저장소 구현체가 함께 쓰는 드라이버. 노드는 직접 쓰지 않는다(CLAUDE.md 원칙 9)
    neo4j: Neo4jClient | None = None
    # 업로드 원본 보관소(CR-006 H4). service·API·CLI만 읽고 노드는 읽지 않는다(tests/unit/test_import_boundaries.py)
    sources: SourceFileStore | None = None


def build_context(settings: Settings, *, check_sources: bool = False) -> RegistryContext:
    """check_sources=True면 운영 조립 전에 보관 위치를 검증한다(CLI run·resume·retry, H3). Studio 기본 context는 하지 않는다."""
    if settings.REGISTRY_BACKEND == GOLD_BACKEND:
        # 데모 백엔드의 임시 폴더는 build_backend의 close가 지운다. 여기로 만든 것은 프로세스가 끝날 때까지 남는다
        return _demo_backend(settings).ctx
    if check_sources:
        check_source_store_dir(settings)
    return _main_context(settings, server=False)[0]


def _application_name(server: bool) -> dburl.ApplicationName:
    return dburl.API_APP if server else dburl.CLI_APP


def ops_repo(settings: Settings, *, server: bool = False) -> SqlOpsRepo:
    """운영 DB 저장소 조립(CR-009 G10). 운영 DB를 여는 곳은 이것 하나다(API·CLI·migrate 명령, 데모·평가·테스트의 임시 SQLite 제외).
    PostgreSQL이면 settings.postgres의 풀·연결 시한을 쓰고, 서버(server=True)는 registry-api·서버 풀, 그 밖(CLI)은 registry-cli·
    CLI 풀(cli_pool_size, overflow 0)이다. SQLite면 두 값을 쓰지 않는다(지금 그대로)."""
    return SqlOpsRepo(settings.DATABASE_URL, pg=settings.postgres,
                      application_name=_application_name(server), pool="server" if server else "cli")


class OpsDbMissing(FileNotFoundError):
    """dry run 이전 명령이 열 운영 DB 파일이 없다(만들지 않는다)."""


def account_source(settings: Settings, ops: SqlOpsRepo | None) -> AccountSource:
    """로그인 계정 원천(KAN-124). 서버(api/app.py)와 CLI(`registry auth`)가 같은 이 함수로 고른다.
    운영 백엔드는 운영 DB 표 auth_account(ops가 필요하다), 데모 백엔드(REGISTRY_BACKEND=gold)는 운영 DB가 임시 폴더라(닫으면 지운다)
    계정 파일 AUTH_USERS_FILE이다. 데모에서는 ops를 보지 않는다."""
    if settings.REGISTRY_BACKEND == GOLD_BACKEND:
        return FileAccountStore(settings.auth_users_file())
    return SqlAccountStore(require(ops, "ops"), clock=time.time)


@contextmanager
def migration_ops_repo(settings: Settings, *, apply: bool) -> Iterator[SqlOpsRepo]:
    """운영 DB를 여는 이전 명령의 저장소. --apply면 ops_repo다. dry run은 아무것도 쓰지 않는다: SQLite 파일은 여는 것만으로
    SqlOpsRepo가 스키마를 맞추고 WAL로 바꾸므로, 원본을 읽기 전용(mode=ro)으로 임시 사본에 떠서 사본으로 계산한다(--apply가 스키마를
    맞춘 뒤 볼 값과 같다). 파일이 없으면 만들지 않고 OpsDbMissing. PostgreSQL·메모리 DB는 여는 것이 아무것도 바꾸지 않아 그대로 연다."""
    import sqlite3

    url = settings.DATABASE_URL
    if apply or dburl.is_postgres(url) or SqlOpsRepo(url).shares_one_connection:
        ops = ops_repo(settings)
        try:
            yield ops
        finally:
            ops.close()
        return
    path = Path(str(dburl.parse(url).database))
    if not path.is_file():
        raise OpsDbMissing(f"운영 DB 파일이 없다: {path}. dry run은 만들지 않는다(DATABASE_URL을 확인한다)")
    with tempfile.TemporaryDirectory(prefix="registry-dry-run-") as tmp:
        copy = Path(tmp) / path.name
        source, target = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True), sqlite3.connect(copy)
        try:
            source.backup(target)
        finally:
            target.close()
            source.close()
        ops = SqlOpsRepo(f"sqlite:///{copy.as_posix()}")
        try:
            yield ops
        finally:
            ops.close()


@dataclass(frozen=True)
class PgCheckpointLocation:
    """PostgreSQL 체크포인터 위치(CR-009 G6·G18): 운영 DB와 같은 데이터베이스의 스키마 langgraph.
    conninfo는 dburl.checkpointer_connect_args(search_path=langgraph + 시한 셋 + application_name)를 담은 psycopg 연결 문자열이고
    비밀번호가 들어 있다. repr·로그에 넣지 않는다(G36). 메시지에는 shown(가린 URL)을 쓴다."""

    conninfo: str = field(repr=False)
    pool_size: int  # settings.postgres.checkpointer_pool_size(psycopg 풀 최대, 최소 1)
    timeout_seconds: float  # 풀에서 연결을 기다리는 시한·처음 열 때 기다리는 시한(settings.postgres.pool_timeout_seconds)
    shown: str


def checkpoint_location(settings: Settings, *, server: bool = False) -> Path | PgCheckpointLocation:
    """체크포인터 위치(G18). 운영 DB(DATABASE_URL)가 PostgreSQL이면 같은 DB의 langgraph 스키마, 아니면 CHECKPOINTS_PATH.
    체크포인터 위치를 따로 정하는 환경 변수는 없다(운영 DB와 체크포인터가 다른 곳을 가리키는 조합을 없앤다).
    server는 ops_repo와 같은 뜻이다(pg_stat_activity의 이름 registry-api·registry-cli)."""
    url = settings.DATABASE_URL
    if not dburl.is_postgres(url):
        return CHECKPOINTS_PATH
    pg = settings.postgres
    args = dburl.checkpointer_connect_args(pg, application_name=_application_name(server))
    return PgCheckpointLocation(conninfo=dburl.psycopg_conninfo(url, args), pool_size=pg.checkpointer_pool_size,
                                timeout_seconds=pg.pool_timeout_seconds, shown=dburl.shown(url))


def _norm(path: Path) -> Path:
    """resolve() 뒤 대소문자·구분자를 운영체제 규칙으로 맞춘다(Windows는 대소문자를 구분하지 않는다)."""
    return Path(os.path.normcase(path.resolve()))


def _sqlite_dir(database_url: str) -> Path | None:
    """SQLite 파일 DB의 폴더. 메모리 DB나 다른 방언이면 None. 상대 경로는 엔진과 같이 현재 폴더 기준이다."""
    url = make_url(database_url)
    if url.get_backend_name() != "sqlite" or url.database in (None, "", ":memory:"):
        return None
    return Path(url.database).parent  # type: ignore[arg-type]  # 위에서 None을 걸렀다


def check_source_store_dir(settings: Settings) -> Path:
    """H3: SOURCE_STORE_DIR을 resolve()해 검증하고 그 경로를 돌려준다. 폴더를 만들지 않는다. 위반이면 ValueError(시작 거부).
    거부: PROJECT_ROOT와 그 상위(같거나 포함), ONTOLOGY_DIR(같거나 포함하거나 그 안), SQLite DATABASE_URL 파일의 폴더(같거나 포함),
    체크포인트 폴더 CHECKPOINTS_PATH.parent(같거나 포함). 프로젝트 안의 하위 폴더(data/uploads)와 바깥 절대 경로는 된다."""
    resolved = settings.source_store_dir().resolve()
    root = _norm(resolved)
    ontology = _norm(PROJECT_ROOT / settings.ONTOLOGY_DIR)
    problems: list[str] = []
    if _norm(PROJECT_ROOT).is_relative_to(root):
        problems.append(f"프로젝트 루트({PROJECT_ROOT})이거나 그 상위")
    if root.is_relative_to(ontology) or ontology.is_relative_to(root):
        problems.append(f"온톨로지 폴더({settings.ONTOLOGY_DIR})와 겹침")
    db_dir = _sqlite_dir(settings.DATABASE_URL)
    if db_dir is not None and _norm(db_dir).is_relative_to(root):
        problems.append(f"운영 DB 폴더({db_dir})이거나 그것을 포함")
    if _norm(CHECKPOINTS_PATH.parent).is_relative_to(root):
        problems.append(f"체크포인트 폴더({CHECKPOINTS_PATH.parent})이거나 그것을 포함")
    if problems:
        raise ValueError(f"SOURCE_STORE_DIR={settings.SOURCE_STORE_DIR!r}({root})는 원본 보관 위치로 쓸 수 없다: "
                         + ", ".join(problems))
    return resolved


def _main_context(settings: Settings, *, server: bool) -> tuple[RegistryContext, RegistryAudit, ProposalDeps]:
    """운영 구현체와, 제품 저장소(Neo4jProductRepo)와 같은 드라이버를 읽는 운영 도구 읽기(예약·출처 검사),
    같은 운영 DB 엔진·드라이버를 쓰는 제안 묶음. server는 운영 DB 조립(ops_repo)의 서버·CLI 구분이다."""
    neo4j = Neo4jClient.from_conn(settings.neo4j_conn("main"))  # 드라이버는 처음 쿼리할 때 접속한다
    ops = ops_repo(settings, server=server)
    ctx = RegistryContext(
        ontology=Neo4jOntologySource(neo4j),
        products=Neo4jProductRepo(neo4j, fmt=settings.part_no.to_format(),
                                  search_timeout_seconds=settings.part_search.query_timeout_seconds),  # B2-FIX-B
        ops=ops,
        parsers=build_parsers(settings.upload, settings.split),
        llm=get_chat_model(settings),
        llm_budget=CallBudget(settings.llm.max_calls_per_invocation),
        settings=settings,
        review_mode=settings.REVIEW_MODE,
        register_mode=settings.REGISTER_MODE,
        neo4j=neo4j,
        sources=LocalSourceStore(settings.source_store_dir().resolve()),  # 검증은 시작 지점에서(check_source_store_dir)
    )
    return ctx, Neo4jRegistryAudit(neo4j), _proposal_deps(ctx, ops, Neo4jOntologyHistory(neo4j))


def _proposal_deps(ctx: RegistryContext, ops: SqlOpsRepo, history: OntologyHistory) -> ProposalDeps:
    """제안 묶음: ctx와 같은 운영 DB·온톨로지·LLM·settings로 만든 생성 서비스(reference_docs 없음)."""
    from registry.proposals.service import ProposalService

    generate = ProposalService(ops=ops, ontology=require(ctx.ontology, "ontology"), history=history,
                               llm=require(ctx.llm, "llm"), settings=require(ctx.settings, "settings"))
    return ProposalDeps(store=SqlProposalStore(ops), history=history, generate=generate)


@contextmanager
def open_graph(settings: Settings, *, server: bool = False) -> Iterator[Graph]:
    """운영 체크포인터(checkpoint_location: PostgreSQL 운영 DB면 그 DB의 langgraph 스키마, 아니면 data/checkpoints.sqlite)로
    compile한 그래프(open_graph_at). API 실행기(build_backend(server=True))와 CLI(_pipeline·_backend)가 쓴다."""
    with open_graph_at(checkpoint_location(settings, server=server)) as graph:
        yield graph


@contextmanager
def open_graph_at(location: Path | PgCheckpointLocation) -> Iterator[Graph]:
    """체크포인터를 열고 그것으로 compile한 그래프. 체크포인터를 여는 곳은 여기 하나다(CR-008 P13, CR-009 G18).
    Path면 SqliteSaver(연결 하나 + 저장기 잠금), PgCheckpointLocation이면 PostgresSaver(psycopg 풀 + 저장기 잠금, G19).
    두 저장기 모두 모든 접근이 저장기 잠금 안이라, 웹 실행기는 start()에서 한 번 열어 작업 스레드가 같이 쓴다
    (CR-008 P5, 근거는 api/runner.py 머리말). API 요청 스레드는 쓰지 않는다."""
    from registry.graph import build_graph

    if isinstance(location, PgCheckpointLocation):
        with _postgres_saver(location) as pg_saver:
            yield build_graph().compile(checkpointer=pg_saver)
        return
    from langgraph.checkpoint.sqlite import SqliteSaver

    location.parent.mkdir(parents=True, exist_ok=True)
    with SqliteSaver.from_conn_string(str(location)) as saver:
        yield build_graph().compile(checkpointer=saver)


@contextmanager
def _postgres_saver(location: PgCheckpointLocation) -> Iterator[PostgresSaver]:
    """G19: 자동 커밋·prepare_threshold=0·dict_row 연결의 psycopg 풀(min 1, max pool_size, 끊긴 연결 확인)을 열고
    체크포인터 표 개정(checkpoint_migrations의 최대 v = len(MIGRATIONS) - 1)을 확인한 뒤 PostgresSaver 하나를 내준다.
    setup()은 부르지 않는다(`registry migrate schema --apply`만, schema.py). 개정이 다르면 SchemaOutdated(시작 거부).
    처음 열 때 연결을 기다려(wait) 접속 실패가 시작 실패로 드러난다(CR-008 D8). 닫으면 풀의 연결을 모두 닫는다(R13)."""
    from langgraph.checkpoint.postgres import PostgresSaver
    from psycopg.rows import dict_row
    from psycopg_pool import ConnectionPool

    from registry import schema

    pool: ConnectionPool[Any] = ConnectionPool(
        location.conninfo, min_size=1, max_size=location.pool_size, timeout=location.timeout_seconds,
        kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row},
        check=ConnectionPool.check_connection, open=False, name="registry-checkpointer")
    try:
        pool.open(wait=True, timeout=location.timeout_seconds)
        with pool.connection() as conn:
            status = schema.checkpointer_status(schema.psycopg_fetch(conn))
        problems = status.version_problems()
        if problems:
            raise SchemaOutdated(f"{location.shown}: " + " / ".join(problems))
        if status.invalid_indexes:  # 쓰기를 막지 않고 읽기만 느려지므로 시작은 거부하지 않고 경고만(C9-U2 db 검토 사소 2)
            log.warning("체크포인터 스키마 langgraph에 INVALID 인덱스 %s가 있다. 서버를 끄고 관리자가 DROP INDEX 뒤 "
                        "`registry migrate schema --apply`를 다시 실행한다", ", ".join(status.invalid_indexes))
        yield PostgresSaver(pool)
    finally:
        pool.close()


@dataclass(frozen=True)
class Backend:
    """웹 API와 CLI reconcile이 쓰는 구현체 묶음(build_backend). 그래프는 실행기가 start()에서 open_graph()로 한 번 연다.
    audit는 ctx.products와 같은 곳을 읽는 예약·출처 검사(reconcile 전용)다.
    proposals는 ctx.ops와 같은 운영 DB, ctx.ontology와 같은 온톨로지를 읽는 제안 묶음(CR-003)이다. 생성 함수는 ProposalService다.
    업로드 원본은 ctx.sources(CR-006)에 둔다."""

    ctx: RegistryContext
    audit: RegistryAudit
    open_graph: Callable[[], AbstractContextManager[Graph]]
    close: Callable[[], None]
    proposals: ProposalDeps
    ontology_versions: OntologyVersionDeps  # 온톨로지 버전 열람(CR-007 V2). 웹 API만 쓴다(노드는 쓰지 않는다)
    # 제안 관계 그래프(CR-010 G14). ontology_versions의 카탈로그(스냅샷 캐시)와 proposals.history로 만든다. 웹 API만 쓴다
    proposal_graphs: ProposalGraphBuilder
    # 실행기 대기열 만들기(CR-009 G21). max_queue를 받는다. PostgreSQL 운영 DB면 SqlJobQueue, 아니면 MemoryJobQueue(지금 그대로)
    make_queue: Callable[[int], JobQueue] = MemoryJobQueue
    # 작업 큐 감사(G27, reconcile 검사 12·13). 메모리 큐 조립이면 None(검사 12는 지금 그대로)
    jobs: JobAudit | None = None
    # 챗봇(KAN-110, PRD-chatbot 9절). build_backend가 채운다: 운영(server=True)은 챗봇 전용 모델, 데모는 결정적 가짜 모델.
    # 웹 API 수명 주기(api/app.py)만 읽는다. 챗봇 설정이 꺼져 있으면 chat_llm은 None이다
    chat_llm: LLM | None = None
    chat_settings: ChatSettings | None = None


def build_backend(settings: Settings, *, server: bool = False) -> Backend:
    """운영 백엔드: build_context(Neo4j·LLM·운영 DB·원본 보관소 SOURCE_STORE_DIR) + 체크포인터(open_graph, checkpoint_location).
    server=True는 웹 API 수명 주기만 넘긴다(서버 풀·registry-api). CLI(reconcile·제안 명령)는 기본값으로 CLI 풀·registry-cli를 쓴다
    (CR-009 G10, C9-U1 검토 R1).
    보관 위치를 먼저 검증한다(CR-006 H3, 위반이면 ValueError로 시작 거부).
    REGISTRY_BACKEND=gold면 데모 백엔드(임시 폴더 하나에 운영 DB·업로드 원본·체크포인터, 닫으면 지운다. 보관 위치 검증 대상이 아니다).
    작업 스레드가 둘 이상(api.runner_workers > 1)인데 운영 DB가 메모리 SQLite면 ValueError로 시작을 거부한다(CR-008 P9)."""
    if settings.REGISTRY_BACKEND not in BACKENDS:
        raise ValueError(f"REGISTRY_BACKEND는 {BACKENDS} 중 하나다: {settings.REGISTRY_BACKEND!r}")
    if settings.REGISTRY_BACKEND == GOLD_BACKEND:
        backend = _demo_backend(settings)
    else:
        check_source_store_dir(settings)
        ctx, audit, proposals = _main_context(settings, server=server)
        versions = neo4j_ontology_versions(settings, require(ctx.neo4j, "neo4j"))
        backend = Backend(ctx=ctx, audit=audit,
                          open_graph=lambda: open_graph(settings, server=server), close=lambda: close_context(ctx),
                          proposals=proposals, ontology_versions=versions,
                          proposal_graphs=proposal_graph_builder(settings, versions, ctx, proposals.history),
                          **_job_parts(settings, ctx.ops))
    try:
        _check_runner_workers(settings, backend.ctx.ops)
        backend = replace(backend, **_chat_parts(settings, server=server))
    except Exception:
        backend.close()
        raise
    return backend


def _chat_parts(settings: Settings, *, server: bool) -> dict[str, Any]:
    """Backend의 chat_llm·chat_settings(KAN-110). 챗봇 모델을 고르는 분기는 이 함수 하나다: 데모(REGISTRY_BACKEND=gold)는
    DemoChatLLM, 운영은 get_chat_llm(CHAT_LLM_MODEL). 운영은 웹 API 수명 주기(server=True)에서만 만든다: CLI(reconcile·제안 명령)는
    챗봇을 쓰지 않으므로 모델을 만들지 않는다. 설정이 꺼져 있으면(enabled: false) 모델도 만들지 않는다.
    .env는 get_settings()가 이미 환경에 올렸으므로 여기서는 환경을 그대로 읽는다(테스트가 .env를 환경에 올리지 않게)."""
    demo = settings.REGISTRY_BACKEND == GOLD_BACKEND
    if not (demo or server):
        return {}
    chat_settings = load_chat_settings(environ=os.environ)
    if not chat_settings.enabled:
        return {"chat_settings": chat_settings}
    if demo:
        from registry.chat.demo_llm import DemoChatLLM

        return {"chat_settings": chat_settings, "chat_llm": DemoChatLLM(agent_name=chat_settings.agent_name)}
    from registry.chat.llm import get_chat_llm

    return {"chat_settings": chat_settings, "chat_llm": get_chat_llm(chat_settings)}


def uses_durable_queue(settings: Settings) -> bool:
    """영속 작업 큐(SqlJobQueue)를 쓰는 조립인가(CR-009 G21): 운영 백엔드이고 운영 DB가 PostgreSQL. SQLite 운영 DB·데모는
    메모리 큐다(SQLite 영속 큐는 폴링 쓰기가 쓰기 잠금과 다퉈 켜지 않는다, F5). CLI(retry --from-processing)도 이것으로 고른다."""
    return settings.REGISTRY_BACKEND != GOLD_BACKEND and dburl.is_postgres(settings.DATABASE_URL)


def _job_parts(settings: Settings, ops: OpsRepo | None) -> dict[str, Any]:
    """Backend의 make_queue·jobs(G21·G27). 영속 큐면 같은 운영 DB의 SqlJobQueue·SqlJobAudit, 아니면 기본값(메모리 큐, 감사 없음)."""
    if not uses_durable_queue(settings) or not isinstance(ops, SqlOpsRepo):
        return {}
    budget = node_budget_seconds(settings)
    return {"make_queue": lambda max_queue: SqlJobQueue(ops, max_queue=max_queue, settings=settings.job,
                                                        node_budget_seconds=budget),
            "jobs": SqlJobAudit(ops, settings.job)}


def clean_up_at_start(backend: Backend, queue: JobQueue) -> None:
    """앱 시작 정리(CR-003 E36, CR-009 G26). 실행기를 띄우기 전에 부른다.
    메모리 큐: 대기열이 사라졌으므로 queued·running 제안을 모두 failed(server_restarted)로(fail_stale).
    영속 큐: 살아 있는 작업 행이 없는 queued·running 제안·api_action만 failed로(job_store.fail_orphans). 작업 행이 있는 것은
    다음 꺼내기가 이어 간다(남은 queued·회수)."""
    if not queue.durable:
        stale = backend.proposals.store.fail_stale(error_code="server_restarted")
        if stale:
            log.warning("재시작 전 남은 온톨로지 제안 작업 %d건을 failed(server_restarted)로 정리했다", stale)
        return
    ops = backend.ctx.ops
    if not isinstance(ops, SqlOpsRepo):
        raise TypeError("영속 작업 큐는 SqlOpsRepo 운영 DB와 함께 조립한다")
    cleaned = fail_orphans(ops)
    if cleaned.count:
        log.warning("작업 행 없이 남은 제안 %d건·웹 재개 작업 %d건을 failed로 정리했다(넣기 틈·서버가 꺼진 동안)",
                    len(cleaned.proposal_ids), len(cleaned.action_ids))


def _check_runner_workers(settings: Settings, ops: OpsRepo | None) -> None:
    """조립 검사(CR-008 P9). 메모리 SQLite는 연결 하나를 모든 스레드가 같이 써서 작업 스레드 둘 이상이면 트랜잭션이 섞인다."""
    workers = settings.api.runner_workers
    if workers > 1 and isinstance(ops, SqlOpsRepo) and ops.shares_one_connection:
        raise ValueError(f"api.runner_workers={workers}는 메모리 SQLite 운영 DB와 함께 쓰지 못한다. "
                         "DATABASE_URL을 SQLite 파일(또는 SQLite가 아닌 DB)로 하거나 runner_workers를 1로 둔다")


def _demo_backend(settings: Settings) -> Backend:
    from registry.llm.gold_llm import GoldLibrary
    from registry.ontology.source import FileOntologySource
    from registry.stores.memory_product_repo import InMemoryProductRepo

    work = Path(tempfile.mkdtemp(prefix="registry-demo-"))
    ontology = FileOntologySource(PROJECT_ROOT / settings.ONTOLOGY_DIR)
    ops = SqlOpsRepo(f"sqlite:///{(work / 'ops.sqlite').as_posix()}")

    def source_of_review(review_id: str) -> tuple[str | None, int | None]:
        """(원본 SHA-256, 후보 번호). 여러 부품 사양서는 후보마다 다른 gold 응답을 쓴다(CR-012 4.9절)."""
        task = ops.get_review_task(review_id)
        doc = ops.get_source_doc(task["doc_id"]) if task else None
        return (doc["sha256"] if doc else None), (task.get("candidate_no") if task else None)

    def planned_count_of_review(review_id: str) -> int | None:
        """확정된 계획의 후보 수. gold 응답의 후보 수와 다르면 번호가 어긋난 것이라 GoldLibrary가 실패시킨다."""
        task = ops.get_review_task(review_id)
        doc = ops.get_source_doc(task["doc_id"]) if task else None
        return doc["candidate_count"] if doc and doc["plan_status"] == PLAN_CONFIRMED else None

    products = InMemoryProductRepo.from_seed(ontology.compiled, PROJECT_ROOT / "data" / "seed", ontology=ontology,
                                             fmt=settings.part_no.to_format())
    ctx = RegistryContext(
        ontology=ontology,
        products=products,
        ops=ops,
        parsers=build_parsers(settings.upload, settings.split),
        llm=GoldLibrary(PROJECT_ROOT / "data" / "specs", PROJECT_ROOT / "data" / "gold", source_of_review,
                        planned_count_of_review=planned_count_of_review,
                        extra=((DEMO_PROPOSALS, DEMO_PROPOSALS),)),  # 풀림방지너트 사양서 → 온톨로지 제안(CR-010 X8)
        llm_budget=CallBudget(settings.llm.max_calls_per_invocation),
        settings=settings,
        review_mode=settings.REVIEW_MODE,
        register_mode=settings.REGISTER_MODE,
        sources=LocalSourceStore(work / "uploads"),  # H13. 임시 폴더(닫으면 지운다)
    )

    def close() -> None:  # 닫는 순서: 실행기 → 그래프(체크포인터, 실행기가 닫는다) → 운영 DB → 폴더(CR-008 R7)
        ops.close()
        shutil.rmtree(work, ignore_errors=True)

    # 데모는 버전 하나(FileOntologySource)라 제안 생성·그래프·웹 판단까지만 된다(apply 이후는 안 된다, E30·CR-010 X8).
    # 응답은 GoldLibrary(data/gold, 데모 전용 짝 data/demo/proposals)에서만 온다
    proposals = _proposal_deps(ctx, ops, FileOntologyHistory(ontology))
    versions = memory_ontology_versions(settings, ontology.compiled)
    return Backend(ctx=ctx, audit=InMemoryRegistryAudit(products),
                   open_graph=lambda: open_graph_at(work / "checkpoints.sqlite"), close=close, proposals=proposals,
                   ontology_versions=versions,
                   proposal_graphs=proposal_graph_builder(settings, versions, ctx, proposals.history))


def proposal_graph_builder(settings: Settings, versions: OntologyVersionDeps, ctx: RegistryContext,
                           history: OntologyHistory) -> ProposalGraphBuilder:
    """제안 그래프 빌더의 조립 지점(CR-010 4.6절, 이 함수 하나). 현재 버전은 ctx.ontology, 스냅샷은 versions.catalog(CR-007
    스냅샷 캐시를 함께 쓴다), 코드 이력은 history다. 운영은 Neo4jOntologySource·Neo4j 카탈로그·Neo4jOntologyHistory,
    데모는 FileOntologySource·MemoryOntologyCatalog·FileOntologyHistory가 들어온다."""
    from registry.proposals.graph_service import ProposalGraphService

    return ProposalGraphService(source=require(ctx.ontology, "ontology"), catalog=versions.catalog, history=history,
                                settings=settings)


def ontology_version_deps(settings: Settings, catalog: OntologyCatalog) -> OntologyVersionDeps:
    """카탈로그 + settings.ontology_versions로 만든 비교 서비스(결과 LRU·동시 비교 세마포어, CR-007 V24)."""
    conf = settings.ontology_versions
    comparer = VersionComparer(cache_size=conf.diff_cache_size, max_concurrent=conf.max_concurrent_diffs,
                               wait_seconds=conf.diff_wait_seconds, max_changes=conf.max_diff_changes)
    return OntologyVersionDeps(catalog=catalog, comparer=comparer)


def neo4j_ontology_versions(settings: Settings, neo4j: Neo4jClient) -> OntologyVersionDeps:
    """운영: 제품 저장소와 같은 드라이버를 읽는 카탈로그와 설정값으로 만든 스냅샷 캐시(V6). 파이프라인 캐시는 빌려 쓰지 않는다(V25)."""
    conf = settings.ontology_versions
    cache = SnapshotCache(size=conf.snapshot_cache_size, failure_ttl_seconds=conf.snapshot_failure_ttl_seconds,
                          wait_seconds=conf.snapshot_wait_seconds)
    return ontology_version_deps(settings, Neo4jOntologyCatalog(neo4j, cache))


def memory_ontology_versions(settings: Settings, compiled: CompiledOntology) -> OntologyVersionDeps:
    """데모·테스트: 스냅샷 한 버전(current, git·applied 필드 null, compiler_version은 지금 COMPILER_VERSION, V15)."""
    from registry.ontology.compile import COMPILER_VERSION

    catalog = MemoryOntologyCatalog([compiled], current=compiled.version,
                                    metas={compiled.version: {"compiler_version": COMPILER_VERSION}})
    return ontology_version_deps(settings, catalog)


def close_context(ctx: RegistryContext) -> None:
    """운영 DB 연결과 Neo4j 드라이버를 닫는다(웹 앱 종료, 테스트 정리)."""
    if ctx.ops is not None:
        ctx.ops.close()
    if ctx.neo4j is not None:
        ctx.neo4j.close()


@lru_cache(maxsize=1)
def _default_context() -> RegistryContext:
    return build_context(get_settings())


def resolve_context(runtime: Runtime[RegistryContext]) -> RegistryContext:
    """context가 비어 있으면(langgraph dev) 환경 변수로 만든 기본 context를 쓴다. 돌려준 context의 settings는 None이 아니다."""
    ctx = runtime.context
    return ctx if ctx is not None and ctx.settings is not None else _default_context()


def require[T](dep: T | None, name: str) -> T:
    """노드가 쓰는 의존성이 조립되지 않았으면 이름을 밝혀 실패한다."""
    if dep is None:
        raise RuntimeError(f"RegistryContext.{name}이(가) 조립되지 않았습니다(build_context 확인)")
    return dep
