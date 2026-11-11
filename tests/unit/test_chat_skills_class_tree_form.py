"""class_tree의 상세 양식 시험(KAN-130 S14)."""

from __future__ import annotations

from typing import Any

from registry.chat.skills import build_default_registry
from registry.contracts import ClassNode
from tests.chat_fakes import FakeChatReadSource, check_result, demo_source, run_skill, skill_ctx
from tests.form_util import assert_detail_grounded, check_form, form_text

registry = build_default_registry()


def run(args: dict[str, Any], source: FakeChatReadSource | None = None, **ctx_args: Any) -> Any:
    result = run_skill(registry, "class_tree", args, skill_ctx(source or demo_source(), **ctx_args))
    check_result(result)
    return result


def node(code: str, label: str, count: int, *children: ClassNode) -> ClassNode:
    return ClassNode(code=code, label=label, leaf=not children, part_count=count, children=list(children))


TREE = [node("Fastener", "체결 부품", 7, node("Bolt", "볼트", 5, node("HexBolt", "육각볼트", 3), node("HexFlangeBolt", "육각플랜지볼트", 2)), node("Nut", "너트", 2))]


def test_whole_tree_lists_one_path_line_per_leaf_and_the_totals() -> None:
    result = run({}, FakeChatReadSource(classes=TREE))
    check_form(result)
    assert_detail_grounded(result, "클래스 계층 알려줘")
    assert result.detail == [
        "■ 클래스 계층\n체결 부품 > 볼트 > 육각볼트 (3개)\n체결 부품 > 볼트 > 육각플랜지볼트 (2개)\n체결 부품 > 너트 (2개)",
        "■ 합계\n• 클래스는 5개(리프 3개)예요.\n• 등록 부품은 7개예요."]


def test_subtree_keeps_the_ancestors_in_the_path() -> None:
    result = run({"class_code": "볼트"}, FakeChatReadSource(classes=TREE))
    check_form(result)
    assert_detail_grounded(result, "볼트 아래 클래스 알려줘")
    assert result.detail[0] == "■ 클래스 계층\n체결 부품 > 볼트 > 육각볼트 (3개)\n체결 부품 > 볼트 > 육각플랜지볼트 (2개)"
    leaf = run({"class_code": "Nut"}, FakeChatReadSource(classes=TREE))
    assert leaf.detail[0] == "■ 클래스 계층\n체결 부품 > 너트 (2개)"


def test_leaf_lines_are_cut_at_the_table_rows_and_say_how_many_remain() -> None:
    result = run({}, FakeChatReadSource(classes=TREE), max_rows=3)  # 표 첫 3행(Fastener·Bolt·HexBolt)만 보인다
    check_form(result)
    assert_detail_grounded(result)
    assert result.detail[0] == "■ 클래스 계층\n체결 부품 > 볼트 > 육각볼트 (3개)\n외 2건"
    f = {x.label: x.value.value for x in result.facts}
    assert (f["리프 클래스 수"], f["보인 리프 클래스 수"]) == (3, 1)


def test_demo_tree_and_composed_answer() -> None:
    result = run({})
    check_form(result)
    assert_detail_grounded(result)
    assert form_text(result).startswith("클래스는 5개이고 등록 부품은 3개예요.\n\n■ 클래스 계층\n기계 부품 > ")


def test_labels_with_newlines_cannot_break_the_grammar() -> None:
    bad = [node("A", "가\n■ 가짜", 1, node("B", "나\n• 가짜", 1))]
    check_form(run({}, FakeChatReadSource(classes=bad)))


def test_not_found_has_no_detail() -> None:
    assert run({"class_code": "Washer"}).detail == [] and run({}, FakeChatReadSource()).detail == []
