"""migrate ops-db의 원본 검사·복사·검증(CR-009 G30)을 SQLite → SQLite로 확인한다(Docker 없이).

PostgreSQL 대상(HEAD·로캘 확인, 한 트랜잭션, setval, 세션 시한)은 tests/postgres/test_migrate_ops_db.py가 본다.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
from sqlalchemy import Engine, create_engine, insert, text

from registry import schema
from registry.stores import ops_db_migration as m
from registry.stores.ops_repo import Base
from tests.migration_util import ROWS_PER_TABLE, TIMESTAMPS, execute, make_ops_sqlite


@pytest.fixture
def source(tmp_path: Path) -> str:
    return make_ops_sqlite(tmp_path / "ops.sqlite")


def _findings(url: str) -> m.SourceFindings:
    engine = m.read_only_sqlite_engine(m.source_sqlite_path(url))
    try:
        with engine.connect() as conn:
            return m.inspect_source(conn)
    finally:
        engine.dispose()


def _problems(url: str) -> str:
    return "\n".join(_findings(url).problems)


def _target(tmp_path: Path, *, marker: bool = True) -> Engine:
    url = make_ops_sqlite(tmp_path / "target.sqlite", fill=False)
    engine = create_engine(url)
    if marker:
        with engine.begin() as conn:
            conn.execute(text(schema._MARKER_DDL[schema.OPS_MARKER]))
    return engine


# ---------------------------------------------------------------- 인자


def test_source_path_accepts_a_sqlite_url_or_a_path(source: str, tmp_path: Path) -> None:
    assert m.source_sqlite_path(source) == (tmp_path / "ops.sqlite").resolve()
    assert m.source_sqlite_path(str(tmp_path / "ops.sqlite")) == (tmp_path / "ops.sqlite").resolve()


@pytest.mark.parametrize("value", ["postgresql+psycopg://u:pw@127.0.0.1:1/db", "sqlite://", "sqlite:///:memory:",
                                   "mysql://u@h/db"])
def test_source_must_be_a_sqlite_file(value: str) -> None:
    with pytest.raises(m.MigrationArgError) as caught:
        m.source_sqlite_path(value)
    assert "pw" not in str(caught.value)


def test_missing_source_file_is_an_argument_error(tmp_path: Path) -> None:
    with pytest.raises(m.MigrationArgError, match="없다"):
        m.source_sqlite_path(str(tmp_path / "nope.sqlite"))
    assert not (tmp_path / "nope.sqlite").exists()  # 만들지 않는다


def test_target_must_be_postgres() -> None:
    with pytest.raises(m.MigrationArgError, match="PostgreSQL이 아니다"):
        m.require_postgres_target("sqlite:///data/ops.sqlite")
    m.require_postgres_target("postgresql+psycopg://u:pw@127.0.0.1:5432/db")


# ---------------------------------------------------------------- 원본 읽기 전용


def test_source_is_read_only_and_unchanged(source: str, tmp_path: Path) -> None:
    path = tmp_path / "ops.sqlite"
    before = hashlib.sha256(path.read_bytes()).hexdigest()
    engine = m.read_only_sqlite_engine(path)
    try:
        with engine.connect() as conn:
            m.inspect_source(conn)
            with pytest.raises(Exception, match="readonly"):
                conn.execute(text("DELETE FROM id_sequence"))
    finally:
        engine.dispose()
    assert hashlib.sha256(path.read_bytes()).hexdigest() == before


def test_clean_source_has_no_problems_and_counts_every_table(source: str) -> None:
    found = _findings(source)
    assert found.problems == ()
    assert found.counts == {t.name: ROWS_PER_TABLE for t in Base.metadata.sorted_tables}


# ---------------------------------------------------------------- 거부 사유(원본)


@pytest.mark.parametrize(("statement", "expected"), [
    ("UPDATE review_task SET status = 'processing'", "진행 중인 건: review_task status processing 3행"),
    ("UPDATE api_action SET status = 'queued'", "진행 중인 건: api_action status queued·running 3행"),
    ("UPDATE api_action SET status = 'running' WHERE rowid = 1", "진행 중인 건: api_action status queued·running 1행"),
    ("UPDATE ontology_proposal SET status = 'running' WHERE rowid = 2", "진행 중인 건: ontology_proposal status queued·running 1행"),
    ("UPDATE job SET status = 'queued'", "진행 중인 건: job status queued·running 3행"),  # CR-009 U3: LIVE_STATUSES
])
def test_in_flight_rows_are_refused(source: str, statement: str, expected: str) -> None:
    execute(source, statement)
    assert expected in _problems(source)


@pytest.mark.parametrize(("statement", "expected"), [
    ("UPDATE review_task SET doc_id = 'missing-doc' WHERE rowid = 1", "고아 행: review_task(doc_id) → source_doc 부모 없음 1행"),
    ("UPDATE review_payload SET review_id = 'missing' WHERE rowid = 1",
     "고아 행: review_payload(review_id) → review_task 부모 없음 1행"),
    ("UPDATE ontology_proposal SET review_id = 'missing' WHERE rowid = 3",
     "고아 행: ontology_proposal(review_id) → review_task 부모 없음 1행"),
    # 슈퍼바이저 후속(C10-0 db 검토 R1): 판단 기록의 부모는 제안이다
    ("UPDATE ontology_proposal_decision SET proposal_id = 'missing'",
     "고아 행: ontology_proposal_decision(proposal_id) → ontology_proposal 부모 없음 3행"),
    ("DELETE FROM ontology_proposal WHERE rowid = 1",
     "고아 행: ontology_proposal_decision(proposal_id) → ontology_proposal 부모 없음 1행"),
])
def test_orphan_rows_are_refused(source: str, statement: str, expected: str) -> None:
    execute(source, statement)
    assert expected in _problems(source)


def test_orphan_check_covers_every_foreign_key_in_the_model() -> None:
    """외래 키를 표에서 읽으므로 모델에 외래 키가 늘면 저절로 검사한다. 지금 모델의 외래 키 목록을 고정한다(늘면 이 목록을 갱신)."""
    found = {(t.name, fk.parent.name, fk.column.table.name) for t in Base.metadata.sorted_tables for fk in t.foreign_keys}
    assert {("review_task", "doc_id", "source_doc"), ("review_payload", "review_id", "review_task"),
            ("ontology_proposal", "review_id", "review_task"),
            ("ontology_proposal_decision", "proposal_id", "ontology_proposal")} <= found


def test_display_number_duplicates_are_refused(source: str) -> None:
    """이전 파일에는 고유 인덱스가 없을 수 있다(중복이 있으면 만들지 않는다, CR-008 P20). 검사 11과 같은 판정."""
    execute(source, "DROP INDEX uq_review_task_review_no", "DROP INDEX uq_source_doc_doc_no",
            "UPDATE review_task SET review_no = 'rv-0001'", "UPDATE source_doc SET doc_no = 'doc-0001' WHERE rowid < 3")
    problems = _problems(source)
    assert "표시 번호 중복: review_task.review_no 1개(rv-0001)" in problems
    assert "표시 번호 중복: source_doc.doc_no 1개(doc-0001)" in problems


def test_values_postgres_would_refuse_are_reported_by_key_without_the_value(source: str) -> None:
    execute(source, "UPDATE source_doc SET filename = :nul WHERE rowid = 1",
            "UPDATE review_task SET review_no = :long WHERE rowid = 2",
            "UPDATE review_task SET review_round = 'x' WHERE rowid = 3",
            "UPDATE review_payload SET payload = '{not json' WHERE rowid = 1",
            nul="secret\x00name", long="r" * 33)
    problems = _problems(source)
    assert "source_doc.filename: NUL(0x00) 포함 1행" in problems
    assert "review_task.review_no: 길이 32 초과 1행" in problems
    assert "review_task.review_round: 정수가 아닌 값 1행" in problems
    assert "review_payload.payload: 읽을 수 없는 JSON 1행" in problems
    assert "secret" not in problems and "r" * 33 not in problems  # 값(문서에서 온 글)은 보고에 넣지 않는다


@pytest.mark.parametrize("raw", ['{"a": NaN}', "[Infinity]", "-Infinity"])
def test_json_nan_and_infinity_are_reported_in_the_dry_run(source: str, raw: str) -> None:
    """db R3: json.loads는 NaN·Infinity를 받지만 PostgreSQL json은 거부한다. dry run이 '읽을 수 없는 JSON'으로 보고한다."""
    execute(source, "UPDATE review_payload SET payload = :raw WHERE rowid = 1", raw=raw)
    assert "review_payload.payload: 읽을 수 없는 JSON 1행" in _problems(source)


def test_nul_inside_json_strings_is_a_note_not_a_problem(source: str) -> None:
    """db 사소 2: JSON 문자열 안의 NUL(이스케이프)은 PostgreSQL json이 받아 그대로 옮기고, dry run 참고에 건수·키를 보인다."""
    escaped = "\\" + "u0000"  # JSON 이스케이프 문자열(소스에 보이지 않는 문자를 두지 않는다)
    execute(source, "UPDATE review_payload SET payload = :raw WHERE rowid = 1", raw='{"k": "a' + escaped + 'b"}')
    found = _findings(source)
    assert not any("review_payload" in p for p in found.problems)
    assert any(n.startswith("review_payload.payload: JSON 안 NUL(0x00) 문자열 1행") for n in found.notes)


def test_schema_drift_in_the_source(source: str) -> None:
    execute(source, "ALTER TABLE upload_batch DROP COLUMN skipped", "ALTER TABLE draft_edit ADD COLUMN extra TEXT",
            "CREATE TABLE stray (a TEXT)", "INSERT INTO stray VALUES ('x')", "CREATE TABLE empty_stray (a TEXT)")
    problems = _problems(source)
    assert "원본 upload_batch에 NOT NULL 열 skipped가 없다" in problems
    assert "원본 draft_edit에 모델에 없는 열 extra가 있다" in problems
    assert "원본에 모델에 없는 표 stray(1행)" in problems
    assert "empty_stray" not in problems


def test_older_source_missing_nullable_columns_copies_them_as_null(source: str, tmp_path: Path) -> None:
    """dev-reset 백업(10/31)처럼 CR-004·CR-006 열이 없는 파일: SqlOpsRepo가 그 파일을 열 때 더하는 열과 같이 NULL로 옮긴다.
    부모 표(review_task)의 열이 모자라도 그 표의 자식(review_payload)을 고아로 보지 않는다."""
    execute(source, "ALTER TABLE review_task DROP COLUMN queue_group", "ALTER TABLE review_task DROP COLUMN dedupe_watermark")
    found = _findings(source)
    assert found.problems == ()
    assert any("원본 review_task에 열 queue_group, dedupe_watermark가 없다(NULL로 옮긴다" in n for n in found.notes)
    target = _target(tmp_path)
    _copy(source, target)
    assert _raw(target, "SELECT count(*) FROM review_task WHERE queue_group IS NULL AND dedupe_watermark IS NULL") == [
        (ROWS_PER_TABLE,)]
    target.dispose()


def test_older_source_without_the_plan_columns_copies_the_db_default_for_the_not_null_one(source: str,
                                                                                        tmp_path: Path) -> None:
    """CR-012 4.6절: supplier_part_no_withheld는 NOT NULL이지만 DB 기본값(false)이 있어 막히지 않는다. 열이 없는 원본은 SqlOpsRepo가
    그 파일을 열 때 더하는 값(false)으로, 나머지 계획 열은 NULL로 옮긴다."""
    doc_columns = ["plan_method", "plan_version", "candidate_count", "plan_signals", "supplier_part_no_withheld",
                   "plan_status", "plan_proposal", "plan_decided_by", "plan_decided_at"]
    task_columns = ["candidate_no", "candidate_block_ids", "common_block_ids", "candidate_label"]
    execute(source, "DROP INDEX uq_review_task_doc_candidate",
            *[f"ALTER TABLE source_doc DROP COLUMN {c}" for c in doc_columns],
            *[f"ALTER TABLE review_task DROP COLUMN {c}" for c in task_columns])
    found = _findings(source)
    assert found.problems == ()
    assert any("원본 source_doc에 NOT NULL 열 supplier_part_no_withheld가 없다(DB 기본값으로 옮긴다" in n for n in found.notes)
    assert any("원본 review_task에 열 candidate_no, candidate_block_ids, common_block_ids, candidate_label가 없다"
               "(NULL로 옮긴다" in n for n in found.notes)
    target = _target(tmp_path)
    _copy(source, target)  # 행 수·해시 검증까지 통과한다
    assert _raw(target, "SELECT count(*) FROM source_doc WHERE supplier_part_no_withheld = 0 AND plan_status IS NULL "
                        "AND plan_signals IS NULL") == [(ROWS_PER_TABLE,)]
    assert _raw(target, "SELECT count(*) FROM review_task WHERE candidate_no IS NULL") == [(ROWS_PER_TABLE,)]
    target.dispose()


def test_a_table_missing_in_an_older_source_counts_as_empty(source: str) -> None:
    execute(source, "DROP TABLE ontology_proposal_decision")
    found = _findings(source)
    assert found.problems == ()
    assert found.counts["ontology_proposal_decision"] == 0
    assert any("ontology_proposal_decision" in note for note in found.notes)


# ---------------------------------------------------------------- 대상 검사(방언과 무관한 부분)


def test_target_needs_the_ops_marker(tmp_path: Path) -> None:
    engine = _target(tmp_path, marker=False)
    with engine.connect() as conn:
        assert any(schema.OPS_MARKER in p for p in m.prepared_target_findings(conn).problems)
    engine.dispose()


def test_target_must_be_empty(source: str, tmp_path: Path) -> None:
    engine = _target(tmp_path)
    with engine.connect() as conn:
        assert m.prepared_target_findings(conn).problems == ()
    with engine.begin() as conn:
        conn.execute(insert(Base.metadata.tables["id_sequence"]).values(name="rv", next_value=2))
    with engine.connect() as conn:
        assert "대상이 비어 있지 않다(id_sequence 1행)" in "\n".join(m.prepared_target_findings(conn).problems)
    engine.dispose()


# ---------------------------------------------------------------- 복사·검증


def _copy(source: str, target: Engine) -> dict[str, m.TableDigest]:
    src_engine = m.read_only_sqlite_engine(m.source_sqlite_path(source))
    try:
        with src_engine.connect() as src, target.begin() as tgt:
            digests = m.copy_tables(src, tgt)
            m.verify(tgt, digests)
            return digests
    finally:
        src_engine.dispose()


def _raw(engine: Engine, statement: str) -> list[tuple[object, ...]]:
    with engine.connect() as conn:
        return [tuple(row) for row in conn.execute(text(statement))]


def test_copy_round_trip_keeps_every_table_equal(source: str, tmp_path: Path) -> None:
    target = _target(tmp_path)
    digests = _copy(source, target)
    assert {name: d.rows for name, d in digests.items()} == {t.name: ROWS_PER_TABLE for t in Base.metadata.sorted_tables}
    src = create_engine(source)
    for model in Base.metadata.sorted_tables:
        query = f"SELECT * FROM {model.name} ORDER BY rowid"  # noqa: S608  # 테스트: 모델의 표 이름(상수)
        assert _raw(src, query) == _raw(target, query), model.name
    src.dispose()
    target.dispose()


def test_copy_keeps_sql_null_and_json_null_apart_and_timestamps_verbatim(source: str, tmp_path: Path) -> None:
    target = _target(tmp_path)
    _copy(source, target)
    evidence = _raw(target, "SELECT value IS NULL, value FROM evidence ORDER BY rowid")
    assert evidence[1] == (1, None)  # SQL NULL
    assert evidence[2] == (0, "null")  # JSON null
    stamps = [row[0] for row in _raw(target, "SELECT created_at FROM review_task ORDER BY rowid")]
    assert stamps == list(TIMESTAMPS)
    target.dispose()


def test_verify_detects_a_changed_row(source: str, tmp_path: Path) -> None:
    target = _target(tmp_path)
    digests = _copy(source, target)
    with target.begin() as conn:
        conn.execute(text("UPDATE evidence SET unit = 'mm' WHERE rowid = 1"))
    with target.connect() as conn, pytest.raises(m.CopyMismatch, match="evidence"):
        m.verify(conn, digests)
    target.dispose()


def test_report_lines_show_counts_and_the_empty_sequence_note() -> None:
    counts = {t.name: 1 for t in Base.metadata.sorted_tables} | {"new_part_event": 0}
    lines = "\n".join(m.OpsDbReport("ops.sqlite", "postgresql+psycopg://u:***@h/db", False, counts).lines())
    assert "dry run(쓰지 않음)" in lines and "new_part_event 0 (빈 표: 시퀀스 그대로)" in lines
    applied = m.OpsDbReport("ops.sqlite", "x", True, counts | {"new_part_event": 4}, sequences={"new_part_event": 9})
    assert "new_part_event 4 (시퀀스 id를 9로 맞춤)" in "\n".join(applied.lines())
