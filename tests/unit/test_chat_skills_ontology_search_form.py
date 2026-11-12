"""ontology_search의 상세 양식 시험(KAN-130 S14). 데이터는 tests/fixtures/ontology를 컴파일한 스키마 뷰(실제 모양)다."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

from registry.api.ontology_views import schema_view
from registry.chat.skills.ontology_search import OntologySearchSkill
from registry.chat.skills.registry import SkillRegistry
from registry.config import PROJECT_ROOT
from registry.contracts import OntologySchemaView
from registry.ontology.compile import compile_ontology
from tests.chat_fakes import check_result, demo_source, run_skill, skill_ctx
from tests.form_util import assert_detail_grounded, check_form, form_text

registry = SkillRegistry()
registry.register(OntologySearchSkill())


@lru_cache(maxsize=1)
def real_view() -> OntologySchemaView:
    return schema_view(compile_ontology(Path(PROJECT_ROOT / "tests" / "fixtures" / "ontology")))


def run(args: dict[str, Any], view: OntologySchemaView | None = None, **ctx_args: Any) -> Any:
    view = view or real_view()
    result = run_skill(registry, "ontology_search", args, skill_ctx(demo_source(schemas={view.version: view}, versions=[]), **ctx_args))
    check_result(result)
    return result


def facts(result: Any) -> dict[str, Any]:
    return {f.label: f.value.value for f in result.facts}


def test_class_hits_show_code_line_and_description_line_with_parent_and_count() -> None:
    result = run({"term": "볼트"})
    check_form(result)
    assert_detail_grounded(result, "볼트가 뭐야?")
    assert result.detail[0].splitlines()[:6] == [
        "■ 찾은 항목 (10개)", "Bolt", "클래스 · 볼트 · 상위 체결 부품 (Fastener) · 등록 부품 3개 · 정의: 머리와 수나사부를 가진 체결 부품",
        "ButtonHeadBolt", "클래스 · 버튼헤드볼트 · Button head cap screw · 상위 볼트 (Bolt)", "CountersunkHeadBolt"]  # 버튼·접시 머리(0.20.0)
    assert form_text(result).startswith("'볼트'와 관련된 항목은 클래스 8개, 속성 2개예요.\n\n■ 찾은 항목 (10개)\n")  # 속성 둘은 설치 볼트 규격·길이(로봇 장비급, 0.17.0)


def test_property_and_concept_hits() -> None:
    prop = run({"term": "재질"})
    check_form(prop)
    assert_detail_grounded(prop, "재질")
    assert prop.detail == ["■ 찾은 항목 (1개)\nmaterial\n속성 · 재질 · 개념 · 개념 체계 material · 쓰는 모든 클래스에서 필수"]
    concept = run({"term": "스테인리스"})
    check_form(concept)
    assert_detail_grounded(concept, "스테인리스가 뭐야")
    assert concept.detail == ["■ 찾은 항목 (1개)\nStainless\n개념 · 스테인리스(강종 미상) · 개념 체계 material · 선택할 수 없는 상위 개념"]


def test_mixed_kinds_are_ordered_by_rank_and_cut_with_the_remaining_count() -> None:
    result = run({"term": "M"}, max_rows=3)  # 표 첫 3행 안에서만 보인다
    check_form(result)
    assert_detail_grounded(result)
    lines = result.detail[0].splitlines()
    assert lines[0] == "■ 찾은 항목 (27개)" and lines[-1] == "외 24건"  # 0.21.0: 표면처리 Dacromet이 'm'을 포함한다
    assert (facts(result)["일치한 항목 수"], facts(result)["보인 항목 수"]) == (27, 3)


def test_definition_is_quoted_only_for_the_top_exact_hit_and_cleaned_to_one_line() -> None:
    view = real_view()
    classes = [c.model_copy(update={"definition": "정의\n■ 가짜 제목\n• 가짜 글머리"}) if c.code == "Bolt" else c for c in view.classes]
    result = run({"term": "볼트"}, view.model_copy(update={"classes": classes}))
    check_form(result)
    assert "정의: 정의 ■ 가짜 제목 • 가짜 글머리" in result.detail[0]


def test_form_is_absent_when_nothing_is_found_or_beyond_the_first_page() -> None:
    assert run({"term": "없는용어zz"}).detail == []
    assert run({"term": "M", "page": 2}, max_rows=3).detail == []  # 2쪽 이후는 양식이 없다(기존 사실·표)
