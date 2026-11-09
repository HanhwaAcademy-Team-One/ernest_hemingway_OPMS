"""registry migrate review-queue(CR-004 D12): in_review 검토 건의 queue_group을 현재 payload로 채운다. 운영 DB만, Neo4j 없이."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from registry import cli, ops_commands
from registry.config import Settings
from registry.ids import new_ulid
from registry.lifecycle import CLASS_ONLY_ACTIONS, FULL_ACTIONS
from registry.queue_migration import QueueMigration, migrate_review_queue, plan_queue_groups
from registry.stores.ops_repo import SqlOpsRepo


def payload(**changes: Any) -> dict[str, Any]:
    return {"allowed_actions": list(FULL_ACTIONS), "approve_blockers": [], "duplicates": [], "issues": [], **changes}


@pytest.fixture
def ops(tmp_path: Path) -> Iterator[SqlOpsRepo]:
    repo = SqlOpsRepo(f"sqlite:///{(tmp_path / 'ops.sqlite').as_posix()}")
    yield repo
    repo.close()


def put(ops: SqlOpsRepo, stored: dict[str, Any], *, status: str = "in_review", group: str | None = None,
        review_round: int = 1) -> str:
    review_id, doc_id = new_ulid(), new_ulid()
    ops.add_source_doc(doc_id=doc_id, doc_no=ops.next_display_no("doc"), filename="x.md", path="x.md",
                       sha256="0" * 64, size_bytes=1, supplier=None)
    ops.create_review_task(review_id=review_id, review_no=ops.next_display_no("rv"), doc_id=doc_id,
                           status=status)  # type: ignore[arg-type]
    ops.record_payload(review_id, review_round, stored)  # 묶음 없이(이 CR 전에 기록된 payload)
    if group is not None:
        ops.update_review_task(review_id, queue_group=group)
    return review_id


def group(ops: SqlOpsRepo, review_id: str) -> str | None:
    task = ops.get_review_task(review_id)
    assert task is not None
    return task["queue_group"]


def test_plan_is_pure_and_skips_matching_rows() -> None:
    rows = [{"review_id": "R1", "review_round": 1, "queue_group": None, "payload": payload()},
            {"review_id": "R2", "review_round": 2, "queue_group": "blocked",
             "payload": payload(approve_blockers=["format:pitch"])},
            {"review_id": "R3", "review_round": 1, "queue_group": "approvable",
             "payload": payload(allowed_actions=CLASS_ONLY_ACTIONS)}]
    assert plan_queue_groups(rows) == (1, [
        {"review_id": "R1", "review_round": 1, "before": None, "after": "approvable"},
        {"review_id": "R3", "review_round": 1, "before": "approvable", "after": "class_pending"}])


def test_dry_run_writes_nothing(ops: SqlOpsRepo) -> None:
    review_id = put(ops, payload())
    report = migrate_review_queue(ops, apply=False)
    assert report.changes == 1 and not report.applied
    assert group(ops, review_id) is None


def test_apply_fixes_only_different_rows_and_is_idempotent(ops: SqlOpsRepo) -> None:
    empty = put(ops, payload())
    wrong = put(ops, payload(approve_blockers=["format:pitch"]), group="approvable")
    right = put(ops, payload(), group="approvable")
    ended = put(ops, payload(), status="registered")
    report = migrate_review_queue(ops, apply=True)
    assert [(r["review_id"], r["after"]) for r in report.changed] == sorted(
        [(empty, "approvable"), (wrong, "blocked")])
    assert report.current == 1 and report.skipped == 0
    assert (group(ops, empty), group(ops, wrong), group(ops, right), group(ops, ended)) == (
        "approvable", "blocked", "approvable", None)  # in_review가 아닌 건은 대상이 아니다
    assert migrate_review_queue(ops, apply=True).changes == 0  # 다시 돌리면 0건


def test_apply_moves_a_clean_first_round_to_agent_approved(ops: SqlOpsRepo) -> None:
    """CR-013: 규칙이 바뀌어(에이전트 승인) 저장된 approvable이 agent_approved로 바뀐다. 이 때문에 배포 때 --apply가 필수다."""
    props = [{"prop_key": "length", "label": "길이", "value": 20.0, "presence": "stated", "raw_text": "20",
              "methods": ["llm", "code"], "source": "extracted"}]
    review_id = put(ops, payload(review_round=1, **{"class": {"code": "HexBolt"}}, properties=props), group="approvable")
    report = migrate_review_queue(ops, apply=True)
    assert [(r["review_id"], r["before"], r["after"]) for r in report.changed] == [(review_id, "approvable",
                                                                                   "agent_approved")]
    assert group(ops, review_id) == "agent_approved"


def test_apply_skips_a_review_with_a_newer_round_after_reading(ops: SqlOpsRepo, monkeypatch: pytest.MonkeyPatch) -> None:
    """읽은 뒤 새 라운드가 생긴 건은 쓰지 않는다(그 라운드는 record_payload가 이미 맞게 썼다)."""
    review_id = put(ops, payload())
    real = ops.list_in_review_payloads

    def read_then_new_round() -> list[dict[str, Any]]:
        rows = real()
        ops.record_payload(review_id, 2, payload(allowed_actions=CLASS_ONLY_ACTIONS), queue_group="class_pending")
        return rows

    monkeypatch.setattr(ops, "list_in_review_payloads", read_then_new_round)
    report = migrate_review_queue(ops, apply=True)
    assert report.changed == [] and report.skipped == 1
    assert group(ops, review_id) == "class_pending"


def test_apply_skips_a_row_whose_group_changed_after_reading(ops: SqlOpsRepo) -> None:
    review_id = put(ops, payload(), group="blocked")
    assert ops.replace_queue_group(review_id, 1, None, "approvable") is False  # 저장된 값이 읽은 값과 다르다
    assert ops.replace_queue_group(review_id, 1, "blocked", "approvable") is True
    assert group(ops, review_id) == "approvable"


def test_report_lines() -> None:
    report = QueueMigration(applied=False, current=2,
                            changed=[{"review_id": "R1", "review_round": 3, "before": None, "after": "blocked"}])
    assert report.lines() == ["dry run(쓰지 않음): 검토 대기 묶음(queue_group)을 고칠 검토 건 1건, 이미 맞음 2건",
                              "  R1 라운드 3: (없음) → blocked"]


def test_migrate_order_puts_review_queue_before_reconcile() -> None:
    assert ops_commands.MIGRATE_REVIEW_QUEUE == "registry migrate review-queue --apply"
    assert ops_commands.MIGRATE_ORDER == (  # CR-006 H40: review-queue 다음에 원본 보관 키(sources), 그다음 정합 확인
        "registry migrate schema --apply → "  # CR-009 G29: 운영 DB 스키마가 맨 앞
        "registry migrate reservations --apply → registry migrate parts --apply → "
        "registry migrate review-payloads --apply → registry migrate review-queue --apply → "
        "registry migrate sources --apply → registry reconcile --apply")


@pytest.mark.parametrize(("args", "hint"), [
    ([], "쓰려면 --apply. 순서: " + ops_commands.MIGRATE_ORDER),
    (["--apply"], f"다음: `{ops_commands.MIGRATE_SOURCES}`"),  # CR-006 H40
])
def test_cli_migrate_review_queue(monkeypatch: pytest.MonkeyPatch, settings: Settings, tmp_path: Path,
                                  args: list[str], hint: str) -> None:
    url = f"sqlite:///{(tmp_path / 'cli-ops.sqlite').as_posix()}"
    seeded = SqlOpsRepo(url)
    review_id = put(seeded, payload())
    seeded.close()
    monkeypatch.setattr(cli, "get_settings", lambda: settings.model_copy(update={"DATABASE_URL": url}))
    result = CliRunner().invoke(cli.app, ["migrate", "review-queue", *args])
    assert result.exit_code == 0, result.output
    assert f"{review_id} 라운드 1: (없음) → approvable" in result.stdout and hint in result.stdout
    check = SqlOpsRepo(url)
    try:
        assert group(check, review_id) == ("approvable" if args else None)
    finally:
        check.close()
