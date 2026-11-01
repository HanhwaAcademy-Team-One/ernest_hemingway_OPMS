"""Runtime context 조립(PRD 8절, 11절)."""

from __future__ import annotations

from pathlib import Path

import pytest
from dotenv import dotenv_values
from langgraph.checkpoint.sqlite import SqliteSaver

from registry.config import PROJECT_ROOT, Settings, load_settings
from registry.context import Backend, build_backend, build_context, open_graph_at
from registry.llm.gold_llm import GoldLibrary
from registry.ontology.catalog import MemoryOntologyCatalog, Neo4jOntologyCatalog, SnapshotCache
from registry.ontology.compare import VersionComparer
from registry.ontology.compile import COMPILER_VERSION
from registry.ontology.source import FileOntologyHistory, Neo4jOntologyHistory
from registry.proposals.records import ProposalDeps
from registry.proposals.service import ProposalService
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
    work = backend.upload_dir.parent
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
