"""Runtime context 조립(PRD 8절, 11절)."""

from __future__ import annotations

import ast
import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest
from dotenv import dotenv_values
from langgraph.checkpoint.sqlite import SqliteSaver

from registry import context as context_module
from registry import dburl
from registry.config import PROJECT_ROOT, Settings, load_settings
from registry.context import (
    CHECKPOINTS_PATH, Backend, PgCheckpointLocation, build_backend, build_context, check_source_store_dir,
    checkpoint_location, close_context, open_graph, open_graph_at,
)
from registry.llm.gold_llm import GoldLibrary
from registry.ontology.catalog import MemoryOntologyCatalog, Neo4jOntologyCatalog, SnapshotCache
from registry.ontology.compare import VersionComparer
from registry.ontology.compile import COMPILER_VERSION
from registry.ontology.source import FileOntologyHistory, Neo4jOntologyHistory
from registry.proposals.records import ProposalDeps
from registry.proposals.service import ProposalService
from registry.sources.local import LocalSourceStore
from registry.stores.ops_repo import SqlOpsRepo
from registry.stores.proposal_store import SqlProposalStore
from registry.stores.product_repo import Neo4jProductRepo
from registry.stores.registry_audit import Neo4jRegistryAudit
from tests.conftest import TEST_ENV


def test_studio_env_uses_dry_run_and_separate_ops_db() -> None:
    studio = {k: v for k, v in dotenv_values(PROJECT_ROOT / ".env.studio").items() if v is not None}
    default_ctx = build_context(load_settings(environ=TEST_ENV, dotenv_path=None))
    studio_ctx = build_context(load_settings(environ={**TEST_ENV, **studio}, dotenv_path=None))

    assert studio_ctx.register_mode == "dry_run"
    assert default_ctx.register_mode == "commit"
    assert isinstance(studio_ctx.ops, SqlOpsRepo) and isinstance(default_ctx.ops, SqlOpsRepo)
    assert studio_ctx.ops.url != default_ctx.ops.url
    assert studio_ctx.settings is not None and studio_ctx.settings.NEO4J_URI == studio_ctx.settings.NEO4J_EVAL_URI


def test_build_context_does_not_touch_disk(tmp_path) -> None:  # type: ignore[no-untyped-def]
    db = tmp_path / "nested" / "ops.sqlite"
    ctx = build_context(load_settings(environ={**TEST_ENV, "DATABASE_URL": f"sqlite:///{db.as_posix()}"},
                                      dotenv_path=None))
    assert ctx.ontology is not None and ctx.ops is not None
    assert not db.parent.exists()  # 엔진은 처음 쓸 때 만든다
    ctx.ops.next_display_no("rv")
    assert db.exists()


def test_build_backend_pairs_reservation_audit_with_the_product_repo() -> None:
    """운영 조립은 제품 저장소와 같은 드라이버를 읽는 예약 검사를 함께 만든다(reconcile용, RegistryContext 밖). 접속하지 않는다."""
    backend = build_backend(load_settings(environ=TEST_ENV, dotenv_path=None))
    try:
        assert isinstance(backend.ctx.products, Neo4jProductRepo) and isinstance(backend.audit, Neo4jRegistryAudit)
        assert backend.audit.client is backend.ctx.products.client is backend.ctx.neo4j
    finally:
        backend.close()


def assert_service_paired(deps: ProposalDeps, backend: Backend) -> None:
    """생성 서비스가 조립의 운영 DB·온톨로지·이력·LLM·settings를 그대로 쓴다(reference_docs 없음)."""
    service = deps.generate
    assert isinstance(service, ProposalService)
    assert service.ops is backend.ctx.ops and service.ontology is backend.ctx.ontology
    assert service.history is deps.history and service.llm is backend.ctx.llm
    assert service.settings is backend.ctx.settings and service.reference_docs == {}


def test_build_backend_pairs_proposal_deps_with_ops_db_and_driver(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """제안 묶음(CR-003)은 ctx.ops와 같은 운영 DB, ctx.neo4j와 같은 드라이버를 쓴다. 생성 함수는 같은 운영 DB·온톨로지·이력·
    LLM·settings로 만든 ProposalService이고 참고 문서는 없다(U5). 조립만으로는 파일을 만들거나 접속하지 않는다."""
    db = tmp_path / "nested" / "ops.sqlite"
    backend = build_backend(load_settings(environ={**TEST_ENV, "DATABASE_URL": f"sqlite:///{db.as_posix()}"},
                                          dotenv_path=None))
    try:
        deps = backend.proposals
        assert_service_paired(deps, backend)
        assert isinstance(deps.store, SqlProposalStore) and deps.store.ops is backend.ctx.ops
        assert isinstance(deps.history, Neo4jOntologyHistory) and deps.history.client is backend.ctx.neo4j
        assert not db.parent.exists()
    finally:
        backend.close()


def test_demo_backend_pairs_proposal_deps_with_its_ops_db_and_file_ontology() -> None:
    """데모는 임시 운영 DB와 FileOntologySource 하나(E30): 이력은 그 버전의 코드다. 생성 함수의 LLM은 GoldLibrary다."""
    backend = build_backend(load_settings(environ={**TEST_ENV, "REGISTRY_BACKEND": "gold"}, dotenv_path=None))
    try:
        deps = backend.proposals
        assert_service_paired(deps, backend)
        assert isinstance(deps.generate, ProposalService) and isinstance(deps.generate.llm, GoldLibrary)
        assert isinstance(deps.store, SqlProposalStore) and deps.store.ops is backend.ctx.ops
        assert isinstance(deps.history, FileOntologyHistory) and deps.history.source is backend.ctx.ontology
        assert deps.store.list() == []
    finally:
        backend.close()


# ---------------------------------------------------------------- 원본 보관소 조립과 보관 위치 검증(CR-006 H3·H4·H5·H13)


def settings_with(**env: str) -> Settings:
    return load_settings(environ={**TEST_ENV, **env}, dotenv_path=None)


def test_main_context_sources_root_is_source_store_dir(tmp_path: Path) -> None:
    default = build_context(settings_with())
    assert isinstance(default.sources, LocalSourceStore)
    assert default.sources.root == (PROJECT_ROOT / "data" / "uploads").resolve()
    outside = tmp_path / "nested" / "sources"
    ctx = build_context(settings_with(SOURCE_STORE_DIR=str(outside)), check_sources=True)
    assert isinstance(ctx.sources, LocalSourceStore) and ctx.sources.root == outside.resolve()
    assert not (tmp_path / "nested").exists()  # 조립은 폴더를 만들지 않는다(첫 put에서 만든다)


def test_demo_sources_live_under_the_temp_work_dir() -> None:
    backend = build_backend(settings_with(REGISTRY_BACKEND="gold", SOURCE_STORE_DIR="."))  # 데모는 검증 대상이 아니다
    try:
        sources = backend.ctx.sources
        assert isinstance(sources, LocalSourceStore)
        assert sources.root.parent.name.startswith("registry-demo-") and not sources.root.exists()
    finally:
        backend.close()


def with_workers(settings: Settings, workers: int) -> Settings:
    return settings.model_copy(update={"api": settings.api.model_copy(update={"runner_workers": workers})})


def test_memory_ops_db_with_two_workers_is_refused() -> None:
    """조립 검사(CR-008 P9): 메모리 SQLite는 연결 하나를 모든 스레드가 같이 써서 작업 스레드 둘 이상과 함께 못 쓴다."""
    settings = with_workers(load_settings(environ={**TEST_ENV, "DATABASE_URL": "sqlite://"}, dotenv_path=None), 2)
    with pytest.raises(ValueError, match="runner_workers"):
        build_backend(settings)
    one = build_backend(with_workers(settings, 1))  # 작업 스레드 하나면 그대로 된다
    one.close()


def test_file_ops_db_with_two_workers_is_accepted(tmp_path: Path) -> None:
    db = tmp_path / "ops.sqlite"
    settings = load_settings(environ={**TEST_ENV, "DATABASE_URL": f"sqlite:///{db.as_posix()}"}, dotenv_path=None)
    backend = build_backend(with_workers(settings, 2))
    try:
        assert isinstance(backend.ctx.ops, SqlOpsRepo) and not backend.ctx.ops.shares_one_connection
    finally:
        backend.close()


@pytest.mark.parametrize("value", [
    ".", "..", str(PROJECT_ROOT), str(PROJECT_ROOT.parent), "ontology", "ontology/classes", "data",
    "data/uploads/../..", str(PROJECT_ROOT).upper() if os.name == "nt" else str(PROJECT_ROOT),
])
def test_source_store_dir_overlapping_project_files_is_refused(value: str) -> None:
    with pytest.raises(ValueError, match="SOURCE_STORE_DIR"):
        check_source_store_dir(settings_with(SOURCE_STORE_DIR=value))
    with pytest.raises(ValueError, match="SOURCE_STORE_DIR"):
        build_backend(settings_with(SOURCE_STORE_DIR=value))  # API 시작 지점
    with pytest.raises(ValueError, match="SOURCE_STORE_DIR"):
        build_context(settings_with(SOURCE_STORE_DIR=value), check_sources=True)  # CLI 시작 지점


def test_source_store_dir_containing_the_ops_db_folder_is_refused(tmp_path: Path) -> None:
    db = tmp_path / "db" / "ops.sqlite"
    with pytest.raises(ValueError, match="운영 DB"):
        check_source_store_dir(settings_with(SOURCE_STORE_DIR=str(tmp_path), DATABASE_URL=f"sqlite:///{db.as_posix()}"))
    with pytest.raises(ValueError, match="운영 DB"):
        check_source_store_dir(settings_with(SOURCE_STORE_DIR=str(db.parent),
                                             DATABASE_URL=f"sqlite:///{db.as_posix()}"))
    ok = check_source_store_dir(settings_with(SOURCE_STORE_DIR=str(tmp_path / "db" / "sources"),
                                              DATABASE_URL=f"sqlite:///{db.as_posix()}"))
    assert ok.name == "sources"


@pytest.mark.parametrize("value", ["data/uploads", "data/studio/uploads", "data/uploads/../uploads2"])
def test_project_subfolders_are_accepted(value: str) -> None:
    root = check_source_store_dir(settings_with(SOURCE_STORE_DIR=value))
    assert root.is_relative_to(PROJECT_ROOT.resolve()) and root.is_absolute()


def test_outside_absolute_dir_is_accepted(tmp_path: Path) -> None:
    assert check_source_store_dir(settings_with(SOURCE_STORE_DIR=str(tmp_path / "sources"))).name == "sources"


def test_studio_default_context_does_not_validate_the_store_dir() -> None:
    """Studio 노드 경로(_default_context → build_context)는 보관소를 쓰지 않으므로 검증하지 않는다(후속 결정)."""
    ctx = build_context(settings_with(SOURCE_STORE_DIR="."))
    assert isinstance(ctx.sources, LocalSourceStore)


def test_studio_env_uses_a_separate_source_store() -> None:
    studio = {k: v for k, v in dotenv_values(PROJECT_ROOT / ".env.studio").items() if v is not None}
    assert studio["SOURCE_STORE_DIR"] == "data/studio/uploads"
    studio_root = check_source_store_dir(settings_with(**studio))
    assert studio_root != check_source_store_dir(settings_with())


def test_studio_keeps_a_sqlite_ops_db_even_when_the_ops_db_is_postgres() -> None:
    """CR-009 G33: .env.studio의 DATABASE_URL은 SQLite이고 .env(PostgreSQL)보다 이긴다(langgraph dev가 .env.studio를 먼저 환경에
    올린다). 체크포인트 위치도 SQLite 파일 쪽이라 우리 조립이 PostgreSQL로 가지 않는다(Studio 자체는 런타임 체크포인터를 쓴다)."""
    studio = {k: v for k, v in dotenv_values(PROJECT_ROOT / ".env.studio").items() if v is not None}
    assert dburl.backend(studio["DATABASE_URL"]) == "sqlite"
    settings = load_settings(environ={**TEST_ENV, "DATABASE_URL": PG_URL, **studio}, dotenv_path=None)
    assert settings.DATABASE_URL == studio["DATABASE_URL"]
    assert checkpoint_location(settings) == CHECKPOINTS_PATH


def test_build_backend_assembles_ontology_versions_on_the_same_driver() -> None:
    """운영 조립: 같은 드라이버를 읽는 Neo4jOntologyCatalog, 설정값으로 만든 스냅샷 캐시·비교 서비스(CR-007 V2·V6·V24).
    파이프라인 캐시(Neo4jOntologySource)와는 따로다(V25). 접속하지 않는다."""
    settings = load_settings(environ=TEST_ENV, dotenv_path=None)
    conf = settings.ontology_versions
    backend = build_backend(settings)
    try:
        catalog, comparer = backend.ontology_versions.catalog, backend.ontology_versions.comparer
        assert isinstance(catalog, Neo4jOntologyCatalog) and catalog.client is backend.ctx.neo4j
        assert isinstance(catalog.cache, SnapshotCache)
        assert (catalog.cache._size, catalog.cache._ttl, catalog.cache._wait) == (
            conf.snapshot_cache_size, conf.snapshot_failure_ttl_seconds, conf.snapshot_wait_seconds)
        assert isinstance(comparer, VersionComparer)
        assert (comparer._size, comparer._wait, comparer.max_changes) == (
            conf.diff_cache_size, conf.diff_wait_seconds, conf.max_diff_changes)
    finally:
        backend.close()


def test_demo_backend_checkpoints_in_its_temp_folder_and_removes_it_on_close() -> None:
    """데모의 체크포인터는 임시 폴더의 SqliteSaver(CR-008 P13). 닫는 순서(그래프 → 운영 DB → 폴더) 뒤 폴더가 지워진다(R7)."""
    backend = build_backend(with_workers(load_settings(environ={**TEST_ENV, "REGISTRY_BACKEND": "gold"},
                                                       dotenv_path=None), 2))
    assert isinstance(backend.ctx.sources, LocalSourceStore)
    work = backend.ctx.sources.root.parent
    with backend.open_graph() as graph:
        assert isinstance(graph.checkpointer, SqliteSaver)
        assert graph.checkpointer.get_tuple({"configurable": {"thread_id": "t-1", "checkpoint_ns": ""}}) is None
        assert (work / "checkpoints.sqlite").is_file()
    assert backend.ctx.ops is not None and backend.ctx.ops.next_display_no("rv")  # 운영 DB 파일도 같은 폴더
    backend.close()
    assert not work.exists()


def test_open_graph_at_creates_parent_and_uses_sqlite_saver(tmp_path: Path) -> None:
    path = tmp_path / "nested" / "checkpoints.sqlite"
    with open_graph_at(path) as graph:
        assert isinstance(graph.checkpointer, SqliteSaver)
        graph.checkpointer.get_tuple({"configurable": {"thread_id": "t-1", "checkpoint_ns": ""}})
    assert path.is_file()


def test_demo_backend_assembles_memory_ontology_catalog() -> None:
    backend = build_backend(load_settings(environ={**TEST_ENV, "REGISTRY_BACKEND": "gold"}, dotenv_path=None))
    try:
        catalog = backend.ontology_versions.catalog
        assert isinstance(catalog, MemoryOntologyCatalog)
        compiled = backend.ctx.ontology.compiled  # type: ignore[union-attr]
        meta = catalog.get(compiled.version)
        assert meta is not None and meta.current and meta.compiler_version == COMPILER_VERSION
        assert catalog.snapshot(meta) is compiled
    finally:
        backend.close()


# ---------------------------------------------------------------- 체크포인터 위치와 여는 곳(CR-009 G18·G19, C9-U1 검토 R1)
# 단위 테스트는 접속하지 않는다. URL의 호스트는 해석되지 않는 이름(.invalid)이라 실수로 열어도 사용자 서비스에 닿지 않는다

PG_SECRET = "unit-test-secret-pw"
PG_URL = f"postgresql+psycopg://registry:{PG_SECRET}@pg.invalid:5432/registry"


def pg_settings_env() -> Settings:
    return settings_with(DATABASE_URL=PG_URL)


def test_checkpoint_location_is_the_sqlite_file_unless_the_ops_db_is_postgres(tmp_path: Path) -> None:
    sqlite = settings_with(DATABASE_URL=f"sqlite:///{(tmp_path / 'ops.sqlite').as_posix()}")
    assert checkpoint_location(sqlite) == checkpoint_location(sqlite, server=True) == CHECKPOINTS_PATH


@pytest.mark.parametrize(("server", "name"), [(False, "registry-cli"), (True, "registry-api")])
def test_checkpoint_location_is_the_langgraph_schema_of_the_postgres_ops_db(server: bool, name: str) -> None:
    """같은 DB(호스트·포트·DB 이름·사용자), search_path=langgraph + 운영과 같은 시한 셋(G9 ⓑ), 풀 크기·시한은 settings.postgres."""
    from psycopg.conninfo import conninfo_to_dict

    settings = pg_settings_env()
    location = checkpoint_location(settings, server=server)
    assert isinstance(location, PgCheckpointLocation)
    info = conninfo_to_dict(location.conninfo)
    pg = settings.postgres
    assert (info["host"], info["port"], info["dbname"], info["user"]) == ("pg.invalid", "5432", "registry", "registry")
    assert info["application_name"] == name
    assert info["options"] == (f"-c search_path=langgraph -c lock_timeout={pg.lock_timeout_ms} "
                               f"-c statement_timeout={pg.statement_timeout_ms} "
                               f"-c idle_in_transaction_session_timeout={pg.idle_in_transaction_timeout_ms}")
    assert (location.pool_size, location.timeout_seconds) == (pg.checkpointer_pool_size, pg.pool_timeout_seconds)
    assert PG_SECRET not in repr(location) and PG_SECRET not in location.shown  # G36


class RecordingOpen:
    """context.open_graph_at 대역: 받은 위치를 기록하고 그래프 대신 표지를 내준다(접속하지 않는다)."""

    def __init__(self) -> None:
        self.locations: list[Path | PgCheckpointLocation] = []

    @contextmanager
    def __call__(self, location: Path | PgCheckpointLocation) -> Iterator[Any]:
        self.locations.append(location)
        yield "graph"


@pytest.fixture
def recording_open(monkeypatch: pytest.MonkeyPatch) -> RecordingOpen:
    recorder = RecordingOpen()
    monkeypatch.setattr(context_module, "open_graph_at", recorder)
    return recorder


def app_name(location: Path | PgCheckpointLocation) -> str:
    from psycopg.conninfo import conninfo_to_dict

    assert isinstance(location, PgCheckpointLocation)
    return str(conninfo_to_dict(location.conninfo)["application_name"])


def test_open_graph_opens_the_checkpoint_location(recording_open: RecordingOpen, tmp_path: Path) -> None:
    sqlite = settings_with(DATABASE_URL=f"sqlite:///{(tmp_path / 'ops.sqlite').as_posix()}")
    with open_graph(sqlite) as graph:
        assert graph == "graph"
    with open_graph(pg_settings_env(), server=True):
        pass
    assert recording_open.locations[0] == CHECKPOINTS_PATH and app_name(recording_open.locations[1]) == "registry-api"


@pytest.mark.parametrize(("server", "name", "pool"), [(False, "registry-cli", "cli"), (True, "registry-api", "server")])
def test_build_backend_pairs_the_checkpointer_and_ops_db_roles(recording_open: RecordingOpen, server: bool, name: str,
                                                               pool: str) -> None:
    """R1: API 수명 주기만 server=True(서버 풀·registry-api). CLI(reconcile·제안 명령)는 기본값으로 CLI 풀·registry-cli.
    운영 DB와 체크포인터가 같은 역할 이름을 쓴다. 조립만으로는 접속하지 않는다."""
    backend = build_backend(pg_settings_env(), server=True) if server else build_backend(pg_settings_env())
    try:
        ops = backend.ctx.ops
        assert isinstance(ops, SqlOpsRepo) and (ops._application_name, ops._pool) == (name, pool)
        with backend.open_graph():
            pass
        assert app_name(recording_open.locations[-1]) == name
    finally:
        backend.close()


def test_api_lifespan_assembles_the_server_backend() -> None:
    """웹 API 수명 주기는 build_backend(settings, server=True)로 조립한다(R1). CLI는 server를 넘기지 않는다."""
    app_source = (PROJECT_ROOT / "src" / "registry" / "api" / "app.py").read_text(encoding="utf-8")
    cli_source = (PROJECT_ROOT / "src" / "registry" / "cli.py").read_text(encoding="utf-8")
    assert "build_backend(settings, server=True)" in app_source
    assert "server=True" not in cli_source


def test_cli_pipeline_opens_the_ops_db_and_checkpointer_as_cli(recording_open: RecordingOpen,
                                                               monkeypatch: pytest.MonkeyPatch) -> None:
    from registry import cli

    monkeypatch.setattr(cli, "get_settings", pg_settings_env)
    with cli._pipeline() as (graph, ctx):
        assert graph == "graph"
        assert isinstance(ctx.ops, SqlOpsRepo) and (ctx.ops._application_name, ctx.ops._pool) == ("registry-cli", "cli")
    assert app_name(recording_open.locations[-1]) == "registry-cli"
    close_context(ctx)


# 체크포인터 저장기·풀을 만드는 곳(G18): context.open_graph_at(실행), schema.py(setup 연결의 PostgresSaver만, G29),
# checkpoint_migration.py(C9-U4 이전 도구). setup()은 schema.py만 부른다(G19: 앱 시작에서 부르지 않는다)
SAVER_PLACES: dict[str, frozenset[str]] = {
    "context.py": frozenset({"SqliteSaver", "PostgresSaver", "ConnectionPool"}),
    "schema.py": frozenset({"PostgresSaver"}),
    "checkpoint_migration.py": frozenset({"SqliteSaver", "PostgresSaver", "ConnectionPool"}),
}
SAVER_NAMES = frozenset({"SqliteSaver", "PostgresSaver", "ConnectionPool", "AsyncPostgresSaver", "AsyncConnectionPool"})


def saver_constructions(source: str) -> list[tuple[str, str]]:
    """[(이름, 형태)]: 이름(…) 호출, 이름.from_conn_string(…) 같은 클래스 메서드 호출, 인자 없는 X.setup() 호출."""
    found: list[tuple[str, str]] = []
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        name = func.id if isinstance(func, ast.Name) else func.attr if isinstance(func, ast.Attribute) else ""
        if name in SAVER_NAMES:
            found.append((name, "call"))
        elif isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name) and func.value.id in SAVER_NAMES:
            found.append((func.value.id, func.attr))
        elif name == "setup" and not node.args and not node.keywords:
            found.append(("setup", "call"))
    return found


def test_checkpointers_are_created_only_at_the_assembly_points() -> None:
    src = PROJECT_ROOT / "src" / "registry"
    bad: list[str] = []
    for path in sorted(src.rglob("*.py")):
        rel = path.relative_to(src).as_posix()
        for name, form in saver_constructions(path.read_text(encoding="utf-8")):
            ok = rel == "schema.py" if name == "setup" else name in SAVER_PLACES.get(rel, frozenset())
            if not ok:
                bad.append(f"{rel}: {name}.{form}")
    assert bad == []


def test_saver_checker_catches_forms() -> None:
    source = ("PostgresSaver(pool)\nSqliteSaver.from_conn_string('x')\nConnectionPool('c')\nsaver.setup()\n"
              "other.setup(1)\n")
    assert saver_constructions(source) == [("PostgresSaver", "call"), ("SqliteSaver", "from_conn_string"),
                                           ("ConnectionPool", "call"), ("setup", "call")]
