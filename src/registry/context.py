"""LangGraph Runtime context. 구현체 조립은 이 파일(build_context·build_backend)에서만 한다(PRD 11절).

REGISTRY_BACKEND=gold면 데모 백엔드(PRD 9.2절): InMemoryProductRepo(시드) + GoldLibrary(업로드 파일과 SHA-256이 같은
data/specs 사양서의 .llm.json) + 임시 SQLite 운영 DB + InMemorySaver. Neo4j·LLM·네트워크 없이 실제 규칙으로 돈다.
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

import os
import shutil
import tempfile
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager, nullcontext
from dataclasses import dataclass
from pathlib import Path
from functools import lru_cache
from typing import TYPE_CHECKING

from langgraph.runtime import Runtime
from sqlalchemy.engine import make_url

from registry.config import PROJECT_ROOT, RegisterMode, ReviewMode, Settings, get_settings
from registry.llm.client import LLM, CallBudget, get_chat_model
from registry.ontology.source import FileOntologyHistory, Neo4jOntologyHistory, Neo4jOntologySource, OntologySource
from registry.parsing.base import DocParser, build_parsers
from registry.proposals.records import OntologyHistory, ProposalDeps
from registry.sources.local import LocalSourceStore
from registry.sources.store import SourceFileStore
from registry.stores.neo4j_client import Neo4jClient
from registry.stores.ops_repo import OpsRepo, SqlOpsRepo
from registry.stores.product_repo import Neo4jProductRepo, ProductRepo
from registry.stores.proposal_store import SqlProposalStore
from registry.stores.registry_audit import InMemoryRegistryAudit, Neo4jRegistryAudit, RegistryAudit

if TYPE_CHECKING:
    from registry.service import Graph

CHECKPOINTS_PATH = PROJECT_ROOT / "data" / "checkpoints.sqlite"
GOLD_BACKEND = "gold"  # REGISTRY_BACKEND 값. 빈 값이면 운영 백엔드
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
    return _main_context(settings)[0]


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


def _main_context(settings: Settings) -> tuple[RegistryContext, RegistryAudit, ProposalDeps]:
    """운영 구현체와, 제품 저장소(Neo4jProductRepo)와 같은 드라이버를 읽는 운영 도구 읽기(예약·출처 검사),
    같은 운영 DB 엔진·드라이버를 쓰는 제안 묶음."""
    neo4j = Neo4jClient.from_conn(settings.neo4j_conn("main"))  # 드라이버는 처음 쿼리할 때 접속한다
    ops = SqlOpsRepo(settings.DATABASE_URL)
    ctx = RegistryContext(
        ontology=Neo4jOntologySource(neo4j),
        products=Neo4jProductRepo(neo4j, fmt=settings.part_no.to_format()),
        ops=ops,
        parsers=build_parsers(settings.upload),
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
def open_graph(settings: Settings) -> Iterator[Graph]:
    """체크포인터를 열고 그 체크포인터로 compile한 그래프. 웹 실행기는 작업 스레드 안에서만 연다(SQLite 연결은 스레드에 묶인다)."""
    from langgraph.checkpoint.sqlite import SqliteSaver

    from registry.graph import build_graph

    CHECKPOINTS_PATH.parent.mkdir(parents=True, exist_ok=True)
    with SqliteSaver.from_conn_string(str(CHECKPOINTS_PATH)) as saver:
        yield build_graph().compile(checkpointer=saver)


@dataclass(frozen=True)
class Backend:
    """웹 API와 CLI reconcile이 쓰는 구현체 묶음(build_backend). 그래프는 실행기의 작업 스레드가 open_graph()로 연다.
    audit는 ctx.products와 같은 곳을 읽는 예약·출처 검사(reconcile 전용)다.
    proposals는 ctx.ops와 같은 운영 DB, ctx.ontology와 같은 온톨로지를 읽는 제안 묶음(CR-003)이다. 생성 함수는 ProposalService다.
    업로드 원본은 ctx.sources(CR-006)에 둔다."""

    ctx: RegistryContext
    audit: RegistryAudit
    open_graph: Callable[[], AbstractContextManager[Graph]]
    close: Callable[[], None]
    proposals: ProposalDeps


def build_backend(settings: Settings) -> Backend:
    """운영 백엔드: build_context(Neo4j·LLM·운영 DB·원본 보관소 SOURCE_STORE_DIR) + data/checkpoints.sqlite.
    보관 위치를 먼저 검증한다(H3, 위반이면 ValueError로 시작 거부).
    REGISTRY_BACKEND=gold면 데모 백엔드(임시 폴더 하나에 운영 DB와 업로드 원본, 닫으면 지운다. 검증 대상이 아니다)."""
    if settings.REGISTRY_BACKEND not in BACKENDS:
        raise ValueError(f"REGISTRY_BACKEND는 {BACKENDS} 중 하나다: {settings.REGISTRY_BACKEND!r}")
    if settings.REGISTRY_BACKEND == GOLD_BACKEND:
        return _demo_backend(settings)
    check_source_store_dir(settings)
    ctx, audit, proposals = _main_context(settings)
    return Backend(ctx=ctx, audit=audit, open_graph=lambda: open_graph(settings), close=lambda: close_context(ctx),
                   proposals=proposals)


def _demo_backend(settings: Settings) -> Backend:
    from langgraph.checkpoint.memory import InMemorySaver

    from registry.graph import build_graph
    from registry.llm.gold_llm import GoldLibrary
    from registry.ontology.source import FileOntologySource
    from registry.stores.memory_product_repo import InMemoryProductRepo

    work = Path(tempfile.mkdtemp(prefix="registry-demo-"))
    ontology = FileOntologySource(PROJECT_ROOT / settings.ONTOLOGY_DIR)
    ops = SqlOpsRepo(f"sqlite:///{(work / 'ops.sqlite').as_posix()}")

    def sha_of_review(review_id: str) -> str | None:
        task = ops.get_review_task(review_id)
        doc = ops.get_source_doc(task["doc_id"]) if task else None
        return doc["sha256"] if doc else None

    products = InMemoryProductRepo.from_seed(ontology.compiled, PROJECT_ROOT / "data" / "seed", ontology=ontology,
                                             fmt=settings.part_no.to_format())
    ctx = RegistryContext(
        ontology=ontology,
        products=products,
        ops=ops,
        parsers=build_parsers(settings.upload),
        llm=GoldLibrary(PROJECT_ROOT / "data" / "specs", PROJECT_ROOT / "data" / "gold", sha_of_review),
        llm_budget=CallBudget(settings.llm.max_calls_per_invocation),
        settings=settings,
        review_mode=settings.REVIEW_MODE,
        register_mode=settings.REGISTER_MODE,
        sources=LocalSourceStore(work / "uploads"),  # H13. 임시 폴더(닫으면 지운다)
    )
    graph = build_graph().compile(checkpointer=InMemorySaver())  # 실행기 작업 스레드만 쓴다

    def close() -> None:
        ops.close()
        shutil.rmtree(work, ignore_errors=True)

    # 데모는 버전 하나(FileOntologySource)라 제안 생성까지만 된다(E30). 응답은 GoldLibrary(data/gold)에서만 온다
    proposals = _proposal_deps(ctx, ops, FileOntologyHistory(ontology))
    return Backend(ctx=ctx, audit=InMemoryRegistryAudit(products), open_graph=lambda: nullcontext(graph), close=close,
                   proposals=proposals)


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
