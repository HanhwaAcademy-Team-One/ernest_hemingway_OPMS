"""챗봇 읽기 통로 구현(api/chat_source.py, PRD-chatbot 5·9절). 기존 읽기 경로에 위임하고, 못 찾으면 None, 실패는 ChatSourceError다.

tests/api_util.ApiFactory(동기 실행기 + 임시 SQLite + 메모리 제품 저장소 + 실제 온톨로지 원본)로 실제 읽기 경로를 부른다.
"""

from __future__ import annotations

import inspect
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from registry.api import chat_source as module
from registry.api.chat_source import ApiChatReadSource
from registry.chat.errors import ChatSourceError
from registry.chat.source import ChatReadSource
from registry.config import PROJECT_ROOT
from registry.contracts import (
    PAGE_MAX, ClassNode, DocumentPage, DocumentView, DraftView, OntologyProposalPage, OntologySchemaView, OntologyVersionPage,
    OntologyVersionView, PartPage, PartSearchIn, PartSearchPage, PartView, ReviewQueuePage, ReviewQueueQuery,
    SearchPropertyView, SplitProposalView,
)
from registry.llm.gold_llm import GoldLLM
from tests.api_util import Api, ApiFactory, api_factory

GOLD = PROJECT_ROOT / "data" / "gold"
SEED_PART = "P-00000000001"
MISSING_ULID = "01ARZ3NDEKTSV4RRFFQ69G5FAV"  # 형식만 맞는 없는 ULID


@pytest.fixture
def make(tmp_path: Path) -> Iterator[ApiFactory]:
    yield from api_factory(tmp_path)


@pytest.fixture
def api(make: ApiFactory) -> Api:
    return make()


@pytest.fixture
def src(api: Api) -> ApiChatReadSource:
    return ApiChatReadSource(api.services)


@pytest.fixture
def reviewed(make: ApiFactory) -> tuple[Api, dict[str, Any]]:
    """spec_03 한 건을 검토 대기(in_review)까지 돌린 API와 그 첫 검토 초안."""
    api = make(GoldLLM.from_file(GOLD / "spec_03_bom_sts.llm.json"))
    return api, api.start("spec_03_bom_sts.txt")


def refused(call: Callable[[], object]) -> ChatSourceError:
    with pytest.raises(ChatSourceError) as caught:
        call()
    return caught.value


# ---------------------------------------------------------------- Protocol 적합성·읽기 전용


def test_implements_every_protocol_method_with_the_same_signature() -> None:
    protocol = {name: inspect.signature(fn) for name, fn in vars(ChatReadSource).items()
                if callable(fn) and not name.startswith("_")}
    assert len(protocol) == 25  # KAN-130: S2(review_actions·review_action_reviewers·document_status_counts) + S1(part_value_counts·parts_batch·review_created_parts·supplier_part_counts) + KAN-supplier-price(supplies)
    for name, signature in protocol.items():
        mine = inspect.signature(getattr(ApiChatReadSource, name))
        assert list(mine.parameters) == list(signature.parameters), name
        assert [p.kind for p in mine.parameters.values()] == [p.kind for p in signature.parameters.values()], name


def test_has_no_public_method_beyond_the_read_protocol() -> None:
    public = {name for name, fn in vars(ApiChatReadSource).items() if callable(fn) and not name.startswith("_")}
    assert public == {name for name, fn in vars(ChatReadSource).items() if callable(fn) and not name.startswith("_")}
    assert not {name for name in public if name.startswith(("save", "set", "write", "update", "delete", "create", "put"))}


# ---------------------------------------------------------------- 부품·클래스(제품 저장소)


def test_parts_list_filters_by_class_and_text_and_pages(src: ApiChatReadSource) -> None:
    page = src.parts(q=None, class_code=None, page=1, size=20)
    assert isinstance(page, PartPage) and page.total == 3
    flange = src.parts(q=None, class_code="HexFlangeBolt", page=1, size=20)
    assert [p.part_no for p in flange.items] == ["P-00000000003"]
    assert src.parts(q="00000000002", class_code=None, page=1, size=20).total == 1
    assert len(src.parts(q=None, class_code=None, page=2, size=2).items) == 1
    assert src.parts(q=None, class_code="NoSuchClass", page=1, size=20).total == 0  # A-08과 같다: 모르는 클래스는 0건


def test_part_detail_and_missing(src: ApiChatReadSource) -> None:
    part = src.part(SEED_PART)
    assert isinstance(part, PartView) and part.part_no == SEED_PART and part.label.startswith("육각볼트")
    assert src.part("P-99999999999") is None


def test_classes_tree(src: ApiChatReadSource) -> None:
    tree = src.classes()
    assert all(isinstance(n, ClassNode) for n in tree) and [n.code for n in tree] == ["MechanicalPart"]
    assert tree[0].part_count == 3


def test_search_properties_and_unknown_class(src: ApiChatReadSource) -> None:
    rows = src.search_properties("Bolt")
    assert rows and all(isinstance(r, SearchPropertyView) for r in rows)
    assert src.search_properties("NoSuchClass") is None


def test_search_parts_runs_the_server_search(src: ApiChatReadSource) -> None:
    body = PartSearchIn.model_validate({"class_code": "Bolt", "criteria": [
        {"kind": "equals", "prop_key": "threadSize", "value": "M8"}]})
    page = src.search_parts(body)
    assert isinstance(page, PartSearchPage) and page.total >= 1


def test_search_parts_errors_become_chat_source_errors(src: ApiChatReadSource) -> None:
    body = PartSearchIn.model_validate({"class_code": "NoSuchClass", "criteria": [
        {"kind": "equals", "prop_key": "x", "value": "1"}]})
    error = refused(lambda: src.search_parts(body))
    assert error.code == "CLASS_NOT_FOUND" and "NoSuchClass" not in error.message
    bad = PartSearchIn.model_validate({"class_code": "Bolt", "criteria": [
        {"kind": "equals", "prop_key": "noSuchProp", "value": "1"}]})
    assert refused(lambda: src.search_parts(bad)).code == "INVALID_CRITERIA"


def test_search_parts_respects_the_search_gate_and_releases_it(api: Api, src: ApiChatReadSource) -> None:
    body = PartSearchIn.model_validate({"class_code": "Bolt", "criteria": [
        {"kind": "equals", "prop_key": "threadSize", "value": "M8"}]})
    gate = api.services.search_gate
    held = [gate.try_enter() for _ in range(gate.max_concurrent)]  # 자리를 모두 차지한다
    assert refused(lambda: src.search_parts(body)).code == "SEARCH_BUSY"
    for release in held:
        release()
    assert src.search_parts(body).total >= 1  # 놓은 뒤에는 된다
    for _ in range(gate.max_concurrent):  # 위 호출이 자리를 놓았다: 다시 모두 잡을 수 있다
        gate.try_enter()


# ---------------------------------------------------------------- 온톨로지


def test_ontology_versions_version_and_schema(api: Api, src: ApiChatReadSource) -> None:
    versions = src.ontology_versions(page=1, size=10)
    assert isinstance(versions, OntologyVersionPage) and versions.total == 1
    current = versions.items[0].version
    view = src.ontology_version(current)
    assert isinstance(view, OntologyVersionView) and view.summary.version == current
    assert src.ontology_version("9.9.9") is None
    schema = src.ontology_schema(None)  # 현재 버전
    assert isinstance(schema, OntologySchemaView) and schema.version == current and schema.classes
    assert src.ontology_schema(current) is not None
    assert src.ontology_schema("9.9.9") is None


def test_ontology_proposals_empty_and_status_validation(src: ApiChatReadSource) -> None:
    page = src.ontology_proposals(statuses=None, page=1, size=10)
    assert isinstance(page, OntologyProposalPage) and page.total == 0
    assert src.ontology_proposals(statuses=["draft", "accepted"], page=1, size=10).total == 0
    assert refused(lambda: src.ontology_proposals(statuses=["nope"], page=1, size=10)).code == "INVALID_QUERY"


def test_page_arguments_are_checked(src: ApiChatReadSource) -> None:
    for call in (lambda: src.parts(q=None, class_code=None, page=0, size=10),
                 lambda: src.parts(q=None, class_code=None, page=1, size=0),
                 lambda: src.documents(status=None, plan_state=None, page=0, size=10),
                 lambda: src.ontology_versions(page=1, size=0),
                 lambda: src.ontology_proposals(statuses=None, page=0, size=10)):
        assert refused(call).code == "INVALID_QUERY"


# ---------------------------------------------------------------- 진행 현황(운영 DB)


def test_empty_database_reads(src: ApiChatReadSource) -> None:
    queue = src.review_queue(ReviewQueueQuery())
    assert isinstance(queue, ReviewQueuePage) and queue.total == 0
    docs = src.documents(status=None, plan_state=None, page=1, size=10)
    assert isinstance(docs, DocumentPage) and docs.total == 0
    assert src.resolve_review("rv-0001") is None and src.resolve_review(MISSING_ULID) is None
    assert src.resolve_document("doc-0001") is None
    assert src.review_detail(MISSING_ULID) is None
    assert src.document(MISSING_ULID) is None
    assert src.split(MISSING_ULID) is None


def test_review_reads_follow_the_server_values(reviewed: tuple[Api, dict[str, Any]]) -> None:
    api, draft = reviewed
    src = ApiChatReadSource(api.services)
    review_id = draft["review_id"]
    task = api.ops.get_review_task(review_id)
    assert task is not None
    assert src.resolve_review(review_id) == review_id
    assert src.resolve_review(task["review_no"]) == review_id  # 표시 번호는 찾기에만 쓴다
    view = src.review_detail(review_id)
    assert isinstance(view, DraftView) and view.review_id == review_id
    assert view.approve_blockers == draft["approve_blockers"]  # 챗봇이 다시 판단하지 않는다: 서버 값 그대로
    assert list(view.resume_actions) == draft["resume_actions"]

    queue = src.review_queue(ReviewQueueQuery())
    assert queue.total == 1 and queue.items[0].review_id == review_id
    docs = src.documents(status="in_review", plan_state=None, page=1, size=10)
    assert docs.total == 1 and docs.items[0].review_id == review_id
    assert src.documents(status="failed", plan_state=None, page=1, size=10).total == 0
    doc_id = view.document.doc_id
    assert src.resolve_document(doc_id) == doc_id
    assert isinstance(src.document(doc_id), DocumentView)
    assert src.split(doc_id) is None  # 분할안이 없는 문서는 SPLIT_NOT_FOUND(404) → None


def test_split_proposal_of_a_multi_part_document(api: Api, src: ApiChatReadSource) -> None:
    doc = api.upload("spec_09_mixed_table.csv").json()
    assert api.process(doc["doc_id"]).status_code == 202
    assert api.run() == 1
    proposal = src.split(doc["doc_id"])
    assert isinstance(proposal, SplitProposalView)
    waiting = src.documents(status=None, plan_state="proposed", page=1, size=10)
    assert [d.doc_id for d in waiting.items] == [doc["doc_id"]]
    assert refused(lambda: src.documents(status=None, plan_state="nope", page=1, size=10)).code == "INVALID_QUERY"
    assert refused(lambda: src.documents(status="nope", plan_state=None, page=1, size=10)).code == "INVALID_QUERY"


# ---------------------------------------------------------------- 오류 변환


def test_storage_failure_is_a_chat_source_error_without_internal_values(
        api: Api, src: ApiChatReadSource, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    secret = "postgresql://user:hunter2@db/ops"

    def boom(**_: object) -> object:
        raise RuntimeError(f"connection to {secret} failed")

    monkeypatch.setattr(api.ops, "list_documents", boom)
    error = refused(lambda: src.documents(status=None, plan_state=None, page=1, size=10))
    assert error.code == "SOURCE_UNAVAILABLE"
    assert secret not in error.message and "hunter2" not in str(error) and "connection" not in error.message
    assert any("hunter2" in r.getMessage() or r.exc_info for r in caplog.records)  # 원문은 로그에만 남는다


def test_api_errors_keep_their_code_and_fixed_message(
        src: ApiChatReadSource, monkeypatch: pytest.MonkeyPatch) -> None:
    from registry.api.errors import ApiException

    def failing(*_: object) -> object:
        raise ApiException(409, "INVALID_STATE", "지금 상태에서는 처리할 수 없습니다", {"status": "x", "secret": "y"})

    monkeypatch.setattr(module.requests, "document_detail", failing)
    error = refused(lambda: src.document(MISSING_ULID))
    assert (error.code, error.message) == ("INVALID_STATE", "지금 상태에서는 처리할 수 없습니다")
    assert "secret" not in str(error)


def test_provenance_missing_and_payload_outdated_become_chat_source_errors(
        src: ApiChatReadSource, monkeypatch: pytest.MonkeyPatch) -> None:
    def no_provenance(*_: object) -> object:
        raise module.ProvenanceMissing(SEED_PART)

    monkeypatch.setattr(module, "part_view", no_provenance)
    assert refused(lambda: src.part(SEED_PART)).code == "PROVENANCE_MISSING"

    def outdated(*_: object) -> object:
        raise module.PayloadOutdated(MISSING_ULID, "1")

    monkeypatch.setattr(module.requests, "draft", outdated)
    error = refused(lambda: src.review_detail(MISSING_ULID))
    assert error.code == "PAYLOAD_OUTDATED" and MISSING_ULID not in error.message


def test_ambiguous_display_number_is_a_chat_source_error(
        api: Api, src: ApiChatReadSource, monkeypatch: pytest.MonkeyPatch) -> None:
    from registry.stores.ops_repo import AmbiguousDisplayNo

    def ambiguous(_: str) -> str:
        raise AmbiguousDisplayNo("rv-0001", ["A", "B"])

    monkeypatch.setattr(api.ops, "resolve_review_id", ambiguous)
    error = refused(lambda: src.resolve_review("rv-0001"))
    assert error.code == "AMBIGUOUS_DISPLAY_NO" and "A" not in error.message.split()


def test_chat_errors_pass_through_unchanged(src: ApiChatReadSource, monkeypatch: pytest.MonkeyPatch) -> None:
    original = ChatSourceError("MINE", "그대로")

    def failing(*_: object) -> object:
        raise original

    monkeypatch.setattr(module.requests, "split_proposal", failing)
    assert refused(lambda: src.split(MISSING_ULID)) is original


def test_ontology_unavailable_becomes_a_chat_source_error(
        api: Api, src: ApiChatReadSource, monkeypatch: pytest.MonkeyPatch) -> None:
    """온톨로지 읽기의 도메인 오류(예: 스냅샷 대기 시한)는 ontology_errors가 ApiException으로 바꾼 코드로 올라온다."""
    from registry.ontology.catalog import SnapshotBusy

    def busy(*_: object) -> object:
        raise SnapshotBusy(2.0)

    monkeypatch.setattr(api.services.ontology_versions.catalog, "page", busy)
    assert refused(lambda: src.ontology_versions(page=1, size=10)).code == "ONTOLOGY_BUSY"


# ---------------------------------------------------------------- 결정 이력(KAN-118): review_history와 날짜·검토자 질문 종단


NEW_SPEC03 = {"material": "SUS304", "strengthGrade": "A2-70"}


def approve_spec03(api: Api, draft: dict[str, Any]) -> str:
    """spec_03 검토 건을 저장 → 반영(edit) → 연결 승인(approve)까지 테스트 안에서 진행한다. review_id를 돌려준다."""
    review_id, who = draft["review_id"], {"reviewer": "홍길동", "review_round": 1}
    assert api.client.patch(f"/api/v1/drafts/{review_id}", json={**who, "edits": NEW_SPEC03}).status_code == 200
    assert api.post(review_id, "apply", **who).status_code == 202
    api.run()
    who = {"reviewer": "홍길동", "review_round": api.draft(review_id)["review_round"]}
    assert api.post(review_id, "approve", **who, link_to=SEED_PART, comment="비밀 메모 A2-70 확인").status_code == 202
    api.run()
    return review_id


def test_review_history_follows_a1_20_and_missing_is_none(reviewed: tuple[Api, dict[str, Any]]) -> None:
    from registry.contracts import ReviewHistoryView

    api, draft = reviewed
    src = ApiChatReadSource(api.services)
    review_id = approve_spec03(api, draft)
    view = src.review_history(review_id)
    assert isinstance(view, ReviewHistoryView) and view.review_id == review_id and view.status == "registered"
    assert [(e.action, e.reviewer, e.outcome) for e in view.entries] == [("edit", "홍길동", "applied"), ("approve", "홍길동", "applied")]
    assert api.client.get(f"/api/v1/reviews/{review_id}/history").json() == view.model_dump(mode="json")  # 화면(A-20)과 같은 값
    assert src.review_history(MISSING_ULID) is None


def test_review_history_storage_failure_is_a_chat_source_error(
        api: Api, src: ApiChatReadSource, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    def boom(*_: object) -> object:
        raise RuntimeError("connection to postgresql://user:hunter2@db/ops failed")

    monkeypatch.setattr(api.ops, "review_history_rows", boom)
    error = refused(lambda: src.review_history(MISSING_ULID))
    assert error.code == "SOURCE_UNAVAILABLE" and "hunter2" not in str(error)


def test_approved_today_is_found_end_to_end_through_the_default_service(reviewed: tuple[Api, dict[str, Any]]) -> None:
    """문서를 올리고 검토 건 하나를 승인한 뒤 '오늘 승인된 건'이 그 건을 찾는다(챗봇 서비스 + 데모 LLM + 실제 읽기 통로)."""
    from registry.chat.demo_llm import DemoChatLLM
    from registry.chat.factory import build_chat_service
    from registry.contracts import ChatAskIn
    from tests.chat_service_util import chat_settings

    api, draft = reviewed
    review_id = approve_spec03(api, draft)
    review_no = api.ops.get_review_task(review_id)["review_no"]  # type: ignore[index]
    service = build_chat_service(source=ApiChatReadSource(api.services), llm=DemoChatLLM(), settings=chat_settings(), environ={})

    def ask(question: str):
        return service.ask(ChatAskIn(question=question))

    approved = ask("오늘 승인된 건 알려줘")
    assert approved.outcome == "found" and approved.skill_ids == ["review_activity"]
    assert approved.answer.splitlines()[0].startswith("오늘(") and "승인된 건(반영됨)은 1건이에요." in approved.answer
    assert review_no in approved.answer and "홍길동 1건" in approved.answer
    assert [(r.kind, r.value) for r in approved.references] == [("review", review_id)]
    assert [(lk.target.screen, lk.target.id) for lk in approved.links] == [("review", review_id)]
    assert "비밀 메모" not in approved.model_dump_json() and "A2-70" not in approved.model_dump_json()  # 메모·수정값은 나가지 않는다

    by_reviewer = ask("오늘 검토자 홍길동의 작업내용을 알려줘")
    assert by_reviewer.outcome == "found" and "검토자 홍길동의 작업은 2건이에요." in by_reviewer.answer
    assert "■ 검토자별 건수" in by_reviewer.answer and "• 홍길동 2건" in by_reviewer.answer
    assert {f.label: f.value.value for f in by_reviewer.facts}["행동별 건수"] == "승인 1건, 수정 1건"  # 미리 보기 밖 사실도 응답 facts에는 있다
    assert ask("오늘 검토자 이몽룡의 작업내용을 알려줘").outcome == "empty"
    assert ask("어제 승인된 건 알려줘").outcome == "empty"  # 어제는 없다(없다고 말해도 되는 완전한 조회)

    uploaded = ask("오늘 업로드한 문서 알려줘")
    assert uploaded.outcome == "found" and uploaded.skill_ids == ["documents"] and "오늘(" in uploaded.answer and "1건이에요" in uploaded.answer
    assert ask("어제 업로드한 내용 알려줘").outcome == "empty"


# ---------------------------------------------------------------- 작업 내역·문서 상태 집계(KAN-130 S2)


def test_review_actions_read_all_decisions_by_period_reviewer_and_action(reviewed: tuple[Api, dict[str, Any]]) -> None:
    from datetime import UTC, datetime, timedelta

    from registry.chat.activity_types import ReviewActionPage

    api, draft = reviewed
    src = ApiChatReadSource(api.services)
    review_id = approve_spec03(api, draft)
    now = datetime.now(UTC)
    found = src.review_actions(since=now - timedelta(days=1), until=now + timedelta(days=1), reviewers=None, action=None,
                               outcome=None, page=1, size=10, scan_limit=50)
    assert isinstance(found, ReviewActionPage) and found.total == 2 and found.complete and found.reviews == 1
    assert {(i.entry.action, i.entry.reviewer, i.entry.outcome) for i in found.items} == {("edit", "홍길동", "applied"), ("approve", "홍길동", "applied")}
    assert {i.review_id for i in found.items} == {review_id} and found.by_reviewer == {"홍길동": 2}
    view = src.review_history(review_id)
    assert view is not None and {e.action_id: e.outcome for e in view.entries} == {i.entry.action_id: i.entry.outcome for i in found.items}  # A-20과 같은 규칙
    approved = src.review_actions(since=None, until=None, reviewers=["홍길동"], action="approve", outcome="applied", page=1, size=10, scan_limit=50)
    assert approved.total == 1 and approved.items[0].entry.action == "approve"
    assert src.review_actions(since=now + timedelta(days=1), until=None, reviewers=None, action=None, outcome=None, page=1, size=10, scan_limit=50).total == 0
    assert src.review_action_reviewers(limit=5) == ["홍길동"]


def test_review_actions_validate_their_arguments(src: ApiChatReadSource) -> None:
    base: dict[str, Any] = dict(since=None, until=None, reviewers=None, action=None, outcome=None, page=1, size=10, scan_limit=10)
    for bad in ({"page": 0}, {"size": 0}, {"action": "bogus"}, {"outcome": "bogus"}, {"scan_limit": 0}):
        assert refused(lambda bad=bad: src.review_actions(**{**base, **bad})).code == "INVALID_QUERY"  # type: ignore[misc]
    assert refused(lambda: src.review_action_reviewers(limit=0)).code == "INVALID_QUERY"
    assert src.review_actions(**base).total == 0  # 빈 DB


def test_review_actions_storage_failure_is_a_chat_source_error(
        api: Api, src: ApiChatReadSource, monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(**_: object) -> object:
        raise RuntimeError("connection to postgresql://user:hunter2@db/ops failed")

    monkeypatch.setattr(api.ops, "list_review_actions_between", boom)
    monkeypatch.setattr(api.ops, "review_action_reviewers", boom)
    error = refused(lambda: src.review_actions(since=None, until=None, reviewers=None, action=None, outcome=None,
                                               page=1, size=10, scan_limit=10))
    assert error.code == "SOURCE_UNAVAILABLE" and "hunter2" not in str(error)
    assert refused(lambda: src.review_action_reviewers(limit=5)).code == "SOURCE_UNAVAILABLE"


def test_document_status_counts_follow_the_classified_review_tasks(reviewed: tuple[Api, dict[str, Any]]) -> None:
    api, draft = reviewed
    src = ApiChatReadSource(api.services)
    task = api.ops.get_review_task(draft["review_id"])
    assert task is not None and task["class_code"]
    assert src.document_status_counts(class_code=task["class_code"]) == {"in_review": 1}
    assert src.document_status_counts(class_code=None) == {"in_review": 1}
    assert src.document_status_counts(class_code=None, unclassified=True) == {}  # 분류 뒤라 클래스 미정 건은 없다
    classes = src.classes()
    root = classes[0].code
    assert src.document_status_counts(class_code=root) == {"in_review": 1}  # 하위 클래스까지 센다
    assert refused(lambda: src.document_status_counts(class_code="NoSuchClass")).code == "INVALID_QUERY"


# ---------------------------------------------------------------- 부품 읽기 통로 확장(KAN-130)


def criterion(prop_key: str, value: str) -> Any:
    from registry.contracts import EqualsCriterionIn

    return EqualsCriterionIn(kind="equals", prop_key=prop_key, value=value)


def test_part_value_counts_without_criteria_counts_the_stored_values(src: ApiChatReadSource) -> None:
    from registry.chat.source import PartValueCounts, ValueCount

    found = src.part_value_counts("Bolt", "material", [])
    assert isinstance(found, PartValueCounts) and (found.class_code, found.prop_key, found.total) == ("Bolt", "material", 3)
    assert found.counts == (ValueCount(value="SUS304", count=2), ValueCount(value="SCM435", count=1))  # 개수 내림차순
    assert src.part_value_counts("HexFlangeBolt", "material", []).counts == (ValueCount(value="SUS304", count=1),)


def test_part_value_counts_numeric_values_are_floats(src: ApiChatReadSource) -> None:
    counts = src.part_value_counts("Bolt", "length", []).counts
    assert counts and all(isinstance(c.value, float) for c in counts if c.value is not None) and sum(c.count for c in counts) == 3


def test_part_value_counts_with_criteria_matches_search_parts(src: ApiChatReadSource) -> None:
    found = src.part_value_counts("Bolt", "material", [criterion("threadSize", "M8")])
    searched = src.search_parts(PartSearchIn.model_validate({"class_code": "Bolt", "criteria": [
        {"kind": "equals", "prop_key": "threadSize", "value": "M8"}]}))
    assert found.total == searched.total == 2 and [(c.value, c.count) for c in found.counts] == [("SUS304", 2)]


def test_part_value_counts_errors_become_chat_source_errors(src: ApiChatReadSource) -> None:
    assert refused(lambda: src.part_value_counts("NoSuchClass", "material", [])).code == "CLASS_NOT_FOUND"
    assert refused(lambda: src.part_value_counts("Bolt", "noSuchProp", [])).code == "INVALID_CRITERIA"
    assert refused(lambda: src.part_value_counts("Bolt", "material", [criterion("noSuchProp", "x")])).code == "INVALID_CRITERIA"


def test_part_value_counts_respects_the_search_gate_and_releases_it(api: Api, src: ApiChatReadSource) -> None:
    gate = api.services.search_gate
    held = [gate.try_enter() for _ in range(gate.max_concurrent)]
    assert refused(lambda: src.part_value_counts("Bolt", "material", [])).code == "SEARCH_BUSY"
    for release in held:
        release()
    assert src.part_value_counts("Bolt", "material", []).total == 3


def test_part_value_counts_storage_failure_is_a_chat_source_error(api: Api, src: ApiChatReadSource, monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*_: object) -> object:
        raise RuntimeError("bolt://neo4j:hunter2@db failed")

    monkeypatch.setattr(api.services.ctx.products, "value_counts", boom)
    error = refused(lambda: src.part_value_counts("Bolt", "material", []))
    assert error.code == "SOURCE_UNAVAILABLE" and "hunter2" not in str(error)


def test_parts_batch_reads_many_parts_like_part_and_skips_missing(src: ApiChatReadSource) -> None:
    nos = ["P-00000000003", "P-99999999999", SEED_PART, "P-00000000003"]
    batch = src.parts_batch(nos)
    assert list(batch) == ["P-00000000003", SEED_PART]  # 요청 순서·중복 없음·없는 품번은 키가 없다
    assert all(isinstance(v, PartView) for v in batch.values()) and all(batch[no] == src.part(no) for no in batch)
    assert src.parts_batch([]) == {}


def test_parts_batch_uses_one_repository_read(api: Api, src: ApiChatReadSource, monkeypatch: pytest.MonkeyPatch) -> None:
    products = api.services.ctx.products
    calls: list[list[str]] = []
    original = products.get_part_details

    def counted(nos: list[str]) -> Any:
        calls.append(list(nos))
        return original(nos)

    def forbidden(*_: object) -> Any:
        raise AssertionError("건별 읽기를 하면 안 된다")

    monkeypatch.setattr(products, "get_part_details", counted)
    monkeypatch.setattr(src, "part", forbidden)
    assert len(src.parts_batch(["P-00000000001", "P-00000000002", "P-00000000003"])) == 3 and len(calls) == 1


def test_parts_batch_storage_failure_is_a_chat_source_error(api: Api, src: ApiChatReadSource, monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*_: object) -> object:
        raise RuntimeError("connection refused password=hunter2")

    monkeypatch.setattr(api.services.ctx.products, "get_part_details", boom)
    error = refused(lambda: src.parts_batch([SEED_PART]))
    assert error.code == "SOURCE_UNAVAILABLE" and "hunter2" not in str(error)


def test_review_created_parts_lists_only_parts_the_review_created(reviewed: tuple[Api, dict[str, Any]]) -> None:
    api, draft = reviewed
    src = ApiChatReadSource(api.services)
    review_id = draft["review_id"]
    assert src.review_created_parts(review_id) == []  # 검토 건은 있고 만든 부품은 아직 없다(빈 목록이지 None이 아니다)
    assert src.review_created_parts(MISSING_ULID) is None  # 검토 건이 없다
    api.services.ctx.products.master.parts[SEED_PART].created_by_review = review_id
    api.services.ctx.products.master.parts["P-00000000002"].created_by_review = review_id
    assert src.review_created_parts(review_id) == [SEED_PART, "P-00000000002"]


def test_supplier_part_counts_are_counts_only(src: ApiChatReadSource) -> None:
    from registry.chat.source import SupplierPartCount

    rows = src.supplier_part_counts()
    assert all(isinstance(r, SupplierPartCount) for r in rows)
    by_code = {r.supplier: r for r in rows}
    assert (by_code["SupplierB"].supplier_part_count, by_code["SupplierB"].part_count) == (1, 1) and by_code["SupplierA"].part_count == 0
    assert "HB-0830" not in repr(rows)  # 협력사 품번 값은 읽지 않는다


def test_new_part_reads_end_to_end_through_the_default_service(reviewed: tuple[Api, dict[str, Any]]) -> None:
    """부품 통계·협력사별 수·출처 근거 요약이 데모 LLM + 실제 읽기 통로(메모리 제품 저장소)로 답을 낸다."""
    from registry.chat.demo_llm import DemoChatLLM
    from registry.chat.factory import build_chat_service
    from registry.contracts import ChatAskIn
    from tests.chat_service_util import chat_settings

    api, draft = reviewed
    review_id = draft["review_id"]
    part = api.services.ctx.products.master.parts[SEED_PART]
    part.created_by_review, part.record_origin = review_id, "review"
    service = build_chat_service(source=ApiChatReadSource(api.services), llm=DemoChatLLM(), settings=chat_settings(), environ={})

    stats = service.ask(ChatAskIn(question="Bolt 재질별로 몇 개야?"))
    assert stats.outcome == "found" and stats.skill_ids == ["part_stats"] and "SUS304 · 2개" in stats.answer and "이상" not in stats.answer

    suppliers = service.ask(ChatAskIn(question="협력사별로 연결된 부품이 몇 개야?"))
    assert suppliers.outcome == "found" and suppliers.skill_ids == ["supplier_stats"]
    shown = {f.label: f.value.value for f in suppliers.facts}["협력사별 연결 부품 수"]
    assert "SupplierB: 1개" in shown and "가상 협력사" not in shown  # 기본 설정(skills.supplier_names=false)은 협력사 코드만 보인다
    assert "HB-0830" not in suppliers.model_dump_json()

    origin = service.ask(ChatAskIn(question=f"{SEED_PART} 출처 알려줘"))
    facts = {f.label: f.value.value for f in origin.facts}
    assert origin.outcome == "found" and origin.skill_ids == ["part_origin"] and facts["검토 건이 만든 부품 수"] == 1
    assert "속성별 근거 요약" in facts and "HB-0830" not in origin.model_dump_json()


# ---------------------------------------------------------------- 협력사 단가(KAN-supplier-price Step 5): supplies


def put_supplies(api: Api, rows: list[tuple[str, str, str, str]]) -> None:
    """메모리 제품 저장소 master에 (협력사, 품번, 단가, 통화)를 직접 둔다(쓰기 경로 시험은 test_supplies_memory가 한다)."""
    for supplier, part_no, price, currency in rows:
        api.services.ctx.products.master.supplies[(supplier, part_no)] = {"unit_price": price, "currency": currency, "source": "document", "review_id": "R1"}


def test_supplies_reads_the_repo_prices_as_stored_strings_in_code_order(api: Api) -> None:
    from registry.chat.source import SupplyPage, SupplyRow

    put_supplies(api, [("SupplierB", SEED_PART, "0.9", "USD"), ("SupplierA", SEED_PART, "1200", "KRW"), ("SupplierA", "P-00000000002", "30.5", "KRW")])
    src = ApiChatReadSource(api.services)
    page = src.supplies(supplier=None, part_no=None, page=1, size=10)
    assert isinstance(page, SupplyPage) and (page.total, page.page, page.size) == (3, 1, 10)
    assert page.items == (SupplyRow("SupplierA", SEED_PART, "1200", "KRW"), SupplyRow("SupplierA", "P-00000000002", "30.5", "KRW"),
                          SupplyRow("SupplierB", SEED_PART, "0.9", "USD"))
    assert all(isinstance(r.unit_price, str) for r in page.items)  # float이 아니다
    assert [r.supplier for r in src.supplies(supplier="SupplierA", part_no=None, page=1, size=10).items] == ["SupplierA", "SupplierA"]
    assert [r.currency for r in src.supplies(supplier=None, part_no=SEED_PART, page=1, size=10).items] == ["KRW", "USD"]
    assert src.supplies(supplier="SupplierB", part_no="P-00000000002", page=1, size=10) == SupplyPage(items=(), total=0, page=1, size=10)


def test_supplies_pages_and_never_carries_origin_or_supplier_part_values(api: Api) -> None:
    put_supplies(api, [("SupplierA", f"P-{i:011d}", str(i), "KRW") for i in range(1, 6)])
    src = ApiChatReadSource(api.services)
    second = src.supplies(supplier=None, part_no=None, page=2, size=2)
    assert [r.part_no for r in second.items] == ["P-00000000003", "P-00000000004"] and second.total == 5
    assert src.supplies(supplier=None, part_no=None, page=4, size=2).items == ()
    assert set(vars(second.items[0])) == {"supplier", "part_no", "unit_price", "currency"}  # review_id·source·협력사 품번 값이 없다


@pytest.mark.parametrize("page, size", [(0, 10), (1, 0), (-1, 5), (PAGE_MAX + 1, 5)])
def test_supplies_rejects_a_bad_page(src: ApiChatReadSource, page: int, size: int) -> None:
    assert refused(lambda: src.supplies(supplier=None, part_no=None, page=page, size=size)).code == "INVALID_QUERY"


def test_supplies_with_a_malformed_stored_price_is_a_source_error_not_a_float(api: Api) -> None:
    put_supplies(api, [("SupplierA", SEED_PART, "1200", "KRW")])
    api.services.ctx.products.master.supplies[("SupplierA", SEED_PART)]["unit_price"] = 1200.0  # 저장 형식 위반(문자열이 아님)
    error = refused(lambda: ApiChatReadSource(api.services).supplies(supplier=None, part_no=None, page=1, size=10))
    assert error.code == "SOURCE_UNAVAILABLE" and "1200" not in str(error)


def test_supplier_prices_skill_runs_on_the_real_source(api: Api) -> None:
    """실제 읽기 통로(부품 상세·협력사 이름·단가)로 스킬을 돌려도 통화가 갈리고 협력사 품번 값이 새지 않는다."""
    from registry.chat.skills import build_default_registry
    from tests.chat_fakes import all_values, check_result, run_skill, skill_ctx

    put_supplies(api, [("SupplierA", SEED_PART, "1200", "KRW"), ("SupplierB", SEED_PART, "0.9", "USD")])
    result = run_skill(build_default_registry(), "supplier_prices", {"part_no": SEED_PART}, skill_ctx(ApiChatReadSource(api.services)))
    check_result(result)
    assert result.outcome == "found" and [t.title for t in result.tables] == ["KRW 단가", "USD 단가"]
    assert "HB-0830" not in " ".join(str(v) for v in all_values(result)) + "\n".join(result.detail)
    empty = run_skill(build_default_registry(), "supplier_prices", {"part_no": "P-00000000002"}, skill_ctx(ApiChatReadSource(api.services)))
    assert empty.outcome == "empty"
