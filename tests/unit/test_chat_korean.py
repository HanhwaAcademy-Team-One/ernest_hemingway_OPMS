"""챗봇 문장의 한국어 조사 고르기(korean.py): 이름·번호 뒤 조사를 받침으로 정한다."""

from __future__ import annotations

import pytest

from registry.chat.korean import has_batchim, particle, with_copula, with_object, with_topic


@pytest.mark.parametrize(("word", "expected"), [
    ("다랑이", False), ("철수", False), ("달봉", True), ("검토 건", True), ("부품 상세", False),
    ("rv-0003", True), ("rv-0002", False), ("P-00000000001", True),  # 숫자는 읽는 소리로: 삼(받침)·이(없음)·일(받침)
    ("0", True), ("1", True), ("2", False), ("3", True), ("4", False), ("5", False), ("6", True), ("7", True), ("8", True), ("9", False),
    ("Bot", None), ("", None), ("!", None),
])
def test_has_batchim(word: str, expected: bool | None) -> None:
    assert has_batchim(word) is expected


def test_with_copula_picks_ieyo_or_yeyo() -> None:
    assert with_copula("다랑이") == "다랑이예요" and with_copula("달봉") == "달봉이에요"
    assert with_copula("Bot") == "Bot(이)에요"  # 받침을 알 수 없으면 둘을 함께 적는다


def test_with_topic_and_object() -> None:
    assert with_topic("다랑이") == "다랑이는" and with_topic("달봉") == "달봉은" and with_topic("Bot") == "Bot은(는)"
    assert with_object("검토 대기 화면") == "검토 대기 화면을" and with_object("부품 상세") == "부품 상세를" and with_object("Bot") == "Bot을(를)"


def test_particle_unknown_default_and_custom() -> None:
    assert particle("Bot", "과", "와") == "과(와)" and particle("Bot", "과", "와", "와/과") == "와/과"
