"""챗봇 값 대조(KAN-110, PRD-chatbot 6절 4단계): 환각 품번·숫자를 막고 정상 문장은 통과시킨다."""

from __future__ import annotations

import pytest

from registry.chat.verify import answer_tokens, verify_answer

ULID = "01HZX3Y4N5Q6R7S8T9V0W1X2Y3"
ALLOWED = ["B-10234", "P-00000000001", ULID, "검토 대기 건수", "2", "3.5", "2026-11-10", "M8", "1234", "SUS304"]


def test_all_values_present_passes() -> None:
    answer = f"B-10234와 P-00000000001이 있고 검토 건 {ULID}는 2건입니다. 갱신일은 2026-11-10입니다."
    assert verify_answer(answer, ALLOWED) == []


def test_no_digit_tokens_passes() -> None:
    assert verify_answer("조건에 맞는 결과가 없습니다.", []) == []


@pytest.mark.parametrize("answer, bad", [
    ("품번 B-10235가 있습니다.", ["B-10235"]),  # 한 글자 다른 품번
    ("품번 P-00000000002입니다.", ["P-00000000002"]),
    ("검토 건 01HZX3Y4N5Q6R7S8T9V0W1X2Y4입니다.", ["01HZX3Y4N5Q6R7S8T9V0W1X2Y4"]),  # 한 글자 다른 ULID
    ("검토 대기는 7건입니다.", ["7"]),
    ("합계는 12.5입니다.", ["12.5"]),
    ("갱신일은 2026-11-11입니다.", ["2026-11-11"]),
    ("두 건이 있고 3건은 승인 가능, 9건은 차단입니다.", ["3", "9"]),  # 3은 3.5·ULID·SUS304 속 한 조각이라 통과하지 못한다
])
def test_hallucinated_values_are_caught(answer: str, bad: list[str]) -> None:
    assert verify_answer(answer, ALLOWED) == bad


def test_fragment_of_another_number_does_not_pass() -> None:
    """'5'는 '2026-05-10'이나 '3.5'의 조각일 뿐 그 값이 아니다. '10'은 '1234'가 아니다."""
    assert verify_answer("5건", ["2026-05-10"]) == ["5"]
    assert verify_answer("5건", ["3.5"]) == ["5"]
    assert verify_answer("12건", ["1234"]) == ["12"]
    assert verify_answer("34건", ["1234"]) == ["34"]
    assert verify_answer("B-1023", ["B-10234"]) == ["B-1023"]


def test_digits_inside_codes_do_not_pass_as_standalone_values() -> None:
    """'SUS304'의 304, 'M8x30'의 30은 그 값이 따로 있는 것이 아니다. 코드 전체를 쓰면 통과한다."""
    assert verify_answer("재질 304", ["SUS304"]) == ["304"]
    assert verify_answer("길이 30", ["M8x30"]) == ["30"]
    assert verify_answer("재질 SUS304, 규격 M8x30", ["SUS304", "M8x30"]) == []
    assert verify_answer("2건", [ULID]) == ["2"]


def test_fragment_of_longer_identifier_does_not_pass() -> None:
    assert verify_answer("품번 B-10234", ["AB-10234"]) == ["B-10234"]
    assert verify_answer("P-0000000000", ["P-00000000001"]) == ["P-0000000000"]


def test_korean_particles_do_not_block_or_hide_tokens() -> None:
    assert verify_answer("B-10234에서 확인했고 P-00000000001은 없습니다.", ALLOWED) == []
    assert verify_answer("B-10299에서 확인했습니다.", ALLOWED) == ["B-10299"]
    assert answer_tokens("검토 대기는2건입니다") == ["2"]


def test_thousands_separator_is_normalized_both_ways() -> None:
    assert verify_answer("전체 1,234건", ["1234"]) == []
    assert verify_answer("전체 1234건", ["1,234"]) == []
    assert verify_answer("전체 1,235건", ["1234"]) == ["1235"]
    assert verify_answer("전체 12,345,678건", ["12345678"]) == []


def test_fullwidth_and_other_script_digits_are_normalized() -> None:
    assert verify_answer("품번 Ｂ－１０２３４", ["B-10234"]) == []
    assert verify_answer("검토 대기 ２건", ["2"]) == []
    assert verify_answer("검토 대기 ９건", ["2"]) == ["9"]
    assert verify_answer("검토 대기 ٩건", ["2"]) == ["9"]  # 아랍-인도 숫자로 대조를 피하지 못한다


def test_case_is_folded_but_violation_keeps_the_answer_form() -> None:
    assert verify_answer("sus304 재질", ["SUS304"]) == []
    assert verify_answer("p-00000000009", ["P-00000000001"]) == ["p-00000000009"]


def test_equal_numeric_value_passes() -> None:
    assert verify_answer("길이 3.50", ["3.5"]) == []
    assert verify_answer("길이 30.0", ["30"]) == []
    assert verify_answer("길이 31.0", ["30"]) == ["31.0"]


def test_number_with_unit_checks_the_number() -> None:
    assert verify_answer("길이 30mm", ["30"]) == []
    assert verify_answer("길이 31mm", ["30"]) == ["31mm"]
    assert verify_answer("길이 30mm", ["30mm"]) == []


def test_korean_dates_are_compared_as_iso_dates() -> None:
    assert verify_answer("2026년 11월 10일에 갱신", ["2026-11-10"]) == []
    assert verify_answer("2026년 11월 10일에 갱신", ["2026-11-10T09:00:00+00:00"]) == []
    assert verify_answer("2026년 11월 11일에 갱신", ["2026-11-10"]) == ["2026-11-11"]
    assert verify_answer("2026년 5월 3일", ["2026-05-03"]) == []


def test_list_markers_are_not_values() -> None:
    answer = "1. 첫째 항목\n2) 둘째 항목\n   3. 셋째 항목"
    assert verify_answer(answer, []) == []
    assert verify_answer("1. 7건입니다", []) == ["7"]


def test_question_digits_are_allowed_when_passed_in() -> None:
    assert verify_answer("M10 볼트를 찾았습니다.", ["M10 볼트 알려줘"]) == []
    assert verify_answer("M12 볼트를 찾았습니다.", ["M10 볼트 알려줘"]) == ["M12"]


def test_violations_are_ordered_and_deduplicated() -> None:
    assert verify_answer("9건, B-1, 9건, B-1, 8건", []) == ["9", "B-1", "8"]


def test_text_without_ascii_alnum_has_no_tokens() -> None:
    assert answer_tokens("모든 부품이 없습니다") == []
    assert verify_answer("", ["1"]) == []
