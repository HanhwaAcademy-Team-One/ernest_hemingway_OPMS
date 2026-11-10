"""챗봇 답 문장의 형식(11/10 사용자 요구): 해요체 대화체, 첫 줄 결론 + 줄바꿈 `• ` 글머리, 마크다운 없음.

- tidy_answer(순수 함수): LLM 문장의 마크다운을 코드가 한 번 정리한다.
- 코드 문장·데모 문장은 모두 같은 뼈대(첫 줄 결론, 빈 줄 하나, `• ` 줄, 링크가 있을 때만 버튼 안내 줄)를 지킨다.
- 정리한 뒤에도 값 대조(verify)는 약해지지 않는다.
"""

from __future__ import annotations

import re
from typing import Any

import pytest

from registry.chat.answering import (
    LINK_SENTENCE, ChatAnswerDraft, ambiguous_answer, answer_found, clarify_answer, empty_answer, error_answer, found_answer,
    greeting_answer, navigation_ambiguous_answer, plan_failed_answer, suggestion_line, timeout_answer, unsupported_answer,
)
from registry.chat.demo_llm import draft_for
from registry.chat.tidy import BULLET, tidy_answer
from registry.chat.verify import answer_tokens, verify_answer
from registry.llm.client import load_prompt
from tests.chat_service_util import chat_schemas, chat_settings, draft_of, fact, link, table  # noqa: F401
from tests.fakes import FakeLLM

pytestmark = pytest.mark.usefixtures("chat_schemas")

SETTINGS = chat_settings()
CALL = SETTINGS.call
AGENT = SETTINGS.agent_name
A, B = "registry_state:review_queue", "part_master:parts_list"
FACTS = [fact("검토 대기 건수", 2, A), fact("승인 가능 건수", 1, A)]
TABLES = [table("검토 대기 목록", ["검토 번호", "상태"], [["rv-0003", "승인 가능"], ["rv-0009", "오류 확인 필요"]], B)]
LINKS = [link("검토 대기 열기", "review_queue")]
EXAMPLES = ["검토 대기 알려줘", "클래스 계층 알려줘"]


def big_table(rows: int) -> Any:
    return table("검토 대기 목록", ["검토 번호", "상태"], [[f"rv-{i:04d}", "승인 가능"] for i in range(1, rows + 1)], B)


# ---------------------------------------------------------------------------- tidy_answer

@pytest.mark.parametrize("text, expected", [
    ("검토 대기는 **2건**이에요.", "검토 대기는 2건이에요."),
    ("`rv-0003`은 승인 가능해요.", "rv-0003은 승인 가능해요."),
    ("## 결과\n검토 대기는 2건이에요.", "결과\n검토 대기는 2건이에요."),
    ("  ### 결과", "결과"),
    ("- 승인 가능 1건\n* 조치 필요 1건", "• 승인 가능 1건\n• 조치 필요 1건"),
    ("  - 들여쓴 줄", "• 들여쓴 줄"),
    ("•승인 가능 1건\n•  조치 필요 1건", "• 승인 가능 1건\n• 조치 필요 1건"),
    ("| 번호 | 상태 |\n|---|---|\n| rv-0003 | 승인 가능 |", "번호 상태\nrv-0003 승인 가능"),
    ("첫 줄\r\n둘째 줄\r셋째 줄", "첫 줄\n둘째 줄\n셋째 줄"),
    ("줄 끝 공백   \n다음 줄\t", "줄 끝 공백\n다음 줄"),
    ("결론이에요.\n\n\n\n• 값", "결론이에요.\n\n• 값"),
    ("   앞뒤 공백이에요.  \n\n", "앞뒤 공백이에요."),
    ("* **라벨**: 값", "• 라벨: 값"),
    ("", ""),
])
def test_tidy_answer_removes_markdown_and_normalizes_whitespace(text: str, expected: str) -> None:
    assert tidy_answer(text) == expected


def test_tidy_answer_keeps_what_is_allowed_and_is_idempotent() -> None:
    text = "현재 검토 대기는 9건이에요.\n\n• 승인 가능 5건\n• 목록: rv-0001, rv-0002 외 7건\n\n자세한 내용은 아래 버튼으로 볼 수 있어요."
    assert tidy_answer(text) == text and tidy_answer(tidy_answer(text)) == text
    messy = "## 결과\r\n\r\n\r\n\r\n- **승인 가능** 5건  \r\n* `조치 필요` 4건"
    once = tidy_answer(messy)
    assert once == "결과\n\n• 승인 가능 5건\n• 조치 필요 4건" and tidy_answer(once) == once


def test_tidy_answer_does_not_touch_negative_numbers_or_hyphenated_codes() -> None:
    assert tidy_answer("-5도에서 B-10234를 봤어요.") == "-5도에서 B-10234를 봤어요."
    assert tidy_answer("규격은 M8x30-A예요.") == "규격은 M8x30-A예요."


# ---------------------------------------------------------------------------- 값 대조는 약해지지 않는다

def test_bullets_and_newlines_do_not_break_token_extraction() -> None:
    text = "검토 대기는 2건이에요.\n\n• 승인 가능 1건\n• 목록: rv-0003, rv-0009 외 4건\n\n끝이에요."
    assert answer_tokens(text) == ["2", "1", "rv-0003", "rv-0009", "4"]
    assert verify_answer(text, ["2", "1", "rv-0003", "rv-0009", "4"]) == []
    assert verify_answer(text, ["2", "1", "rv-0003", "rv-0009"]) == ["4"]  # 파생 값이 허용 집합에 없으면 걸린다


def test_a_hallucinated_value_on_a_bullet_line_is_still_caught() -> None:
    text = "검토 대기는 2건이에요.\n\n• 승인 가능 7건\n• 품번: P-00000000099"
    assert verify_answer(text, ["2", "rv-0003"]) == ["7", "P-00000000099"]


def test_leading_list_numbers_are_still_not_values_but_bullets_values_are_checked() -> None:
    assert verify_answer("1. 첫째 항목이에요.\n2) 둘째 항목이에요.", []) == []
    assert verify_answer("• 3건이에요.", []) == ["3"]
    assert verify_answer("• 3. 항목이에요.", []) == ["3"]  # 글머리 뒤의 숫자는 목록 번호가 아니라 값으로 본다


# ---------------------------------------------------------------------------- LLM 문장은 정리한 뒤 대조한다

def ask(text: str, facts: Any = FACTS, tables: Any = TABLES, links: Any = ()) -> Any:
    llm = FakeLLM({ChatAnswerDraft: [draft_of(text)]})
    return answer_found(llm, SETTINGS, "검토 대기 몇 건이야?", facts, tables, links)


def test_markdown_in_the_llm_sentence_is_tidied_and_then_passes() -> None:
    answer = ask("**검토 대기는 2건**이에요.\n\n\n\n- 승인 가능 1건\n* 목록: `rv-0003`, rv-0009\n")
    assert answer.policy_reference is None
    assert answer.text == "검토 대기는 2건이에요.\n\n• 승인 가능 1건\n• 목록: rv-0003, rv-0009"


def test_markdown_table_in_the_llm_sentence_is_flattened_and_still_value_checked() -> None:
    ok = ask("| 번호 | 상태 |\n|---|---|\n| rv-0003 | 승인 가능 |")
    assert ok.policy_reference is None and "|" not in ok.text and "-" * 3 not in ok.text
    bad = ask("| 번호 | 상태 |\n|---|---|\n| rv-0042 | 승인 가능 |")
    assert bad.policy_reference == "answer_fallback" and "rv-0042" not in bad.text


def test_tidied_text_that_is_too_long_still_falls_back() -> None:
    limit = CALL.answer_max_chars
    assert ask("가" * limit).policy_reference is None
    assert ask("**" + "가" * (limit + 1)).policy_reference == "answer_fallback"
    assert ask("**" + "**").policy_reference == "answer_fallback"  # 정리하면 빈 문장


def test_button_line_is_added_after_a_blank_line_and_not_twice() -> None:
    added = ask("검토 대기는 2건이에요.\n\n• 승인 가능 1건", links=LINKS)
    assert added.text == f"검토 대기는 2건이에요.\n\n• 승인 가능 1건\n\n{LINK_SENTENCE}"
    kept = ask(f"검토 대기는 2건이에요.\n\n{LINK_SENTENCE}", links=LINKS)
    assert kept.text.count("아래 버튼") == 1
    assert "\n\n\n" not in added.text and "\n\n\n" not in kept.text


# ---------------------------------------------------------------------------- 코드 문장의 형식

def sentences() -> dict[str, str]:
    """모든 코드 문장 생성기의 대표 출력(링크 있음·없음, 사유 있음·없음, 일부 실패 포함)."""
    cut = big_table(9).model_copy(update={"truncated": True})
    return {
        "found": found_answer(FACTS, TABLES, CALL).text,
        "found_links": found_answer(FACTS, TABLES, CALL, LINKS).text,
        "found_many": found_answer(FACTS * 6, [big_table(9)], CALL, LINKS).text,
        "found_cut": found_answer([], [cut], CALL).text,
        "found_nothing": found_answer([], [], CALL).text,
        "empty": empty_answer(["품번 'B-99999'에 해당하는 등록 부품이 없습니다."]).text,
        "empty_plain": empty_answer([]).text,
        "empty_partial": empty_answer(["사유"], partial=True).text,
        "error": error_answer(["저장소에 연결하지 못했습니다."]).text,
        "error_plain": error_answer([]).text,
        "ambiguous": ambiguous_answer(["'볼트'에 맞는 부품이 여러 개입니다."], False, [big_table(9)], CALL.answer_preview_rows).text,
        "ambiguous_plain": ambiguous_answer([]).text,
        "ambiguous_partial": ambiguous_answer([], True, TABLES, 2).text,
        "navigation": navigation_ambiguous_answer([f"화면{i}" for i in range(6)], CALL.answer_preview_facts).text,
        "plan_failed": plan_failed_answer().text,
        "timeout": timeout_answer().text,
        "greeting": greeting_answer(EXAMPLES, AGENT).text,
        "unsupported": unsupported_answer(EXAMPLES, AGENT).text,
        "clarify": clarify_answer(EXAMPLES).text,
        "demo": draft_for(DEMO_PROMPT).answer,
    }


DEMO_PROMPT = (
    '<facts>[{"label": "검토 대기 건수", "value": 9}, {"label": "승인 가능", "value": 5}]</facts>'
    '<tables>[{"title": "검토 대기 목록", "columns": ["검토 번호"], "rows": [{"검토 번호": "rv-0001"}, {"검토 번호": "rv-0002"}],'
    ' "truncated": false, "row_count": 2, "extra_rows": 0}]</tables>'
    '<preview>[{"max_facts": 4, "extra_facts": 0, "max_rows": 5}]</preview><links>[{"label": "열기"}]</links>')


@pytest.mark.parametrize("name", list(sentences()))
def test_every_code_sentence_follows_the_format(name: str) -> None:
    text = sentences()[name]
    lines = text.split("\n")
    assert text == text.strip() and "\n\n\n" not in text  # 연속 줄바꿈은 둘까지
    assert lines[0] and not lines[0].startswith(BULLET)  # 첫 줄은 결론이다
    assert not any(line != line.rstrip() for line in lines)  # 줄 끝 공백 없음
    assert not re.search(r"\*\*|`|^#|\|", text, re.M)  # 마크다운 없음
    assert not any(re.match(r"\s*(?:[-*+]\s|\d+[.)]\s)", line) for line in lines)  # 허용 글머리는 '• '뿐
    for i, line in enumerate(lines):
        if line.startswith("•"):
            assert line.startswith(BULLET) and line[2:].strip() == line[2:]
            assert lines[i - 1].startswith(BULLET) or lines[i - 1] == "" or i == 1  # 글머리는 한 덩어리다
    assert tidy_answer(text) == text  # 코드 문장은 정리해도 그대로다


@pytest.mark.parametrize("name", ["found", "found_many", "found_cut", "ambiguous", "ambiguous_partial", "navigation", "demo"])
def test_bullet_sentences_have_one_blank_line_before_and_after_the_bullets(name: str) -> None:
    text = sentences()[name]
    head, rest = text.split("\n\n", 1)
    assert "\n" not in head or name in {"ambiguous"}  # 첫 문단은 결론 줄(ambiguous는 사유 줄이 더 올 수 있다)
    assert rest.startswith(BULLET)
    bullets = rest.split("\n\n")[0].split("\n")
    assert all(line.startswith(BULLET) for line in bullets) and bullets


def test_found_code_sentence_matches_the_documented_shape() -> None:
    nine = [fact("검토 대기 전체", 9, A)]
    text = found_answer(nine, [big_table(9)], CALL, LINKS).text
    assert text == ("조회 결과를 알려 드려요.\n\n• 검토 대기 전체: 9\n"
                    "• 검토 대기 목록: rv-0001, rv-0002, rv-0003, rv-0004, rv-0005 외 4건\n\n" + LINK_SENTENCE)
    lines = text.split("\n")
    assert lines[1] == "" and lines[-2] == "" and lines.count("") == 2  # 빈 줄은 문단 구분용으로 두 번(결론 뒤, 버튼 안내 앞)


def test_extra_facts_become_one_summary_bullet() -> None:
    many = [fact(f"항목{i}", i + 100, A) for i in range(CALL.answer_preview_facts + 2)]
    lines = found_answer(many, [], CALL).text.split("\n")
    assert lines[-1] == "• 외 2개 항목" and sum(1 for line in lines if line.startswith(BULLET)) == CALL.answer_preview_facts + 1


def test_button_guide_line_appears_only_when_there_are_links() -> None:
    for build in (lambda ls: found_answer(FACTS, TABLES, CALL, ls).text, lambda ls: found_answer([], [], CALL, ls).text,
                  lambda ls: draft_for(DEMO_PROMPT.replace('[{"label": "열기"}]', "[]" if not ls else '[{"label": "열기"}]')).answer):
        assert LINK_SENTENCE not in build(())
        with_links = build(LINKS)
        assert with_links.endswith(LINK_SENTENCE) and with_links.count("아래 버튼") == 1


def test_error_and_empty_sentences_are_short_and_conversational() -> None:
    assert error_answer([]).text == "조회하지 못했어요.\n잠시 후 다시 시도해 주세요."
    assert empty_answer(["품번 'B-99999'에 해당하는 등록 부품이 없어요."]).text == (
        "조건에 맞는 결과가 없어요.\n품번 'B-99999'에 해당하는 등록 부품이 없어요.\n\n조건을 바꿔서 다시 물어봐 주세요.")


def test_example_line_stays_one_line_after_the_sentences() -> None:
    for text in (greeting_answer(EXAMPLES, AGENT).text, unsupported_answer(EXAMPLES, AGENT).text, clarify_answer(EXAMPLES).text):
        assert text.endswith(suggestion_line(EXAMPLES)) and text.count("이렇게 물어보세요") == 1
        assert "\n\n" not in text


def test_code_sentences_have_no_other_value_than_the_inputs() -> None:
    """코드 문장의 숫자는 입력 값과 코드가 센 파생 값뿐이다(해요체로 바꿔도 새 값을 만들지 않는다)."""
    text = found_answer(FACTS, [big_table(9)], CALL, LINKS).text
    allowed = ["검토 대기 건수", "2", "1", *[f"rv-{i:04d}" for i in range(1, 10)], "4"]
    assert verify_answer(text, allowed) == []


# ---------------------------------------------------------------------------- 프롬프트 계약

def test_answer_prompt_tells_the_new_format_and_marks_examples_as_fake() -> None:
    system = load_prompt("chat_answer").chat().messages[0].prompt.template
    for needed in ("해요체", '"• "', "첫 줄", "빈 줄", "마크다운", "예시", "실제 사실이 아니니", "외 N건", "facts와 tables에 있는 값만"):
        assert needed in system
    assert "글머리표를 쓰지 않는다" not in system  # 옛 규칙(글머리 금지)은 없다
    assert "한두 문장이고" not in system


def test_talk_prompt_tells_the_polite_style_and_line_breaks() -> None:
    system = load_prompt("chat_talk").chat().messages[0].prompt.template
    for needed in ("해요체", "두 문장 이내", "줄바꿈", "이렇게 물어보세요", "마크다운"):
        assert needed in system
    assert "존댓말을 쓴다" not in system
