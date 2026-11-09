"""문서 계획(CR-012 U2a, 4.6절)의 PostgreSQL 단계: Alembic 0003, NULL 정렬(nulls_first), 고유 인덱스, 조건부 쓰기 경합.

단위 테스트(tests/unit/test_doc_plan_ops.py·test_plan_audit.py)는 test_ops_contract_pg.py가 PostgreSQL로 다시 돈다.
여기서는 PostgreSQL에서만 뜻이 있는 것만 본다. 경합의 순서는 Barrier로 맞추고 sleep에 기대지 않는다."""

from __future__ import annotations

import threading
from typing import Any

import pytest
from alembic import command
from sqlalchemy import Engine, text
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import IntegrityError

from registry import schema
from registry.contracts import REVIEWER_MAX_LEN
from registry.ids import new_ulid
from registry.stores.doc_plan import PLAN_CONFIRMED, PLAN_PROPOSED, DocPlanRecord
from registry.stores.ops_repo import SqlOpsRepo
from tests.unit.test_doc_plan_ops import add_doc, multi_plan, plan, proposed_doc, sibling

pytestmark = pytest.mark.postgres

WAIT = 30.0
NEW_DOC_COLUMNS = {"plan_method", "plan_version", "candidate_count", "plan_signals", "supplier_part_no_withheld",
                   "plan_status", "plan_proposal", "plan_decided_by", "plan_decided_at"}
NEW_TASK_COLUMNS = {"candidate_no", "candidate_block_ids", "common_block_ids", "candidate_label"}


def columns(engine: Engine, table: str) -> dict[str, dict[str, Any]]:
    with engine.connect() as conn:
        rows = conn.execute(text("SELECT column_name, is_nullable, column_default, data_type, character_maximum_length FROM information_schema.columns "
                                 "WHERE table_schema = 'public' AND table_name = :t"), {"t": table}).mappings().all()
    return {row["column_name"]: dict(row) for row in rows}


# ---------------------------------------------------------------- Alembic 0003


def test_upgrade_0003_keeps_existing_rows_and_adds_the_columns_and_the_index(empty_postgres: Engine) -> None:
    """0002까지의 스키마에 행을 넣고 0003을 적용한다: 행은 그대로이고 새 열은 NULL(supplier_part_no_withheld는 false)이다."""
    with empty_postgres.begin() as conn:
        command.upgrade(schema.alembic_config(conn), "0002_job")
    now = "2026-11-06T00:00:00+00:00"
    with empty_postgres.begin() as conn:
        conn.execute(text("INSERT INTO source_doc (doc_id, doc_no, filename, path, sha256, size_bytes, uploaded_at) "
                          "VALUES (:d, 'doc-0001', 'a.md', 'a.md', :h, 1, :t)"), {"d": "D" * 26, "h": "0" * 64, "t": now})
        conn.execute(text("INSERT INTO review_task (review_id, review_no, kind, doc_id, status, review_round, created_at, "
                          "updated_at) VALUES (:r, 'rv-0001', 'register', :d, 'in_review', 2, :t, :t)"),
                     {"r": "R" * 26, "d": "D" * 26, "t": now})
    assert "plan_status" not in columns(empty_postgres, "source_doc")
    with empty_postgres.begin() as conn:
        command.upgrade(schema.alembic_config(conn), "head")
    doc, task = columns(empty_postgres, "source_doc"), columns(empty_postgres, "review_task")
    assert NEW_DOC_COLUMNS <= set(doc) and NEW_TASK_COLUMNS <= set(task)
    assert doc["supplier_part_no_withheld"]["is_nullable"] == "NO" and doc["supplier_part_no_withheld"]["column_default"] == "false"
    assert all(doc[c]["is_nullable"] == "YES" for c in NEW_DOC_COLUMNS - {"supplier_part_no_withheld"})
    assert all(task[c]["is_nullable"] == "YES" and task[c]["column_default"] is None for c in NEW_TASK_COLUMNS)
    assert doc["plan_decided_by"]["character_maximum_length"] == REVIEWER_MAX_LEN  # 검토자 이름 상한(계약)과 같다
    with empty_postgres.connect() as conn:
        row = conn.execute(text("SELECT doc_no, filename, supplier_part_no_withheld, plan_status, plan_method, plan_signals "
                                "FROM source_doc")).one()
        assert tuple(row) == ("doc-0001", "a.md", False, None, None, None)
        row = conn.execute(text("SELECT review_no, status, review_round, candidate_no, candidate_block_ids FROM review_task")).one()
        assert tuple(row) == ("rv-0001", "in_review", 2, None, None)
        index = conn.execute(text("SELECT indexdef FROM pg_indexes WHERE indexname = 'uq_review_task_doc_candidate'")).scalar_one()
        assert "UNIQUE" in index and "(doc_id, candidate_no)" in index
        schema.check(conn)  # 모델과 어긋남이 없다


def test_confirm_plan_keeps_a_reviewer_name_of_the_contract_limit(pg_ops: SqlOpsRepo, clean_postgres: Engine) -> None:
    """검토자 이름 상한(200자)의 이름으로 확인해도 value too long이 나지 않는다(plan_decided_by는 String(200))."""
    doc_id, review_id = proposed_doc(pg_ops)
    reviewer = "가" * REVIEWER_MAX_LEN
    assert pg_ops.confirm_plan(doc_id, review_id, plan(), [], decided_by=reviewer, decision={"action": "no_split"})
    with clean_postgres.connect() as conn:
        assert conn.execute(text("SELECT plan_decided_by FROM source_doc")).scalar_one() == reviewer


def test_new_columns_json_types_and_none_as_null(pg_ops: SqlOpsRepo, clean_postgres: Engine) -> None:
    """JSON 열의 None은 JSON null이 아니라 SQL NULL로 저장된다(single의 블록 id, M8)."""
    doc_id, review_id = add_doc(pg_ops)
    assert pg_ops.record_plan(doc_id, review_id, plan(plan_signals=None), [])  # type: ignore[arg-type]
    with clean_postgres.connect() as conn:
        assert conn.execute(text("SELECT plan_signals IS NULL, plan_proposal IS NULL FROM source_doc")).one() == (True, True)
        assert conn.execute(text("SELECT candidate_block_ids IS NULL, common_block_ids IS NULL FROM review_task")).one() \
            == (True, True)


# ---------------------------------------------------------------- 고유 인덱스·정렬


def test_candidate_index_allows_many_nulls_and_refuses_a_repeated_number(pg_ops: SqlOpsRepo, clean_postgres: Engine) -> None:
    doc_id, _ = add_doc(pg_ops, "uploaded")
    for i in range(3):
        pg_ops.create_review_task(review_id=new_ulid(), review_no=f"rv-n{i}", doc_id=doc_id, status="uploaded")
    with clean_postgres.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM review_task WHERE candidate_no IS NULL")).scalar_one() == 4
    first, second = new_ulid(), new_ulid()
    for review_id in (first, second):
        pg_ops.create_review_task(review_id=review_id, review_no=f"rv-{review_id[-6:]}", doc_id=doc_id, status="uploaded")
    pg_ops.update_review_task(first, candidate_no=1)
    with pytest.raises(IntegrityError):
        pg_ops.update_review_task(second, candidate_no=1)


def test_nulls_first_ordering_differs_from_the_postgres_default(pg_ops: SqlOpsRepo) -> None:
    """PostgreSQL의 기본은 NULL이 뒤다. nulls_first()로 번호 없는(계획 전) 행이 먼저 나오게 했다(1.3절)."""
    doc_id, first = add_doc(pg_ops, "uploaded", uploaded_at="2026-01-01T00:00:00+00:00")
    numbered = [new_ulid(), new_ulid()]
    for n, review_id in zip((2, 1), numbered, strict=True):  # 번호와 반대 순서로 만든다
        pg_ops.create_review_task(review_id=review_id, review_no=f"rv-{review_id[-6:]}", doc_id=doc_id, status="uploaded")
        pg_ops.update_review_task(review_id, candidate_no=n)
    expected = [first, numbered[1], numbered[0]]  # NULL, 1, 2
    assert [t["review_id"] for t in pg_ops.tasks_of_doc(doc_id)] == expected
    assert [t["review_id"] for t in pg_ops.oldest_uploaded(10)] == expected
    assert [t["review_id"] for t in pg_ops.list_documents(status=None, page=1, size=10)[0]] == expected
    assert pg_ops.task_of_doc(doc_id)["review_id"] == first  # type: ignore[index]
    with pg_ops.read_session() as s:  # 대조: 정렬을 명시하지 않은 PostgreSQL은 NULL을 뒤에 둔다
        default = s.execute(text("SELECT review_id FROM review_task ORDER BY candidate_no ASC")).scalars().all()
    assert default[-1] == first
    sql = str(pg_ops._doc_tasks(doc_id).compile(dialect=postgresql.dialect()))
    assert "candidate_no ASC NULLS FIRST" in sql


# ---------------------------------------------------------------- 조건부 쓰기 경합


def race(*calls: Any) -> list[Any]:
    """호출들을 Barrier로 동시에 출발시켜 결과를 모은다(출발 순서만 맞추고 sleep에 기대지 않는다)."""
    start = threading.Barrier(len(calls))
    results: list[Any] = [None] * len(calls)
    errors: list[BaseException] = []

    def run(i: int, call: Any) -> None:
        try:
            start.wait(WAIT)
            results[i] = call()
        except BaseException as exc:  # noqa: BLE001  # 스레드 밖에서 단언한다
            errors.append(exc)

    workers = [threading.Thread(target=run, args=(i, c), daemon=True) for i, c in enumerate(calls)]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(WAIT)
    assert errors == [] and not any(w.is_alive() for w in workers)
    return results


def test_record_plan_race_has_one_winner_and_one_set_of_siblings(pg_ops: SqlOpsRepo) -> None:
    doc_id, review_id = add_doc(pg_ops)
    mine = [multi_plan(2) for _ in range(2)]
    siblings = [[sibling(2)], [sibling(2)]]
    results = race(*(lambda i=i: pg_ops.record_plan(doc_id, review_id, mine[i], siblings[i]) for i in range(2)))
    assert sorted(results) == [False, True]
    tasks = pg_ops.tasks_of_doc(doc_id)
    winner = siblings[results.index(True)][0]
    assert [t["review_id"] for t in tasks] == [review_id, winner["review_id"]]  # 진 쪽의 형제는 없다
    plan_row = pg_ops.doc_plan(doc_id)
    assert plan_row is not None and plan_row["plan_status"] == PLAN_CONFIRMED and plan_row["candidate_count"] == 2


def test_record_proposal_and_record_plan_race_have_one_winner(pg_ops: SqlOpsRepo) -> None:
    doc_id, review_id = add_doc(pg_ops)
    results = race(lambda: pg_ops.record_proposal(doc_id, review_id, {"recommended": "table_rows"}),
                   lambda: pg_ops.record_plan(doc_id, review_id, plan(), []))
    assert sorted(results) == [False, True]
    got: DocPlanRecord | None = pg_ops.doc_plan(doc_id)
    assert got is not None
    task = pg_ops.get_review_task(review_id)
    assert task is not None
    if results[0]:  # 분할안이 이겼다: 후보 1은 uploaded로 돌아왔고 계획은 확정되지 않았다
        assert (got["plan_status"], task["status"]) == (PLAN_PROPOSED, "uploaded")
    else:
        assert (got["plan_status"], task["status"]) == (PLAN_CONFIRMED, "processing")


def test_record_proposal_race_between_two_workers_has_one_winner(pg_ops: SqlOpsRepo) -> None:
    doc_id, review_id = add_doc(pg_ops)
    results = race(*(lambda i=i: pg_ops.record_proposal(doc_id, review_id, {"by": i}) for i in range(2)))
    assert sorted(results) == [False, True]
    got = pg_ops.doc_plan(doc_id)
    assert got is not None and got["plan_proposal"] == {"by": results.index(True)}


def test_confirm_plan_race_has_one_winner_and_one_set_of_siblings(pg_ops: SqlOpsRepo) -> None:
    doc_id, review_id = proposed_doc(pg_ops)
    siblings = [[sibling(2), sibling(3)], [sibling(2), sibling(3)]]
    results = race(*(lambda i=i: pg_ops.confirm_plan(doc_id, review_id, multi_plan(3), siblings[i],
                                                     decided_by=f"담당{i}", decision={"by": i}) for i in range(2)))
    assert sorted(results) == [False, True]
    winner = results.index(True)
    assert [t["review_id"] for t in pg_ops.tasks_of_doc(doc_id)] == [review_id, *(s["review_id"] for s in siblings[winner])]
    got = pg_ops.doc_plan(doc_id)
    assert got is not None and got["plan_decided_by"] == f"담당{winner}"
    assert got["plan_proposal"] == {"version": "0.3.0", "recommended": "table_rows", "decision": {"by": winner}}
