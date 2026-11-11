"""온톨로지 검색·규칙 스킬 2개(챗봇 KAN-118): ontology_search, ontology_rules.

기본 등록부에 의존하지 않고 SkillRegistry를 새로 만들어 두 스킬만 등록한다. 데이터는 tests/fixtures/ontology를 컴파일한 스키마 뷰(실제 모양)와
계약 예시 OntologySchemaView.small(손으로 바꿔 끼우는 경계 시험)이다.
"""

from __future__ import annotations

import ast
import re
from dataclasses import replace
from functools import lru_cache
from pathlib import Path
from typing import Any

import pytest

from registry.api.ontology_views import schema_view
from registry.chat.errors import ChatSourceError, SkillArgsInvalid
from registry.chat.skills import ontology_rules, ontology_search
from registry.chat.skills.base import SKILL_ID_PATTERN
from registry.chat.skills.ontology_rules import OntologyRulesSkill
from registry.chat.skills.ontology_search import OntologySearchSkill
from registry.chat.skills.registry import SkillRegistry
from registry.config import PROJECT_ROOT
from registry.contracts import OntologySchemaView, SchemaConceptView, SchemaPropertyView
from registry.ontology.compile import compile_ontology
from tests.chat_fakes import FakeChatReadSource, all_values, check_result, demo_source, run_skill, skill_ctx

FIXTURE_ONTOLOGY = PROJECT_ROOT / "tests" / "fixtures" / "ontology"
UNAVAILABLE = ChatSourceError("SOURCE_UNAVAILABLE", "조회 대상을 읽지 못했습니다")

registry = SkillRegistry()
registry.register(OntologySearchSkill())
registry.register(OntologyRulesSkill())


@lru_cache(maxsize=1)
def real_view() -> OntologySchemaView:
    """픽스처 온톨로지를 컴파일한 스키마 뷰(별칭·상위 개념·필수 제약이 있는 실제 모양)."""
    return schema_view(compile_ontology(Path(FIXTURE_ONTOLOGY)))


def real_source(view: OntologySchemaView | None = None, **overrides: Any) -> FakeChatReadSource:
    view = view or real_view()
    return demo_source(schemas={view.version: view}, versions=[], **overrides)


def run(skill_id: str, args: dict[str, Any], source: FakeChatReadSource | None = None, **ctx_args: Any):
    source = source or real_source()
    ctx = skill_ctx(source, **{k: v for k, v in ctx_args.items() if k in ("max_rows", "environment", "filter_scan_rows")})
    if "preview_facts" in ctx_args:
        ctx = replace(ctx, preview_facts=ctx_args["preview_facts"])
    result = run_skill(registry, skill_id, args, ctx)
    check_result(result)
    return result, source


def facts(result: Any) -> dict[str, Any]:
    return {f.label: f.value.value for f in result.facts}


def fact_labels(result: Any) -> list[str]:
    return [f.label for f in result.facts]


def rows(result: Any, title: str) -> list[dict[str, Any]]:
    table = next(t for t in result.tables if t.title == title)
    return [{c: row[c].value for c in table.columns} for row in table.rows]


def with_extra(**lists: list[Any]) -> OntologySchemaView:
    """실제 스키마 뷰에 항목을 덧붙인 것."""
    view = real_view()
    return view.model_copy(update={k: [*getattr(view, k), *v] for k, v in lists.items()})


# ---------------------------------------------------------------- 명세


@pytest.mark.parametrize("skill", [OntologySearchSkill(), OntologyRulesSkill()])
def test_spec_is_valid_and_registrable(skill: Any) -> None:
    spec = skill.spec
    assert re.match(SKILL_ID_PATTERN, spec.skill_id) and spec.data_kinds
    assert spec.input_schema.model_config["extra"] == "forbid"
    assert spec.suggestion in {"스테인리스가 뭐야?", "볼트 필수 속성 알려줘"}
    assert {e["skill_id"] for e in registry.catalog()} == {"ontology_search", "ontology_rules"}


@pytest.mark.parametrize(("skill_id", "args"), [
    ("ontology_search", {}), ("ontology_search", {"term": ""}), ("ontology_search", {"term": "x" * 65}),
    ("ontology_search", {"term": "a", "kinds": ["rule"]}), ("ontology_search", {"term": "a", "kinds": []}),
    ("ontology_search", {"term": "a", "page": 0}), ("ontology_search", {"term": "a", "extra": 1}),
    ("ontology_rules", {}), ("ontology_rules", {"class_code": ""}), ("ontology_rules", {"class_code": "a", "property": ""}),
    ("ontology_rules", {"class_code": "a", "extra": 1}),
])
def test_invalid_args_are_rejected(skill_id: str, args: dict[str, Any]) -> None:
    with pytest.raises(SkillArgsInvalid):
        run_skill(registry, skill_id, args, skill_ctx())


# ---------------------------------------------------------------- ontology_search: 개념


def test_search_alias_synonym_finds_the_concept_before_partial_hits() -> None:
    result, _ = run("ontology_search", {"term": "스텐"})
    table = rows(result, "일치한 개념")
    assert [r["개념 코드"] for r in table] == ["Stainless", "SUS304"]  # 별칭 정확 일치가 앞, '스텐304' 부분 일치가 뒤
    assert table[0]["일치 방식"].startswith("정확 일치") and table[1]["일치 방식"].startswith("부분 일치")
    assert "STS" in table[0]["별칭"] and "스텐" in table[0]["별칭"]
    assert result.headline == "'스텐'과 관련된 항목은 개념 2개예요."


def test_search_concept_code_ignores_case_and_describes_scheme_parent_and_properties() -> None:
    result, _ = run("ontology_search", {"term": "sus304"})
    f = facts(result)
    assert f["개념"] == "SUS304" and f["SUS304 개념 체계"] == "material" and f["SUS304 선택 가능 여부"] == "예"
    assert f["SUS304 쓰는 속성"] == "재질 (material)"
    assert f["SUS304 상위 개념"] == "스테인리스(강종 미상) (Stainless)" and f["SUS304 하위 개념"] == "-"
    row = rows(result, "일치한 개념")[0]
    assert row["일치 방식"] == "정확 일치(코드: SUS304)" and "STS304" in row["별칭"] and "Stainless 304" in row["별칭"]


def test_search_korean_partial_match_on_the_preferred_label() -> None:
    result, _ = run("ontology_search", {"term": "스테인리스"})
    row = rows(result, "일치한 개념")[0]
    assert row["개념 코드"] == "Stainless" and row["일치 방식"].startswith("부분 일치")
    assert row["하위 개념"] == "SUS304, SUS316" and row["선택 가능"] == "아니오"
    assert result.facts[0].label == "개념" and "Stainless" in str(result.facts[0].value.value)  # 1순위가 첫 사실이다
    assert facts(result)["Stainless 하위 개념"] == "SUS304, SUS316"  # 후보가 하나뿐이면 부분 일치여도 자세히 말한다
    many, _ = run("ontology_search", {"term": "스"})  # 후보가 여럿이고 1순위가 부분 일치면 상세 없이 한 줄씩만
    assert len(many.facts) > 3 and not any(" 하위 " in label or " 상위 " in label for label in fact_labels(many))


def test_search_normalization_ignores_spaces_hyphens_and_punctuation() -> None:
    by_text, _ = run("ontology_search", {"term": "Stainless 304"})
    by_norm, _ = run("ontology_search", {"term": "stainless-304"})
    assert [r["개념 코드"] for r in rows(by_text, "일치한 개념")] == [r["개념 코드"] for r in rows(by_norm, "일치한 개념")] == ["SUS304"]


# ---------------------------------------------------------------- ontology_search: 클래스·속성


def test_search_exact_name_ranks_before_partial_and_reports_parent_children_and_part_count() -> None:
    result, source = run("ontology_search", {"term": "볼트"})
    table = rows(result, "일치한 클래스")
    # 부분 일치는 이름이 짧은 순이다. 손조임볼트·나비볼트가 늘었다(KAN-121). 버튼·접시 머리 볼트가 늘었다(0.20.0)
    assert [r["클래스 코드"] for r in table] == ["Bolt", "ButtonHeadBolt", "CountersunkHeadBolt", "HandTightBolt", "WingBolt", "HexBolt",
                                                  "HexFlangeBolt", "SocketHeadBolt"]
    assert [r["일치 방식"].split("(")[0] for r in table] == ["정확 일치"] + ["부분 일치"] * 7
    assert table[0]["상위 클래스"] == "체결 부품 (Fastener)" and table[0]["하위 클래스"] == ("버튼헤드볼트 (ButtonHeadBolt), 접시머리볼트 (CountersunkHeadBolt), 손조임볼트 (HandTightBolt), 육각볼트 (HexBolt), "
                                                                   "육각플랜지볼트 (HexFlangeBolt), 육각구멍붙이볼트 (SocketHeadBolt)")
    f = facts(result)
    assert f["Bolt 등록 부품 수"] == table[0]["등록 부품 수"] == 3 and f["Bolt 정의"] == "머리와 수나사부를 가진 체결 부품"
    assert f["일치한 클래스 수"] == 8 and f["일치한 속성 수"] == 2 and f["일치한 개념 수"] == 0  # 속성 둘은 설치 볼트 규격·길이(로봇 장비급, 0.17.0)
    assert source.called("classes") == [{}]


def test_search_class_by_alias_english_name_and_code() -> None:
    for term in ("6각볼트", "Hex bolt", "hexbolt", "BOLT HEX"):
        result, _ = run("ontology_search", {"term": term, "kinds": ["class"]})
        first = rows(result, "일치한 클래스")[0]
        assert first["클래스 코드"] == "HexBolt" and first["일치 방식"].startswith("정확 일치"), term
    assert "6각볼트" in first["별칭"]


def test_search_property_by_label_alias_and_english_name_with_required_text() -> None:
    for term in ("나사 규격", "thread size", "threadsize"):
        result, _ = run("ontology_search", {"term": term})
        row = rows(result, "일치한 속성")[0]
        assert row["속성 코드"] == "threadSize" and row["일치 방식"].startswith("정확 일치"), term
    assert row["필수 여부"] == "쓰는 모든 클래스에서 필수" and row["쓰는 클래스(가장 상위)"] == "볼트 (Bolt), 너트 (Nut), 와셔 (Washer)"
    alias, _ = run("ontology_search", {"term": "전장"})
    assert rows(alias, "일치한 속성")[0]["속성 코드"] == "length" and "전장" in rows(alias, "일치한 속성")[0]["별칭"]


def test_search_property_partly_required_names_the_topmost_classes() -> None:
    result, _ = run("ontology_search", {"term": "strengthGrade"})
    text = rows(result, "일치한 속성")[0]["필수 여부"]
    assert text.startswith("일부 클래스에서 필수(") or text == "쓰는 모든 클래스에서 필수"
    result, _ = run("ontology_search", {"term": "widthAcrossFlats"})
    assert rows(result, "일치한 속성")[0]["필수 여부"] == "필수 아님"
    assert facts(result)["widthAcrossFlats 필수 여부"] == "필수 아님"


def test_search_groups_all_kinds_instead_of_ambiguous() -> None:
    view = with_extra(
        properties=[SchemaPropertyView(key="boltGrade", label="볼트 등급", label_en=None, datatype="string", canonical_unit=None, assume_unit=False,
                                       scheme=None, pattern=None, value_patterns_json="[]", terms=[])],
        concepts=[SchemaConceptView(code="BoltSteel", scheme="material", pref_label="볼트강", broader=None, selectable=True, is_none=False, terms=[])])
    result, _ = run("ontology_search", {"term": "볼트"}, real_source(view))
    assert result.outcome == "found"
    assert [t.title for t in result.tables] == ["일치한 클래스", "일치한 속성", "일치한 개념"]
    f = facts(result)
    assert (f["일치한 클래스 수"], f["일치한 속성 수"], f["일치한 개념 수"]) == (8, 3, 1)  # 가짜 뷰의 속성 하나 + 실제 원본의 설치 볼트 규격·길이(0.17.0). 클래스 8개는 버튼·접시 머리 볼트(0.20.0)가 늘었다
    assert result.headline == "'볼트'와 관련된 항목은 클래스 8개, 속성 3개, 개념 1개예요."


def test_search_kinds_filter_limits_tables_counts_and_the_empty_reason() -> None:
    both, _ = run("ontology_search", {"term": "길이"})
    assert [t.title for t in both.tables] == ["일치한 속성"]
    only_class, _ = run("ontology_search", {"term": "길이", "kinds": ["class"]})
    assert only_class.outcome == "empty" and "클래스를" in (only_class.reason or "") and "길이" in (only_class.reason or "")
    pair, _ = run("ontology_search", {"term": "볼트", "kinds": ["concept", "class", "concept"]})
    assert [t.title for t in pair.tables] == ["일치한 클래스"] and "일치한 속성 수" not in facts(pair) and "일치한 개념 수" in facts(pair)


# ---------------------------------------------------------------- ontology_search: 없음·오류·상한


def test_search_empty_echoes_term_kinds_and_version() -> None:
    result, source = run("ontology_search", {"term": "  없는   용어 "})
    assert result.outcome == "empty" and "'없는 용어'" in (result.reason or "") and "클래스·속성·개념" in (result.reason or "")
    assert real_view().version in (result.reason or "") and not result.facts and result.headline is None
    assert source.called("classes") == []  # 클래스가 맞지 않으면 등록 부품 수를 읽지 않는다


def test_search_missing_version_is_empty() -> None:
    result, source = run("ontology_search", {"term": "볼트", "version": "9.9.9"})
    assert result.outcome == "empty" and "9.9.9" in (result.reason or "")
    assert source.called("ontology_schema") == [{"version": "9.9.9"}]
    nothing, _ = run("ontology_search", {"term": "볼트"}, FakeChatReadSource())
    assert nothing.outcome == "empty" and "현재 버전" in (nothing.reason or "")


@pytest.mark.parametrize("fail_on", [None, {"classes"}])
def test_search_store_failure_is_error_not_empty(fail_on: set[str] | None) -> None:
    source = real_source(fail_with=UNAVAILABLE, fail_on=fail_on)
    result, _ = run("ontology_search", {"term": "볼트"}, source)
    assert result.outcome == "error" and "SOURCE_UNAVAILABLE" in (result.reason or "") and not result.facts


def test_search_rows_are_capped_by_max_rows_and_the_next_page_has_the_rest() -> None:
    first, _ = run("ontology_search", {"term": "볼트"}, max_rows=2)
    table = first.tables[0]
    assert len(table.rows) == 2 and table.truncated and [w.code for w in first.warnings] == ["TRUNCATED_RESULT"]
    second, _ = run("ontology_search", {"term": "볼트", "page": 2}, max_rows=2)
    assert [r["클래스 코드"] for r in rows(second, "일치한 클래스")] == ["CountersunkHeadBolt", "HandTightBolt"] and second.tables[0].truncated
    assert "클래스" not in fact_labels(second)  # 둘째 쪽에는 1순위 사실 줄을 다시 내지 않는다
    third, _ = run("ontology_search", {"term": "볼트", "page": 3}, max_rows=2)
    assert [r["클래스 코드"] for r in rows(third, "일치한 클래스")] == ["WingBolt", "HexBolt"] and third.tables[0].truncated
    fourth, _ = run("ontology_search", {"term": "볼트", "page": 4}, max_rows=2)
    assert [r["클래스 코드"] for r in rows(fourth, "일치한 클래스")] == ["HexFlangeBolt", "SocketHeadBolt"] and not fourth.tables[0].truncated
    beyond, _ = run("ontology_search", {"term": "볼트", "page": 5}, max_rows=2)
    assert beyond.outcome == "empty" and "5쪽" in (beyond.reason or "") and "10건" in (beyond.reason or "")  # 클래스 8건 + 속성 2건(설치 볼트 규격·길이, 0.17.0)


def test_search_fact_lines_follow_the_preview_limit() -> None:
    result, _ = run("ontology_search", {"term": "볼트"}, preview_facts=2)
    lines = [f for f in result.facts if f.label == "클래스"]
    assert [f.value.value for f in lines] == ["볼트 (Bolt)", "버튼헤드볼트 (ButtonHeadBolt)"]
    unlimited, _ = run("ontology_search", {"term": "볼트"})
    # 기본 미리보기 한도 안의 줄만 낸다(일치 8건 중 앞 4줄, KAN-121. 0.20.0에서 일치가 늘었다)
    assert [f.value.value for f in unlimited.facts if f.label == "클래스"] == [
        "볼트 (Bolt)", "버튼헤드볼트 (ButtonHeadBolt)", "접시머리볼트 (CountersunkHeadBolt)", "손조임볼트 (HandTightBolt)"]


def test_search_values_all_come_from_the_schema_view() -> None:
    view = real_view()
    result, _ = run("ontology_search", {"term": "스텐"})
    codes = {c.code for c in view.concepts}
    assert {r["개념 코드"] for r in rows(result, "일치한 개념")} <= codes
    result, _ = run("ontology_search", {"term": "볼트"})
    assert {r["클래스 코드"] for r in rows(result, "일치한 클래스")} <= {c.code for c in view.classes}
    assert [(r.kind, r.value) for r in result.references] == [("ontology_version", view.version)]
    assert [(link.target.screen, link.target.id) for link in result.links] == [("ontology_version", view.version)]


def test_search_works_on_the_contract_example_schema() -> None:
    result, source = run("ontology_search", {"term": "SUS304"}, demo_source())
    assert facts(result)["개념"] == "SUS304" and facts(result)["SUS304 개념 체계"] == "Material"
    assert source.called("ontology_schema") == [{"version": None}] and source.called("classes") == []


def test_search_is_read_only() -> None:
    result, source = run("ontology_search", {"term": "볼트"})
    assert {name for name, _ in source.calls} <= {"ontology_schema", "classes"}
    assert not [m for m in FakeChatReadSource.public_methods() if m.startswith(("create", "update", "delete", "write", "save", "apply", "sync"))]
    assert result.outcome == "found"


# ---------------------------------------------------------------- ontology_rules: 클래스 전체


def test_rules_class_lists_required_and_optional_properties_as_facts() -> None:
    result, source = run("ontology_rules", {"class_code": "HexBolt"})
    cls = next(c for c in real_view().classes if c.code == "HexBolt")
    f = facts(result)
    required = {e.prop_key for e in cls.properties if e.required}
    optional = {e.prop_key for e in cls.properties if not e.required}
    assert required == {"threadSize", "length", "material", "pitch", "strengthGrade", "surfaceTreatment",
                        "threadDirection"} and optional == {"headType", "widthAcrossFlats"}  # 나사 방향(KAN-126, 필수 + 관례값). 머리 모양은 선택(0.20.0)
    assert all(f"({key})" in f["필수 속성"] for key in required) and all(f"({key})" not in f["필수 속성"] for key in optional)
    assert "(widthAcrossFlats)" in f["선택 속성"]
    assert (f["필수 속성 수"], f["선택 속성 수"]) == (7, 2)
    assert result.headline == "육각볼트 (HexBolt) 클래스의 필수 속성은 7개, 선택 속성은 2개예요."
    assert source.called("ontology_schema") == [{"version": None}] and {n for n, _ in source.calls} == {"ontology_schema"}


def test_rules_class_gives_ranges_allowed_values_and_rule_sentences() -> None:
    result, _ = run("ontology_rules", {"class_code": "볼트"})
    f = facts(result)
    assert f["길이 (length) 허용 범위"] == "3 mm 이상"
    assert f["재질 (material) 허용 값"] == "SCM435, SS400, SUS304, SUS316, SWCH10A"  # 선택할 수 없는 상위 개념(Stainless·CarbonSteel)은 허용 값이 아니다
    assert "아연도금 (ZincPlated)" in f["표면처리 (surfaceTreatment) 허용 값"] and "Plain" in f["표면처리 (surfaceTreatment) 허용 값"]
    assert f["규칙 length_over_300"] == "길이 300mm 초과: 특수 규격인지 확인하세요 (경고)"
    assert f["블로킹 속성"] == "나사 규격 (threadSize)" and f["적용 규칙 수"] == 1
    table = {r["속성 코드"]: r for r in rows(result, "속성 규칙")}
    assert table["threadSize"]["핵심 속성"] == "핵심(블로킹)" and table["material"]["허용 값"] == "SCM435, SS400, SUS304, SUS316, SWCH10A"
    assert rows(result, "적용 규칙") == [{"규칙 코드": "length_over_300", "유형": "max_warn", "등급": "경고", "설명": "길이 300mm 초과: 특수 규격인지 확인하세요"}]


def test_rules_required_properties_come_first_in_the_table() -> None:
    result, _ = run("ontology_rules", {"class_code": "HexBolt"})
    flags = [r["필수 여부"] for r in rows(result, "속성 규칙")]
    assert flags == sorted(flags, key=lambda x: x != "필수")


def test_rules_class_lookup_by_code_case_label_and_alias() -> None:
    for text in ("HexBolt", "hexbolt", "육각볼트", "6각볼트", "Hex bolt"):
        result, _ = run("ontology_rules", {"class_code": text})
        assert facts(result)["클래스"] == "육각볼트 (HexBolt)", text


def test_rules_class_without_properties_says_so() -> None:
    # Fastener는 분류 특성 규칙(제작 단위·구매·단계, 0.17.0)이 생겨 규칙 표가 있으므로, 규칙이 하나도 없는 최상위 분류로 본다
    result, _ = run("ontology_rules", {"class_code": "MechanicalPart"})
    assert result.outcome == "found" and result.headline == "기계 부품 (MechanicalPart) 클래스에는 속성 규칙이 없어요."
    assert not result.tables and facts(result)["필수 속성"] == "-"


def test_rules_unknown_class_is_empty_with_the_condition() -> None:
    result, _ = run("ontology_rules", {"class_code": "Gear"})
    assert result.outcome == "empty" and "Gear" in (result.reason or "") and real_view().version in (result.reason or "")


def test_rules_ambiguous_class_lists_candidates() -> None:
    view = real_view()
    twin = next(c for c in view.classes if c.code == "HexBolt").model_copy(update={"code": "HexBolt2"})
    patched = view.model_copy(update={"classes": [*view.classes, twin]})
    result, _ = run("ontology_rules", {"class_code": "육각볼트"}, real_source(patched))
    assert result.outcome == "ambiguous" and [r["클래스 코드"] for r in rows(result, "후보 클래스")] == ["HexBolt", "HexBolt2"]


def test_rules_missing_version_is_empty_and_store_failure_is_error() -> None:
    missing, source = run("ontology_rules", {"class_code": "Bolt", "version": "9.9.9"})
    assert missing.outcome == "empty" and "9.9.9" in (missing.reason or "") and source.called("ontology_schema") == [{"version": "9.9.9"}]
    failed, _ = run("ontology_rules", {"class_code": "Bolt"}, real_source(fail_with=UNAVAILABLE))
    assert failed.outcome == "error" and "SOURCE_UNAVAILABLE" in (failed.reason or "")


def test_rules_fact_lines_and_rows_are_capped_by_max_rows() -> None:
    result, _ = run("ontology_rules", {"class_code": "HexBolt"}, max_rows=2)
    assert len(result.tables[0].rows) == 2 and result.tables[0].truncated and "TRUNCATED_RESULT" in [w.code for w in result.warnings]
    assert facts(result)["필수 속성"].endswith("외 5개")  # 필수 7개 중 2개만 보인다(나사 방향, KAN-126)
    assert len([label for label in fact_labels(result) if label.endswith(("허용 값", "허용 범위"))]) <= 2 * 2


# ---------------------------------------------------------------- ontology_rules: 속성 하나


def test_rules_property_concept_shows_allowed_values_and_concept_table() -> None:
    result, _ = run("ontology_rules", {"class_code": "HexBolt", "property": "재질"})
    f = facts(result)
    assert f["속성"] == "재질 (material)" and f["필수 여부"] == "필수" and f["자료형"] == "개념"
    assert f["개념 체계"] == "material" and f["허용 값"] == "SCM435, SS400, SUS304, SUS316, SWCH10A"
    assert [(r["개념 코드"], r["선택 가능"]) for r in rows(result, "허용 개념(material)")] == [
        ("CarbonSteel", "아니오"), ("SCM435", "예"), ("SS400", "예"), ("SUS304", "예"), ("SUS316", "예"), ("SWCH10A", "예"),
        ("Stainless", "아니오")]
    assert result.headline == "재질은 육각볼트 클래스에서 필수 속성이에요."
    assert "기본과 다른 이슈 등급" not in f  # 모두 스키마 기본 등급이면 말하지 않는다


def test_rules_property_decimal_shows_unit_range_and_related_rule_sentence() -> None:
    result, _ = run("ontology_rules", {"class_code": "HexBolt", "property": "length"})
    f = facts(result)
    assert (f["기준 단위"], f["허용 범위"], f["단위 생략 시 기준 단위로 읽기"]) == ("mm", "3 mm 이상", "예")
    assert f["규칙 length_over_300"].endswith("(경고)") and f["핵심 속성 여부"] == "예" and f["블로킹 속성 여부"] == "아니오"
    assert [r["규칙 코드"] for r in rows(result, "적용 규칙")] == ["length_over_300"]


def test_rules_property_optional_pattern_and_value_conversions() -> None:
    result, _ = run("ontology_rules", {"class_code": "Bolt", "property": "threadSize"})
    f = facts(result)
    assert f["형식(정규식)"].startswith("^M[0-9]+") and f["값 형식 변환 수"] == 3 and f["블로킹 속성 여부"] == "예"
    optional, _ = run("ontology_rules", {"class_code": "HexBolt", "property": "이면폭"})
    assert facts(optional)["필수 여부"] == "선택" and optional.headline == "이면폭은 육각볼트 클래스에서 선택 속성이에요."
    assert "허용 값" not in facts(optional) and "적용 규칙" not in [t.title for t in optional.tables]


def test_rules_property_found_by_alias_and_english_name() -> None:
    for text in ("전장", "Length", "LENGTH"):
        result, _ = run("ontology_rules", {"class_code": "Bolt", "property": text})
        assert facts(result)["속성"] == "길이 (length)", text


def test_rules_property_not_in_class_tells_where_it_exists_and_lists_the_class_properties() -> None:
    result, _ = run("ontology_rules", {"class_code": "HexBolt", "property": "플랜지 지름"})
    assert result.outcome == "empty"
    assert "flangeDiameter" in (result.reason or "") and "이 클래스의 속성은 아니에요" in (result.reason or "") and "threadSize" in (result.reason or "")
    unknown, _ = run("ontology_rules", {"class_code": "HexBolt", "property": "색상"})  # 무게는 로봇 장비급(0.17.0)에 생겨 온톨로지에 없는 이름으로 바꿨다
    assert unknown.outcome == "empty" and "'색상'" in (unknown.reason or "") and "이 클래스의 속성" not in (unknown.reason or "").replace("클래스의 속성:", "")


def test_rules_property_ambiguous_partial_match_lists_candidates() -> None:
    result, _ = run("ontology_rules", {"class_code": "Washer", "property": "diameter"})
    assert result.outcome == "ambiguous"
    assert {r["속성 코드"] for r in rows(result, "후보 속성")} == {"innerDiameter", "outerDiameter"}


def test_rules_property_severity_differing_from_defaults_is_reported() -> None:
    result, _ = run("ontology_rules", {"class_code": "Bolt", "property": "length"}, demo_source())
    assert facts(result)["기본과 다른 이슈 등급"] == "out_of_range=오류"
    assert facts(result)["허용 범위"] == "1~300 mm"
    assert "적용 규칙" not in [t.title for t in result.tables]  # Bolt에는 규칙이 걸려 있지 않다


def test_rules_property_rule_link_uses_the_rule_spec_on_the_example_schema() -> None:
    result, _ = run("ontology_rules", {"class_code": "HexBolt", "property": "length"}, demo_source())
    assert [r["규칙 코드"] for r in rows(result, "적용 규칙")] == ["R-001"]
    assert facts(result)["규칙 R-001"] == "길이는 1~300 mm (오류)"


def test_rules_results_never_carry_untracked_sources_or_display_numbers() -> None:
    for args in ({"class_code": "HexBolt"}, {"class_code": "HexBolt", "property": "재질"}):
        result, _ = run("ontology_rules", args)
        assert {s.kind for s in result.sources} == {"ontology"}
        assert all(isinstance(v, (str, int, float, bool, type(None))) for v in all_values(result))


# ---------------------------------------------------------------- 원칙 1: 이름으로 분기하지 않는다


def branch_literals(path: str) -> set[str]:
    """비교·집합·사전·목록·튜플 안에 직접 적힌 문자열 상수(분기·대조에 쓰일 수 있는 값). 설명 문장(키워드 인자)·독스트링은 아니다."""
    out: set[str] = set()
    for node in ast.walk(ast.parse(Path(path).read_text(encoding="utf-8"))):
        if isinstance(node, (ast.Compare, ast.Dict, ast.Set, ast.List, ast.Tuple)):
            out.update(n.value for n in ast.walk(node) if isinstance(n, ast.Constant) and isinstance(n.value, str))
    return out


def test_skill_sources_do_not_branch_on_ontology_names() -> None:
    """두 모듈의 비교·목록·사전에 스키마의 클래스·속성·개념·규칙 코드가 적혀 있지 않다(규칙은 데이터에서 읽는다, 원칙 1)."""
    view = real_view()
    names = {c.code for c in view.classes} | {p.key for p in view.properties} | {c.code for c in view.concepts} | {r.rule_id for r in view.rules}
    for module in (ontology_search, ontology_rules):
        literals = branch_literals(module.__file__)
        assert literals, "검사가 실제로 상수를 본다"
        found = {text for text in literals if any(re.search(rf"(?<![A-Za-z0-9_]){re.escape(n)}(?![A-Za-z0-9_])", text) for n in names)}
        assert not found, f"{module.__name__}이 {found}를 코드에 적었다"
