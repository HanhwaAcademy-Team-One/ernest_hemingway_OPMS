"""온톨로지 관계 추적 스킬 ontology_relations(챗봇 KAN-118): 이웃 모드·경로 모드·용어 해석·인스턴스 연결·상한·확장 지점.

기본 등록부에 의존하지 않고 SkillRegistry를 새로 만들어 이 스킬만 등록한다. 데이터는 tests/fixtures/ontology를 컴파일한 스키마 뷰(실제 모양)와
계약 예시 OntologySchemaView.small(다른 온톨로지)이다. 그래프 계산 자체는 test_chat_ontology_graph.py가 본다.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Iterable
from dataclasses import replace
from functools import lru_cache, partial
from pathlib import Path
from typing import Any

import pytest

from registry.api.ontology_views import schema_view
from registry.chat.errors import ChatSourceError, SkillArgsInvalid
from registry.chat.skills import ontology_relations
from registry.chat.skills.base import SKILL_ID_PATTERN
from registry.chat.skills.ontology_graph import EDGE_EXTRACTORS, RELATION_TYPES, Edge, Node, RelationType, build_graph
from registry.chat.skills.ontology_relations import OntologyRelationsSkill, relation_filter, resolve_relations
from registry.chat.skills.registry import SkillRegistry
from registry.config import PROJECT_ROOT
from registry.contracts import OntologySchemaView, PartSearchIn, PartSearchPage
from registry.ontology.compile import compile_ontology
from tests.chat_fakes import FakeChatReadSource, all_values, check_result, demo_source, example, run_skill, skill_ctx
from tests.chat_service_util import chat_schemas  # noqa: F401  (서비스 조립 시험이 쓰는 픽스처)

FIXTURE_ONTOLOGY = PROJECT_ROOT / "tests" / "fixtures" / "ontology"
UNAVAILABLE = ChatSourceError("SOURCE_UNAVAILABLE", "조회 대상을 읽지 못했습니다")
READ_ONLY_CALLS = {"ontology_schema", "classes", "search_parts", "search_properties"}
DEFAULT_CAPS = {"relation_max_depth": 5, "relation_max_nodes": 500}  # chat_settings.yaml의 skills 값과 같다(아래 시험이 맞춰 본다)

registry = SkillRegistry()
registry.register(OntologyRelationsSkill())


@lru_cache(maxsize=1)
def real_view() -> OntologySchemaView:
    return schema_view(compile_ontology(Path(FIXTURE_ONTOLOGY)))


def parts_page(body: PartSearchIn) -> PartSearchPage:
    """클래스마다 다른 부품 수를 내는 검색 대역(같음 조건 하나를 요구한다)."""
    base: PartSearchPage = example("PartSearchPage.bolt_m8_stainless")
    sizes = {"Bolt": 2, "Nut": 1, "Washer": 0}
    total = sizes.get(body.class_code, 0)
    return base.model_copy(update={"class_code": body.class_code, "total": total, "items": base.items[:min(total, 2)]})


def real_source(view: OntologySchemaView | None = None, **overrides: Any) -> FakeChatReadSource:
    view = view or real_view()
    return demo_source(schemas={view.version: view}, versions=[], **{"search_page": parts_page, **overrides})


def run(args: dict[str, Any], source: FakeChatReadSource | None = None, **ctx_args: Any):
    source = source or real_source()
    caps = {**DEFAULT_CAPS, **{k: ctx_args.pop(k) for k in tuple(ctx_args) if k in DEFAULT_CAPS}}
    ctx = replace(skill_ctx(source, **ctx_args), **caps)
    result = run_skill(registry, "ontology_relations", args, ctx)
    check_result(result)
    return result, source


def facts(result: Any) -> dict[str, Any]:
    return {f.label: f.value.value for f in result.facts}


def labels(result: Any) -> list[str]:
    return [f.label for f in result.facts]


def rows(result: Any, title: str) -> list[dict[str, Any]]:
    table = next(t for t in result.tables if t.title == title)
    return [{c: row[c].value for c in table.columns} for row in table.rows]


def codes(result: Any) -> set[str]:
    return {w.code for w in result.warnings}


# ---------------------------------------------------------------- 명세


def test_spec_is_valid_and_catalog_lists_the_relation_kinds() -> None:
    spec = OntologyRelationsSkill().spec
    assert re.match(SKILL_ID_PATTERN, spec.skill_id) and spec.skill_id == "ontology_relations"
    assert spec.input_schema.model_config["extra"] == "forbid" and set(spec.data_kinds) == {"ontology", "part_master"}
    entry = registry.catalog()[0]
    description = entry["args_schema"]["properties"]["relations"]["description"]
    assert all(t.out_label in description for t in RELATION_TYPES.values())  # 카탈로그가 늘면 계획 프롬프트의 입력 설명도 는다
    assert "ontology_search" in spec.description and "ontology_rules" in spec.description


@pytest.mark.parametrize("args", [
    {}, {"start": ""}, {"start": "x" * 65}, {"start": "a", "end": ""}, {"start": "a", "relations": []}, {"start": "a", "relations": [""]},
    {"start": "a", "relations": ["x"] * 10}, {"start": "a", "direction": "up"}, {"start": "a", "depth": 0}, {"start": "a", "depth": 1.5},
    {"start": "a", "start_kind": "table"}, {"start": "a", "end_kind": "thing"}, {"start": "a", "extra": 1},
])
def test_invalid_args_are_rejected(args: dict[str, Any]) -> None:
    with pytest.raises(SkillArgsInvalid):
        run_skill(registry, "ontology_relations", args, skill_ctx())


# ---------------------------------------------------------------- 이웃 모드


def test_neighbors_depth_one_groups_by_relation_kind() -> None:
    result, _ = run({"start": "SUS304", "depth": 1})
    f = facts(result)
    assert f["시작 항목"] == "개념 SUS304"
    assert f["1단계 상위 개념"] == "스테인리스(강종 미상) (Stainless)" and f["1단계 개념 체계"] == "material 체계"
    assert not [label for label in labels(result) if label.startswith("2단계")]
    assert (f["탐색 깊이"], f["연결된 항목 수"], f["관계 종류 수"]) == ("1단계", 2, 2)
    assert result.headline == "SUS304는 관계 2종류로 2개 항목과 연결돼요."
    assert [(r["단계"], r["관계"], r["코드"]) for r in rows(result, "연결된 항목")] == [(1, "상위 개념", "Stainless"), (1, "개념 체계", "material")]


def test_neighbors_default_depth_is_two_and_shows_the_way_there() -> None:
    result, _ = run({"start": "SUS304"})
    f = facts(result)
    assert f["2단계 하위 개념"] == "SUS316 (스테인리스(강종 미상) 경유)"
    assert f["2단계 값 범위로 쓰는 속성"] == "재질 (material) (material 경유)"
    assert result.headline == "SUS304는 2단계 안에서 관계 3종류로 8개 항목과 연결돼요."  # 탄소강·SS400·SWCH10A가 같은 체계 항목으로 늘었다(KAN-121)


def test_neighbors_depth_three_follows_the_property_to_classes() -> None:
    result, _ = run({"start": "SUS304", "depth": 3})
    f = facts(result)
    assert "볼트 (Bolt) [필수]" in f["3단계 선언한 클래스"] and "볼트 (Bolt)" in f["3단계 핵심 속성으로 쓰는 클래스"]  # 커버·위치 결정 핀(로봇 부품급, 0.16.0)이 더해져 맨 앞이 아니다
    assert f["연결된 항목 수"] > 5 and f["탐색 깊이"] == "3단계"


def test_neighbors_depth_above_the_setting_cap_is_reduced_and_said_so() -> None:
    result, _ = run({"start": "SUS304", "depth": 9}, relation_max_depth=3)
    assert facts(result)["탐색 깊이"] == "3단계(설정 상한 3단계로 줄였어요)"
    assert not [label for label in labels(result) if label.startswith("4단계")]
    default_cap, _ = run({"start": "SUS304", "depth": 9})  # 기본 상한은 5단계다
    assert facts(default_cap)["탐색 깊이"] == "5단계(설정 상한 5단계로 줄였어요)"
    lowered, _ = run({"start": "SUS304", "depth": 3}, relation_max_depth=1)
    assert facts(lowered)["탐색 깊이"] == "1단계(설정 상한 1단계로 줄였어요)" and "2단계 하위 개념" not in facts(lowered)
    default, _ = run({"start": "SUS304"}, relation_max_depth=1)
    assert facts(default)["탐색 깊이"] == "1단계"  # 기본 깊이가 상한보다 크면 조용히 상한으로 줄인다


def test_neighbors_without_setting_caps_use_the_requested_depth() -> None:
    ctx = skill_ctx(real_source())
    assert ctx.relation_max_depth is None and ctx.relation_max_nodes is None
    result = run_skill(registry, "ontology_relations", {"start": "SUS304", "depth": 4}, ctx)
    reached = facts(result)["탐색 깊이"]
    assert reached.startswith(("3단계", "4단계")) and "설정 상한" not in reached  # 상한이 없으면 줄이지 않는다(스키마가 끝나면 거기서 멈춘다)


def test_relation_filter_by_label_code_and_synonym() -> None:
    by_label, _ = run({"start": "Stainless", "relations": ["하위 개념"]})
    assert facts(by_label)["1단계 하위 개념"] == "SUS304, SUS316" and "1단계 상위 개념" not in facts(by_label)
    assert facts(by_label)["시작 항목"] == "개념 스테인리스(강종 미상) (Stainless)"
    assert by_label.headline == "스테인리스(강종 미상)는 관계 1종류로 2개 항목과 연결돼요."  # 끝 괄호 설명을 빼고 받침을 본다
    by_code, _ = run({"start": "SUS304", "relations": ["broader"], "depth": 1})
    by_synonym, _ = run({"start": "SUS304", "relations": ["부모 개념"], "depth": 1})
    assert facts(by_code)["1단계 상위 개념"] == facts(by_synonym)["1단계 상위 개념"] == "스테인리스(강종 미상) (Stainless)"
    both, _ = run({"start": "SUS304", "relations": ["상위 개념", "개념 체계"], "depth": 1})
    assert {"1단계 상위 개념", "1단계 개념 체계"} <= set(facts(both))


def test_relation_word_implies_a_direction_and_the_direction_argument_overrides_it() -> None:
    chosen, unknown = resolve_relations(RELATION_TYPES, ["하위 개념", "속성", "상위"])
    assert unknown == [] and chosen["broader"] == {"in", "out"} and chosen["has_property"] == {"both"} and chosen["subclass_of"] == {"out"}
    assert relation_filter({"broader": {"in"}}, "both") == {"broader": "in"} and relation_filter({"broader": {"in"}}, "in") == {"broader": "in"}
    assert relation_filter({"broader": {"in"}}, "out") == {} and relation_filter({"broader": {"both"}}, "out") == {"broader": "out"}  # 말과 인자가 어긋나면 뺀다
    assert relation_filter({"broader": {"in", "out"}}, "in") == {"broader": "in"}
    up, _ = run({"start": "SUS304", "relations": ["하위 개념"], "direction": "out", "depth": 1})
    assert up.outcome == "empty" and "나가는 방향만" in (up.reason or "") and "관계 하위 개념" in (up.reason or "")


def test_unknown_relation_word_lists_the_usable_relations() -> None:
    result, _ = run({"start": "SUS304", "relations": ["호환"]})
    assert result.outcome == "empty" and "'호환'" in (result.reason or "") and "상위 클래스/하위 클래스" in (result.reason or "")


def test_neighbors_direction_in_and_out() -> None:
    out, _ = run({"start": "HexBolt", "direction": "out", "depth": 1})
    into, _ = run({"start": "Bolt", "direction": "in", "depth": 1, "relations": ["subclass_of"]})
    assert "1단계 상위 클래스" in facts(out) and "1단계 하위 클래스" not in facts(out)
    assert facts(into)["1단계 하위 클래스"] == "버튼헤드볼트 (ButtonHeadBolt), 접시머리볼트 (CountersunkHeadBolt), 손조임볼트 (HandTightBolt), 육각볼트 (HexBolt), 육각플랜지볼트 (HexFlangeBolt), 육각구멍붙이볼트 (SocketHeadBolt)"  # KAN-121, 소켓 헤드(PDM 시연), 버튼·접시 머리(0.20.0)


def test_neighbors_show_edge_values_and_only_declared_properties() -> None:
    result, _ = run({"start": "HexBolt", "depth": 1, "relations": ["선언한 속성"]})
    assert facts(result)["1단계 선언한 속성"] == "머리 모양 (headType), 강도 등급 (strengthGrade) [필수], 이면폭 (widthAcrossFlats) [선택]"  # 머리 모양은 고정 값이라 필수·선택 표시가 없다(0.20.0). 물려받은 속성은 상위 클래스를 따라가야 닿는다
    key, _ = run({"start": "Bolt", "depth": 1, "relations": ["핵심 속성"], "direction": "out"})
    assert "나사 규격 (threadSize) [블로킹, 가중치 1.0]" in facts(key)["1단계 핵심 속성"]


def test_neighbors_of_a_rule_and_a_scheme() -> None:
    rule, _ = run({"start": "length_over_300", "depth": 1})
    assert facts(rule)["1단계 적용 클래스"] == "볼트 (Bolt)" and facts(rule)["1단계 검사하는 속성"] == "길이 (length)"
    scheme, _ = run({"start": "material", "start_kind": "scheme", "depth": 1})
    assert facts(scheme)["시작 항목"] == "material 체계" and facts(scheme)["1단계 값 범위로 쓰는 속성"] == "재질 (material)"


def test_neighbors_with_nothing_found_is_empty_and_echoes_the_conditions() -> None:
    result, _ = run({"start": "MechanicalPart", "relations": ["상위 클래스"], "direction": "out"})
    assert result.outcome == "empty" and "기계 부품" in (result.reason or "") and "관계 상위 클래스" in (result.reason or "") and "없다는 뜻은 아니" in (result.reason or "")


# ---------------------------------------------------------------- 경로 모드


def test_path_between_a_concept_and_a_class() -> None:
    result, _ = run({"start": "SUS304", "end": "볼트"})
    f = facts(result)
    assert f["경로 1"] == "SUS304 → (개념 체계) → material 체계 → (값 범위로 쓰는 속성) → 재질 (material) → (선언한 클래스 / 핵심 속성으로 쓰는 클래스) → 볼트 (Bolt)"
    assert "경로 2" not in f  # 같은 두 노드를 잇는 두 관계는 한 경로 안에 합쳐 말한다
    assert (f["최단 경로 수"], f["경로 길이"], f["시작 항목"], f["끝 항목"]) == (1, "3단계", "개념 SUS304", "클래스 볼트 (Bolt)")
    assert result.headline == "SUS304에서 볼트까지 연결 경로가 1개 있어요."
    assert [r["경로"] for r in rows(result, "연결 경로")] == [1]


def test_path_shows_the_first_paths_and_says_how_many_exist() -> None:
    result, _ = run({"start": "Bolt", "end": "Nut"}, preview_rows=3)
    f = facts(result)
    assert f["경로 1"] == "볼트 (Bolt) → (상위 클래스) → 체결 부품 (Fastener) → (하위 클래스) → 너트 (Nut)"  # 관계 카탈로그 순서가 앞선 길부터
    assert len([label for label in labels(result) if label.startswith("경로 ") and label != "경로 길이"]) == 3  # ctx.preview_rows
    assert f["표시한 경로"] == "앞 3개(전체 6개)" and f["최단 경로 수"] == 6  # 볼트·너트가 함께 쓰는 나사 방향(KAN-126)
    assert rows(result, "연결 경로")[0]["단계 수"] == 2


def test_path_relation_filter_restricts_the_chain() -> None:
    result, _ = run({"start": "SUS304", "end": "SUS316", "relations": ["상위 개념", "하위 개념"]})
    assert facts(result)["경로 1"] == "SUS304 → (상위 개념) → 스테인리스(강종 미상) (Stainless) → (하위 개념) → SUS316"
    assert facts(result)["최단 경로 수"] == 1


def test_path_not_found_within_depth_is_empty_and_never_claims_there_is_no_connection() -> None:
    result, _ = run({"start": "SUS304", "end": "볼트", "depth": 2})
    assert result.outcome == "empty" and "깊이 2단계 안에서 연결을 찾지 못했어요" in (result.reason or "") and "없다는 뜻은 아니" in (result.reason or "")
    filtered, _ = run({"start": "Bolt", "end": "Nut", "relations": ["상위 클래스"], "direction": "out"})
    assert filtered.outcome == "empty" and "관계 상위 클래스, 나가는 방향만 조건" in (filtered.reason or "")
    clamped, _ = run({"start": "SUS304", "end": "육각볼트", "depth": 8}, relation_max_depth=3)
    assert clamped.outcome == "empty" and "설정 상한 3단계로 줄였어요" in (clamped.reason or "")
    deep, _ = run({"start": "SUS304", "end": "육각볼트", "depth": 8})  # 기본 상한 5단계 안에서 4단계 경로를 찾는다
    assert deep.outcome == "found" and facts(deep)["경로 길이"] == "4단계"


def test_path_default_depth_is_the_setting_cap_or_the_whole_graph() -> None:
    capped, _ = run({"start": "SUS304", "end": "육각볼트"}, relation_max_depth=3)
    assert capped.outcome == "empty" and "깊이 3단계" in (capped.reason or "")
    default, _ = run({"start": "SUS304", "end": "육각볼트"})  # 기본 상한 5단계라 4단계 경로가 보인다
    assert default.outcome == "found" and facts(default)["경로 길이"] == "4단계"
    uncapped = run_skill(registry, "ontology_relations", {"start": "SUS304", "end": "육각볼트"}, skill_ctx(real_source()))
    assert uncapped.outcome == "found" and facts(uncapped)["경로 길이"] == "4단계"


def test_path_node_limit_marks_truncation() -> None:
    result, _ = run({"start": "SUS304", "end": "육각볼트"}, relation_max_depth=6, relation_max_nodes=6)
    assert result.outcome == "empty" and "상한(6개)에 닿아 중간에 멈췄어요" in (result.reason or "")
    near, _ = run({"start": "SUS304", "end": "Stainless"}, relation_max_nodes=2)
    assert near.outcome == "found" and "탐색 한도" in facts(near) and "TRUNCATED_RESULT" in codes(near) and "더 짧은 경로가 있을 수 있어요" in (near.headline or "")


def test_neighbors_node_limit_marks_truncation() -> None:
    result, _ = run({"start": "Bolt", "depth": 2}, relation_max_nodes=4)
    assert facts(result)["연결된 항목 수"] == 4 and "방문 항목이 상한(4개)에 닿아" in facts(result)["탐색 한도"] and "TRUNCATED_RESULT" in codes(result)


def test_path_with_same_start_and_end_is_empty() -> None:
    result, _ = run({"start": "볼트", "end": "Bolt"})
    assert result.outcome == "empty" and "같은 항목" in (result.reason or "")


# ---------------------------------------------------------------- 용어 해석


def test_term_resolution_exact_partial_alias_and_case() -> None:
    for text in ("sus304", "SUS304"):
        assert facts(run({"start": text, "depth": 1})[0])["시작 항목"] == "개념 SUS304"
    assert facts(run({"start": "스프링와셔", "depth": 1})[0])["시작 항목"] == "클래스 스프링와셔 (SpringWasher)"
    assert facts(run({"start": "스프링", "depth": 1})[0])["시작 항목"] == "클래스 스프링와셔 (SpringWasher)"  # 부분 일치가 하나뿐이면 그 항목
    alias = run({"start": "스텐", "depth": 1})[0]
    assert facts(alias)["시작 항목"] == "개념 스테인리스(강종 미상) (Stainless)"  # 별칭 정확 일치가 부분 일치(스텐304)보다 먼저
    assert facts(run({"start": "Length", "depth": 1})[0])["시작 항목"] == "속성 길이 (length)"


def test_ambiguous_term_shows_candidates_by_kind() -> None:
    result, _ = run({"start": "육각", "end": "SUS304"})
    assert result.outcome == "ambiguous" and "시작 '육각'" in (result.reason or "")
    assert {r["코드"] for r in rows(result, "시작 후보 항목(육각)")} == {"HexBolt", "HexFlangeBolt", "HexFlangeNut", "HexNut", "SocketHeadBolt", "socketSize", "Hex", "HexFlange", "Socket"}  # 소켓 헤드 캡 볼트·육각구멍 크기(PDM 시연), 머리 모양 개념 라벨 셋(0.20.0)
    assert facts(result)["시작 후보"].startswith("클래스 육각볼트 (HexBolt)")
    both, _ = run({"start": "육각", "end": "와셔"})
    assert both.outcome == "ambiguous" and "시작 '육각'" in (both.reason or "")  # 끝 용어 '와셔'는 하나로 정해지므로 후보 표는 시작 쪽뿐


def test_same_code_in_property_and_scheme_prefers_the_named_kind_and_kind_argument_selects() -> None:
    default, _ = run({"start": "material", "depth": 1})
    assert facts(default)["시작 항목"] == "속성 재질 (material)"  # 코드로만 맞추는 체계는 이름 있는 종류보다 뒤
    chosen, _ = run({"start": "material", "start_kind": "scheme", "end": "SUS304", "end_kind": "concept"})
    assert chosen.outcome == "found" and facts(chosen)["경로 1"] == "material 체계 → (소속 개념) → SUS304"
    none, _ = run({"start": "material", "start_kind": "rule"})
    assert none.outcome == "empty"


def test_unknown_term_and_missing_version_are_empty() -> None:
    result, _ = run({"start": "존재하지않는용어", "end": "볼트"})
    assert result.outcome == "empty" and "시작 용어 '존재하지않는용어'" in (result.reason or "") and "끝 용어" not in (result.reason or "")
    both, _ = run({"start": "가나다", "end": "라마바"})
    assert "시작 용어 '가나다', 끝 용어 '라마바'" in (both.reason or "")
    missing, source = run({"start": "볼트", "version": "9.9.9"})
    assert missing.outcome == "empty" and "9.9.9" in (missing.reason or "") and source.called("ontology_schema") == [{"version": "9.9.9"}]


def test_store_failure_is_error_not_empty() -> None:
    result, _ = run({"start": "볼트"}, real_source(fail_with=UNAVAILABLE))
    assert result.outcome == "error" and "SOURCE_UNAVAILABLE" in (result.reason or "")


# ---------------------------------------------------------------- 인스턴스 연결(등록 부품)


def test_concept_end_adds_registered_parts_through_the_property_that_uses_its_scheme() -> None:
    result, source = run({"start": "SUS304", "end": "볼트"})
    f = facts(result)
    assert f["재질이 SUS304인 등록 부품"] == "3개 (예: P-00000000001, P-00000000003)"  # Bolt 2 + Nut 1 + Washer 0
    calls = source.called("search_parts")
    assert [c["body"].class_code for c in calls] == ["Cover", "Bolt", "Nut", "Washer", "LocatingPin"]  # 속성을 쓰는 가장 위 클래스마다 한 번(커버·위치 결정 핀은 로봇 부품급, 0.16.0)
    criterion = calls[0]["body"].criteria[0]
    assert (criterion.kind, criterion.prop_key, criterion.value) == ("equals", "material", "SUS304")
    assert calls[0]["body"].size == 5  # 예시 품번 수(미리 보기 행 수)
    sid = next(s.source_id for s in result.sources if s.kind == "part_master" and "search_parts" in s.source_id)
    assert result.facts[[x.label for x in result.facts].index("재질이 SUS304인 등록 부품")].value.source_ids == [sid]
    assert {r.value for r in result.references if r.kind == "part"} == {"P-00000000001", "P-00000000003"}
    assert any(link.target.screen == "parts" for link in result.links)
    assert f["볼트 (Bolt) 등록 부품 수"] == 3 and "ontology_version" in {r.kind for r in result.references}


def test_class_end_adds_the_registered_part_count_and_single_part_links_to_the_detail() -> None:
    result, source = run({"start": "육각볼트", "depth": 1, "relations": ["상위 클래스"]})
    assert "육각볼트 (HexBolt) 등록 부품 수" in facts(result) and source.called("search_parts") == []
    base: PartSearchPage = example("PartSearchPage.bolt_m8_stainless")
    single = real_source(search_page=lambda body: base.model_copy(
        update={"total": int(body.class_code == "Bolt"), "items": base.items[:int(body.class_code == "Bolt")]}))
    one, _ = run({"start": "SUS304", "depth": 1}, single)
    assert any(link.target.screen == "part" and link.target.id == "P-00000000001" for link in one.links)


def test_instance_search_failure_drops_only_that_fact_with_a_partial_failure_warning() -> None:
    result, source = run({"start": "SUS304", "end": "볼트"}, real_source(fail_with=UNAVAILABLE, fail_on={"search_parts"}))
    assert result.outcome == "found" and "재질이 SUS304인 등록 부품" not in facts(result)
    assert "PARTIAL_FAILURE" in codes(result) and "경로 1" in facts(result) and "볼트 (Bolt) 등록 부품 수" in facts(result)
    assert len(source.called("search_parts")) == 5  # 실패해도 나머지를 계속 시도한다
    classes_down, _ = run({"start": "볼트", "depth": 1}, real_source(fail_with=UNAVAILABLE, fail_on={"classes"}))
    assert classes_down.outcome == "found" and "PARTIAL_FAILURE" in codes(classes_down) and "볼트 (Bolt) 등록 부품 수" not in facts(classes_down)


def test_instance_search_calls_are_capped_by_max_rows() -> None:
    result, source = run({"start": "SUS304", "depth": 1}, max_rows=2)
    assert len(source.called("search_parts")) == 2 and "TRUNCATED_RESULT" in codes(result) and "PARTIAL_FAILURE" in codes(result)
    assert "재질이 SUS304인 등록 부품" not in facts(result)  # 세다 만 것은 숫자를 내지 않는다


def test_instance_query_rejection_is_a_partial_failure_not_an_error() -> None:
    rejected = ChatSourceError("INVALID_CRITERIA", "조건을 해석하지 못했습니다")
    result, _ = run({"start": "SUS304", "depth": 1}, real_source(fail_with=rejected, fail_on={"search_parts"}))
    assert result.outcome == "found" and "PARTIAL_FAILURE" in codes(result)


def test_no_instance_lookup_for_properties_schemes_and_rules() -> None:
    for start in ("길이", "length_over_300"):
        _, source = run({"start": start, "depth": 1})
        assert source.called("search_parts") == [] and source.called("classes") == []


def test_concept_without_a_property_using_its_scheme_has_no_instance_fact() -> None:
    result, source = run({"start": "Coarse", "depth": 1})
    assert result.outcome == "found" and source.called("search_parts") == [] and "PARTIAL_FAILURE" not in codes(result)


# ---------------------------------------------------------------- 읽기 전용·출처·다른 온톨로지


def test_only_read_functions_are_called_and_every_cell_has_a_source() -> None:
    for args in ({"start": "SUS304", "end": "볼트"}, {"start": "SUS304", "depth": 3}, {"start": "볼트"}, {"start": "육각", "end": "SUS304"}):
        result, source = run(args)
        assert {name for name, _ in source.calls} <= READ_ONLY_CALLS and source.called("ontology_schema")
        assert {s.kind for s in result.sources} <= {"ontology", "part_master"}
        assert all(isinstance(v, (str, int, float, bool, type(None))) for v in all_values(result))
        assert all(c.source_ids for c in [f.value for f in result.facts] + [c for t in result.tables for row in t.rows for c in row.values()])


def test_works_on_another_ontology() -> None:
    result, _ = run({"start": "육각볼트", "end": "길이"}, demo_source(search_page=parts_page))
    assert result.outcome == "found" and facts(result)["경로 1"] == "육각볼트 (HexBolt) → (상위 클래스) → 볼트 (Bolt) → (선언한 속성 / 핵심 속성) → 길이 (length)"
    rule, _ = run({"start": "R-001", "depth": 1}, demo_source(search_page=parts_page))
    assert facts(rule)["1단계 적용 클래스"] == "육각볼트 (HexBolt)" and facts(rule)["1단계 검사하는 속성"] == "길이 (length)"
    concept, source = run({"start": "SUS304", "end": "볼트"}, demo_source(search_page=parts_page))
    assert concept.outcome == "empty" and source.called("search_parts") == []  # 이 스키마의 속성은 개념 체계를 쓰지 않아 이어지지 않는다


# ---------------------------------------------------------------- 확장 지점


def test_new_relation_definition_flows_into_filter_neighbors_and_paths(monkeypatch: pytest.MonkeyPatch) -> None:
    """추출기 한 개와 카탈로그 한 줄이면 스킬이 새 관계를 거르고(이름·동의어), 이웃으로 보여 주고, 경로에 쓴다."""
    rel = RelationType("compatible_with", "호환 부품", "호환 부품", ("호환",))

    def extract(view: OntologySchemaView) -> Iterable[Edge]:
        yield Edge(Node("class", "HexBolt"), rel.code, Node("class", "HexNut"))

    monkeypatch.setattr(ontology_relations, "build_graph", partial(build_graph, extractors=(*EDGE_EXTRACTORS, extract), catalog={**RELATION_TYPES, rel.code: rel}))
    neighbors, _ = run({"start": "육각볼트", "relations": ["호환"], "depth": 1})
    assert neighbors.outcome == "found" and facts(neighbors)["1단계 호환 부품"] == "육각너트 (HexNut)"
    reverse, _ = run({"start": "육각너트", "relations": ["compatible_with"], "depth": 1})
    assert facts(reverse)["1단계 호환 부품"] == "육각볼트 (HexBolt)"
    path, _ = run({"start": "육각볼트", "end": "육각너트"})
    assert path.outcome == "found" and facts(path)["경로 1"] == "육각볼트 (HexBolt) → (호환 부품) → 육각너트 (HexNut)" and facts(path)["경로 길이"] == "1단계"
    listed, _ = run({"start": "육각볼트", "relations": ["없는관계"]})
    assert "호환 부품/호환 부품" in (listed.reason or "")  # 쓸 수 있는 관계 안내에도 나온다


# ---------------------------------------------------------------- 설정과 서비스 조립


def test_default_caps_in_these_tests_match_the_settings_file() -> None:
    from registry.chat.settings import load_chat_settings

    s = load_chat_settings(environ={})
    assert (s.skills.relation_max_depth, s.skills.relation_max_nodes) == (DEFAULT_CAPS["relation_max_depth"], DEFAULT_CAPS["relation_max_nodes"])


@pytest.mark.usefixtures("chat_schemas")
def test_service_passes_the_relation_caps_from_the_settings_into_the_skill_context() -> None:
    from registry.chat.answering import ChatAnswerDraft
    from registry.chat.planning import ChatPlan
    from registry.chat.service import ChatService
    from registry.chat.skills.base import SkillContext, SkillResult
    from registry.contracts import ChatAskIn
    from tests.chat_service_util import NOW, StubSkill, chat_settings, draft_of, found, plan_of, registry_of
    from tests.fakes import FakeLLM

    seen: list[SkillContext] = []

    class CtxSkill(StubSkill):
        def run(self, args: Any, ctx: SkillContext) -> SkillResult:
            seen.append(ctx)
            return super().run(args, ctx)

    settings = chat_settings()
    llm = FakeLLM({ChatPlan: [plan_of(calls=[("demo", "{}")])], ChatAnswerDraft: [draft_of("조회 결과입니다.")]})
    svc = ChatService(registry_of(CtxSkill("demo", found())), settings, llm, object(), clock=lambda: NOW)  # type: ignore[arg-type]
    svc.ask(ChatAskIn(question="아무거나"))
    assert (seen[0].relation_max_depth, seen[0].relation_max_nodes) == (settings.skills.relation_max_depth, settings.skills.relation_max_nodes)


# ---------------------------------------------------------------- 원칙 1


def branch_literals(path: str) -> set[str]:
    out: set[str] = set()
    for node in ast.walk(ast.parse(Path(path).read_text(encoding="utf-8"))):
        if isinstance(node, (ast.Compare, ast.Dict, ast.Set, ast.List, ast.Tuple)):
            out.update(n.value for n in ast.walk(node) if isinstance(n, ast.Constant) and isinstance(n.value, str))
    return out


def test_skill_source_does_not_branch_on_ontology_names() -> None:
    """비교·목록·사전에 스키마의 클래스·속성·개념·규칙의 코드나 이름이 적혀 있지 않다(규칙은 데이터에서 읽는다, 원칙 1)."""
    small: OntologySchemaView = example("OntologySchemaView.small")
    for view in (real_view(), small):
        names = ({c.code for c in view.classes} | {p.key for p in view.properties} | {c.code for c in view.concepts} | {r.rule_id for r in view.rules}
                 | {c.label for c in view.classes} | {p.label for p in view.properties} | {c.pref_label for c in view.concepts})
        literals = branch_literals(ontology_relations.__file__)
        assert literals, "검사가 실제로 상수를 본다"
        found = {text for text in literals for n in names if n and re.search(rf"(?<![A-Za-z0-9_가-힣]){re.escape(n)}(?![A-Za-z0-9_가-힣])", text)}
        assert not found, f"ontology_relations가 {found}를 코드에 적었다"
