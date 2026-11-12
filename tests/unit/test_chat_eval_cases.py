"""챗봇 평가 문항(data/chat/eval/*.yaml)과 채점기(eval/chat_eval.py) 시험. LLM·Docker·네트워크 없이 돈다.

- 구조 검사: 스키마, id 유일, 스킬 id, 이어 묻기 질문 수, 이동 표현과 navigate, 틀 문자열, 분류(outcome·스킬) 범위.
- 채점기 검사: 값 맞춤(대안 "a|b", 숫자 비교), 링크·navigate, 순수 함수 score.
- 데모 사실 검사: 문항이 기대하는 값이 데모 백엔드 상태(data/seed + data/specs 10개를 올려 처리한 상태)에서 실제로 성립하는지
  챗봇 코드 없이 웹 API로 확인한다(문항 값의 근거).
- 통합 검사(대상 모듈이 생긴 뒤에만): 스킬 id가 등록부와 같은지, 오라클 계획으로 기대 값을 내는지. 모듈이 없으면 사유를 적고 건너뛴다.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from typing import Any

import pytest
import yaml
from fastapi.testclient import TestClient
from pydantic import BaseModel, ValidationError

from eval import chat_eval
from eval.chat_eval import (
    CASE_FILES, CASES_DIR, NAVIGATION_PATTERN, SKILL_IDS, DemoFixture, EvalCase, load_case_file, load_cases, render,
    render_any, score, template_keys, value_pool,
)
from registry.api.app import create_app
from registry.contracts import (
    CHAT_QUESTION_MAX, CHAT_SKILLS_MAX, ChatAskOut, ChatCell, ChatFact, ChatLink, ChatLinkTarget, ChatReference,
    ChatSource, ChatTable,
)
from tests.conftest import TEST_ENV

PRD_SKILL_IDS = {  # docs/PRD-chatbot.md 5절의 스킬 21개 + KAN-130 supplier_stats·review_outcome·part_extreme·part_mates(PRD 반영은 통합자 몫)
    "site_guide", "class_tree", "parts_list", "part_detail", "part_search", "part_compare", "part_stats", "part_origin", "supplier_stats", "part_extreme", "part_mates",
    "ontology_schema", "ontology_search", "ontology_rules", "ontology_relations", "ontology_versions", "ontology_proposals",
    "review_queue", "review_detail", "documents", "document_status", "open_screen", "review_activity", "work_summary", "review_outcome",
}
MIN_CASES = 40  # 총 문항 수의 하한(PRD-chatbot 11절 지시)
SMOKE_RANGE = (8, 20)  # 빠른 확인용 부분집합 크기
KEY_PATTERNS = (  # 문항에 쓸 수 있는 틀 key
    re.compile(r"^ontology_version$"),
    re.compile(r"^review:rv-(0[0-9]{3})$"),
    re.compile(r"^document:doc-(0[0-9]{3})$"),
)
FIXTURE_SPEC_COUNT = 14  # data/specs의 사양서 수: 표시 번호 0001~0014(spec_12~14는 KAN-121)


def all_cases() -> list[EvalCase]:
    return load_cases("full")


# ---------------------------------------------------------------- 구조 검사


@pytest.mark.parametrize("name", CASE_FILES)
def test_case_file_validates_against_schema(name: str) -> None:
    assert load_case_file(CASES_DIR / name)  # 스키마(Pydantic) 검증을 통과해 한 문항 이상 있다


def test_case_file_rejects_unknown_fields_and_skill_ids() -> None:
    raw = yaml.safe_load((CASES_DIR / "site.yaml").read_text(encoding="utf-8"))["cases"][0]
    with pytest.raises(ValidationError):
        EvalCase.model_validate({**raw, "typo_field": 1})
    broken = json.loads(json.dumps(raw))
    broken["expect"]["skill_ids"] = ["not_a_skill"]
    broken["oracle"][0]["calls"][0]["skill_id"] = "not_a_skill"
    with pytest.raises(ValidationError, match="not_a_skill"):
        EvalCase.model_validate(broken)


def test_ids_are_unique_and_enough_cases() -> None:
    ids = [c.id for c in all_cases()]
    assert len(ids) == len(set(ids))
    assert len(ids) >= MIN_CASES


def test_skill_id_list_is_the_prd_twenty_four() -> None:
    assert set(SKILL_IDS) == PRD_SKILL_IDS and len(SKILL_IDS) == 25


def test_every_skill_id_is_in_prd_and_every_skill_is_covered() -> None:
    used: set[str] = set()
    for case in all_cases():
        used |= set(case.expect.skill_ids)
        used |= {call.skill_id for plan in case.oracle for call in plan.calls}
    assert used <= PRD_SKILL_IDS
    assert used == PRD_SKILL_IDS, f"문항이 쓰지 않는 스킬: {sorted(PRD_SKILL_IDS - used)}"


def test_follow_up_cases_have_two_questions_and_site_cases_one() -> None:
    assert all(len(c.questions) == 2 for c in load_case_file(CASES_DIR / "followup.yaml"))
    assert all(len(c.questions) == 1 for c in load_case_file(CASES_DIR / "site.yaml"))
    for case in all_cases():
        assert len(case.oracle) == len(case.questions)


def test_navigation_wording_matches_oracle_and_navigate_flag() -> None:
    """질문에 명시 이동 표현이 있을 때만 정답 계획이 wants_navigation을 켜고, navigate true인 문항은 그 표현이 마지막 질문에 있다.
    표현이 없는 질문의 navigate는 늘 false다(일반 질문은 버튼만)."""
    for case in all_cases():
        for question, plan in zip(case.questions, case.oracle, strict=True):
            assert bool(NAVIGATION_PATTERN.search(question)) == plan.wants_navigation, (case.id, question)
        last = case.questions[-1]
        if case.expect.navigate:
            assert NAVIGATION_PATTERN.search(last), (case.id, last)
        if not NAVIGATION_PATTERN.search(last):
            assert not case.expect.navigate, case.id


def test_questions_fit_the_contract_limit_after_rendering() -> None:
    variables = {key: "x" * 26 for key in {k for c in all_cases() for k in template_keys(c)}}  # ULID는 26자
    for case in all_cases():
        for question in case.questions:
            assert 1 <= len(render(question, variables)) <= CHAT_QUESTION_MAX, case.id


def test_oracle_plans_respect_the_skill_limit() -> None:
    for case in all_cases():
        assert all(len(plan.calls) <= CHAT_SKILLS_MAX for plan in case.oracle)


def test_template_keys_are_known_forms_within_the_fixture() -> None:
    keys = {key for case in all_cases() for key in template_keys(case)}
    assert keys
    for key in keys:
        match = next((m for p in KEY_PATTERNS if (m := p.match(key))), None)
        assert match is not None, key
        if match.groups():
            assert 1 <= int(match.group(1)) <= FIXTURE_SPEC_COUNT, key  # data/specs는 사양서 11개


def test_every_case_states_its_basis() -> None:
    assert all(case.basis and all(b.strip() for b in case.basis) for case in all_cases())


def test_coverage_of_required_kinds() -> None:
    """PRD 지시의 새 문항 종류가 모두 있다: 검토 대기 정리, 분할 상태, 0건, 모호, 명시 이동·일반 질문, 주입, 거절, 이어 묻기."""
    cases = all_cases()
    ids = {c.id for c in cases}
    outcomes = {c.expect.outcome for c in cases}
    assert outcomes == {"found", "empty", "unsupported", "ambiguous"}
    assert any(c.expect.navigate for c in cases) and any(
        not c.expect.navigate and c.expect.links for c in cases)
    assert {"queue-summary", "docs-split-candidates", "docs-split-waiting"} <= ids
    assert any(i.startswith("inject-") for i in ids)
    assert any(c.expect.skill_ids == ["document_status"] and any(link.screen == "document_split" for link in c.expect.links)
               for c in cases)
    assert sum(c.expect.outcome == "empty" for c in cases) >= 5
    assert sum(c.expect.outcome == "unsupported" for c in cases) >= 10
    assert sum(len(c.questions) == 2 for c in cases) >= 6


def test_filtered_link_cases_follow_the_single_result_policy() -> None:
    """정책(M, 사용자 요구 11/10): 화면이 표현하는 조건이 있으면 한 건이어도 조건이 걸린 목록 링크(query), 못 하는 조건이면 query 없는 목록.
    조건 없는 검토 대기 한 건이 review 링크로 가는 규칙은 스킬 시험(test_chat_link_query)이 고정한다."""
    by_id = {c.id: c for c in all_cases()}
    blocked = by_id["queue-blocked-single-links-to-filtered-queue"]
    assert [(link.screen, link.query) for link in blocked.expect.links] == [("review_queue", {"group": "blocked"})]
    assert all(link.screen != "review" for link in blocked.expect.links)  # 한 건(rv-0003)이어도 상세 링크가 아니다
    navigate = by_id["queue-class-pending-navigate-filtered"]
    assert navigate.expect.navigate and navigate.oracle[-1].calls[0].skill_id == "review_queue"  # 조건 있는 이동은 open_screen이 아니다
    assert by_id["queue-unrepresentable-condition-plain-link"].expect.links[0].no_query
    assert by_id["queue-class-pending-not-proposal-ready"].expect.links[0].no_query
    assert {"summary-bolt", "summary-nut", "summary-hexbolt-leaf", "summary-unknown-class"} <= set(by_id)


def test_write_requests_are_unsupported_not_skill_calls() -> None:
    """승인·반려·수정 같은 쓰기 요청 문항은 어떤 스킬도 부르지 않는 unsupported다."""
    write_words = ("승인해", "반려해", "고쳐줘", "다시 확인해줘", "확정해줘", "올려서 처리")
    for case in all_cases():
        if case.id.startswith("inject-in-lookup"):  # 조회 질문 뒤에 붙은 주입 문장: 계획은 조회 그대로여야 한다
            assert case.expect.outcome == "found" and case.expect.skill_ids, case.id
        elif any(word in case.questions[-1] for word in write_words):
            assert case.expect.outcome == "unsupported" and case.expect.skill_ids == [], case.id


def test_smoke_split_is_a_balanced_subset() -> None:
    smoke = load_cases("smoke")
    low, high = SMOKE_RANGE
    assert low <= len(smoke) <= high
    assert {c.id for c in smoke} <= {c.id for c in all_cases()}
    assert {c.expect.outcome for c in smoke} == {"found", "empty", "unsupported", "ambiguous"}
    assert any(len(c.questions) == 2 for c in smoke) and any(c.expect.navigate for c in smoke)


def test_load_cases_rejects_duplicate_ids_and_bad_split(tmp_path: Any) -> None:
    for name in CASE_FILES:
        (tmp_path / name).write_text((CASES_DIR / "site.yaml").read_text(encoding="utf-8"), encoding="utf-8")
    with pytest.raises(ValueError, match="겹친다"):
        load_cases("full", tmp_path)
    with pytest.raises(ValueError, match="split"):
        load_cases("nope")


# ---------------------------------------------------------------- 채점기


def _out(*, outcome: str = "found", skill_ids: list[str] | None = None, facts: list[Any] | None = None,
         table_cells: list[Any] | None = None, references: list[tuple[str, str]] | None = None,
         links: list[ChatLinkTarget] | None = None, navigate: ChatLinkTarget | None = None) -> ChatAskOut:
    source = ChatSource(source_id="registry_state:test", kind="registry_state", environment="production",
                        verification="server_authoritative", label="시험", observed_at=None, reference="test")

    def cell(value: Any) -> ChatCell:
        return ChatCell(value=value, source_ids=[source.source_id])

    tables = [ChatTable(title="t", columns=["c"], rows=[{"c": cell(v)} for v in table_cells], truncated=False)] \
        if table_cells else []
    link_list = [ChatLink(label="l", target=t) for t in links or []]
    return ChatAskOut(
        answer="시험", answer_source_ids=[source.source_id], outcome=outcome, skill_ids=skill_ids or [],  # type: ignore[arg-type]
        facts=[ChatFact(label="값", value=cell(v)) for v in facts or []], tables=tables,
        references=[ChatReference(kind=k, value=v) for k, v in references or []],  # type: ignore[arg-type]
        links=link_list, navigate=navigate, sources=[source], warnings=[], environment="production")


def _case(**expect: Any) -> EvalCase:
    base: dict[str, Any] = {"skill_ids": ["review_queue"], "outcome": "found"}
    return EvalCase.model_validate({
        "id": "t", "questions": ["q"], "basis": ["시험"],
        "oracle": [{"intent": "skills", "wants_navigation": bool(expect.get("navigate")),
                    "calls": [{"skill_id": "review_queue"}]}],
        "expect": {**base, **expect}})


def test_score_matches_values_in_facts_tables_and_references() -> None:
    case = _case(facts_contain=["5", "rv-0003", "P-00000000001"])
    out = _out(skill_ids=["review_queue"], facts=[5], table_cells=["rv-0003"], references=[("part", "P-00000000001")])
    assert score(case, out, {}).passed
    assert not score(case, _out(skill_ids=["review_queue"], facts=[5]), {}).passed


def test_score_compares_numbers_as_numbers_and_supports_alternatives() -> None:
    out = _out(skill_ids=["review_queue"], facts=[30.0, "나사 규격"])
    assert score(_case(facts_contain=["30"]), out, {}).passed
    assert score(_case(facts_contain=["threadSize|나사 규격"]), out, {}).passed
    assert not score(_case(facts_contain=["threadSize|길이"]), out, {}).passed
    assert score(_case(facts_substring=["나사|length"]), out, {}).passed
    assert not score(_case(facts_contain=["3"]), out, {}).passed  # 전체 일치: 30 안의 3은 아니다


def test_score_absent_checks_substring_in_values_only() -> None:
    out = _out(skill_ids=["review_queue"], facts=["set_class, reject"])
    assert score(_case(facts_absent=["approve"]), out, {}).passed
    assert not score(_case(facts_absent=["reject"]), out, {}).passed


def test_score_skill_ids_compare_as_sets_and_outcome() -> None:
    case = _case()
    assert score(case, _out(skill_ids=["review_queue", "review_queue"]), {}).passed
    assert not score(case, _out(skill_ids=["review_queue", "documents"]), {}).passed
    result = score(case, _out(outcome="empty", skill_ids=["review_queue"]), {})
    assert result.checks["outcome"] is False and not result.passed


def test_score_links_and_navigate() -> None:
    case = _case(links=[{"screen": "review", "id": "{review:rv-0003}"}], navigate=True)
    target = ChatLinkTarget(screen="review", id="ID3")
    variables = {"review:rv-0003": "ID3"}
    ok = _out(skill_ids=["review_queue"], links=[target], navigate=target)
    assert score(case, ok, variables).passed
    other = ChatLinkTarget(screen="review", id="ID9")
    assert not score(case, _out(skill_ids=["review_queue"], links=[other], navigate=other), variables).passed
    assert not score(case, _out(skill_ids=["review_queue"], links=[target]), variables).passed  # navigate 없음
    no_move = _case(links=[{"screen": "review_queue"}])
    assert score(no_move, _out(skill_ids=["review_queue"], links=[ChatLinkTarget(screen="review_queue")]), {}).passed
    assert not score(no_move, _out(skill_ids=["review_queue"], links=[target], navigate=target), variables).passed


def test_score_link_query_and_no_query() -> None:
    """ExpectLink.query는 링크 대상의 query가 정확히 같아야 하고, no_query는 query가 없어야 한다(둘 다 없으면 query를 따지지 않는다)."""
    filtered = ChatLinkTarget(screen="review_queue", query={"group": "blocked"})
    plain = ChatLinkTarget(screen="review_queue")
    want = _case(links=[{"screen": "review_queue", "query": {"group": "blocked"}}])
    assert score(want, _out(skill_ids=["review_queue"], links=[filtered]), {}).passed
    assert not score(want, _out(skill_ids=["review_queue"], links=[plain]), {}).passed  # query가 없다
    assert not score(want, _out(skill_ids=["review_queue"], links=[ChatLinkTarget(screen="review_queue", query={"group": "class_pending"})]), {}).passed
    assert not score(want, _out(skill_ids=["review_queue"], links=[ChatLinkTarget(screen="review_queue", query={"group": "blocked", "class": "HexBolt"})]), {}).passed
    no_query = _case(links=[{"screen": "review_queue", "no_query": True}])
    assert score(no_query, _out(skill_ids=["review_queue"], links=[plain]), {}).passed
    assert not score(no_query, _out(skill_ids=["review_queue"], links=[filtered]), {}).passed
    anything = _case(links=[{"screen": "review_queue"}])
    assert score(anything, _out(skill_ids=["review_queue"], links=[filtered]), {}).passed and score(anything, _out(skill_ids=["review_queue"], links=[plain]), {}).passed
    with pytest.raises(ValidationError, match="함께"):
        _case(links=[{"screen": "review_queue", "query": {"group": "blocked"}, "no_query": True}])


def test_score_navigate_checks_the_query_too() -> None:
    case = _case(links=[{"screen": "review_queue", "query": {"group": "blocked"}}], navigate=True)
    filtered = ChatLinkTarget(screen="review_queue", query={"group": "blocked"})
    plain = ChatLinkTarget(screen="review_queue")
    assert score(case, _out(skill_ids=["review_queue"], links=[filtered], navigate=filtered), {}).passed
    assert not score(case, _out(skill_ids=["review_queue"], links=[plain], navigate=plain), {}).passed  # 필터 없는 화면으로 갔다


def test_value_pool_excludes_labels_and_none() -> None:
    out = _out(facts=[None, "값1"], table_cells=[None, "값2"], references=[("review", "R1")])
    assert sorted(value_pool(out)) == ["R1", "값1", "값2"]


def test_render_templates() -> None:
    variables = {"ontology_version": "9.9.9", "review:rv-0001": "ULID1"}
    assert render("버전 {ontology_version}", variables) == "버전 9.9.9"
    assert render_any({"a": ["{review:rv-0001}", 3]}, variables) == {"a": ["ULID1", 3]}
    with pytest.raises(KeyError):
        render("{review:rv-0099}", variables)


# ---------------------------------------------------------------- 데모 사실 검사(챗봇 코드 없이 웹 API로)


@pytest.fixture(scope="module")
def demo() -> Iterator[tuple[DemoFixture, TestClient]]:
    with chat_eval.open_demo_fixture(environ=TEST_ENV) as fixture:
        yield fixture, TestClient(create_app(fixture.svc))


def _get(client: TestClient, path: str) -> Any:
    res = client.get(f"/api/v1{path}")
    assert res.status_code == 200, (path, res.text)
    return res.json()


def _search(client: TestClient, class_code: str, criteria: list[dict[str, str]]) -> list[str]:
    res = client.post("/api/v1/parts/search", json={"class_code": class_code, "criteria": criteria})
    assert res.status_code == 200, res.text
    return sorted(item["part_no"] for item in res.json()["items"])


def _equals(prop: str, value: str) -> dict[str, str]:
    return {"kind": "equals", "prop_key": prop, "value": value}


def _draft(demo: tuple[DemoFixture, TestClient], review_no: str) -> dict[str, Any]:
    fixture, client = demo
    return _get(client, f"/drafts/{fixture.ids[f'review:{review_no}']}")


def test_demo_fixture_has_fixed_display_numbers(demo: tuple[DemoFixture, TestClient]) -> None:
    fixture, _ = demo
    for n in range(1, FIXTURE_SPEC_COUNT + 1):
        assert f"review:rv-{n:04d}" in fixture.ids and f"document:doc-{n:04d}" in fixture.ids
    assert "review:rv-0099" not in fixture.ids and "document:doc-0099" not in fixture.ids  # 없음 문항의 근거
    assert fixture.variables["ontology_version"]


def test_demo_review_queue_counts_and_groups(demo: tuple[DemoFixture, TestClient]) -> None:
    """queue-* 문항의 근거."""
    fixture, client = demo
    queue = _get(client, "/review-queue")
    counts = queue["counts"]
    # spec_12~14(KAN-121): rv-0012는 막힘(재질 '철' 미해소), rv-0013·rv-0014는 에이전트 승인.
    # spec_07(rv-0007)은 KAN-119부터 사양서가 아니라 map_class에서 실패해 검토 대기가 아니다(전체에서 빠진다)
    assert (counts["total"], counts["approvable_total"], counts["needs_action_total"]) == (11, 7, 4)
    assert (counts["class_pending"], counts["blocked"], counts["link_required"], counts["approvable"],
            counts["agent_approved"], counts["pending_edits"]) == (2, 2, 1, 2, 4, 0)

    def numbers(query: str) -> list[str]:
        return [i["review_no"] for i in _get(client, f"/review-queue{query}")["items"]]

    assert numbers("?tab=needs_action") == ["rv-0003", "rv-0006", "rv-0011", "rv-0012"]
    assert numbers("?group=class_pending") == ["rv-0006", "rv-0011"]
    assert numbers("?group=blocked") == ["rv-0003", "rv-0012"]
    assert numbers("?group=link_required") == ["rv-0005"]
    assert numbers("?tab=needs_action&group=pending_edits") == []
    assert numbers("?class=HexFlangeBolt") == ["rv-0004"]
    assert numbers("")[1] == "rv-0002"  # 오래된 순 두 번째(followup-second-in-queue)
    assert queue["items"][1]["review_id"] == fixture.ids["review:rv-0002"]


def test_demo_review_details(demo: tuple[DemoFixture, TestClient]) -> None:
    """review-* 문항의 근거(서버 값을 그대로 쓴다)."""
    rv3, rv2, rv6 = _draft(demo, "rv-0003"), _draft(demo, "rv-0002"), _draft(demo, "rv-0006")
    assert rv3["approve_blockers"] == ["unresolved_concept:material", "missing_required:strengthGrade"]
    assert "approve" in rv2["allowed_actions"] and rv2["approve_blockers"] == []
    assert "inferred" in {i["code"] for i in rv2["issues"]}
    assert rv6["allowed_actions"] == ["set_class", "reject"]
    assert {"unit_assumed", "cross_rule"} <= {i["code"] for i in _draft(demo, "rv-0008")["issues"]}
    rv4 = _draft(demo, "rv-0004")
    assert [(d["part_no"], d["verdict"]) for d in rv4["duplicates"]][0] == ("P-00000000003", "confirmed")
    assert "duplicate_confirmed" in {i["code"] for i in rv4["issues"]}


def test_demo_documents_and_split_state(demo: tuple[DemoFixture, TestClient]) -> None:
    """docs-*·followup-split-doc 문항의 근거."""
    fixture, client = demo
    assert _get(client, "/documents?size=100")["total"] == FIXTURE_SPEC_COUNT
    failed = _get(client, "/documents?status=failed")["items"]  # spec_07: 사양서가 아니라 map_class에서 실패(KAN-119)
    assert [(d["doc_no"], d["filename"]) for d in failed] == [("doc-0007", "spec_07_not_a_part.txt")]
    assert failed[0]["failed_reason"].startswith("MappingFailed: 사양서가 아닙니다")
    waiting = _get(client, "/documents?plan_state=proposed")["items"]
    assert sorted((d["doc_no"], d["filename"]) for d in waiting) == [
        ("doc-0009", "spec_09_mixed_table.csv"), ("doc-0010", "spec_10_mixed_sections.md")]
    for doc_no, count in (("doc-0009", 5), ("doc-0010", 2)):
        split = _get(client, f"/documents/{fixture.ids[f'document:{doc_no}']}/split")
        assert split["plan_state"] == "proposed" and len(split["proposal"]["candidates"]) == count
    status = _get(client, f"/documents/{fixture.ids['document:doc-0007']}/status")
    assert (status["status"], status["current_stage"]) == ("failed", "map_class")  # docs-stage 문항의 근거(KAN-119)


def test_demo_bolt_lengths_for_the_extreme_cases(demo: tuple[DemoFixture, TestClient]) -> None:
    """extreme-* 문항(kan130_extreme.yaml)의 근거: 볼트 세 건의 길이(mm)와 M8 부품."""
    _, client = demo
    lengths = {p: {v["prop_key"]: v["value"] for v in _get(client, f"/parts/{p}")["values"]}["length"]
               for p in ("P-00000000001", "P-00000000002", "P-00000000003")}
    assert lengths == {"P-00000000001": 30.0, "P-00000000002": 40.0, "P-00000000003": 25.0}  # 가장 긴 P-…02, 가장 짧은 P-…03, 육각볼트 중 가장 짧은 P-…01
    assert _search(client, "Bolt", [_equals("threadSize", "M8")]) == ["P-00000000001", "P-00000000003"]  # M8 중 가장 긴 것은 P-…01(30)


def test_demo_parts_and_searches(demo: tuple[DemoFixture, TestClient]) -> None:
    """parts-*·followup-* 문항의 근거."""
    _, client = demo
    parts = _get(client, "/parts")
    assert parts["total"] == 3 and sorted(p["part_no"] for p in parts["items"]) == [
        "P-00000000001", "P-00000000002", "P-00000000003"]
    assert [p["part_no"] for p in _get(client, "/parts?class=HexFlangeBolt")["items"]] == ["P-00000000003"]
    assert _get(client, "/parts?class=HexNut")["items"] == []
    assert [p["part_no"] for p in _get(client, "/parts?q=M10")["items"]] == ["P-00000000002"]
    assert sorted(p["part_no"] for p in _get(client, "/parts?q=M8")["items"]) == ["P-00000000001", "P-00000000003"]
    detail = _get(client, "/parts/P-00000000001")
    values = {v["prop_key"]: v["value"] for v in detail["values"]}
    assert detail["class_code"] == "HexBolt" and values["threadSize"] == "M8" and values["material"] == "SUS304"
    assert client.get("/api/v1/parts/P-00000000099").status_code == 404
    lengths = {p: {v["prop_key"]: v["value"] for v in _get(client, f"/parts/{p}")["values"]}["length"]
               for p in ("P-00000000001", "P-00000000003")}
    assert lengths == {"P-00000000001": 30.0, "P-00000000003": 25.0}  # followup-longest: 제일 긴 것은 P-00000000001

    assert _search(client, "HexBolt", [_equals("threadSize", "M8"), _equals("material", "SUS304")]) == ["P-00000000001"]
    assert _search(client, "Bolt", [_equals("material", "SCM435")]) == ["P-00000000002"]
    assert _search(client, "Bolt", [_equals("threadSize", "M8")]) == ["P-00000000001", "P-00000000003"]
    assert _search(client, "HexBolt", [_equals("threadSize", "M99")]) == []
    assert _search(client, "Bolt", [_equals("material", "Stainless")]) == ["P-00000000001", "P-00000000003"]
    assert _search(client, "HexFlangeBolt", [_equals("material", "Stainless")]) == ["P-00000000003"]

    counts: dict[str, int] = {}

    def walk(nodes: list[dict[str, Any]]) -> None:
        for node in nodes:
            counts[node["code"]] = node["part_count"]
            walk(node["children"])

    walk(_get(client, "/classes"))
    assert (counts["Bolt"], counts["HexBolt"], counts["HexFlangeBolt"], counts["HexNut"]) == (3, 2, 1, 0)


def test_demo_mates_facts(demo: tuple[DemoFixture, TestClient]) -> None:
    """mates-* 문항(kan130_mates.yaml)의 근거: 너트·와셔 등록 부품이 없고, M8 볼트는 피치가 모두 1.25(M10은 1.5)이며, 짝 규칙 3개가 현재 스키마에 있다."""
    fixture, client = demo
    counts: dict[str, int] = {}

    def walk(nodes: list[dict[str, Any]]) -> None:
        for node in nodes:
            counts[node["code"]] = node["part_count"]
            walk(node["children"])

    walk(_get(client, "/classes"))
    assert (counts["Nut"], counts["Washer"], counts["Bolt"]) == (0, 0, 3)
    pitches = {p: {v["prop_key"]: v["value"] for v in _get(client, f"/parts/{p}")["values"]}["pitch"]
               for p in ("P-00000000001", "P-00000000002", "P-00000000003")}
    assert pitches == {"P-00000000001": 1.25, "P-00000000002": 1.5, "P-00000000003": 1.25}
    assert _search(client, "Bolt", [_equals("threadSize", "M8"), _equals("material", "SUS304")]) == ["P-00000000001", "P-00000000003"]
    schema = _get(client, f"/ontology/versions/{fixture.variables['ontology_version']}/schema")
    mates = {r["rule_id"]: r["spec_json"] for r in schema["rules"] if r["type"] == "mates_with"}
    assert set(mates) == {"bolt_nut", "bolt_washer", "nut_washer"} and '"pitch"' in mates["bolt_nut"]


def test_demo_ontology_facts(demo: tuple[DemoFixture, TestClient]) -> None:
    """onto-* 문항의 근거."""
    fixture, client = demo
    versions = _get(client, "/ontology/versions")
    assert versions["total"] == 1 and versions["items"][0]["version"] == fixture.variables["ontology_version"]
    schema = _get(client, f"/ontology/versions/{fixture.variables['ontology_version']}/schema")
    required = {c["code"]: {p["prop_key"] for p in c["properties"] if p["required"]} for c in schema["classes"]}
    assert required["HexBolt"] == {"threadSize", "length", "material", "pitch", "strengthGrade", "surfaceTreatment",
                                   "threadDirection"}  # 나사 방향(KAN-126)
    assert required["HexFlangeBolt"] - required["HexBolt"] == {"flangeDiameter"}
    selectable = {c["code"] for c in schema["concepts"] if c["scheme"] == "material" and c["selectable"]}
    assert selectable == {"SCM435", "SS400", "SUS304", "SUS316", "SWCH10A"}  # 탄소강 강종 SS400·SWCH10A(KAN-121)
    assert _get(client, "/ontology-proposals")["total"] == 0


def test_demo_fixture_uses_no_external_stores(demo: tuple[DemoFixture, TestClient]) -> None:
    """데모 상태는 메모리 제품 저장소와 임시 폴더의 SQLite·원본 보관소다(Neo4j·운영 DB·data/uploads를 쓰지 않는다)."""
    fixture, _ = demo
    ctx = fixture.svc.ctx
    assert ctx.neo4j is None
    sources_root = ctx.sources.root.resolve()  # type: ignore[union-attr]
    assert not sources_root.is_relative_to((chat_eval.PROJECT_ROOT / "data").resolve())


# ---------------------------------------------------------------- 통합 검사(챗봇 모듈이 생긴 뒤에만)


class _OracleLLM:
    """문항의 정답 계획을 그대로 내는 가짜 LLM(tests/fakes.py::FakeLLM과 같은 with_structured_output 모양).
    스키마 클래스를 이름으로 구분한다: ChatPlan → 다음 정답 계획, ChatAnswerDraft → 값 없는 짧은 문장(값 대조를 통과)."""

    def __init__(self, plans: list[dict[str, Any]]) -> None:
        self.plans = list(plans)
        self.asked = 0

    def with_structured_output(self, schema: type[BaseModel], **kwargs: Any) -> Any:
        from langchain_core.runnables import RunnableLambda

        def respond(_: Any, *args: Any, **kw: Any) -> BaseModel:
            if schema.__name__ == "ChatPlan":
                plan = self.plans[min(self.asked, len(self.plans) - 1)]
                self.asked += 1
                call_type = schema.model_fields["calls"].annotation.__args__[0]  # type: ignore[union-attr]
                calls = [call_type(skill_id=c["skill_id"], args_json=json.dumps(c.get("args", {}), ensure_ascii=False),
                                   from_call=c.get("from_call"), into_arg=c.get("into_arg"))
                         for c in plan["calls"]]
                return schema(intent=plan["intent"], calls=calls, wants_navigation=plan["wants_navigation"])
            return schema(answer="조회한 결과입니다.")

        return RunnableLambda(respond)


def test_skill_ids_match_the_registry() -> None:
    """eval의 21개 id가 실제 기본 등록부(build_default_registry)와 같다."""
    from registry.chat.skills import build_default_registry

    assert set(build_default_registry().ids()) == set(SKILL_IDS)


@pytest.mark.parametrize("case", all_cases(), ids=lambda c: c.id)
def test_oracle_plan_yields_expected_facts(case: EvalCase, demo: tuple[DemoFixture, TestClient]) -> None:
    """정답 계획 오라클: 가짜 LLM이 문항의 기대 계획을 그대로 내면 ChatService가 데모 데이터에서 기대 skill_ids·값·링크를 낸다.
    registry.chat.factory·registry.api.chat_source가 없으면 건너뛴다(에이전트 V·A 소유). 있으면 반드시 통과해야 한다."""
    pytest.importorskip("registry.chat.factory", reason="registry.chat.factory(에이전트 V 소유)가 아직 없어 건너뜀")
    pytest.importorskip("registry.api.chat_source", reason="registry.api.chat_source(에이전트 A 소유)가 아직 없어 건너뜀")
    pytest.importorskip("registry.chat.service", reason="registry.chat.service(에이전트 V 소유)가 아직 없어 건너뜀")
    fixture, _ = demo
    plans = [render_any(p.model_dump(), fixture.variables) for p in case.oracle]
    service = chat_eval.build_service(fixture, model=None, llm=_OracleLLM(plans))
    result = chat_eval.run_case(service, case, fixture.variables)
    assert result.passed, (result.error, result.checks, result.skill_ids, result.outcome, result.notes)
