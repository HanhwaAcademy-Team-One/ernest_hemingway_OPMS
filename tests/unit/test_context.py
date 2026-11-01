"""Runtime context 조립(PRD 8절, 11절)."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from dotenv import dotenv_values

from registry.config import PROJECT_ROOT, Settings, load_settings
from registry.context import Backend, build_backend, build_context, check_source_store_dir
from registry.llm.gold_llm import GoldLibrary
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
