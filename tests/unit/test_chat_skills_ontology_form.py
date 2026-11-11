"""ontology_schema·ontology_versions·ontology_proposals의 상세 양식 시험(KAN-130 S14)."""

from __future__ import annotations

import dataclasses
from typing import Any

from registry.chat.skills import build_default_registry
from tests.chat_fakes import FakeChatReadSource, check_result, demo_source, example, run_skill, skill_ctx
from tests.form_util import assert_detail_grounded, check_form, form_text

registry = build_default_registry()


def run(skill_id: str, args: dict[str, Any], source: FakeChatReadSource | None = None, **ctx_args: Any) -> Any:
    quote = ctx_args.pop("quote_max_chars", None)
    result = run_skill(registry, skill_id, args, dataclasses.replace(skill_ctx(source or demo_source(), **ctx_args), quote_max_chars=quote))
    check_result(result)
    return result


def facts(result: Any) -> dict[str, Any]:
    return {f.label: f.value.value for f in result.facts}


# ---------------------------------------------------------------- ontology_schema


def test_schema_overview_form() -> None:
    result = run("ontology_schema", {})
    check_form(result)
    assert_detail_grounded(result, "스키마 구조 보여줘")
    assert result.detail == [
        "■ 버전 0.3.0\n• 클래스 3개(리프 1개)\n• 속성 2개\n• 개념 1개(개념 체계 1개)\n• 규칙 1개\n• 단위 1개\n• 표기 2개",
        "■ 클래스\n기계 부품 > 볼트 > 육각볼트",
        "■ 개념 체계 (1개)\nMaterial\n개념 1개 · 선택 가능 1개"]
    assert form_text(result).startswith("온톨로지 0.3.0 버전에는 클래스 3개, 속성 2개가 있어요.\n\n■ 버전 0.3.0\n")


def test_schema_overview_cuts_leaf_paths_and_schemes() -> None:
    schema = example("OntologySchemaView.small")
    leaf = schema.classes[2]
    leaves = [leaf.model_copy(update={"code": f"L{i}", "label": f"잎{i}"}) for i in range(1, 5)]
    base = schema.concepts[0]
    concepts = [base.model_copy(update={"scheme": f"S{i}", "code": f"C{i}"}) for i in range(1, 4)]
    patched = schema.model_copy(update={"classes": [*schema.classes[:2], *leaves], "concepts": concepts})
    source = demo_source(schemas={patched.version: patched})
    result = run("ontology_schema", {}, source, max_rows=4)  # 표 첫 4행(상위 둘 + 잎 둘)만 보인다
    check_form(result)
    assert_detail_grounded(result)
    assert result.detail[1].splitlines()[-3:] == ["기계 부품 > 볼트 > 잎1", "기계 부품 > 볼트 > 잎2", "외 2건"]
    f = facts(result)
    assert (f["리프 클래스 수"], f["보인 리프 클래스 수"]) == (4, 2)
    many = run("ontology_schema", {}, source)
    assert len([ln for ln in many.detail[1].splitlines() if ln.startswith("기계 부품")]) == 4


def test_schema_class_form_lists_properties_with_required_unit_and_range() -> None:
    result = run("ontology_schema", {"class_code": "HexBolt"})
    check_form(result)
    assert_detail_grounded(result, "볼트 클래스 속성 알려줘")
    assert result.detail == [
        "■ 육각볼트 (HexBolt)\n기계 부품 > 볼트 > 육각볼트\n버전 0.3.0 · 깊이 2 · 리프 클래스\n• 정의: 머리가 육각인 볼트\n"
        "• 핵심 속성: 나사 규격(threadSize), 길이(length)\n• 구분 속성: headShape",
        "■ 속성 (2개)\nlength\n길이 · 수치 · mm · 필수 · 최소 1 · 최대 300 · 핵심 속성\nthreadSize\n나사 규격 · 문자열 · 필수 · 핵심 속성"]


def test_schema_class_form_cuts_properties_at_the_table_rows() -> None:
    result = run("ontology_schema", {"class_code": "HexBolt"}, max_rows=1)
    check_form(result)
    assert_detail_grounded(result)
    assert result.detail[1].splitlines() == ["■ 속성 (2개)", "length", "길이 · 수치 · mm · 필수 · 최소 1 · 최대 300 · 핵심 속성", "외 1건"]
    assert (facts(result)["속성 수"], facts(result)["보인 속성 수"]) == (2, 1)


def test_schema_form_neutralises_untrusted_text_in_definitions() -> None:
    schema = example("OntologySchemaView.small")
    cls = schema.classes[2].model_copy(update={"definition": "머리가 육각\n■ 가짜 제목\n• 가짜 글머리 " + "길게" * 300})
    patched = schema.model_copy(update={"classes": [*schema.classes[:2], cls]})
    result = run("ontology_schema", {"class_code": "HexBolt"}, demo_source(schemas={patched.version: patched}), quote_max_chars=40)
    check_form(result)
    line = next(ln for ln in result.detail[0].splitlines() if ln.startswith("• 정의"))
    assert line.startswith("• 정의: 머리가 육각 ■ 가짜 제목") and line.endswith("…") and len(line) <= 60


def test_schema_form_is_absent_unless_found() -> None:
    assert run("ontology_schema", {"class_code": "Washer"}).detail == []
    assert run("ontology_schema", {"version": "9.9.9"}).detail == []


# ---------------------------------------------------------------- ontology_versions


def test_versions_list_form() -> None:
    result = run("ontology_versions", {})
    check_form(result)
    assert_detail_grounded(result, "온톨로지 버전 알려줘")
    assert result.detail == ["■ 현재 버전\n0.4.0\n적용 11-01 10:00",
                             "■ 버전 이력 (2건)\n0.4.0\n적용 11-01 10:00 · 이전 버전 0.3.0\n0.3.0\n적용 11-01 10:00"]


def test_versions_list_cuts_to_the_list_limit_on_the_first_page() -> None:
    base = example("OntologyVersionPage.two_versions").items[1]
    many = [base.model_copy(update={"version": f"0.{i}.0", "current": False, "previous_version": None}) for i in range(1, 13)]
    result = run("ontology_versions", {}, demo_source(versions=many))
    check_form(result)
    assert_detail_grounded(result)
    assert result.detail[0].splitlines()[:3] == ["■ 버전 이력 (12건)", "0.1.0", "적용 11-01 10:00"]
    assert result.detail[0].splitlines()[-1] == "외 2건" and len(result.detail) == 1  # 현재 버전이 없으면 그 섹션도 없다
    assert (facts(result)["기록된 버전 수"], facts(result)["보인 버전 수"]) == (12, 10)


def test_version_form_shows_head_counts_and_applied_proposals() -> None:
    result = run("ontology_versions", {"version": "0.4.0"})
    check_form(result)
    assert_detail_grounded(result, "0.4.0 버전 알려줘")
    assert result.detail == [
        "■ 버전 0.4.0\n• 현재 버전이에요.\n• 적용 시각: 11-01 10:00\n• 이전 버전: 0.3.0",
        "■ 구성\n• 클래스 7개(리프 3개)\n• 속성 9개\n• 개념 8개(개념 체계 2개)\n• 규칙 2개\n• 단위 4개\n• 표기 18개",
        "■ 이 버전에 반영된 제안 (1건)\nHexNut\n새 코드 Class:HexNut, Class:Nut · 검토 번호 rv-0008 · 이 버전에서 처음 생겼어요"]


def test_version_form_for_an_unreadable_snapshot_has_no_counts() -> None:
    view = example("OntologyVersionView.unreadable")
    source = demo_source(version_views={view.summary.version: view})
    result = run("ontology_versions", {"version": view.summary.version}, source)
    check_form(result)
    assert_detail_grounded(result)
    assert all(not block.startswith("■ 구성") for block in result.detail)
    assert any("스냅샷을 읽지 못했어요" in block for block in result.detail)


def test_versions_form_is_absent_when_empty() -> None:
    assert run("ontology_versions", {}, demo_source(versions=[])).detail == []
    assert run("ontology_versions", {"version": "9.9.9"}).detail == []


# ---------------------------------------------------------------- ontology_proposals


def test_proposals_form_lists_status_class_code_requester_and_time() -> None:
    result = run("ontology_proposals", {})
    check_form(result)
    assert_detail_grounded(result, "온톨로지 제안 목록 알려줘")
    assert result.detail == [
        "■ 제안 (2건)\nrv-0012\n판단 대기 · 대상 클래스 SpringPin · 기준 버전 0.3.0 · lee · 11-02 02:00\n"
        "rv-0008\n등록 승인 · 반영 대기 · 대상 클래스 HexNut · 기준 버전 0.3.0 · kim · 11-01 10:00"]


def test_proposals_form_never_carries_proposal_wording_before_it_is_applied() -> None:
    """제안 문장(대상 이름·라벨·정의)은 반영 전에는 양식에 싣지 않는다(원칙 16)."""
    source = demo_source()
    labels = [p.target_label for p in source.proposal_summaries if p.target_label]
    assert labels
    result = run("ontology_proposals", {}, source)
    text = "\n".join(result.detail)
    assert not any(label in text for label in labels)


def test_proposals_form_cuts_to_the_list_limit() -> None:
    base = example("OntologyProposalPage.default").items[0]
    many = [base.model_copy(update={"proposal_id": f"01JBX3K7Q2M4V8N6R1T5Y9W{i:03d}", "review_no": f"rv-{i:04d}"}) for i in range(1, 14)]
    result = run("ontology_proposals", {}, demo_source(proposals=many))
    check_form(result)
    assert_detail_grounded(result)
    assert result.detail[0].splitlines()[0] == "■ 제안 (13건)" and result.detail[0].splitlines()[-1] == "외 3건"
    assert (facts(result)["조건에 맞는 제안 수"], facts(result)["보인 제안 수"]) == (13, 10)


def test_proposals_form_is_absent_when_empty() -> None:
    assert run("ontology_proposals", {"status": "applied"}).detail == []
