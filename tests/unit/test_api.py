"""웹 API 골격과 조회 경로(PRD 9.2절). 흐름 전체는 test_api_flow.py."""

from __future__ import annotations

import dataclasses
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from registry.api.app import create_app
from registry.api.runner import Runner
from registry.config import PROJECT_ROOT
from registry.contracts import (
    CONTRACT_VERSION, ApiError, ClassNode, OntologyProposalView, PartPage, PartView, SupplierView,
)
from registry.llm.gold_llm import GoldLLM
from registry.ontology.source import FileOntologyHistory
from registry.proposals.digest import content_digest
from registry.proposals.records import (
    ERROR_MESSAGES, GenerateResult, ProposalDeps, ProposalGenerator, ProposalRecord, proposal_key,
)
from registry.stores.memory_product_repo import InMemoryProductRepo
from registry.stores.proposal_store import SqlProposalStore
from tests.api_util import ONTOLOGY, Api, ApiFactory, api_factory
from tests.conftest import part_no_format

# 9.2절 표의 경로 전부(A-01~A-16)와 CR-003 A-17·A-18, CR-012 A-36·A-37
DECLARED = [
    ("POST", "/api/v1/documents"), ("POST", "/api/v1/documents/{doc_id}/process"),
    ("GET", "/api/v1/documents/{doc_id}/status"), ("GET", "/api/v1/documents"),
    ("GET", "/api/v1/drafts/{review_id}"), ("PATCH", "/api/v1/drafts/{review_id}"),
    ("POST", "/api/v1/drafts/{review_id}/apply"), ("POST", "/api/v1/drafts/{review_id}/approve"),
    ("POST", "/api/v1/drafts/{review_id}/reject"), ("POST", "/api/v1/drafts/{review_id}/class"),
    ("GET", "/api/v1/actions/{action_id}"), ("GET", "/api/v1/parts"), ("GET", "/api/v1/parts/{part_no}"),
    ("GET", "/api/v1/parts/{part_no}/export"), ("GET", "/api/v1/suppliers"), ("GET", "/api/v1/classes"),
    ("POST", "/api/v1/drafts/{review_id}/ontology-proposals"), ("GET", "/api/v1/ontology-proposals/{proposal_id}"),
    ("GET", "/api/v1/documents/{doc_id}/split"), ("POST", "/api/v1/documents/{doc_id}/split"),  # CR-012 A-36·A-37
]


@pytest.fixture
def make(tmp_path: Path) -> Iterator[ApiFactory]:
    yield from api_factory(tmp_path)


@pytest.fixture
def api(make: ApiFactory) -> Api:
    return make()


def error_code(res: object) -> str:
    return ApiError.model_validate(res.json()).error.code  # type: ignore[attr-defined]


def test_health() -> None:
    res = TestClient(create_app()).get("/api/health")
    assert res.status_code == 200
    assert res.json() == {"status": "ok", "contract_version": CONTRACT_VERSION}


def test_openapi_lists_all_routes() -> None:
    paths = TestClient(create_app()).get("/openapi.json").json()["paths"]
    for method, path in DECLARED:
        assert method.lower() in paths[path], path


def test_cors_allows_vite_dev_server() -> None:
    res = TestClient(create_app()).options(
        "/api/health", headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "GET"})
    assert res.headers.get("access-control-allow-origin") == "http://localhost:5173"


def test_invalid_request_uses_error_format(api: Api) -> None:
    res = api.post("R1", "reject", reviewer="kim", review_round=1, reject_reason="BAD")
    assert res.status_code == 422 and error_code(res) == "INVALID_REQUEST"


def test_not_found_uses_error_format(api: Api) -> None:
    assert error_code(api.client.get("/api/v1/drafts/NOPE")) == "DRAFT_NOT_FOUND"
    assert error_code(api.client.get("/api/v1/documents/NOPE/status")) == "DOCUMENT_NOT_FOUND"
    assert error_code(api.client.get("/api/v1/actions/NOPE-r1")) == "ACTION_NOT_FOUND"
    assert error_code(api.client.get("/api/v1/parts/NOPE")) == "PART_NOT_FOUND"


def test_suppliers_classes_and_seed_parts(api: Api) -> None:
    suppliers = [SupplierView.model_validate(s) for s in api.client.get("/api/v1/suppliers").json()]
    assert [s.code for s in suppliers] == ["SupplierA", "SupplierB"]
    tree = [ClassNode.model_validate(n) for n in api.client.get("/api/v1/classes").json()]
    assert [n.code for n in tree] == ["Assembly", "ElectricalPart", "Equipment", "MechanicalPart"]  # 최상위 분류가 늘었다(로봇 부품급·장비급, 0.16.0·0.17.0)
    mechanical = next(n for n in tree if n.code == "MechanicalPart")
    assert mechanical.part_count == 3 and not mechanical.leaf

    page = PartPage.model_validate(api.client.get("/api/v1/parts", params={"class": "Bolt"}).json())
    assert sorted(p.part_no for p in page.items) == ["P-00000000001", "P-00000000002", "P-00000000003"]  # 상위 클래스는 하위 전부
    flange = PartPage.model_validate(api.client.get("/api/v1/parts", params={"class": "HexFlangeBolt"}).json())
    assert [p.part_no for p in flange.items] == ["P-00000000003"] and flange.items[0].label.startswith("육각플랜지볼트")
    search = PartPage.model_validate(api.client.get("/api/v1/parts", params={"q": "p-0000000000"}).json())
    assert search.total == 3  # 품번 일부, 대소문자 무시
    search = PartPage.model_validate(api.client.get("/api/v1/parts", params={"q": "00000000002"}).json())
    assert [p.part_no for p in search.items] == ["P-00000000002"]
    paged = PartPage.model_validate(api.client.get("/api/v1/parts", params={"size": 2, "page": 2}).json())
    assert paged.total == 3 and len(paged.items) == 1

    part = PartView.model_validate(api.client.get("/api/v1/parts/P-00000000001").json())
    assert part.label == "육각볼트 M8 30mm SUS304 아연도금 1.25mm A2-70" and part.path_labels[-1] == "육각볼트"
    assert [(s.supplier, s.supplier_part_no, s.source) for s in part.supplier_parts] == [("SupplierB", "HB-0830", "seed")]
    assert part.origin == "seed"  # 서버가 준 출처(CR-002 D10). 화면은 이 값으로 문구만 고른다
    length = next(v for v in part.values if v.prop_key == "length")
    assert (length.value, length.unit, length.display) == (30.0, "mm", "30 mm")
    exported = api.client.get("/api/v1/parts/P-00000000001/export").json()
    assert exported["values"]["material"] == "SUS304" and exported["doc_ids"] == []


class _BeforeMigration(InMemoryProductRepo):
    """출처 기록이 없는 품목(이전 전 데이터)을 흉내 낸다. 저장소는 추정하지 않고 record_origin None을 그대로 준다(CR-002 D10)."""

    def get_part_detail(self, part_no: str) -> dict[str, Any] | None:
        detail = super().get_part_detail(part_no)
        return None if detail is None else {**detail, "record_origin": None}


def test_part_without_provenance_is_409_only_on_detail(make: ApiFactory) -> None:
    """A-09만 409 PROVENANCE_MISSING이다. 출처를 쓰지 않는 A-08 목록·A-10 내보내기는 이전 전에도 200, 없는 품번은 404."""
    repo = _BeforeMigration.from_seed(ONTOLOGY.compiled, PROJECT_ROOT / "data" / "seed", fmt=part_no_format())
    api = make(products=repo)
    res = api.client.get("/api/v1/parts/P-00000000001")
    assert res.status_code == 409
    error = ApiError.model_validate(res.json()).error
    assert error.code == "PROVENANCE_MISSING"
    assert error.details == {"part_no": "P-00000000001", "command": "registry migrate parts --apply"}
    assert "registry migrate parts --apply" in error.message
    assert api.client.get("/api/v1/parts/P-00000000001/export").status_code == 200
    listed = api.client.get("/api/v1/parts")
    assert listed.status_code == 200 and PartPage.model_validate(listed.json()).total == 3
    assert api.client.get("/api/v1/parts/NOPE").status_code == 404


# ---------------------------------------------------------------- 온톨로지 제안(A-17·A-18, CR-003)

GOLD = PROJECT_ROOT / "data" / "gold"
PROMPT_VERSION = "t1"
NUT_RESULT = GenerateResult(
    status="draft",
    draft={"target_class": "HexNut", "reason": "너트 계열이 없다", "evidence": [{"block_id": "b1", "quote": "x"}],
           "classes": [{"code": "HexNut", "parent": "Fastener", "label_ko": "육각너트", "label_en": None,
                        "definition": "머리가 육각인 너트", "terms": [], "key_properties": [], "distinguishing": [],
                        "quote": {"block_id": "b1", "quote": "육각너트"}, "extra_key": 1}],
           "properties": [], "constraints": [], "concepts": []},
    check_result={"errors": [], "warnings": [{"code": "tolerance_missing", "target": "Class:HexNut", "message": "m"}],
                  "impacts": []},
    llm_output={"raw": "원본"}, new_codes=("Class:HexNut",), target_class="HexNut", trace_id=None)


class Generate:
    def __init__(self, result: GenerateResult | Exception = NUT_RESULT) -> None:
        self.result = result
        self.calls: list[ProposalRecord] = []

    def __call__(self, proposal: ProposalRecord) -> GenerateResult:
        self.calls.append(proposal)
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


def with_proposals(api: Api, generate: ProposalGenerator, *, max_queue: int = 20) -> tuple[Api, SqlProposalStore]:
    """같은 운영 DB·그래프에 이 생성 함수를 쓰는 제안 묶음을 붙인 API(운영 조립은 context._proposal_deps)."""
    store = SqlProposalStore(api.ops)
    deps = ProposalDeps(store=store, history=FileOntologyHistory(ONTOLOGY), generate=generate)
    old = api.services.runner
    runner = Runner(api.services.ctx, old.open_graph, max_queue=max_queue, sync=True, proposals=deps)
    svc = dataclasses.replace(api.services, runner=runner, proposals=deps, proposal_prompt_version=lambda: PROMPT_VERSION)
    return Api(client=TestClient(create_app(svc)), services=svc), store


def low_confidence(make: ApiFactory, generate: ProposalGenerator | None = None,
                   **kw: Any) -> tuple[Api, SqlProposalStore, dict[str, Any]]:
    """spec_06(품명이 '볼트'뿐) → map_class 저신뢰, 추출 전에 검토 대기."""
    api, store = with_proposals(make(GoldLLM.from_file(GOLD / "spec_06_bolt_generic.llm.json")), generate or Generate(),
                                **kw)
    draft = api.start("spec_06_bolt_generic.md")
    assert draft["allowed_actions"] == ["set_class", "reject"]
    return api, store, draft


def propose(api: Api, review_id: str, review_round: int = 1, reviewer: str = "kim") -> Any:
    return api.client.post(f"/api/v1/drafts/{review_id}/ontology-proposals",
                           json={"reviewer": reviewer, "review_round": review_round})


def test_propose_202_then_poll_a18_until_draft(make: ApiFactory) -> None:
    generate = Generate()
    api, store, draft = low_confidence(make, generate)
    rid = draft["review_id"]
    assert draft["can_request_proposal"] is True and draft["ontology_proposal"] is None
    assert draft["document"]["proposal_state"] is None

    res = propose(api, rid)
    assert res.status_code == 202
    queued = OntologyProposalView.model_validate(res.json())
    assert (queued.status, queued.requested_by, queued.review_round, queued.base_version) == (
        "queued", "kim", 1, ONTOLOGY.current_version())
    row = store.get(queued.proposal_id)
    assert row is not None and row.proposal_key == proposal_key(rid, 1, ONTOLOGY.current_version(), PROMPT_VERSION)
    assert api.ops.get_review_task(rid)["status"] == "in_review"  # type: ignore[index]  # E21: 처리 중으로 바꾸지 않는다
    assert api.draft(rid)["document"]["proposal_state"] == "requested"

    assert api.run() == 1
    got = api.client.get(f"/api/v1/ontology-proposals/{queued.proposal_id}")
    assert got.status_code == 200
    view = OntologyProposalView.model_validate(got.json())
    assert view.status == "draft" and view.target_class == "HexNut" and view.error is None
    assert [c.code for c in view.classes] == ["HexNut"] and view.check is not None
    assert "llm_output" not in got.json() and "extra_key" not in got.json()["classes"][0]  # 원본·계약 밖 키는 내보내지 않는다

    after = api.draft(rid)
    assert after["ontology_proposal"]["proposal_id"] == queued.proposal_id
    assert after["can_request_proposal"] is False  # draft가 있으면 새 작업이 생기지 않는다(E2)
    assert after["class_suggestion"] is None  # draft는 기본 선택을 바꾸지 못한다(E23)
    assert after["document"]["proposal_state"] == "ready"
    listed = api.client.get("/api/v1/documents", params={"status": "in_review"}).json()["items"]
    assert [d["proposal_state"] for d in listed] == ["ready"]
    assert api.client.get(f"/api/v1/documents/{draft['doc_id']}/status").json()["proposal_state"] == "ready"
    assert propose(api, rid).status_code == 200  # 같은 키의 기존 행(새 작업 없음)
    assert len(generate.calls) == 1


def test_double_post_is_one_row_and_one_job(make: ApiFactory) -> None:
    generate = Generate()
    api, store, draft = low_confidence(make, generate)
    first, second = propose(api, draft["review_id"]), propose(api, draft["review_id"], reviewer="lee")
    assert (first.status_code, second.status_code) == (202, 200)
    assert first.json()["proposal_id"] == second.json()["proposal_id"]
    assert len(store.for_review(draft["review_id"])) == 1 and api.services.runner.pending == 1
    assert api.run() == 1 and len(generate.calls) == 1


class HidingStore:
    """for_review가 빈 목록을 돌려주는 저장소 대역. request_state를 본 뒤 다른 요청이 같은 키의 행을 먼저 만든 경합
    (store.request가 created=False로 기존 행을 돌려줌)을 순서 그대로 고정한다(sleep 없음)."""

    def __init__(self, inner: SqlProposalStore) -> None:
        self.inner = inner

    def __getattr__(self, name: str) -> Any:
        return getattr(self.inner, name)

    def for_review(self, review_id: str) -> list[ProposalRecord]:
        return []


def test_propose_race_200_carries_the_last_decision(make: ApiFactory) -> None:
    """B3-FIX-A S1: 경합으로 기존 행을 돌려주는 200도 마지막 웹 판단(last_decision)을 싣는다(기존 행 200 경로와 같은 모양)."""
    api, store, draft = low_confidence(make, Generate())
    rid = draft["review_id"]
    pid = propose(api, rid).json()["proposal_id"]
    assert api.run() == 1
    record = store.get(pid)
    assert record is not None
    assert store.decide(pid, decision="accept", expected="draft", reviewer="김검토", comment="좋음",
                        expected_digest=content_digest(record), basis_version=None) is not None
    deps = dataclasses.replace(api.services.proposals, store=HidingStore(store))
    racing = TestClient(create_app(dataclasses.replace(api.services, proposals=deps)))
    res = racing.post(f"/api/v1/drafts/{rid}/ontology-proposals", json={"reviewer": "lee", "review_round": 1})
    assert res.status_code == 200, res.text
    view = OntologyProposalView.model_validate(res.json())
    assert view.proposal_id == pid and view.status == "accepted"
    assert view.last_decision is not None and (view.last_decision.decision, view.last_decision.current) == ("accept", True)
    assert propose(api, rid).json()["last_decision"] == res.json()["last_decision"]  # 기존 행 200 경로와 같다


def test_failed_proposal_can_be_requested_again(make: ApiFactory) -> None:
    api, store, draft = low_confidence(make, Generate())
    rid = draft["review_id"]
    pid = propose(api, rid).json()["proposal_id"]
    assert store.fail_stale(error_code="server_restarted") == 1  # 재시작으로 대기열을 잃었다
    failed = api.draft(rid)
    assert failed["ontology_proposal"]["status"] == "failed" and failed["can_request_proposal"] is True
    assert failed["ontology_proposal"]["error"] == ERROR_MESSAGES["server_restarted"]
    assert failed["document"]["proposal_state"] == "failed"
    again = propose(api, rid, reviewer="lee")
    assert again.status_code == 202 and again.json()["proposal_id"] == pid  # 같은 행을 다시 queued로
    assert again.json()["request_count"] == 2 and again.json()["requested_by"] == "kim"
    assert again.json()["error_code"] is None and again.json()["error"] is None


def test_propose_409_reasons(make: ApiFactory) -> None:
    api, _, draft = low_confidence(make, Generate())
    rid = draft["review_id"]
    stale = propose(api, rid, review_round=2)
    assert stale.status_code == 409 and error_code(stale) == "STALE_ROUND"

    res = api.post(rid, "class", reviewer="kim", review_round=1, class_code="HexBolt")
    api.run()
    assert api.action(res.json()["action_id"])["result"]["review_status"] == "in_review"
    extracted = propose(api, rid, review_round=2)
    assert extracted.status_code == 409 and error_code(extracted) == "INVALID_STATE"
    assert extracted.json()["error"]["details"]["reason"] == "extracted"

    clean = with_proposals(make(GoldLLM.from_file(GOLD / "spec_03_bom_sts.llm.json")), Generate())[0]
    d3 = clean.start("spec_03_bom_sts.txt")
    assert d3["can_request_proposal"] is False
    res = propose(clean, d3["review_id"])
    assert res.status_code == 409 and res.json()["error"]["details"]["reason"] == "extracted"

    rejected_api, _, d6 = low_confidence(make, Generate())
    res = rejected_api.post(d6["review_id"], "reject", reviewer="kim", review_round=1, reject_reason="NOT_PART")
    rejected_api.run()
    res = propose(rejected_api, d6["review_id"])
    assert res.status_code == 409 and res.json()["error"]["details"]["reason"] == "not_in_review"


def test_propose_409_when_not_low_confidence(make: ApiFactory) -> None:
    api, _, draft = low_confidence(make, Generate())
    rid = draft["review_id"]
    payload = api.ops.current_payload(rid)
    assert payload is not None
    api.ops.record_payload(rid, 1, {**payload, "issues": []})  # 저신뢰 표지가 없는 추출 전 payload
    res = propose(api, rid)
    assert res.status_code == 409 and res.json()["error"]["details"]["reason"] == "no_low_confidence"
    assert api.draft(rid)["can_request_proposal"] is False


def test_propose_409_payload_outdated(make: ApiFactory) -> None:
    api, store, draft = low_confidence(make, Generate())
    rid = draft["review_id"]
    payload = api.ops.current_payload(rid)
    assert payload is not None
    api.ops.record_payload(rid, 1, {**payload, "contract_version": "2"})
    res = propose(api, rid)
    assert res.status_code == 409 and error_code(res) == "PAYLOAD_OUTDATED"
    assert store.for_review(rid) == []


def test_propose_429_writes_nothing(make: ApiFactory) -> None:
    api, store, draft = low_confidence(make, Generate(), max_queue=1)
    with api.services.runner.slot():  # 대기열 자리를 다른 요청이 잡고 있다
        res = propose(api, draft["review_id"])
    assert res.status_code == 429 and error_code(res) == "QUEUE_FULL"
    assert store.for_review(draft["review_id"]) == []


def test_propose_409_not_in_review_before_payload(make: ApiFactory) -> None:
    """R1: 검토 대기가 아니면 payload가 없거나(업로드만 됨) 라운드가 달라도 409 INVALID_STATE(not_in_review)다(404·STALE_ROUND 아님).
    저장분(A-05)처럼 상태를 먼저 본다. 없는 검토 건은 404 그대로다."""
    api, store, _ = low_confidence(make)
    doc = api.upload("spec_03_bom_sts.txt").json()
    res = propose(api, doc["review_id"])
    assert res.status_code == 409 and error_code(res) == "INVALID_STATE"
    assert res.json()["error"]["details"] == {"reason": "not_in_review", "status": "uploaded"}
    api.process(doc["doc_id"])  # 대기열에 들어가 processing
    res = propose(api, doc["review_id"], review_round=7)
    assert res.status_code == 409 and res.json()["error"]["details"]["reason"] == "not_in_review"
    assert store.for_review(doc["review_id"]) == []
    assert error_code(propose(api, "NOPE")) == "DRAFT_NOT_FOUND"


@pytest.mark.parametrize("reviewer", ["", "   ", "\t\n", "가" * 201])
def test_propose_422_when_reviewer_blank_or_too_long(make: ApiFactory, reviewer: str) -> None:
    """R3: ProposalRequestIn.reviewer는 1~200자, 공백만이면 거부(계약 스키마의 minLength·maxLength·pattern)."""
    api, store, draft = low_confidence(make)
    res = propose(api, draft["review_id"], reviewer=reviewer)
    assert res.status_code == 422
    assert store.for_review(draft["review_id"]) == []
    assert propose(api, draft["review_id"], reviewer="가" * 200).status_code == 202


def test_a18_404(make: ApiFactory) -> None:
    api, _, _ = low_confidence(make, Generate())
    res = api.client.get("/api/v1/ontology-proposals/NOPE")
    assert res.status_code == 404 and error_code(res) == "PROPOSAL_NOT_FOUND"
    assert error_code(make().client.get("/api/v1/ontology-proposals/NOPE")) == "PROPOSAL_NOT_FOUND"


def approve_and_apply(store: SqlProposalStore, pid: str) -> None:
    """관리자 apply(draft → approved)와 sync 뒤 표시(approved → applied)를 흉내 낸다."""
    assert store.transition(pid, from_={"draft"}, to="approved", decided_by="admin")
    assert store.transition(pid, from_={"approved"}, to="applied", applied_version=ONTOLOGY.current_version())


def test_class_suggestion_after_applied_and_set_class_assignment(make: ApiFactory) -> None:
    """승인·반영된 제안의 목표가 현재 스냅샷의 리프면 class_suggestion(라벨은 스냅샷). 진행은 A-13 set_class 그대로다."""
    flange = dataclasses.replace(NUT_RESULT, target_class="HexFlangeBolt", new_codes=("Class:HexFlangeBolt",))
    api, store, draft = low_confidence(make, Generate(flange))
    rid = draft["review_id"]
    pid = propose(api, rid).json()["proposal_id"]
    api.run()
    approve_and_apply(store, pid)

    shown = api.draft(rid)
    assert shown["class_suggestion"] == {"class_code": "HexFlangeBolt", "label": "육각플랜지볼트",
                                         "ontology_version": ONTOLOGY.current_version(), "proposal_id": pid}
    assert shown["document"]["proposal_state"] == "applied" and shown["can_request_proposal"] is False
    assert shown["class_assignment"] is None

    res = api.post(rid, "class", reviewer="lee", review_round=1, class_code="HexFlangeBolt")
    api.run()
    assert api.action(res.json()["action_id"])["result"]["review_status"] == "in_review"
    after = api.draft(rid)
    assert after["class"]["code"] == "HexFlangeBolt" and after["class_suggestion"] is None  # 추출 뒤에는 권하지 않는다
    assert after["class_assignment"] == {"class_code": "HexFlangeBolt", "reviewer": "lee", "review_round": 1}
    assert after["document"]["proposal_state"] == "applied"


def test_draft_view_fields_without_proposals(make: ApiFactory) -> None:
    api = make(GoldLLM.from_file(GOLD / "spec_03_bom_sts.llm.json"))
    draft = api.start("spec_03_bom_sts.txt")
    assert {k: draft[k] for k in ("ontology_proposal", "class_suggestion", "can_request_proposal", "class_assignment")} == {
        "ontology_proposal": None, "class_suggestion": None, "can_request_proposal": False, "class_assignment": None}
    assert draft["document"]["proposal_state"] is None


def test_unexpected_generator_error_is_internal_without_raw_text(make: ApiFactory) -> None:
    """보안 검토 R5: 생성 함수가 GenerateFailed가 아닌 예외를 내면 failed·internal이고, 행의 error와 A-18·A-04 응답
    어디에도 예외 원문이 없다(고정 문장만, 원문은 로그로만)."""
    api, store, draft = low_confidence(make, Generate(KeyError("<script>alert(1)</script>")))
    rid = draft["review_id"]
    pid = propose(api, rid).json()["proposal_id"]
    api.run()
    row = store.get(pid)
    assert row is not None and (row.status, row.error_code, row.error) == ("failed", "internal", ERROR_MESSAGES["internal"])
    got = api.client.get(f"/api/v1/ontology-proposals/{pid}")
    assert got.status_code == 200 and got.json()["error"] == ERROR_MESSAGES["internal"]
    assert "<script>" not in got.text and "alert(1)" not in got.text
    shown = api.client.get(f"/api/v1/drafts/{rid}")
    assert "<script>" not in shown.text and shown.json()["ontology_proposal"]["error_code"] == "internal"
