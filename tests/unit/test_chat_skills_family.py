"""계열이 여럿인 상위 분류('체결부품', '부품')를 클래스로 풀고 계열별 건수를 사실로 더하는지(KAN-130 S10).

규칙(계열 뿌리 family_root)은 tests/fixtures/ontology의 스키마 뷰에서 읽고, 부품은 볼트·너트·와셔(tests/mates_util.py)다.
검색 계산은 서버 몫이라 가짜는 같음 검색만 흉내 낸다. 판정 문장·계열별 사실만 본다.
"""

from __future__ import annotations

from typing import Any

import pytest

from registry.chat.errors import ChatSourceError
from registry.chat.skills.common import match_property, pick_class
from registry.chat.skills.parts import PartSearchSkill, PartsListSkill
from registry.chat.skills.part_stats import PartStatsSkill
from registry.chat.skills.registry import SkillRegistry
from tests.chat_fakes import check_result, run_skill, skill_ctx
from tests.mates_util import MatesWorld, search_prop

registry = SkillRegistry()
for skill in (PartSearchSkill(), PartsListSkill(), PartStatsSkill()):
    registry.register(skill)

THREAD = {"property": "규격", "value": "M8"}  # 부분 이름('나사 규격'의 일부)으로 말해도 하나로 정해진다


def run(skill_id: str, args: dict[str, Any], world: MatesWorld | None = None) -> tuple[Any, MatesWorld]:
    world = world or MatesWorld()
    result = run_skill(registry, skill_id, args, skill_ctx(world.source))
    check_result(result)
    return result, world


def facts(result: Any) -> dict[str, Any]:
    return {f.label: f.value.value for f in result.facts}


# ---------------------------------------------------------------- 이름 풀이


@pytest.mark.parametrize("text", ["Fastener", "체결 부품", "체결부품", "fastener", " 체결  부품 "])
def test_pick_class_resolves_the_family_class_by_code_or_name_ignoring_spaces(text: str) -> None:
    assert pick_class(skill_ctx(MatesWorld().source), text) == "Fastener"


def test_pick_class_falls_back_to_the_single_root_that_contains_the_word() -> None:
    assert pick_class(skill_ctx(MatesWorld().source), "기계 부품") == "MechanicalPart"  # '기계 부품'이 최상위 일치 클래스, '체결 부품'은 그 하위. '부품'만으로는 '전기 부품'도 최상위여서 모호하다(0.16.0)


def test_pick_class_asks_when_several_roots_contain_the_word_and_is_empty_when_none_does() -> None:
    ctx = skill_ctx(MatesWorld().source)
    several = pick_class(ctx, "플랜지")  # 육각플랜지볼트·육각플랜지너트는 서로 다른 최상위 일치 클래스
    assert several.outcome == "ambiguous"
    assert {row["클래스 코드"].value for row in several.tables[0].rows} >= {"HexFlangeBolt", "HexFlangeNut"}
    none = pick_class(ctx, "없는분류")
    assert none.outcome == "empty" and "찾지 못했어요" in none.reason


def test_match_property_accepts_one_partial_label_and_returns_all_when_several() -> None:
    props = [search_prop("threadSize", "나사 규격"), search_prop("outerDiameter", "외경", "decimal"), search_prop("innerDiameter", "내경", "decimal")]

    def pick(text: str) -> list[str]:
        return [p.prop_key for p in match_property(props, text, lambda p: p.prop_key, lambda p: p.label)]

    assert pick("규격") == ["threadSize"] and pick("나사규격") == ["threadSize"]
    assert pick("경") == ["outerDiameter", "innerDiameter"]  # 모호하면 전부(호출한 쪽이 되묻는다)
    assert pick("재질") == []


# ---------------------------------------------------------------- part_search


def test_part_search_by_family_name_adds_counts_per_family() -> None:
    result, world = run("part_search", {"class_code": "체결부품", "criteria": [THREAD]})
    f = facts(result)
    assert result.outcome == "found" and f["검색 클래스"] == "Fastener"
    assert f["일치한 부품 수"] == 11 and f["계열별 일치 부품 수"] == "볼트 3건 · 너트 6건 · 와셔 2건"
    assert "이 조건을 쓸 수 없어 제외한 분류" not in f
    assert result.exact_link is False and [link.target.screen for link in result.links] == ["parts"]
    assert {b.class_code for b in world.search_log} >= {"Fastener", "Bolt", "Nut", "Washer"}  # 계열마다 같은 조건으로 센다


def test_part_search_skips_families_that_cannot_use_the_condition() -> None:
    world = MatesWorld()
    world.source.property_map["Washer"] = [search_prop("material", "재질", "concept")]  # 와셔 계열에는 나사 규격이 없는 것처럼
    result, _ = run("part_search", {"class_code": "Fastener", "criteria": [{"property": "threadSize", "value": "M8"}]}, world)
    f = facts(result)
    assert f["계열별 일치 부품 수"] == "볼트 3건 · 너트 6건" and f["이 조건을 쓸 수 없어 제외한 분류"] == "와셔"


def test_part_search_inside_one_family_adds_nothing() -> None:
    result, _ = run("part_search", {"class_code": "볼트", "criteria": [THREAD]})
    f = facts(result)
    assert result.outcome == "found" and f["일치한 부품 수"] == 3 and "계열별 일치 부품 수" not in f


def test_part_search_names_the_problem_when_no_family_has_the_property() -> None:
    result, _ = run("part_search", {"class_code": "체결부품", "criteria": [{"property": "없는속성", "value": "x"}]})
    assert result.outcome == "ambiguous" and "검색 속성에 없어요" in result.reason and result.tables[0].title.startswith("'체결부품'")


def test_part_search_still_answers_when_the_family_lookup_fails() -> None:
    """계열 뿌리를 읽지 못하면 보조 사실만 빠지고 본 답은 그대로다."""
    world = MatesWorld(fail_on={"ontology_schema"}, fail_with=ChatSourceError("SCHEMA_DOWN", "읽지 못했어요"))
    result, _ = run("part_search", {"class_code": "체결부품", "criteria": [THREAD]}, world)
    f = facts(result)
    assert result.outcome == "found" and f["일치한 부품 수"] == 11 and "계열별 일치 부품 수" not in f


# ---------------------------------------------------------------- parts_list·part_stats


def test_parts_list_by_family_name_adds_counts_per_family() -> None:
    result, _ = run("parts_list", {"class_code": "체결부품"})
    f = facts(result)
    assert result.outcome == "found" and f["조건에 맞는 등록 부품 수"] == 15 and f["계열별 등록 부품 수"] == "볼트 5건 · 너트 7건 · 와셔 3건"
    assert [link.target.screen for link in result.links] == ["parts"]


def test_part_stats_count_by_family_name_adds_counts_per_family() -> None:
    result, _ = run("part_stats", {"class_code": "체결부품", "criteria": [THREAD]})
    f = facts(result)
    assert result.outcome == "found" and f["조건에 맞는 등록 부품 수"] == 11 and f["계열별 등록 부품 수"] == "볼트 3건 · 너트 6건 · 와셔 2건"


def test_part_stats_skips_families_that_cannot_use_the_condition() -> None:
    world = MatesWorld()
    world.source.property_map["Nut"] = [search_prop("material", "재질", "concept")]
    result, _ = run("part_stats", {"class_code": "Fastener", "criteria": [{"property": "threadSize", "value": "M8"}]}, world)
    f = facts(result)
    assert f["계열별 등록 부품 수"] == "볼트 3건 · 와셔 2건" and f["이 조건을 쓸 수 없어 제외한 분류"] == "너트"


def test_family_helpers_only_read() -> None:
    result, world = run("part_search", {"class_code": "체결부품", "criteria": [THREAD]})
    assert {name for name, _ in world.source.calls} <= {"classes", "search_properties", "search_parts", "ontology_schema", "parts_batch"} and result.outcome == "found"
