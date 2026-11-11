"""부품 스킬 4개(KAN-110, PRD-chatbot 5절): class_tree, parts_list, part_detail, part_search."""

from __future__ import annotations

from typing import Any

import pytest

from registry.chat.errors import ChatSourceError, SkillArgsInvalid
from registry.chat.form import CUT_NOTE
from registry.chat.settings import load_chat_settings
from registry.chat.skills import build_default_registry
from registry.contracts import (
    ClassNode, EqualsCriterionIn, PartSearchIn, PartSearchPage, PartSummary, PartSupplierRef, RangeCriterionIn, SearchPropertyView,
)
from tests.chat_fakes import FakeChatReadSource, all_values, check_result, demo_source, example, run_skill, skill_ctx
from tests.form_util import assert_detail_grounded, check_form, form_text
from tests.mates_util import MatesWorld, search_prop

registry = build_default_registry()


def run(skill_id: str, args: dict[str, Any], source: FakeChatReadSource | None = None, **ctx_args: Any):
    source = source or demo_source()
    result = run_skill(registry, skill_id, args, skill_ctx(source, **ctx_args))
    check_result(result)
    return result, source


def facts(result: Any) -> dict[str, Any]:
    return {f.label: f.value.value for f in result.facts}


def rows(result: Any, title: str) -> list[list[Any]]:
    table = next(t for t in result.tables if t.title == title)
    return [[row[c].value for c in table.columns] for row in table.rows]


def prop(key: str, label: str, datatype: str = "string", kinds: list[str] | None = None) -> SearchPropertyView:
    return SearchPropertyView(prop_key=key, label=label, datatype=datatype, canonical_unit="mm" if datatype == "decimal" else None,
                              kinds=kinds or (["equals", "range"] if datatype == "decimal" else ["equals"]), key=False, blocking=False,
                              partial=False, options=[])


# ---------------------------------------------------------------- class_tree


def test_class_tree_lists_the_whole_hierarchy_with_part_counts() -> None:
    result, source = run("class_tree", {})
    assert result.outcome == "found"
    assert facts(result) == {"클래스 수": 5, "리프 클래스 수": 2, "등록 부품 수": 3}
    assert rows(result, "클래스 계층")[0] == ["MechanicalPart", "기계 부품", "-", 0, "아니오", 3]
    assert rows(result, "클래스 계층")[-1][:2] == ["HexFlangeBolt", "육각플랜지볼트"]
    assert [link.target.screen for link in result.links] == ["parts"] and [n for n, _ in source.calls] == ["classes"]
    # 클래스 구조는 온톨로지, 부품 수는 부품 마스터 출처다
    assert {s.kind for s in result.sources} == {"ontology", "part_master"}
    assert next(f for f in result.facts if f.label == "등록 부품 수").value.source_ids == ["part_master:class_tree"]


def test_class_tree_subtree_by_code_or_label() -> None:
    by_code, _ = run("class_tree", {"class_code": "Bolt"})
    by_label, _ = run("class_tree", {"class_code": "볼트"})
    assert rows(by_code, "클래스 계층") == rows(by_label, "클래스 계층")
    assert [r[0] for r in rows(by_code, "클래스 계층")] == ["Bolt", "HexBolt", "HexFlangeBolt"]
    assert rows(by_code, "클래스 계층")[0][2:4] == ["Fastener", 2]  # 상위 코드와 깊이는 전체 트리 기준


def test_class_tree_unknown_class_is_empty_with_the_condition_echoed() -> None:
    result, _ = run("class_tree", {"class_code": "Washer"})
    assert result.outcome == "empty" and "Washer" in (result.reason or "") and not result.tables


def test_class_tree_same_label_is_ambiguous_with_candidates() -> None:
    twin = [ClassNode(code="A", label="같은이름", leaf=True, part_count=1, children=[]),
            ClassNode(code="B", label="같은이름", leaf=True, part_count=2, children=[])]
    result, _ = run("class_tree", {"class_code": "같은이름"}, FakeChatReadSource(classes=twin))
    assert result.outcome == "ambiguous" and [r[0] for r in rows(result, "후보 클래스")] == ["A", "B"]


def test_class_tree_without_classes_is_empty() -> None:
    result, _ = run("class_tree", {}, FakeChatReadSource())
    assert result.outcome == "empty" and "등록된 클래스가 없어요" in (result.reason or "")


# ---------------------------------------------------------------- parts_list


def test_parts_list_found_with_counts_refs_and_list_link() -> None:
    result, source = run("parts_list", {})
    assert result.outcome == "found" and facts(result) == {"조건에 맞는 등록 부품 수": 2, "현재 쪽": 1, "이 쪽에 표시한 부품 수": 2,
                                                       "육각볼트 이 쪽 부품 수": 1, "육각플랜지볼트 이 쪽 부품 수": 1}  # 뒤의 둘은 상세 양식의 분류별 건수(S12)
    assert [r[0] for r in rows(result, "등록 부품")] == ["P-00000000001", "P-00000000003"]
    assert [(r.kind, r.value) for r in result.references] == [("part", "P-00000000001"), ("part", "P-00000000003")]
    assert [(link.target.screen, link.target.id) for link in result.links] == [("parts", None)]
    assert source.called("parts") == [{"q": None, "class_code": None, "page": 1, "size": 20}]


def test_parts_list_resolves_class_label_to_code_for_the_server() -> None:
    result, source = run("parts_list", {"class_code": "육각플랜지볼트", "q": "M8", "page": 1})
    assert source.called("parts")[0]["class_code"] == "HexFlangeBolt" and source.called("parts")[0]["q"] == "M8"
    assert [r[0] for r in rows(result, "등록 부품")] == ["P-00000000003"]


def test_parts_list_single_part_links_to_its_detail() -> None:
    result, _ = run("parts_list", {"class_code": "HexFlangeBolt"})
    assert [(link.target.screen, link.target.id) for link in result.links] == [("part", "P-00000000003")]


def test_parts_list_zero_hits_is_empty_and_echoes_the_conditions() -> None:
    result, _ = run("parts_list", {"q": "M99", "class_code": "HexBolt"})
    assert result.outcome == "empty" and "검색어 'M99'" in (result.reason or "") and "클래스 'HexBolt'" in (result.reason or "")
    assert not result.facts and not result.references
    # 비어 있어도 (필터된) 목록 화면이 질문의 내용이라 링크를 낸다(KAN-130 S11)
    assert [(l.target.screen, l.target.query) for l in result.links] == [("parts", {"class": "HexBolt", "q": "M99"})] and result.exact_link is True


def test_parts_list_unknown_class_is_empty_and_does_not_query_parts() -> None:
    result, source = run("parts_list", {"class_code": "HexNut"})
    assert result.outcome == "empty" and "HexNut" in (result.reason or "") and source.called("parts") == []


def test_parts_list_page_beyond_the_end_is_empty_not_error() -> None:
    result, _ = run("parts_list", {"page": 5})
    assert result.outcome == "empty" and "5쪽" in (result.reason or "") and "전체 2건" in (result.reason or "")


def test_parts_list_marks_truncation_when_more_pages_exist() -> None:
    result, source = run("parts_list", {}, max_rows=1)
    assert source.called("parts")[0]["size"] == 1  # 한 쪽이 곧 한 표
    table = result.tables[0]
    assert len(table.rows) == 1 and table.truncated is True
    assert [w.code for w in result.warnings] == ["TRUNCATED_RESULT"]
    assert facts(result)["조건에 맞는 등록 부품 수"] == 2


def test_parts_list_asks_the_server_for_at_most_the_source_page_limit() -> None:
    _, source = run("parts_list", {}, max_rows=10_000)
    assert source.called("parts")[0]["size"] == 200


def test_parts_list_rejects_bad_arguments() -> None:
    for bad in ({"page": 0}, {"q": ""}, {"unknown": 1}, {"page": "x"}):
        with pytest.raises(SkillArgsInvalid):
            run_skill(registry, "parts_list", bad, skill_ctx())


# ---------------------------------------------------------------- part_detail


def test_part_detail_found_projects_values_and_links_by_part_no() -> None:
    result, _ = run("part_detail", {"part_no": "P-00000000001"})
    f = facts(result)
    assert f["품번"] == "P-00000000001" and f["클래스"].endswith("(HexBolt)") and f["분류 경로"] == "기계 부품 > 체결 부품 > 볼트 > 육각볼트"
    assert f["연결 문서 수"] == 1
    values = {r[0]: r[2] for r in rows(result, "속성 값")}
    assert values["threadSize"] == "M8" and values["material"] == "SUS304"
    assert [(link.target.screen, link.target.id) for link in result.links] == [("part", "P-00000000001")]
    assert ("document", example("PartView.p00000000001").documents[0].doc_id) in [(r.kind, r.value) for r in result.references]
    assert rows(result, "연결 문서")[0][0] == "doc-0003"  # 표시 번호는 값으로만 나간다


def test_part_detail_never_exposes_supplier_part_numbers() -> None:
    part = example("PartView.p00000000001")
    risky = part.model_copy(update={"supplier_parts": [
        PartSupplierRef(supplier="S1", supplier_name="가상협력사", supplier_part_no="SECRET-SUP-777", source="document"),
        PartSupplierRef(supplier="S2", supplier_name="다른협력사", supplier_part_no="SECRET-SUP-888", source="input")]})
    result, _ = run("part_detail", {"part_no": part.part_no}, demo_source(part_views={part.part_no: risky}))
    text = " ".join(str(v) for v in all_values(result))
    assert "SECRET-SUP" not in text  # 협력사 품번 값은 설정과 상관없이 싣지 않는다(협력사 이름은 skills.supplier_names가 켜져 있을 때만: 아래 시험)


def test_part_detail_not_found_is_empty_without_a_link() -> None:
    result, _ = run("part_detail", {"part_no": "P-00000000099"})
    assert result.outcome == "empty" and "P-00000000099" in (result.reason or "")
    assert not result.links and not result.references and not result.facts


def test_part_detail_requires_a_part_no() -> None:
    with pytest.raises(SkillArgsInvalid):
        run_skill(registry, "part_detail", {}, skill_ctx())
    with pytest.raises(SkillArgsInvalid):
        run_skill(registry, "part_detail", {"part_no": "x" * 65}, skill_ctx())


def test_part_detail_part_without_documents_has_no_document_table() -> None:
    part = example("PartView.p00000000001")
    bare = part.model_copy(update={"documents": []})
    result, _ = run("part_detail", {"part_no": part.part_no}, demo_source(part_views={part.part_no: bare}))
    assert [t.title for t in result.tables] == ["속성 값"] and facts(result)["연결 문서 수"] == 0


# ---------------------------------------------------------------- part_search


def sent_body(source: FakeChatReadSource) -> PartSearchIn:
    return source.called("search_parts")[0]["body"]


def test_part_search_converts_criteria_to_the_server_request() -> None:
    result, source = run("part_search", {"class_code": "육각볼트", "criteria": [
        {"property": "재질", "value": "SUS304"}, {"property": "length", "min": "25", "max": "35", "unit": "mm"}]},
        demo_source(search_properties={"HexBolt": [prop("material", "재질"), prop("length", "길이", "decimal")]}))
    body = sent_body(source)
    assert body.class_code == "HexBolt" and body.mode == "all" and body.page == 1 and body.size == 20
    first, second = body.criteria
    assert isinstance(first, EqualsCriterionIn) and (first.prop_key, first.value) == ("material", "SUS304")
    assert isinstance(second, RangeCriterionIn) and (second.prop_key, second.min, second.max) == ("length", "25 mm", "35 mm")
    assert result.outcome == "found"


def test_part_search_appends_the_unit_to_an_equals_value() -> None:
    _, source = run("part_search", {"class_code": "HexBolt", "criteria": [{"property": "LENGTH", "value": "30", "unit": "mm"}]},
                    demo_source(search_properties={"HexBolt": [prop("length", "길이", "decimal")]}))
    assert sent_body(source).criteria[0].value == "30 mm"  # 속성 코드는 대소문자를 무시하고 맞춘다


def test_part_search_found_reports_the_servers_interpretation() -> None:
    result, _ = run("part_search", {"class_code": "HexBolt", "criteria": [{"property": "material", "value": "Stainless"}]})
    f = facts(result)
    assert f["일치한 부품 수"] == 2 and f["검색 방식"] == "모든 조건 일치" and f["검색 클래스"] == "Bolt"
    page = example("PartSearchPage.bolt_m8_stainless")
    assert f"해석한 조건 1" in f and page.criteria[0].display in str(f["해석한 조건 1"])
    hits = rows(result, "검색 결과")
    assert [h[0] for h in hits] == ["P-00000000001", "P-00000000003"] and hits[0][3] == 1.0 and "일치" in hits[0][4]
    assert [link.target.screen for link in result.links] == ["parts"]
    assert [(r.kind, r.value) for r in result.references] == [("part", "P-00000000001"), ("part", "P-00000000003")]


def test_part_search_single_hit_links_to_the_part() -> None:
    page = example("PartSearchPage.bolt_m8_stainless")
    one = page.model_copy(update={"items": page.items[:1], "total": 1})
    result, _ = run("part_search", {"class_code": "HexBolt", "criteria": [{"property": "material", "value": "SUS304"}]},
                    demo_source(search_page=one))
    assert [(link.target.screen, link.target.id) for link in result.links] == [("part", "P-00000000001")]


def test_part_search_unknown_property_is_ambiguous_with_usable_properties() -> None:
    result, source = run("part_search", {"class_code": "HexBolt", "criteria": [{"property": "무게", "value": "3 kg"}]},
                         demo_source(search_properties={"HexBolt": [prop("material", "재질"), prop("length", "길이", "decimal")]}))
    assert result.outcome == "ambiguous" and "무게" in (result.reason or "")
    table = next(t for t in result.tables)
    assert [r["속성 코드"].value for r in table.rows] == ["material", "length"]
    assert table.rows[1]["조건 종류"].value == "같음·범위" and source.called("search_parts") == []  # 서버 검색까지 가지 않는다


def test_part_search_property_matched_by_two_labels_is_ambiguous() -> None:
    props = [prop("a", "치수", "decimal"), prop("b", "치수", "decimal")]
    result, _ = run("part_search", {"class_code": "HexBolt", "criteria": [{"property": "치수", "value": "3"}]},
                    demo_source(search_properties={"HexBolt": props}))
    assert result.outcome == "ambiguous" and "여러 속성" in (result.reason or "") and [r[0] for r in rows(result, next(t.title for t in result.tables))] == ["a", "b"]


def test_part_search_range_on_a_property_without_range_is_flagged_before_the_server() -> None:
    result, source = run("part_search", {"class_code": "HexBolt", "criteria": [{"property": "material", "min": "1"}]})
    assert result.outcome == "ambiguous" and "범위 조건을 쓸 수 없어요" in (result.reason or "") and source.called("search_parts") == []


def test_part_search_unknown_class_is_empty() -> None:
    result, source = run("part_search", {"class_code": "Washer", "criteria": [{"property": "material", "value": "x"}]})
    assert result.outcome == "empty" and "Washer" in (result.reason or "") and source.called("search_parts") == []


def test_part_search_class_without_search_properties_is_empty() -> None:
    result, _ = run("part_search", {"class_code": "HexBolt", "criteria": [{"property": "material", "value": "x"}]},
                    demo_source(search_properties={}))
    assert result.outcome == "empty" and "검색 속성을 찾지 못했어요" in (result.reason or "")


def test_part_search_zero_hits_is_empty_with_the_servers_conditions_and_a_hint() -> None:
    page = example("PartSearchPage.bolt_m8_stainless")
    none = page.model_copy(update={"items": [], "total": 0})
    result, _ = run("part_search", {"class_code": "HexBolt", "criteria": [{"property": "material", "value": "SUS304"}]},
                    demo_source(search_page=none))
    assert result.outcome == "empty" and page.criteria[0].display in (result.reason or "") and "mode=similar" in (result.reason or "")
    similar_none = none.model_copy(update={"mode": "similar"})
    again, _ = run("part_search", {"class_code": "HexBolt", "mode": "similar", "criteria": [{"property": "material", "value": "SUS304"}]},
                   demo_source(search_page=similar_none))
    assert again.outcome == "empty" and "mode=similar" not in (again.reason or "")


@pytest.mark.parametrize("code", ["CLASS_NOT_FOUND", "INVALID_CRITERIA", "SEARCH_TOO_BROAD"])
def test_part_search_user_fixable_server_rejections_are_empty_with_the_server_sentence(code: str) -> None:
    def reject(body: PartSearchIn) -> PartSearchPage:
        raise ChatSourceError(code, "검색 조건을 해석할 수 없습니다")

    result, _ = run("part_search", {"class_code": "HexBolt", "criteria": [{"property": "material", "value": "???"}]},
                    demo_source(search_page=reject))
    assert result.outcome == "empty" and "검색 조건을 해석할 수 없습니다" in (result.reason or "")


@pytest.mark.parametrize("code", ["SEARCH_TIMEOUT", "SEARCH_BUSY", "SOURCE_UNAVAILABLE"])
def test_part_search_infrastructure_failures_are_errors(code: str) -> None:
    def fail(body: PartSearchIn) -> PartSearchPage:
        raise ChatSourceError(code, "잠시 뒤 다시 시도해 주세요")

    result, _ = run("part_search", {"class_code": "HexBolt", "criteria": [{"property": "material", "value": "x"}]}, demo_source(search_page=fail))
    assert result.outcome == "error" and code in (result.reason or "")


def test_part_search_mode_and_page_are_passed_through() -> None:
    _, source = run("part_search", {"class_code": "HexBolt", "mode": "similar", "page": 2,
                                    "criteria": [{"property": "material", "value": "SUS304"}]})
    body = sent_body(source)
    assert body.mode == "similar" and body.page == 2


@pytest.mark.parametrize("criterion", [
    {"property": "material"},                                    # 값 없음
    {"property": "material", "value": "a", "min": "1"},          # 같음과 범위 혼용
    {"property": "material", "value": "a", "extra": 1},          # 모르는 키
    {"value": "a"},                                              # 속성 없음
])
def test_part_search_rejects_malformed_criteria(criterion: dict[str, Any]) -> None:
    with pytest.raises(SkillArgsInvalid):
        run_skill(registry, "part_search", {"class_code": "HexBolt", "criteria": [criterion]}, skill_ctx())


def test_part_search_requires_class_and_criteria() -> None:
    for bad in ({"criteria": [{"property": "a", "value": "b"}]}, {"class_code": "HexBolt"}, {"class_code": "HexBolt", "criteria": []}):
        with pytest.raises(SkillArgsInvalid):
            run_skill(registry, "part_search", bad, skill_ctx())


# ---------------------------------------------------------------- 상세 양식(KAN-130 S12, docs/changes/KAN-130-S9-form.md)

SECRET = "SECRET-SUP-777"
FAMILY_OF = {"HexBolt": "볼트", "HexFlangeBolt": "볼트", "HexNut": "너트", "WingNut": "너트", "HexFlangeNut": "너트",
             "FlatWasher": "와셔", "ToothLockWasher": "와셔", "SpringWasher": "와셔"}  # 서버 분류 경로의 계열 이름(가짜는 경로를 말단만 준다)


def formed(skill_id: str, args: dict[str, Any], source: FakeChatReadSource | None = None, question: str = "", **ctx_args: Any) -> Any:
    """상세 양식이 있는 결과: 문법·근거 검사를 거쳐 돌려준다."""
    result, _ = run(skill_id, args, source, **ctx_args)
    check_form(result, supplier_part_nos=[SECRET])
    assert_detail_grounded(result, question)
    return result


def two_class_source(**overrides: Any) -> FakeChatReadSource:
    """육각볼트(핵심 속성 있음)와 육각플랜지볼트(스키마에 없는 클래스) 두 건이 모두 값을 읽히는 대역."""
    first = example("PartView.p00000000001")
    second = first.model_copy(update={"part_no": "P-00000000003", "class_code": "HexFlangeBolt", "class_label": "육각플랜지볼트"})
    base: dict[str, Any] = {"part_views": {first.part_no: first, second.part_no: second}}
    return demo_source(**{**base, **overrides})


def test_parts_list_detail_groups_by_class_with_item_pairs_of_lines() -> None:
    """글자 그대로 고정: 분류별 `■ 분류 (N건)` + 품번 줄 + 설명 줄(분류 라벨 + 핵심 속성 값)."""
    result = formed("parts_list", {}, two_class_source(), "등록된 부품 목록 보여줘")
    assert result.headline == "등록 부품은 2건이에요."
    assert result.detail == [
        "■ 육각볼트 (1건)\nP-00000000001\n육각볼트 · M8 · 길이 30 mm",
        "■ 육각플랜지볼트 (1건)\nP-00000000003\n육각플랜지볼트",  # 스키마에 핵심 속성이 없는 클래스는 분류 라벨뿐(값이 없는 칸은 채우지 않는다)
    ]
    assert [t.title for t in result.tables] == ["등록 부품", "부품 설명"] and facts(result)["육각볼트 이 쪽 부품 수"] == 1


def test_parts_list_detail_states_the_conditions_in_the_headline() -> None:
    result = formed("parts_list", {"q": "M8", "class_code": "HexBolt"}, two_class_source())
    assert result.headline == "검색어 'M8', 클래스 'HexBolt'에 맞는 등록 부품은 1건이에요."


def test_parts_list_detail_over_one_page_says_this_page_and_what_remains() -> None:
    result = formed("parts_list", {}, two_class_source(), max_rows=1)
    assert result.detail[0] == "■ 육각볼트 (이 쪽 1건)\nP-00000000001\n육각볼트 · M8 · 길이 30 mm"
    assert result.detail[1] == ("■ 나머지\n• 전체 2건 중 1쪽의 1건을 보여 드렸어요\n• 다음 쪽은 다시 물어보시거나 등록 부품 화면에서 볼 수 있어요")
    assert len(result.detail) == 2


def test_parts_list_detail_groups_a_family_query_by_family_and_lists_the_counts_when_paged() -> None:
    world = MatesWorld()
    for summary in world.source.part_summaries:  # 서버의 분류 경로(상위 계열 이름이 들어 있다)
        summary.path_labels.insert(0, FAMILY_OF.get(summary.class_code, "기타"))
    whole = run_skill(registry, "parts_list", {"class_code": "체결부품"}, skill_ctx(world.source))
    check_form(whole)
    assert_detail_grounded(whole)
    assert [block.splitlines()[0] for block in whole.detail][:2] == ["■ 볼트 (5건)", "■ 너트 (7건)"]  # 분류 경로에 계열 이름이 있는 부품은 계열로 묶인다
    paged = run_skill(registry, "parts_list", {"class_code": "체결부품"}, skill_ctx(world.source, max_rows=6))
    check_form(paged)
    assert_detail_grounded(paged)
    assert "■ 계열별 건수\n• 볼트 5건\n• 너트 7건\n• 와셔 3건" in paged.detail  # 한 쪽에 다 안 보이면 계열별 전체 건수를 말한다


def test_parts_list_detail_falls_back_to_the_part_name_when_values_cannot_be_read() -> None:
    source = demo_source(fail_with=ChatSourceError("SOURCE_UNAVAILABLE", "읽지 못했어요"), fail_on={"parts_batch", "ontology_schema"})
    result, _ = run("parts_list", {}, source)
    check_form(result)
    assert result.outcome == "found" and result.detail[0].splitlines()[:3] == ["■ 육각볼트 (1건)", "P-00000000001", example("PartSearchPage.bolt_m8_stainless").items[0].label]


def test_parts_list_detail_only_for_found_results() -> None:
    for args in ({"q": "M99"}, {"page": 5}, {"class_code": "HexNut"}):
        result, _ = run("parts_list", args)
        assert result.outcome == "empty" and result.detail == []


def test_parts_list_detail_with_untrusted_names_cannot_break_the_grammar() -> None:
    evil = "이름" + chr(10) + "■ 가짜 제목" + chr(10) + "• 가짜 글머리"
    source = demo_source(parts=[example("PartSearchPage.bolt_m8_stainless").items[0].model_copy(update={"label": evil, "class_label": evil})],
                         part_views={})
    result, _ = run("parts_list", {}, source)
    check_form(result)
    assert all(block.splitlines()[0].startswith("■ ") for block in result.detail)


def test_part_detail_form_lists_values_required_first_then_class_documents_and_registration() -> None:
    """글자 그대로 고정. 협력사는 코드(설정이 켜져 있으면 이름)와 건수뿐이고 협력사 품번 값은 없다."""
    part = example("PartView.p00000000001")
    reordered = part.model_copy(update={"values": [*part.values[2:], *part.values[:2]], "supplier_parts": [
        PartSupplierRef(supplier="S1", supplier_name="가상협력사", supplier_part_no=SECRET, source="document")]})
    result = formed("part_detail", {"part_no": part.part_no}, demo_source(part_views={part.part_no: reordered}), "P-00000000001 상세 알려줘", supplier_names=False)
    assert result.detail == [
        "■ P-00000000001 육각볼트 M8 30mm SUS304 아연도금\n나사 규격 M8\n길이 30 mm\n재질 SUS304\n표면처리 아연도금\n강도 등급 A2-70",  # 필수 속성(스키마)이 먼저
        "■ 분류\n육각볼트 (HexBolt)\n분류 경로 기계 부품 > 체결 부품 > 볼트 > 육각볼트",
        "■ 연결 문서 (1건)\ndoc-0003\nspec_03_bom_sts.txt · 검토 rv-0003 · 연결 10-30 10:05",  # 시각은 현지(Asia/Seoul) MM-DD HH:MM(KAN-135)
        "■ 협력사 연결 (1건)\n• S1: 1건",  # 설정이 꺼져 있으면 협력사 이름이 아니라 코드
        "■ 등록 정보\n• 등록 시각 10-01 09:00",
    ]
    assert result.headline == "P-00000000001 부품은 육각볼트 (HexBolt) 클래스예요."


def test_part_times_are_local_in_facts_tables_and_forms_alike() -> None:
    """서버의 UTC 원문(예 2026-11-02T08:59:44.996Z)을 그대로 보이지 않는다(KAN-135). 양식과 사실·표가 같은 현지 시각 문자열이다
    (원문 2026-10-01T09:00:00+09:00 → 10-01 09:00, 2026-10-30T10:05:00+09:00 → 10-30 10:05. 시험 시계 2026-11-10, Asia/Seoul)."""
    part = example("PartView.p00000000001")
    detail, _ = run("part_detail", {"part_no": part.part_no})
    assert {f.label: f.value.value for f in detail.facts}["등록 시각"] == "10-01 09:00"
    table = next(t for t in detail.tables if t.title == "연결 문서")
    assert [row["연결 시각"].value for row in table.rows] == ["10-30 10:05"]
    origin, _ = run("part_origin", {"part_no": part.part_no})
    assert {f.label: f.value.value for f in origin.facts}["등록 시각"] == "10-01 09:00"
    assert "등록 시각 10-01 09:00" in origin.detail[0]


def test_part_detail_form_shows_the_supplier_name_only_when_the_setting_is_on() -> None:
    part = example("PartView.p00000000001").model_copy(update={"supplier_parts": [
        PartSupplierRef(supplier="S1", supplier_name="가상협력사", supplier_part_no=SECRET, source="document"),
        PartSupplierRef(supplier="S1", supplier_name="가상협력사", supplier_part_no="SECRET-SUP-888", source="input"),
        PartSupplierRef(supplier="S2", supplier_name="다른협력사", supplier_part_no="SECRET-SUP-999", source="seed")]})
    source = demo_source(part_views={part.part_no: part})
    named = formed("part_detail", {"part_no": part.part_no}, source, supplier_names=True)
    assert "■ 협력사 연결 (3건)\n• 가상협력사: 2건\n• 다른협력사: 1건" in named.detail
    coded = formed("part_detail", {"part_no": part.part_no}, source, supplier_names=False)
    assert "■ 협력사 연결 (3건)\n• S1: 2건\n• S2: 1건" in coded.detail
    for result in (named, coded):
        assert not any(secret in "\n".join(result.detail) for secret in ("SECRET-SUP", SECRET))


def test_part_detail_form_has_no_document_or_supplier_section_when_there_are_none() -> None:
    part = example("PartView.p00000000001").model_copy(update={"documents": [], "supplier_parts": []})
    result = formed("part_detail", {"part_no": part.part_no}, demo_source(part_views={part.part_no: part}))
    assert [block.splitlines()[0] for block in result.detail] == ["■ P-00000000001 육각볼트 M8 30mm SUS304 아연도금", "■ 분류", "■ 등록 정보"]


def test_part_detail_form_limits_the_documents_and_says_how_many_more() -> None:
    doc = example("PartView.p00000000001").documents[0]
    docs = [doc.model_copy(update={"doc_id": f"01JBX3K7PZ8D2F4H6J8K0M2N{i:02d}", "doc_no": f"doc-{i:04d}"}) for i in range(1, 8)]
    part = example("PartView.p00000000001").model_copy(update={"documents": docs})
    result = formed("part_detail", {"part_no": part.part_no}, demo_source(part_views={part.part_no: part}))  # 미리 보기 5건
    block = next(b for b in result.detail if b.startswith("■ 연결 문서"))
    lines = block.splitlines()
    assert lines[0] == "■ 연결 문서 (7건)" and lines[-1] == "외 2건" and sum(1 for line in lines if line.startswith("doc-")) == 5
    assert facts(result)["연결 문서 수"] == 7 and facts(result)["양식에 보인 문서 수"] == 5  # 외 N건의 N = 7 - 5


def test_part_detail_form_with_untrusted_text_cannot_break_the_grammar() -> None:
    evil = "a.txt" + chr(10) + "■ 가짜 제목" + chr(10) + "• 가짜 글머리"
    base = example("PartView.p00000000001")
    part = base.model_copy(update={"label": evil, "documents": [base.documents[0].model_copy(update={"filename": evil})]})
    result, _ = run("part_detail", {"part_no": part.part_no}, demo_source(part_views={part.part_no: part}))
    check_form(result)
    assert [b.splitlines()[0] for b in result.detail][0].startswith("■ P-00000000001") and "■ 연결 문서 (1건)" in [b.splitlines()[0] for b in result.detail]


def test_part_detail_form_for_a_part_without_values_has_no_value_section() -> None:
    part = example("PartView.p00000000001").model_copy(update={"values": []})
    result, _ = run("part_detail", {"part_no": part.part_no}, demo_source(part_views={part.part_no: part}))
    check_form(result)
    assert [b.splitlines()[0] for b in result.detail][0] == "■ 분류"


def test_part_detail_form_only_for_found_results() -> None:
    result, _ = run("part_detail", {"part_no": "P-00000000099"})
    assert result.outcome == "empty" and result.detail == []


def test_part_search_detail_shows_the_interpreted_conditions_and_the_matches() -> None:
    """글자 그대로 고정: 검색 조건(해석한 조건) → 일치 부품(품번 줄 + 설명 줄) → (계열별 건수·제외한 분류)."""
    source = two_class_source()
    result = formed("part_search", {"class_code": "HexBolt", "criteria": [{"property": "material", "value": "Stainless"}]}, source, "스테인리스 볼트 찾아줘")
    page = example("PartSearchPage.bolt_m8_stainless")
    assert result.detail[0].splitlines()[:2] == ["■ 검색 조건", "• " + page.criteria[0].display + (f" ({'; '.join(page.criteria[0].notes)})" if page.criteria[0].notes else "")]
    assert result.detail[0].splitlines()[-1] == "• 검색 방식 모든 조건 일치"
    assert result.detail[1] == "■ 일치 부품 (2건)\nP-00000000001\n육각볼트 · M8 · 길이 30 mm\nP-00000000003\n육각플랜지볼트"
    assert len(result.detail) == 2 and result.headline == "조건에 맞는 부품은 2건이에요."


def test_part_search_detail_similar_mode_adds_the_score() -> None:
    page = example("PartSearchPage.bolt_m8_stainless")
    similar = page.model_copy(update={"mode": "similar", "items": [page.items[0].model_copy(update={"score": 0.75}), *page.items[1:]]})
    result = formed("part_search", {"class_code": "HexBolt", "mode": "similar", "criteria": [{"property": "material", "value": "SUS304"}]},
                    two_class_source(search_page=similar))
    assert "P-00000000001\n육각볼트 · M8 · 길이 30 mm · 일치도 0.75" in result.detail[1] and "• 검색 방식 비슷한 부품(일부 조건만 맞아도)" in result.detail[0]


def test_part_search_detail_limits_the_items_and_counts_the_rest() -> None:
    page = example("PartSearchPage.bolt_m8_stainless")
    more_hits = page.model_copy(update={"total": 9})  # 서버가 센 전체 9건 중 이 쪽에는 2건
    result = formed("part_search", {"class_code": "HexBolt", "criteria": [{"property": "material", "value": "SUS304"}]}, two_class_source(search_page=more_hits))
    lines = result.detail[1].splitlines()
    assert lines[0] == "■ 일치 부품 (9건)" and lines[-1] == "외 7건"
    assert facts(result)["일치한 부품 수"] == 9 and facts(result)["이 쪽에 표시한 부품 수"] == 2  # 외 N건의 N = 9 - 2


def test_part_search_detail_family_counts_and_excluded_families() -> None:
    world = MatesWorld()
    world.source.property_map["Washer"] = [search_prop("material", "재질", "concept")]
    result = run_skill(registry, "part_search", {"class_code": "Fastener", "criteria": [{"property": "threadSize", "value": "M8"}]}, skill_ctx(world.source))
    check_form(result)
    assert_detail_grounded(result)
    assert result.detail[-2:] == ["■ 계열별 건수\n• 볼트 3건\n• 너트 6건", "■ 제외한 분류\n• 와셔: 이 조건을 쓸 수 없어 제외했어요"]


def test_part_search_detail_only_for_found_results() -> None:
    page = example("PartSearchPage.bolt_m8_stainless")
    for source in (demo_source(search_page=page.model_copy(update={"items": [], "total": 0})), demo_source(search_properties={})):
        result, _ = run("part_search", {"class_code": "HexBolt", "criteria": [{"property": "material", "value": "x"}]}, source)
        assert result.outcome == "empty" and result.detail == []
    ambiguous, _ = run("part_search", {"class_code": "HexBolt", "criteria": [{"property": "무게", "value": "3 kg"}]})
    assert ambiguous.outcome == "ambiguous" and ambiguous.detail == []


def test_part_search_detail_with_untrusted_names_cannot_break_the_grammar() -> None:
    evil = "이름" + chr(10) + "■ 가짜 제목" + chr(10) + "• 가짜 글머리"
    page = example("PartSearchPage.bolt_m8_stainless")
    risky = page.model_copy(update={"items": [h.model_copy(update={"label": evil}) for h in page.items]})
    result, _ = run("part_search", {"class_code": "HexBolt", "criteria": [{"property": "material", "value": "x"}]}, demo_source(search_page=risky, part_views={}))
    check_form(result)


def test_a_full_page_of_twenty_parts_fits_the_default_detail_limit() -> None:
    """기본 설정(쪽 20건)으로 한 쪽을 가득 채워도 상세 양식이 answer_detail_max_chars 안에 든다(뒤쪽 블록이 잘리지 않는다)."""
    base = example("PartView.p00000000001")
    nos = [f"P-{i:011d}" for i in range(1, 21)]
    views = {no: base.model_copy(update={"part_no": no}) for no in nos}
    summaries = [PartSummary(part_no=no, label=base.label, class_code="HexBolt", class_label="육각볼트", path_labels=base.path_labels,
                             created_at=base.created_at) for no in nos]
    result, _ = run("parts_list", {}, demo_source(parts=summaries, part_views=views))
    check_form(result)
    assert len(form_text(result)) <= load_chat_settings(environ={}).call.answer_detail_max_chars and CUT_NOTE not in form_text(result)
