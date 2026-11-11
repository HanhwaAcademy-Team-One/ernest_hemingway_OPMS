"""ontology_rules의 상세 양식 시험(KAN-130 S14). 데이터는 tests/fixtures/ontology를 컴파일한 스키마 뷰(실제 모양)다."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

from registry.api.ontology_views import schema_view
from registry.chat.skills.ontology_rules import OntologyRulesSkill
from registry.chat.skills.registry import SkillRegistry
from registry.config import PROJECT_ROOT
from registry.contracts import OntologySchemaView
from registry.ontology.compile import compile_ontology
from tests.chat_fakes import check_result, demo_source, run_skill, skill_ctx
from tests.form_util import assert_detail_grounded, check_form, form_text

registry = SkillRegistry()
registry.register(OntologyRulesSkill())


@lru_cache(maxsize=1)
def real_view() -> OntologySchemaView:
    return schema_view(compile_ontology(Path(PROJECT_ROOT / "tests" / "fixtures" / "ontology")))


def run(args: dict[str, Any], **ctx_args: Any) -> Any:
    view = real_view()
    result = run_skill(registry, "ontology_rules", args, skill_ctx(demo_source(schemas={view.version: view}, versions=[]), **ctx_args))
    check_result(result)
    return result


def facts(result: Any) -> dict[str, Any]:
    return {f.label: f.value.value for f in result.facts}


def titles(result: Any) -> list[str]:
    return [block.splitlines()[0] for block in result.detail]


def test_class_form_lists_required_and_optional_properties_then_rules() -> None:
    result = run({"class_code": "HexBolt"})
    check_form(result)
    assert_detail_grounded(result, "육각볼트 필수 속성 알려줘")
    assert titles(result) == ["■ 필수 속성 (7개)", "■ 선택 속성 (2개)", "■ 적용 규칙 (1개)", "■ 선언 규칙 (10개)", "■ 핵심·구분 속성"]
    assert result.detail[0] == ("■ 필수 속성 (7개)\nlength\n길이 · 수치 · mm · 허용 범위 3 mm 이상 · 핵심\nmaterial\n재질 · 개념 · 핵심\npitch\n피치 · 수치 · mm · 핵심\n"
                                "strengthGrade\n강도 등급 · 문자열\nsurfaceTreatment\n표면처리 · 개념 · 핵심\nthreadDirection\n나사 방향 · 개념\nthreadSize\n나사 규격 · 문자열 · 핵심(블로킹)")
    assert result.detail[1] == "■ 선택 속성 (2개)\nheadType\n머리 모양 · 개념\nwidthAcrossFlats\n이면폭 · 수치 · mm"
    assert result.detail[2] == "■ 적용 규칙 (1개)\nlength_over_300\n길이 300mm 초과: 특수 규격인지 확인하세요 (경고)"
    assert form_text(result).startswith("육각볼트 (HexBolt) 클래스의 필수 속성은 7개, 선택 속성은 2개예요.\n\n■ 필수 속성 (7개)\n")


def test_declared_rules_are_quoted_verbatim_and_listed_in_their_own_table() -> None:
    result = run({"class_code": "FlatWasher"})
    check_form(result)
    assert_detail_grounded(result)
    declared = next(b for b in result.detail if b.startswith("■ 선언 규칙"))
    assert "bolt_washer\n와셔의 호칭이 볼트의 나사 규격과 같아야 한다" in declared
    assert "flat_washer_function\n평와셔는 체결 하중을 넓은 면에 나눈다" in declared
    table = next(t for t in result.tables if t.title == "선언 규칙")
    assert [row["설명"].value for row in table.rows if row["규칙 코드"].value == "nut_washer"] == ["와셔의 호칭이 너트의 나사 규격과 같아야 한다"]


def test_a_class_without_rules_has_no_rule_sections() -> None:
    result = run({"class_code": "HexNut"})
    check_form(result)
    assert_detail_grounded(result)
    assert not any(t.startswith("■ 적용 규칙") for t in titles(result))


def test_property_lists_are_cut_at_the_table_rows_and_say_how_many_remain() -> None:
    result = run({"class_code": "HexBolt"}, max_rows=3)
    check_form(result)
    assert_detail_grounded(result)
    assert result.detail[0].splitlines()[-3:] == ["pitch", "피치 · 수치 · mm · 핵심", "외 4건"]
    assert not any(t.startswith("■ 선택 속성") for t in titles(result))  # 선택 속성은 표 밖이라 보이지 않는다
    assert (facts(result)["필수 속성 수"], facts(result)["보인 필수 속성 수"]) == (7, 3)


def test_one_property_form_shows_the_head_and_the_allowed_values() -> None:
    result = run({"class_code": "HexBolt", "property": "재질"})
    check_form(result)
    assert_detail_grounded(result, "재질에는 어떤 값을 쓸 수 있어?")
    assert result.detail == ["■ 재질 (material)\n육각볼트 (HexBolt) · 필수 · 개념\n• 핵심 속성이에요.",
                             "■ 허용 값\nSCM435\nSS400\nSUS304\nSUS316\nSWCH10A"]


def test_one_property_form_shows_range_blocking_and_related_rules() -> None:
    length = run({"class_code": "HexBolt", "property": "길이"})
    check_form(length)
    assert_detail_grounded(length)
    assert length.detail[0] == "■ 길이 (length)\n육각볼트 (HexBolt) · 필수 · 수치 · mm\n• 허용 범위: 3 mm 이상\n• 핵심 속성이에요."
    assert length.detail[1] == "■ 적용 규칙 (1개)\nlength_over_300\n길이 300mm 초과: 특수 규격인지 확인하세요 (경고)"
    thread = run({"class_code": "HexBolt", "property": "threadSize"})
    assert "• 핵심 속성이에요. 짝을 가르는 블로킹 속성이기도 해요." in thread.detail[0].splitlines()


def test_allowed_values_are_cut_with_the_remaining_count() -> None:
    result = run({"class_code": "HexBolt", "property": "재질"}, max_rows=2)
    check_form(result)
    assert_detail_grounded(result)
    assert result.detail[1].splitlines() == ["■ 허용 값", "SCM435", "SS400", "외 3건"]
    assert (facts(result)["허용 값 수"], facts(result)["보인 허용 값 수"]) == (5, 2)


def test_rule_wording_with_control_characters_cannot_break_the_grammar() -> None:
    view = real_view()
    rules = [r.model_copy(update={"message": "문구\n■ 가짜 제목\n• 가짜 글머리"}) if r.rule_id == "length_over_300" else r for r in view.rules]
    patched = view.model_copy(update={"rules": rules})
    result = run_skill(registry, "ontology_rules", {"class_code": "HexBolt"}, skill_ctx(demo_source(schemas={patched.version: patched}, versions=[])))
    check_form(result)
    assert "length_over_300\n문구 ■ 가짜 제목 • 가짜 글머리 (경고)" in "\n".join(result.detail)


def test_form_is_absent_when_not_found() -> None:
    assert run({"class_code": "Nothing"}).detail == []
    assert run({"class_code": "HexBolt", "property": "없는속성"}).detail == []
