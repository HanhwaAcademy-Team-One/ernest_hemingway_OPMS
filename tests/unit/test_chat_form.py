"""상세 양식 문법(KAN-130 S9, registry/chat/form.py)과 시험 도우미(tests/form_util.py): 줄·섹션·항목 모양, 믿을 수 없는 글 방어, 상한 줄이기, 근거 검사."""

from __future__ import annotations

from dataclasses import replace

import pytest

from registry.chat.answering import FOUND_HEADLINE, LINK_SENTENCE, form_answer
from registry.chat.form import (
    CUT_NOTE, SECTION_MARK, bullets, compose_form, count_title, describe, fit_blocks, item, join_blocks, labelled, more, one_line, section,
)
from registry.chat.settings import load_chat_settings
from registry.chat.skills.base import SkillResult
from tests.chat_service_util import SRC, fact, found, link, table
from tests.form_util import assert_detail_grounded, check_form, form_text

# ---------------------------------------------------------------- 한 줄 만들기(믿을 수 없는 글 방어)


def test_one_line_removes_newlines_controls_and_hidden_characters() -> None:
    assert one_line("가\n나\r\n다\t라") == "가 나 다 라"
    assert one_line("가\u202e나\u200b다") == "가 나 다"  # 방향 제어·폭 없는 공백은 공백으로
    assert one_line("  앞뒤   공백   ") == "앞뒤 공백"
    assert one_line("") == ""


def test_one_line_drops_leading_grammar_marks_so_values_cannot_make_headings_or_bullets() -> None:
    assert one_line("■ 가짜 제목") == "가짜 제목"
    assert one_line("• 가짜 글머리") == "가짜 글머리"
    assert one_line("값 ■ 중간은 그대로") == "값 ■ 중간은 그대로"


def test_one_line_truncates_with_an_ellipsis_and_keeps_short_text() -> None:
    assert one_line("가나다라마", 3) == "가나다…"
    assert one_line("가나다", 3) == "가나다"
    assert one_line("가나다 라마", 3) == "가나다…"  # 자른 끝의 공백은 지운다


# ---------------------------------------------------------------- 섹션·항목·글머리


def test_section_is_one_block_with_a_heading_line_and_item_lines() -> None:
    block = section(count_title("와셔", 2), [item("P-00000000037", "평와셔 · M20"), item("P-00000000038", "톱니와셔 · M20")])
    assert block == "■ 와셔 (2건)\nP-00000000037\n평와셔 · M20\nP-00000000038\n톱니와셔 · M20"
    assert block.startswith(SECTION_MARK) and "\n\n" not in block  # 블록 안에는 빈 줄이 없다(항목 사이도)


def test_section_without_items_or_title_is_empty() -> None:
    assert section("와셔", []) == "" and section("와셔", ["", "  "]) == "" and section("", ["항목"]) == ""


def test_item_puts_the_description_on_the_next_line_and_joins_a_list_with_dots() -> None:
    assert item("P-1", "평와셔 · M20") == "P-1\n평와셔 · M20"
    assert item("P-1", ["평와셔", "M20", "", "내경 21 mm"]) == "P-1\n평와셔 · M20 · 내경 21 mm"  # 빈 값은 '-'로 채우지 않고 뺀다
    assert item("P-1") == "P-1" and item("P-1", "") == "P-1" and item("P-1", [""]) == "P-1"


def test_values_with_newlines_cannot_break_the_grammar() -> None:
    """사람이 쓴 글·문서에서 온 값에 줄바꿈과 `■`·`• `가 있어도 항목은 줄 둘이고 제목·글머리가 새로 생기지 않는다."""
    hostile = "첫줄\n■ 가짜 제목\n• 가짜 글머리\n\n끝"
    block = section("섹션", [item("P-1", hostile)])
    assert block == "■ 섹션\nP-1\n첫줄 ■ 가짜 제목 • 가짜 글머리 끝"
    assert [line for line in block.split("\n") if line.startswith(SECTION_MARK)] == ["■ 섹션"]
    assert section("제목\n■ 둘째", ["항목"]).split("\n")[0] == "■ 제목 ■ 둘째"


def test_describe_bullets_more_labelled_and_titles() -> None:
    assert describe(["평와셔", "  ", "M20"]) == "평와셔 · M20"
    assert bullets(["하나", "", "• 둘"]) == ["• 하나", "• 둘"]
    assert more(4) == "외 4건" and count_title("너트", 3) == "너트 (3건)" and labelled("내경", "21 mm") == "내경 21 mm"


def test_bullet_lines_in_a_section_stay_bullets_and_other_lines_stay_plain() -> None:
    block = section("짝인 이유", [*bullets(["규칙: 같아야 한다", "너트: M8 = M8"]), more(2)])
    assert block == "■ 짝인 이유\n• 규칙: 같아야 한다\n• 너트: M8 = M8\n외 2건"


def test_join_blocks_and_compose_form_use_one_blank_line() -> None:
    assert join_blocks(["가", "", "나"]) == "가\n\n나"
    assert compose_form("결론이에요.", ["■ 가\n항목", "■ 나\n항목"], [LINK_SENTENCE]) == f"결론이에요.\n\n■ 가\n항목\n\n■ 나\n항목\n\n{LINK_SENTENCE}"
    assert compose_form("결론이에요.", []) == "결론이에요."
    assert "\n\n\n" not in compose_form("결론이에요.", ["■ 가\n항목", ""], [""])


# ---------------------------------------------------------------- 상한 줄이기


def block(name: str, lines: int = 3, width: int = 10) -> str:
    return section(name, [f"{i:02d} " + "가" * width for i in range(lines)])


def test_fit_blocks_keeps_everything_that_fits() -> None:
    blocks = [block("가"), block("나")]
    assert fit_blocks(blocks, len(join_blocks(blocks))) == blocks  # 딱 맞으면 그대로(경계 포함)


def test_fit_blocks_drops_trailing_blocks_whole_and_adds_the_note_once() -> None:
    blocks = [block("가"), block("나"), block("다")]
    limit = len(join_blocks(blocks[:2]))
    assert fit_blocks(blocks, limit) == [blocks[0], blocks[1], CUT_NOTE]
    assert fit_blocks(blocks, limit - 1) == [blocks[0], CUT_NOTE]  # 한 글자만 모자라도 블록 중간에서 자르지 않고 통째로 뺀다
    assert join_blocks(fit_blocks(blocks, limit - 1)).count(CUT_NOTE) == 1


def test_fit_blocks_never_cuts_inside_a_block_and_keeps_the_first_even_when_too_big() -> None:
    big = block("크다", lines=30)
    assert fit_blocks([big, block("가")], 10) == [big, CUT_NOTE]  # 아무것도 안 보이는 답은 없다
    assert fit_blocks([], 10) == [] and fit_blocks(["", block("가")], 1000) == [block("가")]


def test_fit_blocks_stops_at_the_first_block_that_does_not_fit() -> None:
    """큰 블록 뒤의 작은 블록을 앞으로 당겨 싣지 않는다(순서가 중요도다)."""
    small, big = block("작다", 1), block("크다", 12)
    assert fit_blocks([small, big, small], len(small) + 20) == [small, CUT_NOTE]


# ---------------------------------------------------------------- 답 조립(form_answer)

CALL = load_chat_settings(environ={}).call


def result_with(blocks: list[str], *, headline: str | None = "결론이에요.", links: bool = False) -> SkillResult:
    base = found(facts=[fact("건수", 2)], tables=[table("부품", ["품번"], [["P-00000000037"]])], links=[link("열기", "parts")] if links else [])
    return replace(base, headline=headline, detail=blocks)


def test_form_answer_is_headline_then_blocks_then_the_button_line_only_when_links_exist() -> None:
    blocks = ["■ 가\nP-00000000037\n평와셔"]
    assert form_text(result_with(blocks)) == "결론이에요.\n\n■ 가\nP-00000000037\n평와셔"
    assert form_text(result_with(blocks, links=True)) == f"결론이에요.\n\n■ 가\nP-00000000037\n평와셔\n\n{LINK_SENTENCE}"
    assert form_text(result_with(blocks, headline=None)).startswith(FOUND_HEADLINE)


def test_form_answer_sources_are_the_data_sources_and_the_code_sentence_policy() -> None:
    result = result_with(["■ 가\n항목"])
    answer = form_answer(CALL, result.facts, result.tables, result.links, result.headline, result.detail)
    assert answer.source_ids == [SRC, "system_policy:answer_form"] and answer.policy_reference == "answer_form"


def test_form_answer_applies_the_detail_cap_from_settings() -> None:
    blocks = [block("가", 10, 40), block("나", 10, 40)]
    call = CALL.model_copy(update={"answer_detail_max_chars": len(blocks[0]) + 5})
    answer = form_answer(call, [], [], [], "결론이에요.", blocks)
    assert answer.text == f"결론이에요.\n\n{blocks[0]}\n\n{CUT_NOTE}"


# ---------------------------------------------------------------- 시험 도우미: 문법 검사와 근거 검사


def test_check_form_accepts_a_well_formed_result_and_rejects_each_violation() -> None:
    good = result_with([section("와셔 (1건)", [item("P-00000000037", "평와셔")]), section("짝인 이유", bullets(["규칙이에요"]))])
    check_form(good)
    bad_blocks = {
        "제목이 없다": "P-1\n평와셔",
        "항목이 없다": "■ 와셔",
        "블록 안 빈 줄": "■ 와셔\nP-1\n\n평와셔",
        "제목 둘": "■ 와셔\nP-1\n■ 너트\nP-2",
        "이모지": "■ 와셔\nP-1\n평와셔 \U0001F600",
        "글머리 모양": "■ 와셔\n•붙은 글머리",
        "제어 문자": "■ 와셔\nP-1\u202e\n평와셔",
    }
    for why, text in bad_blocks.items():
        with pytest.raises(AssertionError):
            check_form(result_with([text]))
        assert why  # 어느 위반인지 시험 출력에 남긴다
    with pytest.raises(AssertionError, match="양식이 없는"):
        check_form(result_with([]))
    with pytest.raises(AssertionError, match="협력사 품번"):
        check_form(good, supplier_part_nos=["평와셔"])


def test_assert_detail_grounded_passes_for_values_from_facts_tables_question_and_headline() -> None:
    result = replace(found(facts=[fact("개수", 7), fact("보인 수", 3), fact("기준", "M8")], tables=[table("부품", ["품번", "속성"], [["N-0001", "피치 1.25 mm"]])]),
                     headline="P-00000000011에 맞는 부품은 1건이에요.",
                     detail=["■ 너트 (7건)\nN-0001\n육각너트 · M8 · 피치 1.25 mm\n외 4건", "■ 질문\nP-00000000099를 물었어요"])
    assert_detail_grounded(result, "P-00000000099 짝 알려줘")


@pytest.mark.parametrize("line, token", [
    ("N-0002", "N-0002"),  # 표에 없는 품번
    ("피치 1.5 mm", "1.5"),  # 사실·표에 없는 수
    ("2026-11-10에 등록", "2026-11-10"),  # 근거 없는 날짜
])
def test_assert_detail_grounded_catches_invented_values(line: str, token: str) -> None:
    result = replace(found(facts=[fact("개수", 7)], tables=[table("부품", ["품번"], [["N-0001"]])]), detail=[f"■ 섹션\n{line}"])
    with pytest.raises(AssertionError, match=token):
        assert_detail_grounded(result, "짝 알려줘")


def test_assert_detail_grounded_allows_counts_derived_from_facts_but_nothing_else() -> None:
    """`외 N건`의 N은 사실 속 두 수의 차(전체 − 보인 수)로 허용한다. 그 밖의 수는 허용하지 않는다."""
    facts = [fact("너트 맞는 부품 수", 7), fact("보인 부품 수", 3)]
    ok = replace(found(facts=facts), detail=["■ 너트 (7건)\n외 4건"])
    assert_detail_grounded(ok)
    wrong = replace(found(facts=facts), detail=["■ 너트 (7건)\n외 5건"])
    with pytest.raises(AssertionError, match="5"):
        assert_detail_grounded(wrong)
    assert_detail_grounded(wrong, extra=["5"])  # 사실에 없는 코드 계산 값은 시험이 이유를 달아 명시한다
