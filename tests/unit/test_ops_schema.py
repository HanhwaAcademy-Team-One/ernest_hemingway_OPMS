"""운영 DB 스키마(CR-003 #ops-db, 5.1절): 새 표 ontology_proposal과 create_all 멱등. CR-006: upload_batch·source_doc 컬럼."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Engine, inspect
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import IntegrityError
from sqlalchemy.schema import CreateIndex, CreateTable

from registry.stores import ops_repo
from registry.stores.ops_repo import (
    Base, OntologyProposalDecisionRow, OntologyProposalRow, SourceDocRow, SqlOpsRepo, UploadBatchRow,
)


def _schema(engine: Engine) -> dict[str, Any]:
    insp = inspect(engine)
    return {
        table: {
            "columns": [(c["name"], str(c["type"]), c["nullable"]) for c in insp.get_columns(table)],
            "pk": insp.get_pk_constraint(table)["constrained_columns"],
            "unique": sorted((u["name"], tuple(u["column_names"])) for u in insp.get_unique_constraints(table)),
            "indexes": sorted((i["name"], tuple(i["column_names"])) for i in insp.get_indexes(table)),
            "fks": sorted((tuple(f["constrained_columns"]), f["referred_table"]) for f in insp.get_foreign_keys(table)),
        }
        for table in sorted(insp.get_table_names())
    }


def test_create_all_twice_gives_the_same_schema(tmp_path: Path) -> None:
    url = f"sqlite:///{(tmp_path / 'ops.sqlite').as_posix()}"
    first = SqlOpsRepo(url)
    before = _schema(first.engine)
    first.close()
    second = SqlOpsRepo(url)  # 같은 파일에 create_all·_add_missing_columns를 다시 돈다
    after = _schema(second.engine)
    Base.metadata.create_all(second.engine)
    again = _schema(second.engine)
    second.close()
    assert before == after == again
    assert "ontology_proposal" in before


def test_display_number_unique_indexes_on_a_new_db(tmp_path: Path) -> None:
    """BUG-004 방어(CR-008 P20): 새 DB에는 review_no·doc_no 고유 인덱스가 있다. 다시 열어도 그대로다(IF NOT EXISTS)."""
    url = f"sqlite:///{(tmp_path / 'ops.sqlite').as_posix()}"
    for _ in range(2):
        ops = SqlOpsRepo(url)
        insp = inspect(ops.engine)
        found = {(i["name"], tuple(i["column_names"]), bool(i["unique"]))
                 for table in ("review_task", "source_doc") for i in insp.get_indexes(table)}
        ops.close()
        assert {("uq_review_task_review_no", ("review_no",), True), ("uq_source_doc_doc_no", ("doc_no",), True)} <= found


def test_ontology_proposal_table_shape(tmp_path: Path) -> None:
    ops = SqlOpsRepo(f"sqlite:///{(tmp_path / 'ops.sqlite').as_posix()}")
    table = _schema(ops.engine)["ontology_proposal"]
    ops.close()
    names = [c[0] for c in table["columns"]]
    assert table["pk"] == ["proposal_id"]
    assert ("uq_ontology_proposal_key", ("proposal_key",)) in table["unique"]  # 멱등 키(E22)
    assert (("review_id",), "review_task") in table["fks"]
    assert {i[1] for i in table["indexes"]} >= {("review_id",), ("status",)}
    for column in ("check_result", "last_requested_by", "last_requested_at", "request_count", "new_codes",
                   "llm_output", "draft", "edited", "superseded_by", "trace_id"):
        assert column in names, column
    assert "check" not in names  # 컬럼 이름은 check_result다(2R4)


def test_ontology_proposal_ddl_is_portable_to_postgresql() -> None:
    """SQLite 전용 문법 없이 PostgreSQL 방언으로도 DDL이 나온다(E6)."""
    table = OntologyProposalRow.__table__
    ddl = str(CreateTable(table).compile(dialect=postgresql.dialect()))  # type: ignore[arg-type]
    assert "CONSTRAINT uq_ontology_proposal_key UNIQUE (proposal_key)" in ddl
    assert "JSON" in ddl and "AUTOINCREMENT" not in ddl
    for index in table.indexes:  # type: ignore[attr-defined]
        str(CreateIndex(index).compile(dialect=postgresql.dialect()))


# ---------------------------------------------------------------- CR-006 4.4절: upload_batch, source_doc 컬럼 셋, 인덱스 둘

NEW_SOURCE_COLUMNS = ("storage_key", "batch_id", "relative_path")


def _url(path: Path) -> str:
    return f"sqlite:///{path.as_posix()}"


def _new_db(path: Path) -> dict[str, Any]:
    ops = SqlOpsRepo(_url(path))
    schema = _schema(ops.engine)
    ops.close()
    return schema


def make_v3_file(path: Path) -> None:
    """CR-006 전(계약 v3) 모양: 새 DB에서 CR-006이 더한 것(표·인덱스 둘·컬럼 셋)을 걷어 낸 파일(문서 1건)."""
    _new_db(path)
    conn = sqlite3.connect(path)
    try:
        conn.execute("INSERT INTO source_doc (doc_id, doc_no, filename, path, sha256, size_bytes, uploaded_at) "
                     "VALUES ('D1', 'doc-0001', 'a.txt', 'a', 'x', 1, '2026-10-30')")
        for name in ("uq_source_doc_storage_key", "ix_source_doc_batch_id"):
            conn.execute(f"DROP INDEX {name}")
        for column in NEW_SOURCE_COLUMNS:
            conn.execute(f"ALTER TABLE source_doc DROP COLUMN {column}")
        conn.execute("DROP TABLE upload_batch")
        conn.commit()
    finally:
        conn.close()


def test_new_tables_columns_and_indexes(tmp_path: Path) -> None:
    schema = _new_db(tmp_path / "ops.sqlite")
    batch = schema["upload_batch"]
    assert batch["pk"] == ["batch_id"]
    assert [c[0] for c in batch["columns"]] == ["batch_id", "kind", "filename", "storage_key", "sha256", "size_bytes",
                                                "supplier", "status", "member_count", "skipped", "uploaded_at",
                                                "updated_at"]
    assert ("uq_upload_batch_storage_key", ("storage_key",)) in batch["indexes"]
    assert batch["fks"] == []
    doc = schema["source_doc"]
    assert {c[0] for c in doc["columns"]} >= set(NEW_SOURCE_COLUMNS)
    assert {("uq_source_doc_storage_key", ("storage_key",)), ("ix_source_doc_batch_id", ("batch_id",))} <= set(
        doc["indexes"])
    assert doc["fks"] == []  # batch_id에 외래 키를 두지 않는다(H41)


def test_v3_file_gets_the_same_source_doc_schema_and_is_idempotent(tmp_path: Path) -> None:
    fresh = _new_db(tmp_path / "fresh.sqlite")
    old = tmp_path / "old.sqlite"
    make_v3_file(old)
    assert set(NEW_SOURCE_COLUMNS).isdisjoint(c[0] for c in _schema_of(old)["source_doc"]["columns"])
    migrated = _new_db(old)
    again = _new_db(old)
    assert migrated == again  # 두 번 열어도 같다
    for table in ("source_doc", "upload_batch"):
        assert set(migrated[table]["columns"]) == set(fresh[table]["columns"]), table
        assert migrated[table]["indexes"] == fresh[table]["indexes"], table
    ops = SqlOpsRepo(_url(old))
    try:
        doc = ops.get_source_doc("D1")
        assert doc is not None and (doc["storage_key"], doc["batch_id"], doc["relative_path"]) == (None, None, None)
    finally:
        ops.close()


def _schema_of(path: Path) -> dict[str, Any]:
    from sqlalchemy import create_engine

    engine = create_engine(_url(path))
    try:
        return _schema(engine)
    finally:
        engine.dispose()


def test_storage_key_is_unique_but_null_is_repeatable(tmp_path: Path) -> None:
    ops = SqlOpsRepo(_url(tmp_path / "ops.sqlite"))
    try:
        for n in range(2):  # null 둘
            ops.add_source_doc(doc_id=f"N{n}", doc_no=f"doc-n{n}", filename="a", path="a", sha256="x", size_bytes=1,
                               supplier=None)
        ops.add_source_doc(doc_id="K1", doc_no="doc-k1", filename="a", path="a", sha256="x", size_bytes=1,
                           supplier=None, storage_key="K.md")
        with pytest.raises(IntegrityError):
            ops.add_source_doc(doc_id="K2", doc_no="doc-k2", filename="a", path="a", sha256="x", size_bytes=1,
                               supplier=None, storage_key="K.md")
        ops.add_upload_batch(batch_id="B1", kind="archive", filename="a.zip", storage_key="archives/B.zip",
                             sha256="x", size_bytes=1, supplier=None)
        with pytest.raises(IntegrityError):
            ops.add_upload_batch(batch_id="B2", kind="archive", filename="a.zip", storage_key="archives/B.zip",
                                 sha256="x", size_bytes=1, supplier=None)
        for n in range(2):
            ops.add_upload_batch(batch_id=f"F{n}", kind="folder", filename="d", storage_key=None, sha256=None,
                                 size_bytes=None, supplier=None)
    finally:
        ops.close()


def test_upload_batch_ddl_is_portable_to_postgresql() -> None:
    for table in (UploadBatchRow.__table__, SourceDocRow.__table__):
        str(CreateTable(table).compile(dialect=postgresql.dialect()))  # type: ignore[arg-type]
        for index in table.indexes:  # type: ignore[attr-defined]
            str(CreateIndex(index).compile(dialect=postgresql.dialect()))
    for ddl in ops_repo._ADD_INDEXES:  # 기존 파일용 고정 DDL은 SQLite·PostgreSQL 공통 문법이다
        assert ddl.startswith(("CREATE INDEX IF NOT EXISTS ", "CREATE UNIQUE INDEX IF NOT EXISTS "))


# ---------------------------------------------------------------- CR-010 4.6절: ontology_proposal_decision

DECISION_COLUMNS = ["decision_id", "proposal_id", "seq", "decision", "from_status", "to_status", "reviewer", "comment",
                    "channel", "content_digest", "basis_version", "decided_at"]


def test_decision_table_shape(tmp_path: Path) -> None:
    """기본 키 decision_id, UNIQUE(proposal_id, seq) 하나(외래 키 조회·마지막 판단·이력을 덮는다), proposal_id 외래 키.
    CHECK·따로 둔 인덱스는 없다(db R3·사소 1)."""
    table = _new_db(tmp_path / "ops.sqlite")["ontology_proposal_decision"]
    assert [c[0] for c in table["columns"]] == DECISION_COLUMNS
    assert table["pk"] == ["decision_id"]
    assert [u[1] for u in table["unique"]] == [("proposal_id", "seq")]
    assert table["fks"] == [(("proposal_id",), "ontology_proposal")]
    assert [i for i in table["indexes"] if not i[0].startswith("sqlite_autoindex")] == []
    nullable = {c[0]: c[2] for c in table["columns"]}
    assert [name for name, ok in nullable.items() if ok] == ["basis_version"]
    constraints = OntologyProposalDecisionRow.__table__.constraints  # type: ignore[attr-defined]
    assert sorted(type(c).__name__ for c in constraints) == [
        "ForeignKeyConstraint", "PrimaryKeyConstraint", "UniqueConstraint"]  # CHECK 없음(reconcile 14가 본다)


def test_decision_table_has_no_server_default(tmp_path: Path) -> None:
    """CR-009 G40: 새 표는 server_default를 두지 않는다(기본값은 파이썬 쪽: comment "", channel "web", decided_at _now)."""
    table = OntologyProposalDecisionRow.__table__
    assert [c.name for c in table.columns if c.server_default is not None] == []  # type: ignore[attr-defined]
    defaults = {c.name: c.default.arg for c in table.columns if c.default is not None}  # type: ignore[attr-defined]
    assert defaults["comment"] == "" and defaults["channel"] == "web" and callable(defaults["decided_at"])
    assert set(defaults) == {"comment", "channel", "decided_at"}
    ops = SqlOpsRepo(_url(tmp_path / "ops.sqlite"))
    try:
        found = inspect(ops.engine).get_columns("ontology_proposal_decision")
    finally:
        ops.close()
    assert [c["name"] for c in found if c.get("default") is not None] == []
    ddl = str(CreateTable(table).compile(dialect=postgresql.dialect()))  # type: ignore[arg-type]
    assert "DEFAULT" not in ddl.upper()


def test_decision_table_ddl_is_portable_to_postgresql() -> None:
    ddl = str(CreateTable(OntologyProposalDecisionRow.__table__).compile(  # type: ignore[arg-type]
        dialect=postgresql.dialect()))
    assert "UNIQUE (proposal_id, seq)" in ddl and "FOREIGN KEY(proposal_id) REFERENCES ontology_proposal" in ddl
    assert "AUTOINCREMENT" not in ddl and "CHECK" not in ddl


def test_decision_seq_is_unique_per_proposal(tmp_path: Path) -> None:
    ops = SqlOpsRepo(_url(tmp_path / "ops.sqlite"))
    try:
        ops.add_source_doc(doc_id="D1", doc_no="doc-1", filename="a", path="a", sha256="x", size_bytes=1, supplier=None)
        ops.create_review_task(review_id="R1", review_no="rv-1", doc_id="D1", status="in_review")
        with ops.write_session() as s:
            s.add(OntologyProposalRow(proposal_id="P1", proposal_key="k", review_id="R1", doc_id="D1", review_round=1,
                                      base_version="0.3.0", prompt_version="1", status="accepted", requested_by="kim",
                                      last_requested_by="kim"))

        def row(decision_id: str, seq: int, proposal_id: str = "P1") -> OntologyProposalDecisionRow:
            return OntologyProposalDecisionRow(decision_id=decision_id, proposal_id=proposal_id, seq=seq,
                                               decision="accept", from_status="draft", to_status="accepted",
                                               reviewer="kim", content_digest="v1:" + "0" * 64, basis_version=None)

        with ops.write_session() as s:
            s.add(row("A", 1))
        with pytest.raises(IntegrityError), ops.write_session() as s:
            s.add(row("B", 1))
        with ops.write_session() as s:
            s.add(row("C", 2))
        with ops.read_session() as s:
            saved = s.get(OntologyProposalDecisionRow, "A")
            assert saved is not None and (saved.comment, saved.channel) == ("", "web") and saved.decided_at
    finally:
        ops.close()


def test_existing_file_without_the_decision_table_gets_it(tmp_path: Path) -> None:
    """CR-010 전 파일(표 없음)을 열면 create_all이 표를 만든다(새 표라 _ADD_COLUMNS가 필요 없다). 다시 열어도 같다."""
    path = tmp_path / "old.sqlite"
    fresh = _new_db(tmp_path / "fresh.sqlite")
    _new_db(path)
    conn = sqlite3.connect(path)
    try:
        conn.execute("DROP TABLE ontology_proposal_decision")
        conn.commit()
    finally:
        conn.close()
    assert "ontology_proposal_decision" not in _schema_of(path)
    migrated = _new_db(path)
    assert migrated["ontology_proposal_decision"] == fresh["ontology_proposal_decision"]
    assert _new_db(path) == migrated
