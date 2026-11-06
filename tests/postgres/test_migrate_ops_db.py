"""`registry migrate ops-db`(CR-009 G30·G43): SQLite → PostgreSQL 한 번 옮기기. testcontainers PostgreSQL만 쓴다(.env를 읽지 않는다).

빈 대상·한 트랜잭션·표마다 행 수와 해시·시퀀스(setval, 빈 표 포함)·표지 표·거부 사유·롤백·긴 명령의 세션 시한 해제.
"""

from __future__ import annotations

import hashlib
import time
from pathlib import Path
from typing import Any

import pytest
from click.testing import Result
from sqlalchemy import Connection, Engine, Table, create_engine, text
from typer.testing import CliRunner

from registry import cli
from registry.config import PostgresSettings, Settings, load_settings
from registry.context import RegistryContext
from registry.stores import ops_db_migration as m
from registry.stores.ops_repo import Base
from tests.conftest import TEST_ENV
from tests.migration_util import ROWS_PER_TABLE, execute, make_flow_source, make_ops_sqlite
from tests.postgres.conftest import PostgresTestDB

pytestmark = pytest.mark.postgres


def _settings(url: str, pg: PostgresSettings | None = None) -> Settings:
    settings = load_settings(environ={**TEST_ENV, "DATABASE_URL": url}, dotenv_path=None)
    return settings if pg is None else settings.model_copy(update={"postgres": pg})


def migrate(monkeypatch: pytest.MonkeyPatch, url: str, source: str, *, apply: bool = False,
            pg: PostgresSettings | None = None) -> Result:
    settings = _settings(url, pg)
    monkeypatch.setattr(cli, "get_settings", lambda: settings)
    return CliRunner().invoke(cli.app, ["migrate", "ops-db", "--from", source, *(["--apply"] if apply else [])])


def counts(engine: Engine) -> dict[str, int]:
    with engine.connect() as conn:
        return {t.name: int(conn.execute(text(f"SELECT count(*) FROM {t.name}")).scalar_one())  # noqa: S608  # 모델 표 이름
                for t in Base.metadata.sorted_tables}


def _decoded_rows(conn: Connection, model: Table) -> list[dict[str, Any]]:
    """기본 키 순 행. JSON 열은 (SQL NULL이면 None, 아니면 ('j', 값))으로 풀어 방언의 원문 형식 차이를 없앤다."""
    rows = [row for batch in m._rows(conn, model) for row in batch]
    json_cols = [c.name for c in model.columns if m._is_json(c)]
    return [{k: (m._decode_json(v)[1] if k in json_cols else v) for k, v in row.items()} for row in rows]


@pytest.fixture
def filled(tmp_path: Path) -> str:
    return make_ops_sqlite(tmp_path / "ops.sqlite")


def _assert_same_tables(source: str, target: Engine) -> None:
    src = create_engine(source)
    try:
        with src.connect() as s, target.connect() as t:
            for model in Base.metadata.sorted_tables:
                assert _decoded_rows(s, model) == _decoded_rows(t, model), model.name
    finally:
        src.dispose()


def _next_id(engine: Engine) -> int:
    with engine.begin() as conn:
        return int(conn.execute(text("SELECT nextval(pg_get_serial_sequence('new_part_event', 'id'))")).scalar_one())


# ---------------------------------------------------------------- dry run·적용


def test_dry_run_reports_counts_writes_nothing_and_is_repeatable(postgres: PostgresTestDB, clean_postgres: Engine,
                                                                  filled: str, tmp_path: Path,
                                                                  monkeypatch: pytest.MonkeyPatch) -> None:
    before = hashlib.sha256((tmp_path / "ops.sqlite").read_bytes()).hexdigest()
    first = migrate(monkeypatch, postgres.url, filled)
    second = migrate(monkeypatch, postgres.url, filled)
    assert first.exit_code == 0, first.output
    assert first.output == second.output
    assert "dry run(쓰지 않음)" in first.output and f"review_task {ROWS_PER_TABLE}" in first.output
    assert "registry-test-pw" not in first.output
    assert set(counts(clean_postgres).values()) == {0}
    assert hashlib.sha256((tmp_path / "ops.sqlite").read_bytes()).hexdigest() == before


def test_apply_copies_every_table_with_equal_rows_and_moves_the_sequence(
        postgres: PostgresTestDB, clean_postgres: Engine, filled: str, monkeypatch: pytest.MonkeyPatch) -> None:
    result = migrate(monkeypatch, postgres.url, filled, apply=True)
    assert result.exit_code == 0, result.output
    assert "검증: 표마다 행 수·SHA-256" in result.output
    assert counts(clean_postgres) == {t.name: ROWS_PER_TABLE for t in Base.metadata.sorted_tables}
    _assert_same_tables(filled, clean_postgres)
    with clean_postgres.connect() as conn:  # SQL NULL과 JSON null을 구분해 옮겼다(evidence.value: 1번째 SQL NULL, 2번째 JSON null)
        assert conn.execute(text("SELECT count(*) FROM evidence WHERE value IS NULL")).scalar_one() == 1
        assert conn.execute(text("SELECT count(*) FROM evidence WHERE value::text = 'null'")).scalar_one() == 1
    assert _next_id(clean_postgres) == ROWS_PER_TABLE + 1  # 다음 id > 원본 최대


def test_real_flow_source_round_trip(postgres: PostgresTestDB, clean_postgres: Engine, tmp_path: Path,
                                     clean_ctx: RegistryContext, monkeypatch: pytest.MonkeyPatch) -> None:
    """데모 구현으로 registered·rejected·in_review를 만든 운영 DB."""
    flow = make_flow_source(tmp_path, clean_ctx)
    result = migrate(monkeypatch, postgres.url, flow.ops_url, apply=True)
    assert result.exit_code == 0, result.output
    _assert_same_tables(flow.ops_url, clean_postgres)
    with clean_postgres.connect() as conn:
        statuses = dict(conn.execute(text("SELECT review_id, status FROM review_task")).all())
    assert statuses == {flow.registered: "registered", flow.rejected: "rejected", flow.waiting: "in_review"}
    assert _next_id(clean_postgres) == 2  # 등록 사건 하나


def test_older_source_without_the_plan_columns_moves_with_the_db_default(
        postgres: PostgresTestDB, clean_postgres: Engine, filled: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """CR-012 4.6절: CR-012 전 SQLite 파일(계획 열 없음)이 막히지 않는다. NOT NULL인 supplier_part_no_withheld는 DB 기본값(false)으로,
    나머지 계획 열은 NULL로 옮긴다."""
    doc_columns = ["plan_method", "plan_version", "candidate_count", "plan_signals", "supplier_part_no_withheld",
                   "plan_status", "plan_proposal", "plan_decided_by", "plan_decided_at"]
    task_columns = ["candidate_no", "candidate_block_ids", "common_block_ids", "candidate_label"]
    execute(filled, "DROP INDEX uq_review_task_doc_candidate",
            *[f"ALTER TABLE source_doc DROP COLUMN {c}" for c in doc_columns],
            *[f"ALTER TABLE review_task DROP COLUMN {c}" for c in task_columns])
    dry = migrate(monkeypatch, postgres.url, filled)
    assert dry.exit_code == 0, dry.output
    result = migrate(monkeypatch, postgres.url, filled, apply=True)
    assert result.exit_code == 0, result.output
    with clean_postgres.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM source_doc WHERE supplier_part_no_withheld = false "
                                 "AND plan_status IS NULL AND plan_signals IS NULL")).scalar_one() == ROWS_PER_TABLE
        assert conn.execute(text("SELECT count(*) FROM review_task WHERE candidate_no IS NULL")).scalar_one()             == ROWS_PER_TABLE


def test_empty_new_part_event_keeps_the_sequence(postgres: PostgresTestDB, clean_postgres: Engine, filled: str,
                                                 monkeypatch: pytest.MonkeyPatch) -> None:
    execute(filled, "DELETE FROM new_part_event")
    dry = migrate(monkeypatch, postgres.url, filled)
    assert "new_part_event 0 (빈 표: 시퀀스 그대로)" in dry.output
    assert migrate(monkeypatch, postgres.url, filled, apply=True).exit_code == 0
    assert _next_id(clean_postgres) == 1


# ---------------------------------------------------------------- 대상 거부


def test_rerun_is_refused_because_the_target_is_not_empty(postgres: PostgresTestDB, clean_postgres: Engine, filled: str,
                                                          monkeypatch: pytest.MonkeyPatch) -> None:
    assert migrate(monkeypatch, postgres.url, filled, apply=True).exit_code == 0
    again = migrate(monkeypatch, postgres.url, filled, apply=True)
    assert again.exit_code == 1 and "대상이 비어 있지 않다" in again.output
    assert set(counts(clean_postgres).values()) == {ROWS_PER_TABLE}


def test_target_without_the_ops_marker_is_refused(postgres: PostgresTestDB, clean_postgres: Engine, filled: str,
                                                  monkeypatch: pytest.MonkeyPatch) -> None:
    with clean_postgres.begin() as conn:
        conn.execute(text("DROP TABLE registry_ops_marker"))
    result = migrate(monkeypatch, postgres.url, filled, apply=True)
    assert result.exit_code == 1 and "registry_ops_marker" in result.output
    assert set(counts(clean_postgres).values()) == {0}


def test_target_before_migrate_schema_is_refused(postgres: PostgresTestDB, empty_postgres: Engine, filled: str,
                                                 monkeypatch: pytest.MonkeyPatch) -> None:
    result = migrate(monkeypatch, postgres.url, filled, apply=True)
    assert result.exit_code == 1 and "registry migrate schema --apply" in result.output


# ---------------------------------------------------------------- 원본 거부(--apply도 쓰지 않는다)


@pytest.mark.parametrize(("statements", "expected"), [
    (("UPDATE review_task SET status = 'processing' WHERE rowid = 1",), "진행 중인 건: review_task"),
    (("UPDATE api_action SET status = 'queued' WHERE rowid = 1",), "진행 중인 건: api_action"),
    (("UPDATE ontology_proposal SET status = 'queued' WHERE rowid = 1",), "진행 중인 건: ontology_proposal"),
    (("UPDATE ontology_proposal_decision SET proposal_id = 'gone' WHERE rowid = 1",),
     "고아 행: ontology_proposal_decision(proposal_id) → ontology_proposal"),
    (("UPDATE review_task SET doc_id = 'gone' WHERE rowid = 1",), "고아 행: review_task(doc_id) → source_doc"),
    (("DROP INDEX uq_review_task_review_no", "UPDATE review_task SET review_no = 'rv-0009'"), "표시 번호 중복"),
    (("UPDATE source_doc SET filename = 'a' || char(0) || 'b' WHERE rowid = 1",), "NUL(0x00) 포함"),
    (("UPDATE api_action SET status = 'done_but_far_too_long' WHERE rowid = 1",), "api_action.status: 길이 16 초과"),
])
def test_source_problems_refuse_apply(postgres: PostgresTestDB, clean_postgres: Engine, filled: str,
                                      monkeypatch: pytest.MonkeyPatch, statements: tuple[str, ...], expected: str) -> None:
    execute(filled, *statements)
    dry = migrate(monkeypatch, postgres.url, filled)
    assert dry.exit_code == 1 and expected in dry.output
    applied = migrate(monkeypatch, postgres.url, filled, apply=True)
    assert applied.exit_code == 1 and expected in applied.output and "거부(쓰지 않음)" in applied.output
    assert set(counts(clean_postgres).values()) == {0}


# ---------------------------------------------------------------- 롤백·세션 시한


def test_an_exception_mid_copy_leaves_the_target_empty(postgres: PostgresTestDB, clean_postgres: Engine, filled: str,
                                                       monkeypatch: pytest.MonkeyPatch) -> None:
    real = m.insert_batch

    def fail_on_review_task(target: Connection, writer: Table, rows: list[dict[str, Any]]) -> None:
        if writer.name == "review_task":
            raise RuntimeError("중간 실패")
        real(target, writer, rows)

    monkeypatch.setattr(m, "insert_batch", fail_on_review_task)
    result = migrate(monkeypatch, postgres.url, filled, apply=True)
    assert result.exit_code != 0 and isinstance(result.exception, RuntimeError)
    assert set(counts(clean_postgres).values()) == {0}


def test_a_hash_mismatch_rolls_back(postgres: PostgresTestDB, clean_postgres: Engine, filled: str,
                                    monkeypatch: pytest.MonkeyPatch) -> None:
    real = m.copy_tables

    def wrong_digest(source: Connection, target: Connection) -> dict[str, m.TableDigest]:
        digests = real(source, target)
        digests["evidence"] = m.TableDigest(rows=digests["evidence"].rows, sha256="0" * 64)
        return digests

    monkeypatch.setattr(m, "copy_tables", wrong_digest)
    result = migrate(monkeypatch, postgres.url, filled, apply=True)
    assert result.exit_code == 1 and "롤백" in result.output and "evidence" in result.output
    assert set(counts(clean_postgres).values()) == {0}


def test_long_copy_is_not_cut_by_session_timeouts(postgres: PostgresTestDB, clean_postgres: Engine, filled: str,
                                                  pg_settings: PostgresSettings, monkeypatch: pytest.MonkeyPatch) -> None:
    """db R2: 원본을 읽는 동안 대상 연결은 idle in transaction이다. 짧은 시한(200ms)을 걸어도 SET LOCAL … = 0이 트랜잭션 안에서
    먹어 끊기지 않는다. lock_timeout은 그대로, 연결 이름은 registry-migrate."""
    short = pg_settings.model_copy(update={"statement_timeout_ms": 200, "idle_in_transaction_timeout_ms": 200})
    seen: dict[str, str] = {}
    real = m.insert_batch

    def slow(target: Connection, writer: Table, rows: list[dict[str, Any]]) -> None:
        if not seen:
            for name in ("statement_timeout", "idle_in_transaction_session_timeout", "lock_timeout", "application_name"):
                seen[name] = str(target.execute(text(f"SHOW {name}")).scalar_one())
            time.sleep(0.5)  # idle in transaction > 200ms
            target.execute(text("SELECT pg_sleep(0.5)"))  # 문장 하나 > 200ms
        real(target, writer, rows)

    monkeypatch.setattr(m, "insert_batch", slow)
    result = migrate(monkeypatch, postgres.url, filled, apply=True, pg=short)
    assert result.exit_code == 0, result.output
    assert seen == {"statement_timeout": "0", "idle_in_transaction_session_timeout": "0",
                    "lock_timeout": f"{pg_settings.lock_timeout_ms // 1000}s", "application_name": "registry-migrate"}
