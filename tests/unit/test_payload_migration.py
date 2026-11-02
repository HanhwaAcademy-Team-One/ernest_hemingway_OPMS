"""registry migrate review-payloads: 저장된 검토 payload의 계약 버전 이전(순수 분류, 운영 DB 쓰기, CLI)."""

from __future__ import annotations

import hashlib
import sqlite3
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from registry import cli, payload_migration
from registry.config import Settings
from registry.contract_examples import spec03_round1
from registry.contracts import CONTRACT_VERSION, ReviewPayload
from registry.ids import new_ulid
from registry.ops_commands import MIGRATE_ORDER, MIGRATE_REVIEW_QUEUE
from registry.payload_migration import PayloadMigration, classify_payload, migrate_review_payloads, plan_payloads
from registry.stores.ops_repo import SqlOpsRepo


def stored(version: str | None = CONTRACT_VERSION, **changes: Any) -> dict[str, Any]:
    """운영 DB에 저장되는 모양의 payload(현재 모델로 만든 뒤 버전만 바꾼다)."""
    payload = ReviewPayload.model_validate(spec03_round1()).model_dump(mode="json")
    payload.update(changes)
    if version is None:
        payload.pop("contract_version")
    else:
        payload["contract_version"] = version
    return payload


def test_current_version_is_a_number() -> None:
    assert payload_migration.version_number(CONTRACT_VERSION) is not None


def test_classify_upgrades_older_version_by_changing_only_the_version() -> None:
    old = stored("1")
    kind, after, error = classify_payload(old)
    assert (kind, error) == ("upgrade", None)
    assert after == {**old, "contract_version": CONTRACT_VERSION}
    assert old["contract_version"] == "1"  # 입력은 바꾸지 않는다


@pytest.mark.parametrize(("payload", "kind"), [
    (stored(), "current"),
    (stored(None), "skipped"),  # 버전이 없다
    (stored("v1"), "skipped"),  # 번호가 아니다
    (stored("١"), "skipped"),  # ASCII 숫자가 아니다
    (stored(str(int(CONTRACT_VERSION) + 1)), "skipped"),  # 현재보다 높다(새 코드가 쓴 값)
])
def test_classify_other_versions(payload: dict[str, Any], kind: str) -> None:
    assert classify_payload(payload)[0] == kind
    assert classify_payload(payload)[1] is None


def test_classify_reports_validation_failure_without_fixing() -> None:
    broken = stored("1", unknown_field=1)
    broken.pop("review_no")
    kind, after, error = classify_payload(broken)
    assert (kind, after) == ("invalid", None)
    assert error is not None and "review_no" in error and "unknown_field" in error


def test_plan_payloads_splits_rows() -> None:
    rows = [{"review_id": "A", "review_round": 1, "payload": stored("1")},
            {"review_id": "A", "review_round": 2, "payload": stored()},
            {"review_id": "B", "review_round": 1, "payload": stored("1", review_round="x")},
            {"review_id": "C", "review_round": 1, "payload": stored(None)}]
    plan = plan_payloads(rows)
    assert plan.current == 1
    assert [(r["review_id"], r["review_round"], r["from_version"]) for r in plan.upgrade] == [("A", 1, "1")]
    assert [(r["review_id"], r["from_version"]) for r in plan.invalid] == [("B", "1")]
    assert plan.skipped == [{"review_id": "C", "review_round": 1, "stored_version": None}]


def test_lines_and_changes() -> None:
    report = PayloadMigration(applied=False, current=2,
                              upgraded=[{"review_id": "A", "review_round": 1, "from_version": "1"}],
                              invalid=[{"review_id": "B", "review_round": 1, "from_version": "1", "error": "x: bad"}],
                              skipped=[{"review_id": "C", "review_round": 1, "stored_version": None}])
    assert report.changes == 1
    text = "\n".join(report.lines())
    assert text.startswith("dry run(쓰지 않음)") and "A 라운드 1" in text and "x: bad" in text and "C 라운드 1" in text
    assert PayloadMigration(applied=True).lines()[0].startswith("적용")


# ---------------------------------------------------------------------------- 운영 DB(SQLite)


@pytest.fixture
def ops(tmp_path: Path) -> Iterator[SqlOpsRepo]:
    repo = SqlOpsRepo(f"sqlite:///{(tmp_path / 'ops.sqlite').as_posix()}")
    yield repo
    repo.close()


def put(ops: SqlOpsRepo, review_round: int, payload: dict[str, Any], review_id: str | None = None) -> str:
    if review_id is None:  # 새 검토 건(라운드를 더할 때는 review_id를 넘긴다)
        review_id = new_ulid()
        ops.create_review_task(review_id=review_id, review_no=f"rv-{review_id[-4:]}", doc_id=new_ulid(),
                               status="in_review")
    ops.record_payload(review_id, review_round, payload)
    return review_id


def payloads(ops: SqlOpsRepo) -> dict[tuple[str, int], dict[str, Any]]:
    return {(r["review_id"], r["review_round"]): r["payload"] for r in ops.list_payloads()}


def test_dry_run_writes_nothing_and_apply_is_idempotent(ops: SqlOpsRepo) -> None:
    old = put(ops, 1, stored("1"))
    put(ops, 2, stored("1"), review_id=old)
    current = put(ops, 1, stored())
    broken = put(ops, 1, {**stored("1"), "unknown_field": 1})
    before = payloads(ops)

    dry = migrate_review_payloads(ops, apply=False)
    assert (dry.applied, dry.changes, dry.current) == (False, 2, 1)
    assert [r["review_id"] for r in dry.invalid] == [broken]
    assert payloads(ops) == before

    applied = migrate_review_payloads(ops, apply=True)
    assert [(r["review_id"], r["review_round"]) for r in applied.upgraded] == [(old, 1), (old, 2)]
    after = payloads(ops)
    assert after[(old, 1)] == {**before[(old, 1)], "contract_version": CONTRACT_VERSION}  # 버전 값만 바뀐다
    assert after[(current, 1)] == before[(current, 1)] and after[(broken, 1)] == before[(broken, 1)]  # 보고만
    assert ops.current_payload(old) == after[(old, 2)]

    again = migrate_review_payloads(ops, apply=True)
    assert (again.changes, again.current, len(again.invalid)) == (0, 3, 1)  # 검증 실패 행은 계속 보고된다
    assert payloads(ops) == after


def test_replace_skips_rows_changed_after_reading(ops: SqlOpsRepo) -> None:
    review_id = put(ops, 1, stored("1"))
    [row] = ops.list_payloads()
    ops.record_payload(review_id, 1, stored())  # 읽은 뒤 다른 쪽이 현재 버전으로 다시 썼다
    assert ops.replace_payloads([{**row, "before": row["payload"], "after": {"contract_version": "x"}}]) == []
    assert ops.current_payload(review_id) == stored()


def test_replace_commits_each_row_so_a_failure_keeps_earlier_rows(ops: SqlOpsRepo) -> None:
    """행마다 쓰기 트랜잭션 하나(CR-008 P21). 둘째 행에서 실패해도 첫째 행은 바뀌어 남고, 다시 돌리면 남은 행만 바뀐다."""
    first, second = put(ops, 1, stored("1")), put(ops, 1, stored("1"))
    rows = sorted(ops.list_payloads(), key=lambda r: r["review_id"] != first)  # 첫째, 둘째 순
    after = {**rows[0]["payload"], "contract_version": CONTRACT_VERSION}
    broken = [{**rows[0], "before": rows[0]["payload"], "after": after},
              {**rows[1], "before": rows[1]["payload"], "after": {"bad": object()}}]  # JSON으로 쓸 수 없다
    with pytest.raises(Exception):  # noqa: B017  # 드라이버마다 다른 직렬화 오류
        ops.replace_payloads(broken)
    assert ops.current_payload(first) == after
    assert ops.current_payload(second) == rows[1]["payload"]
    fixed = [{**r, "before": r["payload"], "after": {**r["payload"], "contract_version": CONTRACT_VERSION}}
             for r in rows]
    assert ops.replace_payloads(fixed) == [(second, 1)]  # 첫째는 이미 바뀌어 before와 다르다
    assert ops.current_payload(second) == {**rows[1]["payload"], "contract_version": CONTRACT_VERSION}


# ---------------------------------------------------------------------------- CLI


@pytest.mark.parametrize(("args", "hint"), [
    ([], "쓰려면 --apply. 순서: " + MIGRATE_ORDER),
    (["--apply"], f"다음: `{MIGRATE_REVIEW_QUEUE}`"),  # CR-004: 다음 이전은 검토 대기 묶음
])
def test_cli_migrate_review_payloads(monkeypatch: pytest.MonkeyPatch, settings: Settings, tmp_path: Path,
                                     args: list[str], hint: str) -> None:
    url = f"sqlite:///{(tmp_path / 'cli-ops.sqlite').as_posix()}"
    seeded = SqlOpsRepo(url)
    review_id = put(seeded, 1, stored("1"))
    seeded.close()
    monkeypatch.setattr(cli, "get_settings", lambda: settings.model_copy(update={"DATABASE_URL": url}))
    result = CliRunner().invoke(cli.app, ["migrate", "review-payloads", *args])
    assert result.exit_code == 0, result.output
    assert f"contract_version 1 → {CONTRACT_VERSION} {review_id} 라운드 1" in result.stdout and hint in result.stdout
    check = SqlOpsRepo(url)
    payload = check.current_payload(review_id)
    check.close()
    assert payload is not None and payload["contract_version"] == (CONTRACT_VERSION if args else "1")


# 운영 DB(SQLite)를 여는 이전 명령. dry run은 아무것도 쓰지 않는다(파일·스키마·저널 모드 그대로)
OPS_DRY_RUN_COMMANDS = ["review-payloads", "review-queue", "sources"]


def _use_ops_db(monkeypatch: pytest.MonkeyPatch, settings: Settings, tmp_path: Path, path: Path) -> None:
    monkeypatch.setattr(cli, "get_settings", lambda: settings.model_copy(
        update={"DATABASE_URL": f"sqlite:///{path.as_posix()}", "SOURCE_STORE_DIR": str(tmp_path / "uploads")}))


@pytest.mark.parametrize("command", OPS_DRY_RUN_COMMANDS)
def test_cli_dry_run_does_not_create_a_missing_ops_db(monkeypatch: pytest.MonkeyPatch, settings: Settings,
                                                      tmp_path: Path, command: str) -> None:
    """없는 SQLite 운영 DB를 dry run이 만들지 않는다(폴더도). 잘못 준 경로일 수 있어 0이 아닌 종료 코드로 알린다."""
    path = tmp_path / "missing" / "ops.sqlite"
    _use_ops_db(monkeypatch, settings, tmp_path, path)
    result = CliRunner().invoke(cli.app, ["migrate", command])
    assert result.exit_code == 1, result.output
    assert "운영 DB 파일이 없다" in result.output
    assert not path.parent.exists()


@pytest.mark.parametrize("command", OPS_DRY_RUN_COMMANDS)
def test_cli_dry_run_leaves_an_old_ops_db_unchanged(monkeypatch: pytest.MonkeyPatch, settings: Settings,
                                                    tmp_path: Path, command: str) -> None:
    """뒤에 생긴 열·표가 없고 DELETE 저널인 옛 운영 DB. dry run은 결과를 보이되 열·표·저널 모드를 바꾸지 않는다(파일 바이트 그대로)."""
    path = tmp_path / "db" / "ops.sqlite"
    path.parent.mkdir()
    conn = sqlite3.connect(path)
    try:
        conn.execute("CREATE TABLE source_doc (doc_id VARCHAR(26) PRIMARY KEY, doc_no VARCHAR(32), filename VARCHAR, "
                     "path VARCHAR, sha256 VARCHAR(64), size_bytes INTEGER, supplier VARCHAR, uploaded_at VARCHAR)")
        conn.execute("CREATE TABLE review_task (review_id VARCHAR(26) PRIMARY KEY, review_no VARCHAR(32), kind VARCHAR, "
                     "doc_id VARCHAR, status VARCHAR, review_round INTEGER, created_at VARCHAR, updated_at VARCHAR)")
        conn.commit()
    finally:
        conn.close()
    before = hashlib.sha256(path.read_bytes()).hexdigest()
    _use_ops_db(monkeypatch, settings, tmp_path, path)
    result = CliRunner().invoke(cli.app, ["migrate", command])
    assert result.exit_code == 0, result.output
    assert "쓰려면 --apply" in result.output
    assert hashlib.sha256(path.read_bytes()).hexdigest() == before
    assert sorted(p.name for p in path.parent.iterdir()) == ["ops.sqlite"]  # -wal·-shm도 남기지 않았다
    conn = sqlite3.connect(path)
    try:
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "delete"
    finally:
        conn.close()
