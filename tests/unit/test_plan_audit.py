"""reconcile 검사 15: 문서 계획(CR-012 4.6절, stores/plan_audit.py). 실제 운영 DB(파일 SQLite)에 어긋난 계획을 만들어 본다.
service.reconcile·CLI에 잇는 일은 그 파일을 맡은 단위의 몫이다. 여기서는 검사 함수와 그 재료(OpsRepo)를 본다."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from registry.config import load_settings
from registry.stores.ops_repo import ReviewTaskRow, SqlOpsRepo
from registry.stores.plan_audit import PlanFindings, audit_doc_plans
from tests.conftest import TEST_ENV
from tests.unit.test_doc_plan_ops import add_doc, multi_plan, plan, proposed_doc, sibling

STALE_DAYS = 7
NOW = datetime.now(UTC)


@pytest.fixture
def ops(tmp_path: Path) -> Iterator[SqlOpsRepo]:
    repo = SqlOpsRepo(f"sqlite:///{(tmp_path / 'ops.sqlite').as_posix()}")
    yield repo
    repo.close()


def audit(ops: SqlOpsRepo, *, now: datetime = NOW) -> PlanFindings:
    return audit_doc_plans(ops.list_source_docs(), ops.tasks_of_doc, stale_days=STALE_DAYS, now=now)


def planned_doc(ops: SqlOpsRepo, count: int = 3) -> tuple[str, list[str]]:
    doc_id, first = add_doc(ops)
    siblings = [sibling(n) for n in range(2, count + 1)]
    assert ops.record_plan(doc_id, first, multi_plan(count), siblings)
    return doc_id, [first, *(s["review_id"] for s in siblings)]


def test_stale_days_is_the_settings_value() -> None:
    assert load_settings(environ=TEST_ENV, dotenv_path=None).split.confirm_stale_days == STALE_DAYS


def test_plan_audit_clean_database_has_no_findings(ops: SqlOpsRepo) -> None:
    add_doc(ops, "uploaded")  # 계획 전 문서(이 CR 전 문서 포함)는 보지 않는다
    single, first = add_doc(ops)
    assert ops.record_plan(single, first, plan(), [])
    planned_doc(ops)
    proposed_doc(ops)
    found = audit(ops)
    assert found == PlanFindings() and found.count == 0


def test_plan_audit_reports_a_missing_sibling_row(ops: SqlOpsRepo) -> None:
    doc_id, reviews = planned_doc(ops, 3)
    with ops.write_session() as s:  # 형제 행이 빠졌다(candidate_count 3, 검토 건 2개)
        s.delete(s.get(ReviewTaskRow, reviews[2]))
    found = audit(ops)
    assert found.count_mismatch == [{"doc_id": doc_id, "doc_no": _doc_no(ops, doc_id), "candidate_count": 3, "tasks": 2}]
    assert found.numbering == [] and found.count == 1


def test_plan_audit_reports_a_gap_or_missing_candidate_number(ops: SqlOpsRepo) -> None:
    doc_id, reviews = planned_doc(ops, 3)
    ops.update_review_task(reviews[2], candidate_no=4)  # 1, 2, 4
    other, other_reviews = planned_doc(ops, 2)
    with ops.write_session() as s:
        s.get(ReviewTaskRow, other_reviews[1]).candidate_no = None  # type: ignore[union-attr]
    found = audit(ops)
    assert {row["doc_id"]: row["candidate_nos"] for row in found.numbering} == {doc_id: [1, 2, 4], other: [None, 1]}
    assert found.count_mismatch == [] and found.count == 2


def test_plan_audit_reports_a_non_single_plan_with_a_task_without_blocks(ops: SqlOpsRepo) -> None:
    doc_id, reviews = planned_doc(ops, 3)
    with ops.write_session() as s:
        s.get(ReviewTaskRow, reviews[1]).candidate_block_ids = []  # type: ignore[union-attr]
        s.get(ReviewTaskRow, reviews[2]).candidate_block_ids = None  # type: ignore[union-attr]
    single, first = add_doc(ops)  # single은 블록 id가 비어 있는 것이 정상이다(M8)
    assert ops.record_plan(single, first, plan(), [])
    found = audit(ops)
    assert found.missing_blocks == [{"doc_id": doc_id, "doc_no": _doc_no(ops, doc_id), "plan_method": "table_rows",
                                     "review_ids": [reviews[1], reviews[2]]}]
    assert found.count == 1


def test_plan_audit_reports_a_proposed_doc_with_extra_tasks_or_a_busy_first_task(ops: SqlOpsRepo) -> None:
    extra_doc, _ = proposed_doc(ops)
    ops.create_review_task(review_id=sibling(2)["review_id"], review_no="rv-extra", doc_id=extra_doc, status="uploaded")
    busy_doc, busy_first = proposed_doc(ops)
    assert ops.transition_review_task(busy_first, from_={"uploaded"}, to="processing")
    proposed_doc(ops)  # 정상
    found = audit(ops)
    assert {(row["doc_id"], row["tasks"], row["first_status"]) for row in found.proposed_shape} == \
        {(extra_doc, 2, "uploaded"), (busy_doc, 1, "processing")}
    assert found.count == 2 and found.stale_proposals == []


def test_plan_audit_lists_forgotten_confirmations_but_does_not_count_them(ops: SqlOpsRepo) -> None:
    doc_id, first = proposed_doc(ops)
    updated = ops.get_review_task(first)["updated_at"]  # type: ignore[index]
    assert audit(ops, now=NOW + timedelta(days=STALE_DAYS - 1)).stale_proposals == []
    found = audit(ops, now=NOW + timedelta(days=STALE_DAYS + 1))
    assert [(row["doc_id"], row["waiting_since"]) for row in found.stale_proposals] == [(doc_id, updated)]
    assert found.stale_proposals[0]["days"] >= STALE_DAYS and found.count == 0  # 알림이지 어긋남이 아니다


def _doc_no(ops: SqlOpsRepo, doc_id: str) -> str:
    doc = ops.get_source_doc(doc_id)
    assert doc is not None
    return doc["doc_no"]
