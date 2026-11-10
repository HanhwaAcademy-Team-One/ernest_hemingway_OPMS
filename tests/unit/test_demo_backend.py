"""데모 백엔드(REGISTRY_BACKEND=gold, PRD 9.2절·Step 10 할 일 5). Neo4j·LLM·네트워크 없이 실제 규칙으로 돈다."""

from __future__ import annotations

import io
import shutil
import zipfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.engine import make_url

from registry.api.app import create_app
from registry.api.deps import ApiServices
from registry.api.gates import ConcurrencyGate
from registry.api.runner import Runner
from registry.config import load_settings
from registry.context import Backend, build_backend, build_context
from registry.contracts import DraftView, PartSearchPage, ReviewPayload
from registry.llm.gold_llm import GoldLibrary
from registry.ontology.catalog import MemoryOntologyCatalog
from registry.ontology.compile import COMPILER_VERSION
from registry.proposals.records import ERROR_MESSAGES
from registry.sources.local import LocalSourceStore
from registry.stores.memory_product_repo import InMemoryProductRepo
from registry.stores.ops_repo import SqlOpsRepo
from registry.stores.registry_audit import InMemoryRegistryAudit
from tests.api_util import SPECS, Api
from tests.conftest import TEST_ENV
from tests.gold.conftest import SPECS as GOLD_SPECS
from tests.gold.conftest import load_gold, run_gold

GOLD_ENV = {**TEST_ENV, "REGISTRY_BACKEND": "gold"}
IDS = ("review_id", "review_no", "doc_id", "doc_no")
DRAFT_ONLY = set(DraftView.model_fields) - set(ReviewPayload.model_fields)  # A-04가 payload에 더하는 필드(문서·저장분·제안)


@pytest.fixture
def demo() -> Iterator[tuple[Api, Backend]]:
    settings = load_settings(environ=GOLD_ENV, dotenv_path=None)
    backend = build_backend(settings)
    runner = Runner(backend.ctx, backend.open_graph, max_queue=20, sync=True, proposals=backend.proposals)
    svc = ApiServices(ctx=backend.ctx, runner=runner, settings=settings, proposals=backend.proposals,
                      ontology_versions=backend.ontology_versions,
                      download_gate=ConcurrencyGate(settings.api.max_concurrent_downloads),
                      batch_gate=ConcurrencyGate(settings.upload.batch.max_concurrent),
                      search_gate=ConcurrencyGate(settings.part_search.max_concurrent),
                      proposal_graphs=backend.proposal_graphs)
    yield Api(client=TestClient(create_app(svc)), services=svc), backend
    runner.close()
    backend.close()


def first_draft(api: Api, stem: str) -> dict[str, Any]:
    gold = load_gold(stem)
    return api.start(gold["source"], **{k: v for k, v in gold["inputs"].items() if v})


def first_payload(api: Api, stem: str) -> dict[str, Any]:
    return {k: v for k, v in first_draft(api, stem).items() if k not in {*DRAFT_ONLY, *IDS}}


def test_demo_backend_uses_memory_repo_and_gold_library(demo: tuple[Api, Backend]) -> None:
    api, backend = demo
    assert isinstance(backend.ctx.products, InMemoryProductRepo) and isinstance(backend.ctx.llm, GoldLibrary)
    assert backend.ctx.neo4j is None


@pytest.mark.parametrize("stem", GOLD_SPECS)
def test_first_review_matches_gold_run(demo: tuple[Api, Backend], stem: str, tmp_path: Path) -> None:
    api, _ = demo
    failure = load_gold(stem)["checkpoints"]["llm"].get("failure")
    if failure is not None:  # 실패로 끝나는 사양서(KAN-119): 초안이 없고 문서가 실패로 보인다. gold 실행도 같은 예외로 끝난다
        gold = load_gold(stem)
        doc = api.upload(gold["source"], **{k: v for k, v in gold["inputs"].items() if v})
        assert api.process(doc.json()["doc_id"]).status_code == 202
        api.run()
        status = api.client.get(f"/api/v1/documents/{doc.json()['doc_id']}/status").json()
        assert status["status"] == "failed" and status["current_stage"] == failure["stage"]
        assert status["failed_reason"].startswith(f"{failure['error']}: ") and failure["reason_has"] in status["failed_reason"]
        run = run_gold(stem, tmp_path)
        assert run.failure is not None and run.payload is None
        return
    expected = run_gold(stem, tmp_path).payload
    assert expected is not None
    assert first_payload(api, stem) == {k: v for k, v in expected.items() if k not in IDS}


def test_unknown_file_fails_with_reason(demo: tuple[Api, Backend]) -> None:
    api, _ = demo
    doc = api.upload("mine.txt", data=b"BOLT, HEX M10-40 SUS304 Zn")
    api.process(doc.json()["doc_id"])
    api.run()
    status = api.client.get(f"/api/v1/documents/{doc.json()['doc_id']}/status").json()
    assert status["status"] == "failed" and "GoldNotFound" in status["failed_reason"]


def test_low_confidence_set_class_then_register_new_part(demo: tuple[Api, Backend]) -> None:
    api, _ = demo
    draft = api.start("spec_06_bolt_generic.md", supplier="SupplierA")
    rid = draft["review_id"]
    res = api.post(rid, "class", reviewer="kim", review_round=1, class_code="HexBolt")
    api.run()
    assert api.action(res.json()["action_id"])["result"]["review_status"] == "in_review"
    draft = api.draft(rid)
    assert draft["approve_blockers"] == [] and not [d for d in draft["duplicates"] if d["verdict"] == "confirmed"]
    approve = api.post(rid, "approve", reviewer="kim", review_round=draft["review_round"])
    api.run()
    result = api.action(approve.json()["action_id"])["result"]
    assert result["review_status"] == "registered" and result["part_no"] == "P-00000000004"
    linked = api.client.get("/api/v1/parts/P-00000000004").json()["documents"][0]
    assert linked["review_id"] == rid
    assert linked["source_kind"] == "text" and "storage_key" not in linked  # CR-006: 키 대신 원본 종류(A-09)


def test_demo_proposal_without_prepared_response_fails(demo: tuple[Api, Backend]) -> None:
    """E30: 데모의 생성 함수는 GoldLibrary 기반 ProposalService다. data/gold에 제안 응답이 없는 문서는 failed(no_prepared_response)이고
    고정 문장만 보인다. 버튼은 다시 켜진다(failed는 다시 요청할 수 있다)."""
    api, _ = demo
    draft = api.start("spec_06_bolt_generic.md")
    assert draft["can_request_proposal"] is True
    res = api.client.post(f"/api/v1/drafts/{draft['review_id']}/ontology-proposals",
                          json={"reviewer": "kim", "review_round": draft["review_round"]})
    assert res.status_code == 202, res.text
    assert api.run() == 1
    view = api.client.get(f"/api/v1/ontology-proposals/{res.json()['proposal_id']}").json()
    assert (view["status"], view["error_code"]) == ("failed", "no_prepared_response")
    assert view["error"] == ERROR_MESSAGES["no_prepared_response"]
    after = api.draft(draft["review_id"])
    assert after["can_request_proposal"] is True and after["document"]["proposal_state"] == "failed"


def test_close_removes_work_dir_with_the_stored_originals(demo: tuple[Api, Backend]) -> None:
    """데모의 원본 보관소는 임시 폴더 아래다(CR-006 H13). 닫으면 운영 DB와 보관 원본을 폴더째 지운다."""
    api, backend = demo
    sources = backend.ctx.sources
    assert isinstance(sources, LocalSourceStore)
    work = sources.root.parent
    assert work.name.startswith("registry-demo-") and not sources.root.exists()  # 조립은 폴더를 만들지 않는다
    doc = api.upload("spec_03_bom_sts.txt").json()
    stored = api.ops.get_source_doc(doc["doc_id"])
    assert stored is not None and stored["storage_key"] is not None
    assert sources.local_path(stored["storage_key"]).read_bytes() == (SPECS / "spec_03_bom_sts.txt").read_bytes()
    backend.close()
    assert not work.exists()


def test_demo_backend_pairs_reservation_audit_with_its_product_repo() -> None:
    """데모 조립은 메모리 제품 저장소와 같은 저장소를 읽는 예약 검사를 함께 만든다(reconcile용)."""
    backend = build_backend(load_settings(environ=GOLD_ENV, dotenv_path=None))
    try:
        assert isinstance(backend.audit, InMemoryRegistryAudit) and backend.audit.repo is backend.ctx.products
        assert backend.ctx.products is not None
        part_no = backend.ctx.products.reserve_part_no("01A")
        assert [(r.review_id, r.part_no) for r in backend.audit.review_reservations()] == [("01A", part_no)]
    finally:
        backend.close()


def test_build_context_picks_demo_and_rejects_unknown_backend() -> None:
    ctx = build_context(load_settings(environ=GOLD_ENV, dotenv_path=None))
    assert isinstance(ctx.products, InMemoryProductRepo) and isinstance(ctx.ops, SqlOpsRepo)
    ctx.ops.close()
    shutil.rmtree(Path(str(make_url(ctx.ops.url).database)).parent)  # build_context로 만든 임시 폴더는 부른 쪽이 지운다
    with pytest.raises(ValueError, match="REGISTRY_BACKEND"):
        build_backend(load_settings(environ={**TEST_ENV, "REGISTRY_BACKEND": "fake"}, dotenv_path=None))


# ---------------------------------------------------------------- 온톨로지 버전 열람(CR-007 V15)


def test_demo_ontology_versions_is_one_memory_version(demo: tuple[Api, Backend]) -> None:
    """데모는 원본 디렉터리 하나 = 버전 하나다(current, git·applied 필드 null, compiler_version은 지금 형식)."""
    api, backend = demo
    assert isinstance(backend.ontology_versions.catalog, MemoryOntologyCatalog)
    assert api.services.ontology_versions is backend.ontology_versions
    compiled = backend.ctx.ontology.compiled  # type: ignore[union-attr]
    page = api.client.get("/api/v1/ontology/versions").json()
    assert page["total"] == 1
    assert page["items"] == [{"version": compiled.version, "hash": compiled.hash, "current": True, "applied_at": None,
                              "applied_by": None, "git_commit": None, "git_dirty": None,
                              "compiler_version": COMPILER_VERSION, "previous_version": None}]
    version = compiled.version
    view = api.client.get(f"/api/v1/ontology/versions/{version}").json()
    assert view["counts"]["classes"] == len(compiled.classes) and view["snapshot_problem"] is None
    schema = api.client.get(f"/api/v1/ontology/versions/{version}/schema").json()
    assert len(schema["classes"]) == len(compiled.classes) and len(schema["terms"]) == len(compiled.terms)
    diff = api.client.get(f"/api/v1/ontology/versions/{version}/diff/{version}").json()
    assert (diff["content_equal"], diff["bump_sufficient"], diff["total_changes"]) == (True, True, 0)


# ---------------------------------------------------------------- 부품 속성 검색(CR-005 A-22·A-23)


def test_demo_part_search_uses_memory_repo(demo: tuple[Api, Backend]) -> None:
    """데모 백엔드도 InMemoryProductRepo.search_candidates로 같은 검색을 한다(U3 완료 기준의 curl과 같은 본문)."""
    api, _ = demo
    body = {"class_code": "Bolt", "criteria": [{"kind": "equals", "prop_key": "threadSize", "value": "M8"}]}
    res = api.client.post("/api/v1/parts/search", json=body)
    assert res.status_code == 200, res.text
    page = PartSearchPage.model_validate(res.json())
    assert sorted(i.part_no for i in page.items) == ["P-00000000001", "P-00000000003"] and page.scanned == 2
    assert api.client.get("/api/v1/classes/Bolt/search-properties").status_code == 200


# ---------------------------------------------------------------- 검토 흐름(CR-004 A-19·A-20·A-21)


def test_demo_review_queue_recheck_and_history(demo: tuple[Api, Backend]) -> None:
    """데모 백엔드에서 대기 목록(A-21)·중복 다시 확인(A-19)·결정 이력(A-20)이 Neo4j·LLM 없이 돈다."""
    api, _ = demo
    blocked = first_draft(api, "spec_03_bom_sts")
    clean = first_draft(api, "spec_02_hexbolt_variant")
    page = api.client.get("/api/v1/review-queue").json()
    assert page["total"] == 2 and page["counts"]["blocked"] == 1 and page["counts"]["approvable"] == 1

    approve = api.post(clean["review_id"], "approve", reviewer="kim", review_round=1, comment="신규 등록")
    api.run()
    part_no = api.action(approve.json()["action_id"])["result"]["part_no"]
    page = api.client.get("/api/v1/review-queue").json()
    assert [d["recheck"] for d in page["items"]] == [{"part_nos": [part_no], "total": 1}]  # 같은 범위의 새 품번

    recheck = api.post(blocked["review_id"], "recheck", reviewer="lee", review_round=1)
    assert recheck.status_code == 202, recheck.text
    api.run()
    assert api.action(recheck.json()["action_id"])["status"] == "done"
    after = api.draft(blocked["review_id"])
    assert after["review_round"] == 2 and after["document"]["recheck"] is None
    assert part_no in [d["part_no"] for d in after["duplicates"]]

    history = api.client.get(f"/api/v1/reviews/{clean['review_id']}/history").json()
    assert (history["status"], history["part_no"]) == ("registered", part_no)
    assert [(e["action"], e["comment"], e["outcome"]) for e in history["entries"]] == [("approve", "신규 등록", "applied")]
    rechecked = api.client.get(f"/api/v1/reviews/{blocked['review_id']}/history").json()
    assert [(e["action"], e["reviewer"]) for e in rechecked["entries"]] == [("recheck", "lee")]


BATCH_STEMS = ("spec_01_hexbolt_clean", "spec_04_flange_inch", "spec_06_bolt_generic")  # 협력사가 같은(SupplierA) gold 셋


def test_archive_batch_gives_the_same_first_reviews_as_single_uploads(demo: tuple[Api, Backend],
                                                                      tmp_path: Path) -> None:
    """CR-006 U3: data/specs 셋을 zip으로 묶어 A-26 → 문서 셋(uploaded) → 문서마다 A-02 → 첫 검토가 단건 업로드(gold)와 같다."""
    api, _ = demo
    sources = {stem: load_gold(stem)["source"] for stem in BATCH_STEMS}
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name in sources.values():
            zf.writestr(f"꾸러미/{name}", (SPECS / name).read_bytes())
        zf.writestr("__MACOSX/꾸러미/._x.md", b"apple")
    res = api.client.post("/api/v1/upload-batches", files=[("archive", ("꾸러미.zip", buf.getvalue()))],
                          data={"supplier": "SupplierA"})
    assert res.status_code == 201, res.text
    view = res.json()
    assert [d["filename"] for d in view["documents"]] == sorted(sources.values())
    assert [s["reason"] for s in view["skipped"]] == ["system_file"]
    for doc in view["documents"]:
        assert doc["status"] == "uploaded" and api.process(doc["doc_id"]).status_code == 202
    api.run()
    for stem, name in sources.items():
        [doc] = [d for d in view["documents"] if d["filename"] == name]
        expected = run_gold(stem, tmp_path / stem).payload
        assert expected is not None
        draft = api.draft(doc["review_id"])
        assert {k: v for k, v in draft.items() if k not in {*DRAFT_ONLY, *IDS}} == {
            k: v for k, v in expected.items() if k not in IDS}
    archive = api.client.get(f"/api/v1/upload-batches/{view['batch_id']}/source")
    assert archive.status_code == 200 and archive.content == buf.getvalue()
