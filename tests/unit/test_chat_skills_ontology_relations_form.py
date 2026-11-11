"""ontology_relations의 상세 양식 시험(KAN-130 S14). 데이터는 tests/fixtures/ontology를 컴파일한 스키마 뷰(실제 모양)다."""

from __future__ import annotations

import dataclasses
from functools import lru_cache
from pathlib import Path
from typing import Any

from registry.api.ontology_views import schema_view
from registry.chat.skills.ontology_relations import OntologyRelationsSkill
from registry.chat.skills.registry import SkillRegistry
from registry.config import PROJECT_ROOT
from registry.contracts import OntologySchemaView
from registry.ontology.compile import compile_ontology
from tests.chat_fakes import check_result, demo_source, run_skill, skill_ctx
from tests.form_util import assert_detail_grounded, check_form, form_text

registry = SkillRegistry()
registry.register(OntologyRelationsSkill())


@lru_cache(maxsize=1)
def real_view() -> OntologySchemaView:
    return schema_view(compile_ontology(Path(PROJECT_ROOT / "tests" / "fixtures" / "ontology")))


def run(args: dict[str, Any], **ctx_args: Any) -> Any:
    view = real_view()
    caps = {k: ctx_args.pop(k) for k in ("relation_max_nodes", "relation_max_depth") if k in ctx_args}
    ctx = dataclasses.replace(skill_ctx(demo_source(schemas={view.version: view}, versions=[]), **ctx_args), **caps)
    result = run_skill(registry, "ontology_relations", args, ctx)
    check_result(result)
    return result


def facts(result: Any) -> dict[str, Any]:
    return {f.label: f.value.value for f in result.facts}


def test_path_form_shows_the_chain_with_edge_names_and_the_length() -> None:
    result = run({"start": "볼트", "end": "SUS304"})
    check_form(result)
    assert_detail_grounded(result, "볼트와 SUS304는 어떻게 연결돼?")
    assert result.detail == [
        "■ 관계 경로 (1개)\n볼트 (Bolt) → (선언한 속성 / 핵심 속성) → 재질 (material) → (값 범위 체계) → material 체계 → (소속 개념) → SUS304",
        "■ 연결 정보\n• 시작: 클래스 볼트 (Bolt)\n• 끝: 개념 SUS304\n• 최단 경로 1개 · 3단계"]
    assert form_text(result).startswith("볼트에서 SUS304까지 연결 경로가 1개 있어요.\n\n■ 관계 경로 (1개)\n")


def test_path_form_says_when_only_the_first_paths_are_shown() -> None:
    result = run({"start": "볼트", "end": "와셔"}, preview_rows=1)
    check_form(result)
    assert_detail_grounded(result)
    total = facts(result)["최단 경로 수"]
    assert isinstance(total, int) and total > 1
    assert len(result.detail[0].splitlines()) == 2 and f"• 앞 1개만 보여요(전체 {total}개)" in result.detail[1].splitlines()


def test_neighbor_form_groups_by_level_and_relation() -> None:
    result = run({"start": "HexBolt", "depth": 1})
    check_form(result)
    assert_detail_grounded(result, "육각볼트는 무엇과 이어져?")
    assert result.detail == [
        "■ 연결 요약\n• 시작: 클래스 육각볼트 (HexBolt)\n• 연결된 항목 5개 · 관계 3종류\n• 탐색 깊이: 1단계",
        "■ 1단계\n상위 클래스\n볼트 (Bolt)\n선언한 속성\n머리 모양 (headType), 강도 등급 (strengthGrade) [필수], 이면폭 (widthAcrossFlats) [선택]\n적용 규칙\nhex_bolt_for_wing_bolt 규칙"]


def test_neighbor_form_has_one_section_per_level_and_quotes_the_fact_values() -> None:
    result = run({"start": "재질"})
    check_form(result)
    assert_detail_grounded(result)
    assert [b.splitlines()[0] for b in result.detail] == ["■ 연결 요약", "■ 1단계", "■ 2단계"]
    assert "• 연결된 항목 45개 · 관계 7종류" in result.detail[0].splitlines()
    f = facts(result)
    assert f"소속 개념\n{f['2단계 소속 개념']}" in result.detail[2]  # 항목 줄은 사실의 값 그대로다


def test_the_node_limit_note_is_quoted_in_the_summary() -> None:
    result = run({"start": "재질"}, relation_max_nodes=5)
    check_form(result)
    assert_detail_grounded(result)
    assert f"• {facts(result)['탐색 한도']}" in result.detail[0].splitlines()


def test_form_is_absent_when_nothing_is_found() -> None:
    assert run({"start": "없는용어zz"}).detail == []
    assert run({"start": "볼트", "end": "볼트"}).detail == []
