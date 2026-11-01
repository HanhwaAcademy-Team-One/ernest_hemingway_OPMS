"""CLI registry resume의 recheck와 입력 상한(CR-004 D19). 웹 요청 모델과 같은 Reviewer·Comment 타입으로 검사한다.

픽스처(메모리 체크포인터 + 테스트 context)는 test_cli_part_no_ops의 것을 그대로 쓴다.
"""

from __future__ import annotations

import json

import pytest
import typer
import typer.main
from typer.testing import CliRunner

from registry import cli
from registry.context import RegistryContext
from tests.unit.test_cli_part_no_ops import ctx, runner, start  # noqa: F401  (픽스처 재사용)


def _round(ctx: RegistryContext, review_id: str) -> int:  # noqa: F811  (ctx 이름이 픽스처와 같다)
    assert ctx.ops is not None
    payload = ctx.ops.current_payload(review_id)
    assert payload is not None
    return int(payload["review_round"])


def test_resume_recheck_reruns_dedupe_to_next_round(runner: CliRunner, ctx: RegistryContext) -> None:  # noqa: F811
    review_id = start(runner)
    result = runner.invoke(cli.app, ["resume", review_id, "--action", "recheck", "--comment", "줄바꿈\n메모"])
    assert result.exit_code == 0, result.output
    out = json.loads(result.stdout)
    assert out["status"] == "in_review" and out["payload"]["review_round"] == 2
    assert ctx.ops is not None
    assert [a["action"] for a in ctx.ops.list_review_actions(review_id)] == ["recheck"]


def test_resume_help_lists_recheck() -> None:
    command = typer.main.get_command(cli.app).commands["resume"]  # type: ignore[attr-defined]
    action = next(p for p in command.params if p.name == "action")
    assert action.help.startswith("approve|edit|set_class|reject|recheck")


@pytest.mark.parametrize("args", [
    ["--reviewer", " "],
    ["--reviewer", ""],
    ["--reviewer", "k" * 201],
    ["--reviewer", "kim" + chr(0x07)],
    ["--reviewer", chr(0x202E) + "kim"],
    ["--comment", "x" * 1001],
    ["--comment", "memo" + chr(0x00)],
])
def test_resume_input_limits_are_bad_parameter(runner: CliRunner, ctx: RegistryContext,  # noqa: F811
                                               args: list[str]) -> None:
    review_id = start(runner)
    result = runner.invoke(cli.app, ["resume", review_id, "--action", "recheck", *args])
    assert result.exit_code == 2  # click의 BadParameter(사용법 오류)
    assert "Traceback" not in result.output
    assert _round(ctx, review_id) == 1  # 재개하지 않았다
    assert ctx.ops is not None and ctx.ops.list_review_actions(review_id) == []
