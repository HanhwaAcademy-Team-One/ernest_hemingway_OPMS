"""운영 DB 스키마(CR-003 #ops-db, 5.1절): 새 표 ontology_proposal과 create_all 멱등."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from sqlalchemy import Engine, inspect
from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateIndex, CreateTable

from registry.stores.ops_repo import Base, OntologyProposalRow, SqlOpsRepo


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
