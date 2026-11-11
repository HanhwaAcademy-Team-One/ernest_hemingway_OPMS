"""part_stats의 상세 양식 시험(KAN-130 S14). 값은 part_insight 시험의 작은 부품 세계(볼트)와 계열 시험의 세계(볼트·너트·와셔)를 쓴다."""

from __future__ import annotations

from typing import Any

from tests.chat_fakes import check_result, run_skill, skill_ctx
from tests.form_util import assert_detail_grounded, check_form, form_text
from tests.mates_util import MatesWorld, search_prop
from tests.unit.test_chat_skills_part_insight import BOLT_VIEWS, bolt, node, registry, run, world


def facts(result: Any) -> dict[str, Any]:
    return {f.label: f.value.value for f in result.facts}


def test_group_by_shows_basis_and_distribution_with_shares() -> None:
    result, _ = run("part_stats", {"group_by": "재질"})
    check_form(result)
    assert_detail_grounded(result, "재질별로 몇 개야?")
    assert result.detail[0] == "■ 집계 기준\n• 분류: 체결 부품(Fastener)\n• 나눈 속성: 재질\n• 조건: 없음\n• 조건에 맞는 등록 부품: 5건"
    assert result.detail[1] == "■ 재질별 분포\nSUS304 · 2개 (40%)\nSCM435 · 1개 (20%)\nSUS316 · 1개 (20%)\n값 없음 · 1개 (20%)"
    assert len(result.detail) == 2
    assert [t.title for t in result.tables] == ["재질별 부품 수", "재질별 분포 비율(%)"]  # 기존 표는 그대로, 비율은 새 표에 둔다


def test_group_by_with_conditions_lists_the_interpreted_conditions() -> None:
    result, _ = run("part_stats", {"class_code": "Bolt", "group_by": "재질", "criteria": [{"property": "threadSize", "value": "M8"}]})
    check_form(result)
    assert_detail_grounded(result, "M8 볼트 재질별로 몇 개야?")
    assert result.detail[0].splitlines() == ["■ 집계 기준", "• 분류: 볼트(Bolt)", "• 나눈 속성: 재질", "• 조건: threadSize = M8", "• 조건에 맞는 등록 부품: 3건"]
    assert result.detail[1].splitlines()[1:] == ["SUS304 · 2개 (66.7%)", "SUS316 · 1개 (33.3%)"]


def test_by_class_shows_basis_and_share_lines_including_direct_registrations() -> None:
    result, _ = run("part_stats", {})
    check_form(result)
    assert_detail_grounded(result, "클래스별로 몇 개야?")
    assert result.detail == ["■ 집계 기준\n• 분류: 전체 클래스\n• 조건에 맞는 등록 부품: 5건",
                             "■ 클래스별 부품 수\n육각볼트 · 3개 (60%)\n육각플랜지볼트 · 2개 (40%)"]
    tree = node("Bolt", "볼트", 7, node("HexBolt", "육각볼트", 3), node("Flat", "납작볼트", 2))  # 볼트에 직접 등록된 부품 2건
    direct, _ = run("part_stats", {}, world(BOLT_VIEWS, [tree]))
    check_form(direct)
    assert_detail_grounded(direct)
    assert direct.detail[1].splitlines()[-1] == "리프가 아닌 클래스에 직접 등록 · 2개 (28.6%)"


def test_by_class_scope_names_the_class() -> None:
    result, _ = run("part_stats", {"class_code": "볼트"})
    assert result.detail[0].splitlines()[1] == "• 분류: 볼트(Bolt)"
    check_form(result)
    assert_detail_grounded(result)


def test_criteria_only_has_just_the_basis() -> None:
    result, _ = run("part_stats", {"class_code": "볼트", "criteria": [{"property": "재질", "value": "SUS304"}]})
    check_form(result)
    assert_detail_grounded(result, "SUS304 볼트 몇 개?")
    assert result.detail == ["■ 집계 기준\n• 분류: 볼트(Bolt)\n• 조건: material = SUS304\n• 조건에 맞는 등록 부품: 2건"]


def test_distribution_is_cut_at_the_table_rows_and_says_how_many_remain() -> None:
    result, _ = run("part_stats", {"group_by": "재질"}, max_rows=2)
    check_form(result)
    assert_detail_grounded(result)
    assert result.detail[1].splitlines() == ["■ 재질별 분포", "SUS304 · 2개 (40%)", "SCM435 · 1개 (20%)", "외 2건"]
    assert facts(result)["값 묶음 수"] == 4 and facts(result)["보인 값 묶음 수"] == 2  # 외 N건의 N(4-2)이 사실의 두 정수 차다


def test_family_counts_and_skipped_families_are_sections() -> None:
    world_ = MatesWorld()
    world_.source.property_map["Nut"] = [search_prop("material", "재질", "concept")]
    result = run_skill(registry, "part_stats", {"class_code": "Fastener", "criteria": [{"property": "threadSize", "value": "M8"}]}, skill_ctx(world_.source))
    check_result(result)
    check_form(result)
    assert_detail_grounded(result, "체결 부품 중 M8은 몇 개야?")
    assert result.detail[1] == "■ 계열별 건수\n볼트 · 3건\n와셔 · 2건"
    assert result.detail[2] == "■ 이 조건을 쓸 수 없어 제외한 분류\n• 너트"
    plain = run_skill(registry, "part_stats", {"class_code": "체결부품", "criteria": [{"property": "threadSize", "value": "M8"}]}, skill_ctx(MatesWorld().source))
    check_form(plain)
    assert [b.splitlines()[0] for b in plain.detail] == ["■ 집계 기준", "■ 계열별 건수"]
    assert plain.detail[1] == "■ 계열별 건수\n볼트 · 3건\n너트 · 6건\n와셔 · 2건"


def test_untrusted_value_text_cannot_break_the_grammar() -> None:
    views = [bolt("B-1", "M8", 30, "X\n■ 가짜 제목\n• 가짜 글머리"), bolt("B-2", "M8", 30, "X\n■ 가짜 제목\n• 가짜 글머리")]
    result, _ = run("part_stats", {"group_by": "재질"}, world(views, [node("Fastener", "체결 부품", 2, node("HexBolt", "육각볼트", 2))]))
    check_form(result)


def test_no_detail_when_not_found() -> None:
    assert run("part_stats", {"group_by": "재질", "class_code": "Bolt", "criteria": [{"property": "재질", "value": "Ti"}]})[0].detail == []
    empty, _ = run("part_stats", {}, world([], [node("Fastener", "체결 부품", 0)]))
    assert empty.outcome == "empty" and empty.detail == []


def test_composed_answer_example() -> None:
    result, _ = run("part_stats", {"group_by": "재질"})
    text = form_text(result)
    assert text.startswith("재질별로 3가지 값이 있고, 조건에 맞는 등록 부품은 5건이에요.\n\n■ 집계 기준\n")
