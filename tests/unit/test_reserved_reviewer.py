"""검토자 이름의 예약어(CR-013 PR 리뷰): 자동 판정의 승인자 이름 agent·auto는 사람이 웹·CLI에서 쓰지 못한다.
일치율 보고와 라우팅이 승인자 이름으로 자동 승인을 가리기 때문이다. 내부 결정(ReviewDecisionIn)은 그대로 받는다."""

from __future__ import annotations

import pytest
import typer
from pydantic import TypeAdapter, ValidationError
from typer.testing import CliRunner

from registry import cli
from registry.contracts import RESERVED_REVIEWERS, ApproveIn, ReviewDecisionIn, Reviewer
from registry.decision import AGENT_REVIEWER, AUTO_REVIEWER

REVIEWER: TypeAdapter[str] = TypeAdapter(Reviewer)


def test_reserved_names_are_the_automatic_reviewers() -> None:
    assert RESERVED_REVIEWERS == {AGENT_REVIEWER, AUTO_REVIEWER}


# 탭 같은 제어 문자는 기존 금지 문자 검사가 먼저 막으므로 여기서는 공백만 쓴다
@pytest.mark.parametrize("name", ["agent", "auto", "Agent", "AUTO", " agent ", "auto  "])
def test_reserved_names_are_rejected_ignoring_case_and_surrounding_spaces(name: str) -> None:
    with pytest.raises(ValidationError, match="예약된 이름"):
        REVIEWER.validate_python(name)


@pytest.mark.parametrize("name", ["kim", "agent kim", "autoparts", "에이전트"])
def test_other_names_still_pass(name: str) -> None:
    assert REVIEWER.validate_python(name) == name


def test_web_request_rejects_and_internal_decision_keeps_accepting() -> None:
    with pytest.raises(ValidationError):
        ApproveIn(reviewer="agent", review_round=1)
    assert ReviewDecisionIn(action="approve", reviewer=AGENT_REVIEWER).reviewer == "agent"  # 에이전트·평가의 내부 결정


def test_cli_reviewer_option_rejects_reserved_name() -> None:
    """CLI --reviewer도 같은 Reviewer 타입을 거친다(잘못된 인자, 종료 코드 2). 메시지는 상자 안에서 줄이 바뀌므로 콜백으로 본다."""
    result = CliRunner().invoke(cli.app, ["resume", "rv-0001", "--action", "approve", "--reviewer", "Agent"])
    assert result.exit_code == 2
    with pytest.raises(typer.BadParameter, match="예약된 이름"):
        cli._check_reviewer(" auto ")
