"""CLI registry resume의 recheck와 입력 상한(CR-004 D19). 웹 요청 모델과 같은 Reviewer·Comment 타입으로 검사한다.

픽스처(메모리 체크포인터 + 테스트 context)는 test_cli_part_no_ops의 것을 그대로 쓴다.
"""

from __future__ import annotations

import json
from typing import Any

import pytest
import typer
import typer.main
from sqlalchemy import text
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


@pytest.mark.parametrize("command", [["resume", "rv-0001", "--action", "approve", "--reviewer", "kim"],
                                     ["retry", "rv-0001"]])
def test_a_duplicated_review_no_is_refused_with_a_message(runner: CliRunner, ctx: RegistryContext,  # noqa: F811
                                                          command: list[str]) -> None:
    """정리 전의 표시 번호 중복(BUG-004 전 파일)에서 표시 번호로 고르면 한 건을 몰래 고르지 않고 review_id로 지정하라고 한다."""
    review_id = start(runner)
    assert ctx.ops is not None
    task: Any = ctx.ops.get_review_task(review_id)
    assert task["review_no"] == "rv-0001"
    with ctx.ops.write_session() as s:  # type: ignore[attr-defined]
        s.execute(text("DROP INDEX uq_review_task_review_no"))
        s.execute(text("INSERT INTO review_task (review_id, review_no, kind, doc_id, status, review_round, created_at, "
                       "updated_at) VALUES ('01JZZZZZZZZZZZZZZZZZZZZZZZ', 'rv-0001', 'register', :doc, 'failed', 1, "
                       ":at, :at)"), {"doc": task["doc_id"], "at": "2026-11-01T00:00:00+00:00"})
    result = runner.invoke(cli.app, command)
    assert result.exit_code == 1, result.output
    assert "rv-0001" in result.output and "여러 건" in result.output and "review_id" in result.output
    assert "Traceback" not in result.output
    assert ctx.ops.get_review_task(review_id)["status"] == "in_review"  # type: ignore[index]  # 고르지 않았다
    assert ctx.ops.list_review_actions(review_id) == []


def test_resume_passes_quote_flags_and_quote_edits(runner: CliRunner, ctx: RegistryContext) -> None:  # noqa: F811
    """협력사·단가: --quote-edits는 edit의 견적 수정, --confirm-doc-supplier·--accept-price-change는 결정 플래그로 그래프에 간다."""
    review_id = start(runner)
    result = runner.invoke(cli.app, ["resume", review_id, "--action", "edit", "--quote-edits", '{"currency": "KRW"}',
                                     "--confirm-doc-supplier", "--accept-price-change"])
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["status"] == "in_review"
    assert ctx.ops is not None
    [action] = ctx.ops.list_review_actions(review_id)
    assert action["action"] == "edit"
    assert action["payload"]["quote_edits"] == {"currency": "KRW"}
    assert action["payload"]["confirm_doc_supplier"] is True and action["payload"]["accept_price_change"] is True


def test_resume_edit_without_any_edits_is_still_refused(runner: CliRunner, ctx: RegistryContext) -> None:  # noqa: F811
    review_id = start(runner)
    result = runner.invoke(cli.app, ["resume", review_id, "--action", "edit"])
    assert result.exit_code != 0 and _round(ctx, review_id) == 1
