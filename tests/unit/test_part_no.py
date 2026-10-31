"""품번 형식(PartNoFormat)과 예약 닫힌 목록(CR-001 7절 단위 항목)."""

from __future__ import annotations

import pytest

from registry.part_no import (
    ORIGIN_IMPORT,
    ORIGIN_REVIEW,
    ORIGIN_SEED,
    ORIGINS,
    VOID_LINKED,
    VOID_PART_NO_COLLISION,
    VOID_REASONS,
    VOID_REJECTED,
    PartNoExhausted,
    PartNoFormat,
    PartNoFormatMismatch,
    PartNoFormatUnrecorded,
    check_origin,
    check_void_reason,
)
from registry.retry import is_transient

SIX = PartNoFormat(prefix="P-", digits=6)
ELEVEN = PartNoFormat(prefix="P-", digits=11)


@pytest.mark.parametrize(("fmt", "n", "expected"), [
    (SIX, 1, "P-000001"), (SIX, 1234, "P-001234"), (SIX, 999_999, "P-999999"),
    (ELEVEN, 1, "P-00000000001"), (ELEVEN, 99_999_999_999, "P-99999999999"),
])
def test_format_is_zero_padded_fixed_width(fmt: PartNoFormat, n: int, expected: str) -> None:
    assert fmt.format(n) == expected
    assert len(fmt.format(n)) == len(fmt.prefix) + fmt.digits


def test_max_is_largest_number_of_digits() -> None:
    assert SIX.max == 999_999
    assert ELEVEN.max == 99_999_999_999


@pytest.mark.parametrize("fmt", [SIX, ELEVEN])
def test_format_beyond_max_raises_exhausted(fmt: PartNoFormat) -> None:
    with pytest.raises(PartNoExhausted) as exc:
        fmt.format(fmt.max + 1)
    assert (exc.value.fmt, exc.value.n) == (fmt, fmt.max + 1)


@pytest.mark.parametrize("n", [0, -1])
def test_format_rejects_zero_and_negative(n: int) -> None:
    with pytest.raises(PartNoExhausted):
        SIX.format(n)


@pytest.mark.parametrize("n", [True, 1.0, "1"])
def test_format_rejects_non_int(n: object) -> None:
    with pytest.raises(TypeError):
        SIX.format(n)  # type: ignore[arg-type]


def test_sort_order_equals_number_order() -> None:
    nums = [1, 9, 10, 99, 100, 12_345]
    assert sorted(ELEVEN.format(n) for n in nums) == [ELEVEN.format(n) for n in nums]


@pytest.mark.parametrize(("fmt", "part_no", "seq"), [
    (SIX, "P-000001", 1), (SIX, "P-999999", 999_999), (ELEVEN, "P-00000000001", 1), (ELEVEN, "P-00000012345", 12_345),
])
def test_matches_and_seq_of_accept_issued_numbers(fmt: PartNoFormat, part_no: str, seq: int) -> None:
    assert fmt.matches(part_no)
    assert fmt.seq_of(part_no) == seq
    assert fmt.format(seq) == part_no


@pytest.mark.parametrize(("fmt", "part_no"), [
    (SIX, "P-00001"), (SIX, "P-0000001"), (SIX, "P-00000000001"), (ELEVEN, "P-000001"), (ELEVEN, "P-0000000001"),
    (SIX, "B-10234"), (SIX, "F-2001"), (SIX, "p-000001"), (SIX, "P000001"), (SIX, " P-000001"), (SIX, "P-000001\n"),
    (SIX, "P-00000a"), (SIX, "P-００００01"), (SIX, "P-٠٠٠٠٠١"), (SIX, "P-000000"), (ELEVEN, "P-00000000000"), (SIX, ""),
])
def test_matches_and_seq_of_reject_other_shapes(fmt: PartNoFormat, part_no: str) -> None:
    assert not fmt.matches(part_no)
    assert fmt.seq_of(part_no) is None


def test_prefix_is_matched_literally() -> None:
    dotted = PartNoFormat(prefix="A-B-", digits=6)
    assert dotted.matches("A-B-000001")
    assert not dotted.matches("AXB-000001")


@pytest.mark.parametrize(("raw", "expected"), [
    ("  P-00000000001  ", "P-00000000001"),
    ("p-00000000001", "P-00000000001"),
    ("Ｐ－００００００００００１", "P-00000000001"),  # 전각 문자
    ("　ｐ-000001\t", "P-000001"),  # 전각 공백과 전각 소문자
    ("P-1", "P-1"),  # 0을 채우지 않는다
    ("B-10234", "B-10234"),  # 형식이 달라도 조회는 할 수 있게 남긴다
])
def test_normalize_input(raw: str, expected: str) -> None:
    assert PartNoFormat.normalize_input(raw) == expected
    assert SIX.normalize_input(raw) == expected


@pytest.mark.parametrize("prefix", ["", "p-", "P1", "-P", "P_", "Ｐ-", "P -", "É-"])
def test_invalid_prefix_is_rejected(prefix: str) -> None:
    with pytest.raises(ValueError, match="접두어"):
        PartNoFormat(prefix=prefix, digits=6)


@pytest.mark.parametrize("prefix", ["P", "P-", "PN-", "A1-", "AB"])
def test_valid_prefix_is_accepted(prefix: str) -> None:
    assert PartNoFormat(prefix=prefix, digits=6).format(1) == f"{prefix}000001"


@pytest.mark.parametrize("digits", [5, 19, 0, -1, True])
def test_digits_out_of_range_is_rejected(digits: int) -> None:
    with pytest.raises(ValueError, match="자릿수"):
        PartNoFormat(prefix="P-", digits=digits)


def test_format_is_immutable_and_comparable() -> None:
    assert PartNoFormat(prefix="P-", digits=6) == SIX
    assert SIX != ELEVEN
    with pytest.raises(AttributeError):
        SIX.digits = 11  # type: ignore[misc]


def test_closed_lists() -> None:
    assert VOID_REASONS == ("rejected", "linked", "part_no_collision")
    assert ORIGINS == ("review", "seed", "import")


def test_named_constants_build_the_closed_lists() -> None:
    """닫힌 목록의 값 이름은 part_no 한 곳에 있다(R1). 목록은 이름 붙은 상수로 만든다."""
    assert VOID_REASONS == (VOID_REJECTED, VOID_LINKED, VOID_PART_NO_COLLISION)
    assert ORIGINS == (ORIGIN_REVIEW, ORIGIN_SEED, ORIGIN_IMPORT)


def test_part_no_collision_reason_keeps_issue_code_string() -> None:
    """기존 예약 노드의 void_reason 값과 같아야 한다(Q9)."""
    from registry.issues import ISSUE_CODES

    assert "part_no_collision" in VOID_REASONS
    assert "part_no_collision" in ISSUE_CODES


def test_collision_void_reason_is_the_issue_code() -> None:
    """register 노드는 롤백 이슈 코드를 그대로 폐기 사유로 넘긴다(nodes/register.py). 상수와 이슈 코드는 같은 문자열이어야 한다."""
    from registry.issues import ISSUE_CODES

    assert VOID_PART_NO_COLLISION == "part_no_collision"
    assert VOID_PART_NO_COLLISION in ISSUE_CODES


@pytest.mark.parametrize("reason", VOID_REASONS)
def test_check_void_reason_accepts_listed(reason: str) -> None:
    check_void_reason(reason)


@pytest.mark.parametrize("reason", ["", "used", "low_confidence", "REJECTED", "link_not_found"])
def test_check_void_reason_rejects_unlisted(reason: str) -> None:
    with pytest.raises(ValueError):
        check_void_reason(reason)


@pytest.mark.parametrize("origin", ORIGINS)
def test_check_origin_accepts_listed(origin: str) -> None:
    check_origin(origin)


@pytest.mark.parametrize("origin", ["", "erp", "Seed", "manual"])
def test_check_origin_rejects_unlisted(origin: str) -> None:
    with pytest.raises(ValueError):
        check_origin(origin)


def test_exceptions_carry_context_and_are_not_transient() -> None:
    mismatch = PartNoFormatMismatch(ELEVEN, "P-", 6)
    unrecorded = PartNoFormatUnrecorded(ELEVEN)
    exhausted = PartNoExhausted(SIX, SIX.max + 1)
    assert (mismatch.configured, mismatch.recorded_prefix, mismatch.recorded_digits) == (ELEVEN, "P-", 6)
    assert "digits=11" in str(mismatch) and "digits=6" in str(mismatch)
    assert "registry eval prepare" in str(unrecorded)
    assert "999999" in str(exhausted)
    assert not any(is_transient(e) for e in (mismatch, unrecorded, exhausted))
