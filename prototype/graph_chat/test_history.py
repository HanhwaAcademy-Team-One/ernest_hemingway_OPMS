"""앞 대화 넘기기 단위 테스트. Neo4j·LLM 없이 결과 품번 후보와 입력 상한을 확인한다."""

import pytest
from pydantic import ValidationError

from graph_chat_server import MAX_HISTORY_TURNS, MAX_RESULT_PARTS, AskIn, Turn, part_candidates


def test_find_mates_candidates_are_matched_side_only() -> None:
    rows = [{"기준 품번": "P-1", "맞는 품번": "X-NUT-002"}, {"기준 품번": "P-1", "맞는 품번": "X-WSH-002"},
            {"기준 품번": "P-1", "맞는 품번": "X-NUT-002"}]
    assert part_candidates("find_mates", rows) == ["X-NUT-002", "X-WSH-002"]


def test_other_routes_take_all_strings_in_order() -> None:
    rows = [{"part_no": "P-3", "threadSize": "M8"}, {"해당 부품": ["P-1", "P-3"], "length": 30}]
    assert part_candidates("cypher", rows) == ["P-3", "M8", "P-1"]


def test_history_limits() -> None:
    turn = {"question": "M8 볼트 알려줘", "route": "cypher", "result_parts": ["P-1"]}
    assert len(AskIn(question="그중 제일 긴 거는?", history=[turn] * MAX_HISTORY_TURNS).history) == MAX_HISTORY_TURNS
    with pytest.raises(ValidationError):
        AskIn(question="q", history=[turn] * (MAX_HISTORY_TURNS + 1))
    with pytest.raises(ValidationError):
        Turn(question="q", route="cypher", result_parts=["P-1"] * (MAX_RESULT_PARTS + 1))
    with pytest.raises(ValidationError):
        Turn(question="q", route="cypher", params={"x": "a" * 5000})
