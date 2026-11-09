"""문서 계획의 운영 DB 저장(CR-012 U2a, 4.6절): record_plan·record_proposal·confirm_plan의 조건부 쓰기, 문서·검토 건 조회 순서,
고유 인덱스, 낡은 SQLite 파일의 열 추가. 파일 SQLite로 본다(저장점·롤백이 바깥 트랜잭션에 묶인다, 8.4절 규칙 2).

같은 테스트가 PostgreSQL에서도 돈다(tests/postgres/test_ops_contract_pg.py가 이 모듈을 가져간다). 픽스처 이름은 ops 하나만 쓴다."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from registry.contracts import REVIEWER_MAX_LEN
from registry.ids import new_ulid
from registry.stores.doc_plan import (
    FIRST_CANDIDATE_NO, PLAN_CONFIRMED, PLAN_PROPOSED, PLAN_SECTIONS, PLAN_SINGLE, PLAN_TABLE_ROWS, DocPlanRecord, SiblingTask,
)
from registry.stores.ops_repo import (
    _ADD_COLUMNS, AmbiguousDisplayNo, OntologyProposalDecisionRow, ReviewTaskRow, SourceDocRow, SqlOpsRepo,
)


@pytest.fixture
def ops(tmp_path: Path) -> Iterator[SqlOpsRepo]:
    repo = SqlOpsRepo(f"sqlite:///{(tmp_path / 'ops.sqlite').as_posix()}")
    yield repo
    repo.close()


def add_doc(ops: SqlOpsRepo, status: str = "processing", *, uploaded_at: str | None = None, name: str = "a.csv",
            **doc: Any) -> tuple[str, str]:
    """문서 하나와 검토 건(후보 1) 하나. (doc_id, review_id)."""
    doc_id, review_id = new_ulid(), new_ulid()
    ops.add_source_doc(doc_id=doc_id, doc_no=ops.next_display_no("doc"), filename=name, path=name, sha256="0" * 64,
                       size_bytes=1, supplier=None, **doc)
    ops.create_review_task(review_id=review_id, review_no=ops.next_display_no("rv"), doc_id=doc_id,
                           status=status)  # type: ignore[arg-type]
    if uploaded_at is not None:
        set_uploaded_at(ops, doc_id, uploaded_at)
    return doc_id, review_id


def set_uploaded_at(ops: SqlOpsRepo, doc_id: str, uploaded_at: str) -> None:
    with ops.write_session() as s:
        row = s.get(SourceDocRow, doc_id)
        assert row is not None
        row.uploaded_at = uploaded_at


def plan(method: str = PLAN_SINGLE, count: int = 1, **over: Any) -> DocPlanRecord:
    base: dict[str, Any] = {"plan_method": method, "plan_version": "0.3.0", "candidate_count": count,
                            "plan_signals": {"blocks": 3}, "supplier_part_no_withheld": method != PLAN_SINGLE}
    return {**base, **over}  # type: ignore[return-value]


def sibling(no: int, **over: Any) -> SiblingTask:
    base: dict[str, Any] = {"review_id": new_ulid(), "review_no": f"rv-{new_ulid()[-8:]}", "langsmith_thread": f"thread-{no}",
                            "candidate_no": no, "candidate_block_ids": [f"b{no}"], "common_block_ids": ["c0"],
                            "candidate_label": f"부품 {no}"}
    return {**base, **over}  # type: ignore[return-value]


def first_columns(**over: Any) -> dict[str, Any]:
    return {"candidate_no": FIRST_CANDIDATE_NO, "candidate_block_ids": ["b1"], "common_block_ids": ["c0"],
            "candidate_label": "부품 1", **over}


def multi_plan(count: int = 3) -> DocPlanRecord:
    return plan(PLAN_TABLE_ROWS, count, first=first_columns())  # type: ignore[typeddict-item]


def task_numbers(ops: SqlOpsRepo, doc_id: str) -> list[int | None]:
    return [t["candidate_no"] for t in ops.tasks_of_doc(doc_id)]


# ---------------------------------------------------------------- record_plan


def test_doc_plan_is_none_before_planning_and_for_unknown_docs(ops: SqlOpsRepo) -> None:
    doc_id, _ = add_doc(ops)
    assert ops.doc_plan(doc_id) is None
    assert ops.doc_plan(new_ulid()) is None
    record = ops.get_source_doc(doc_id)
    assert record is not None
    assert record["plan_status"] is None and record["supplier_part_no_withheld"] is False  # 이 CR 전 문서와 같은 값
    task = ops.task_of_doc(doc_id)
    assert task is not None and task["candidate_no"] is None and task["candidate_block_ids"] is None


def test_doc_plan_record_plan_single_writes_confirmed_plan_and_candidate_one(ops: SqlOpsRepo) -> None:
    doc_id, review_id = add_doc(ops)
    assert ops.record_plan(doc_id, review_id, plan(), []) is True
    got = ops.doc_plan(doc_id)
    assert got == {"plan_method": "single", "plan_version": "0.3.0", "candidate_count": 1, "plan_signals": {"blocks": 3},
                   "supplier_part_no_withheld": False, "plan_status": PLAN_CONFIRMED, "plan_proposal": None,
                   "plan_decided_by": None, "plan_decided_at": None}
    task = ops.get_review_task(review_id)
    assert task is not None
    assert (task["candidate_no"], task["candidate_block_ids"], task["common_block_ids"], task["candidate_label"]) == \
        (1, None, None, None)  # M8: single이면 후보 번호만
    assert task["status"] == "processing"  # record_plan은 상태를 바꾸지 않는다


def test_doc_plan_record_plan_is_conditional_a_second_call_writes_nothing(ops: SqlOpsRepo) -> None:
    doc_id, review_id = add_doc(ops)
    assert ops.record_plan(doc_id, review_id, plan(), []) is True
    before = ops.row_counts()
    stored = ops.get_source_doc(doc_id)
    again = ops.record_plan(doc_id, review_id, multi_plan(2), [sibling(2)])
    assert again is False
    assert ops.row_counts() == before and ops.get_source_doc(doc_id) == stored  # 행 수도 값도 그대로
    assert task_numbers(ops, doc_id) == [1]


def test_doc_plan_record_plan_creates_uploaded_siblings_with_thread_and_first_columns(ops: SqlOpsRepo) -> None:
    doc_id, review_id = add_doc(ops)
    s2, s3 = sibling(2), sibling(3)
    assert ops.record_plan(doc_id, review_id, multi_plan(3), [s2, s3]) is True
    tasks = ops.tasks_of_doc(doc_id)
    assert [(t["candidate_no"], t["status"]) for t in tasks] == [(1, "processing"), (2, "uploaded"), (3, "uploaded")]
    assert tasks[0]["review_id"] == review_id and tasks[0]["candidate_block_ids"] == ["b1"]
    assert tasks[1]["review_id"] == s2["review_id"] and tasks[1]["review_no"] == s2["review_no"]
    assert (tasks[1]["candidate_block_ids"], tasks[1]["common_block_ids"], tasks[1]["candidate_label"]) == \
        (["b2"], ["c0"], "부품 2")
    assert all(t["doc_id"] == doc_id and t["kind"] == "register" for t in tasks)
    with ops.read_session() as s:
        assert s.scalar(select(ReviewTaskRow.langsmith_thread).where(ReviewTaskRow.review_id == s3["review_id"])) == "thread-3"
    got = ops.doc_plan(doc_id)
    assert got is not None and got["plan_method"] == PLAN_TABLE_ROWS and got["supplier_part_no_withheld"] is True


def test_doc_plan_record_plan_after_a_proposal_loses_and_writes_nothing(ops: SqlOpsRepo) -> None:
    doc_id, review_id = add_doc(ops)
    assert ops.record_proposal(doc_id, review_id, {"recommended": "table_rows"}) is True
    before = ops.row_counts()
    assert ops.record_plan(doc_id, review_id, plan(), [sibling(2)]) is False
    assert ops.row_counts() == before
    got = ops.doc_plan(doc_id)
    assert got is not None and got["plan_status"] == PLAN_PROPOSED and got["plan_method"] is None


def test_doc_plan_record_plan_rejects_a_first_task_listed_as_sibling_and_a_foreign_first_task(ops: SqlOpsRepo) -> None:
    doc_id, review_id = add_doc(ops)
    _, other_review = add_doc(ops)
    before = ops.row_counts()
    with pytest.raises(ValueError):
        ops.record_plan(doc_id, review_id, multi_plan(2), [sibling(2, review_id=review_id)])
    with pytest.raises(LookupError):  # 다른 문서의 검토 건을 후보 1로 준 실수는 졌다고 숨기지 않는다
        ops.record_plan(doc_id, other_review, plan(), [])
    with pytest.raises(ValueError):
        ops.record_plan(doc_id, review_id, plan("diagonal"), [])
    assert ops.row_counts() == before and ops.doc_plan(doc_id) is None  # 문서 갱신까지 되돌려졌다


def test_doc_plan_duplicate_sibling_number_rolls_back_the_whole_plan(ops: SqlOpsRepo) -> None:
    """고유 인덱스(doc_id, candidate_no)가 마지막 방어선이다: 번호가 겹치면 계획 전체가 되돌려진다."""
    doc_id, review_id = add_doc(ops)
    before = ops.row_counts()
    with pytest.raises(IntegrityError):
        ops.record_plan(doc_id, review_id, multi_plan(3), [sibling(2), sibling(2)])
    assert ops.row_counts() == before and ops.doc_plan(doc_id) is None
    assert task_numbers(ops, doc_id) == [None]


# ---------------------------------------------------------------- record_proposal·confirm_plan


def test_doc_plan_record_proposal_moves_first_task_back_to_uploaded(ops: SqlOpsRepo) -> None:
    doc_id, review_id = add_doc(ops)
    ops.update_review_task(review_id, current_stage="parse")
    proposal = {"version": "0.3.0", "recommended": "table_rows", "reasons": ["multiple_candidates"]}
    assert ops.record_proposal(doc_id, review_id, proposal) is True
    task = ops.get_review_task(review_id)
    assert task is not None and (task["status"], task["current_stage"]) == ("uploaded", None)
    assert task["candidate_no"] is None  # 후보 열은 확인할 때 쓴다
    assert ops.doc_plan(doc_id) == {"plan_method": None, "plan_version": None, "candidate_count": None,
                                    "plan_signals": None, "supplier_part_no_withheld": False,
                                    "plan_status": PLAN_PROPOSED, "plan_proposal": proposal, "plan_decided_by": None,
                                    "plan_decided_at": None}
    assert task_numbers(ops, doc_id) == [None]  # 형제는 만들지 않는다
    assert ops.record_proposal(doc_id, review_id, {"other": 1}) is False  # 두 번째는 진다
    got = ops.doc_plan(doc_id)
    assert got is not None and got["plan_proposal"] == proposal


@pytest.mark.parametrize("status", ["uploaded", "in_review", "failed"])
def test_doc_plan_record_proposal_needs_the_first_task_processing(ops: SqlOpsRepo, status: str) -> None:
    doc_id, review_id = add_doc(ops, status)
    before = ops.row_counts()
    assert ops.record_proposal(doc_id, review_id, {"recommended": "table_rows"}) is False
    assert ops.doc_plan(doc_id) is None  # 문서 갱신도 되돌려졌다
    task = ops.get_review_task(review_id)
    assert task is not None and task["status"] == status
    assert ops.row_counts() == before


def test_doc_plan_record_proposal_loses_when_the_doc_is_already_planned(ops: SqlOpsRepo) -> None:
    doc_id, review_id = add_doc(ops)
    assert ops.record_plan(doc_id, review_id, plan(), []) is True
    assert ops.record_proposal(doc_id, review_id, {"recommended": "table_rows"}) is False
    task = ops.get_review_task(review_id)
    assert task is not None and task["status"] == "processing"  # 상태를 건드리지 않았다


def proposed_doc(ops: SqlOpsRepo, **kw: Any) -> tuple[str, str]:
    doc_id, review_id = add_doc(ops, **kw)
    assert ops.record_proposal(doc_id, review_id, {"version": "0.3.0", "recommended": "table_rows"}) is True
    return doc_id, review_id


def test_doc_reads_do_not_carry_the_proposal_but_doc_plan_does(ops: SqlOpsRepo) -> None:
    """분할안 사본(plan_proposal)은 문서를 읽을 때마다 따라다니지 않는다. doc_plan(doc_id)만 싣는다."""
    doc_id, _ = proposed_doc(ops)
    twin_id, _ = add_doc(ops, name="b.csv")  # 같은 sha256의 다른 문서(먼저 올린 문서 조회 경로)
    reads = [ops.get_source_doc(doc_id), ops.source_docs_by_ids([doc_id])[doc_id], ops.list_source_docs()[0],
             ops.find_earlier_doc("0" * 64, twin_id), ops.earlier_docs({twin_id: "0" * 64}).get(twin_id)]
    assert all(read is not None and "plan_proposal" not in read for read in reads)
    assert ops.get_source_doc(doc_id)["plan_status"] == PLAN_PROPOSED  # type: ignore[index]  # 나머지 계획 열은 그대로
    stored = ops.doc_plan(doc_id)
    assert stored is not None and stored["plan_proposal"] == {"version": "0.3.0", "recommended": "table_rows"}


def test_doc_plan_confirm_plan_writes_everything_once(ops: SqlOpsRepo) -> None:
    doc_id, review_id = proposed_doc(ops)
    s2, s3 = sibling(2), sibling(3)
    decision = {"action": "split", "use": "proposal", "exclude": [], "reviewer": "김담당"}
    assert ops.confirm_plan(doc_id, review_id, multi_plan(3), [s2, s3], decided_by="김담당", decision=decision) is True
    got = ops.doc_plan(doc_id)
    assert got is not None
    assert (got["plan_status"], got["plan_method"], got["candidate_count"]) == (PLAN_CONFIRMED, PLAN_TABLE_ROWS, 3)
    assert got["plan_proposal"] == {"version": "0.3.0", "recommended": "table_rows", "decision": decision}  # 분할안은 남는다
    assert got["plan_decided_by"] == "김담당" and got["plan_decided_at"]
    tasks = ops.tasks_of_doc(doc_id)
    assert [(t["candidate_no"], t["status"]) for t in tasks] == [(1, "uploaded"), (2, "uploaded"), (3, "uploaded")]
    assert tasks[0]["review_id"] == review_id and tasks[0]["candidate_block_ids"] == ["b1"]
    before = ops.row_counts()
    assert ops.confirm_plan(doc_id, review_id, multi_plan(3), [sibling(2), sibling(3)], decided_by="이검토",
                            decision={"action": "no_split"}) is False  # 두 번째 확인은 진다
    assert ops.row_counts() == before
    again = ops.doc_plan(doc_id)
    assert again is not None and again["plan_decided_by"] == "김담당"


def test_doc_plan_confirm_plan_keeps_a_reviewer_name_of_the_contract_limit(ops: SqlOpsRepo) -> None:
    """검토자 이름은 REVIEWER_MAX_LEN자까지 받는다(계약). plan_decided_by가 더 짧으면 PostgreSQL에서 value too long으로 실패한다."""
    doc_id, review_id = proposed_doc(ops)
    reviewer = "가" * REVIEWER_MAX_LEN
    assert ops.confirm_plan(doc_id, review_id, plan(), [], decided_by=reviewer, decision={"action": "no_split"}) is True
    got = ops.doc_plan(doc_id)
    assert got is not None and got["plan_decided_by"] == reviewer


def test_doc_plan_decided_by_column_is_as_long_as_the_reviewer_name_limit() -> None:
    """모델 열과 낡은 SQLite 파일용 고정 DDL이 계약의 상한과 같다(같은 이름을 담는 판단 기록의 reviewer와 같은 상한)."""
    assert SourceDocRow.__table__.c.plan_decided_by.type.length == REVIEWER_MAX_LEN
    assert OntologyProposalDecisionRow.__table__.c.reviewer.type.length == REVIEWER_MAX_LEN
    ddl = {(table, column): sql for table, column, sql in _ADD_COLUMNS}
    assert ddl[("source_doc", "plan_decided_by")].endswith(f"VARCHAR({REVIEWER_MAX_LEN})")


def test_doc_plan_confirm_plan_no_split_writes_candidate_one_only(ops: SqlOpsRepo) -> None:
    doc_id, review_id = proposed_doc(ops)
    assert ops.confirm_plan(doc_id, review_id, plan(), [], decided_by="김담당", decision={"action": "no_split"}) is True
    task = ops.get_review_task(review_id)
    assert task is not None and (task["candidate_no"], task["candidate_block_ids"]) == (1, None)
    assert task["status"] == "uploaded"  # 확인은 상태를 바꾸지 않는다(자동 시작이 처리한다)


def test_doc_plan_confirm_plan_loses_without_a_proposal(ops: SqlOpsRepo) -> None:
    doc_id, review_id = add_doc(ops, "uploaded")
    before = ops.row_counts()
    assert ops.confirm_plan(doc_id, review_id, multi_plan(2), [sibling(2)], decided_by="김담당", decision={}) is False
    assert ops.doc_plan(doc_id) is None and ops.row_counts() == before
    assert ops.record_plan(doc_id, review_id, plan(), []) is True  # 확정된 문서도 confirm_plan은 진다
    assert ops.confirm_plan(doc_id, review_id, multi_plan(2), [sibling(2)], decided_by="김담당", decision={}) is False


def test_doc_plan_confirm_plan_needs_the_first_task_uploaded(ops: SqlOpsRepo) -> None:
    """작업이 후보 1을 쥐고 있는(processing) 동안에는 확인되지 않고, 문서 갱신도 남지 않는다."""
    doc_id, review_id = proposed_doc(ops)
    assert ops.transition_review_task(review_id, from_={"uploaded"}, to="processing")
    before = ops.row_counts()
    assert ops.confirm_plan(doc_id, review_id, multi_plan(2), [sibling(2)], decided_by="김담당", decision={}) is False
    got = ops.doc_plan(doc_id)
    assert got is not None and got["plan_status"] == PLAN_PROPOSED and got["plan_decided_by"] is None
    assert ops.row_counts() == before and task_numbers(ops, doc_id) == [None]


# ---------------------------------------------------------------- 조회


def test_doc_plan_resolve_doc_id_by_ulid_or_display_number(ops: SqlOpsRepo) -> None:
    doc_id, _ = add_doc(ops)
    doc_no = ops.get_source_doc(doc_id)["doc_no"]  # type: ignore[index]
    assert ops.resolve_doc_id(doc_id) == doc_id
    assert ops.resolve_doc_id(doc_no) == doc_id
    assert ops.resolve_doc_id("doc-9999") is None
    assert ops.resolve_doc_id(new_ulid()) is None


def test_doc_plan_resolve_doc_id_refuses_a_display_number_shared_by_documents(ops: SqlOpsRepo) -> None:
    first, _ = add_doc(ops)
    second, _ = add_doc(ops)
    shared = ops.get_source_doc(first)["doc_no"]  # type: ignore[index]
    with ops.write_session() as s:
        s.execute(text("DROP INDEX uq_source_doc_doc_no"))  # BUG-004 전에 생긴 중복을 흉내 낸다
        row = s.get(SourceDocRow, second)
        assert row is not None
        row.doc_no = shared
    with pytest.raises(AmbiguousDisplayNo) as raised:
        ops.resolve_doc_id(shared)
    assert sorted(raised.value.review_ids) == sorted([first, second]) and "doc_id" in str(raised.value)
    assert ops.resolve_doc_id(first) == first  # 키로는 찾는다


def test_doc_plan_tasks_of_doc_orders_by_candidate_number_with_unnumbered_first(ops: SqlOpsRepo) -> None:
    doc_id, first = add_doc(ops, "uploaded")
    late = sibling(3)
    mid = sibling(2)
    for s in (late, mid):  # 번호 순서와 다르게 만든다
        ops.create_review_task(review_id=s["review_id"], review_no=s["review_no"], doc_id=doc_id, status="uploaded")
        ops.update_review_task(s["review_id"], candidate_no=s["candidate_no"])
    assert [t["review_id"] for t in ops.tasks_of_doc(doc_id)] == [first, mid["review_id"], late["review_id"]]
    head = ops.task_of_doc(doc_id)
    assert head is not None and head["review_id"] == first  # 번호 없는(계획 전) 행이 먼저
    ops.update_review_task(first, candidate_no=1)
    head = ops.task_of_doc(doc_id)
    assert head is not None and head["review_id"] == first and head["candidate_no"] == 1
    assert ops.tasks_of_doc(new_ulid()) == [] and ops.task_of_doc(new_ulid()) is None


def plan_three(ops: SqlOpsRepo, uploaded_at: str, status: str = "uploaded") -> tuple[str, list[str]]:
    """후보 3개로 계획한 문서. 후보 1은 status로 만든다. (doc_id, 후보 1..3의 review_id)."""
    doc_id, first = add_doc(ops, "processing", uploaded_at=uploaded_at)
    s2, s3 = sibling(3), sibling(2)  # 일부러 번호와 반대로 넘긴다
    assert ops.record_plan(doc_id, first, multi_plan(3), [s2, s3])
    if status != "processing":
        assert ops.transition_review_task(first, from_={"processing"}, to=status)  # type: ignore[arg-type]
    return doc_id, [first, s3["review_id"], s2["review_id"]]


def test_doc_plan_oldest_uploaded_follows_upload_time_then_candidate_number(ops: SqlOpsRepo) -> None:
    _, newer = add_doc(ops, "uploaded", uploaded_at="2026-01-02T00:00:00+00:00")
    _, old_plain = add_doc(ops, "uploaded", uploaded_at="2026-01-01T00:00:00+00:00")  # 계획 전 문서
    _, planned = plan_three(ops, "2026-01-01T00:00:01+00:00")
    got = [t["review_id"] for t in ops.oldest_uploaded(10)]
    assert got == [old_plain, *planned, newer]
    assert [t["review_id"] for t in ops.oldest_uploaded(2)] == [old_plain, planned[0]]


def test_doc_plan_oldest_uploaded_puts_unnumbered_rows_before_numbered_ones_in_a_doc(ops: SqlOpsRepo) -> None:
    doc_id, first = add_doc(ops, "uploaded", uploaded_at="2026-01-01T00:00:00+00:00")
    extra = sibling(1)
    ops.create_review_task(review_id=extra["review_id"], review_no=extra["review_no"], doc_id=doc_id, status="uploaded")
    ops.update_review_task(extra["review_id"], candidate_no=1)
    assert [t["review_id"] for t in ops.oldest_uploaded(5)] == [first, extra["review_id"]]


def test_doc_plan_oldest_uploaded_skips_documents_waiting_for_confirmation(ops: SqlOpsRepo) -> None:
    _, waiting = proposed_doc(ops, uploaded_at="2026-01-01T00:00:00+00:00")
    _, plain = add_doc(ops, "uploaded", uploaded_at="2026-01-02T00:00:00+00:00")  # plan_status NULL은 건너뛰지 않는다
    confirmed_doc, confirmed = add_doc(ops, "processing", uploaded_at="2026-01-03T00:00:00+00:00")
    assert ops.record_plan(confirmed_doc, confirmed, plan(), [])
    assert ops.transition_review_task(confirmed, from_={"processing"}, to="uploaded")
    assert [t["review_id"] for t in ops.oldest_uploaded(10)] == [plain, confirmed]
    assert waiting not in [t["review_id"] for t in ops.oldest_uploaded(10)]
    # 확인하면 같은 문서가 다시 나온다
    doc_id = ops.get_review_task(waiting)["doc_id"]  # type: ignore[index]
    assert ops.confirm_plan(doc_id, waiting, plan(), [], decided_by="김담당", decision={}) is True
    assert [t["review_id"] for t in ops.oldest_uploaded(10)] == [waiting, plain, confirmed]


def test_doc_plan_list_documents_orders_newest_doc_first_and_candidates_ascending(ops: SqlOpsRepo) -> None:
    _, old = add_doc(ops, "uploaded", uploaded_at="2026-01-01T00:00:00+00:00")
    _, planned = plan_three(ops, "2026-01-02T00:00:00+00:00")
    rows, total = ops.list_documents(status=None, page=1, size=10)
    assert total == 4 and [t["review_id"] for t in rows] == [*planned, old]
    rows, total = ops.list_documents(status=None, page=2, size=3)
    assert total == 4 and [t["review_id"] for t in rows] == [old]


def test_doc_plan_list_documents_orders_unnumbered_rows_first_and_then_review_id_descending(ops: SqlOpsRepo) -> None:
    doc_id, first = add_doc(ops, "uploaded", uploaded_at="2026-01-01T00:00:00+00:00")
    others = [new_ulid(), new_ulid()]
    for i, review_id in enumerate(others):
        ops.create_review_task(review_id=review_id, review_no=f"rv-x{i}", doc_id=doc_id, status="uploaded")
    got = [t["review_id"] for t in ops.list_documents(status=None, page=1, size=10)[0]]
    assert got == [*sorted([first, *others], reverse=True)]  # 모두 번호가 없으면 review_id 내림차순


def test_doc_plan_list_documents_filters_by_plan_state_and_counts_the_filtered_rows(ops: SqlOpsRepo) -> None:
    add_doc(ops, "uploaded", uploaded_at="2026-01-01T00:00:00+00:00")  # 계획 전
    _, waiting = proposed_doc(ops, uploaded_at="2026-01-02T00:00:00+00:00")
    _, planned = plan_three(ops, "2026-01-03T00:00:00+00:00")
    rows, total = ops.list_documents(status=None, page=1, size=10, plan_state=PLAN_PROPOSED)
    assert (total, [t["review_id"] for t in rows]) == (1, [waiting])
    rows, total = ops.list_documents(status=None, page=1, size=10, plan_state=PLAN_CONFIRMED)
    assert (total, [t["review_id"] for t in rows]) == (3, planned)
    rows, total = ops.list_documents(status="processing", page=1, size=10, plan_state=PLAN_CONFIRMED)
    assert total == 0 and rows == []
    assert ops.list_documents(status=None, page=1, size=10)[1] == 5  # 필터를 주지 않으면 지금과 같다


def test_doc_plan_documents_by_ids_filters_by_registered_part_no(ops: SqlOpsRepo) -> None:
    doc_id, planned = plan_three(ops, "2026-01-01T00:00:00+00:00")
    other_doc, _ = add_doc(ops, "registered", uploaded_at="2026-01-02T00:00:00+00:00")
    ops.update_review_task(planned[0], part_no="P-00000000001")
    ops.update_review_task(planned[2], part_no="P-00000000002")
    everything = ops.documents_by_ids([doc_id, other_doc])
    assert [d["review_id"] for d in everything[:3]] == planned and len(everything) == 4  # 주지 않으면 검토 건을 모두 낸다
    only = ops.documents_by_ids([doc_id, other_doc], part_no="P-00000000001")
    assert [d["review_id"] for d in only] == [planned[0]]
    assert only[0]["doc_id"] == doc_id and set(only[0]) == {"doc_id", "doc_no", "filename", "review_id", "review_no",
                                                            "linked_at", "storage_key"}
    assert ops.documents_by_ids([doc_id], part_no="P-00000000099") == []
    assert ops.documents_by_ids([], part_no="P-00000000001") == []


def test_doc_plan_tasks_of_batch_orders_by_path_then_candidate_number(ops: SqlOpsRepo) -> None:
    ops.add_upload_batch(batch_id=new_ulid(), kind="folder", filename="f", storage_key=None, sha256=None, size_bytes=None,
                         supplier=None)
    batch = ops.list_upload_batches()[0]["batch_id"]
    rows: dict[str, list[str]] = {}
    for rel in ("b.csv", "A.csv"):
        doc_id, first = add_doc(ops, "processing", name=rel, batch_id=batch, relative_path=rel)
        s2, s3 = sibling(3), sibling(2)
        assert ops.record_plan(doc_id, first, multi_plan(3), [s2, s3])
        rows[rel] = [first, s3["review_id"], s2["review_id"]]
    unplanned, lone = add_doc(ops, "uploaded", name="a-plain.csv", batch_id=batch, relative_path="a-plain.csv")
    del unplanned
    got = [t["review_id"] for t in ops.tasks_of_batch(batch)]
    assert got == [lone, *rows["A.csv"], *rows["b.csv"]]  # 상대 경로(casefold) 순("a-plain" < "a.csv" < "b.csv"), 문서 안은 후보 번호 순


# ---------------------------------------------------------------- 고유 인덱스·낡은 파일


def test_doc_plan_candidate_number_is_unique_per_document_but_nulls_repeat(ops: SqlOpsRepo) -> None:
    doc_id, first = add_doc(ops, "uploaded")
    for i in range(3):  # 번호 없는(계획 전) 행은 몇 개든 허용
        ops.create_review_task(review_id=new_ulid(), review_no=f"rv-n{i}", doc_id=doc_id, status="uploaded")
    assert task_numbers(ops, doc_id) == [None] * 4
    ops.update_review_task(first, candidate_no=1)
    other_doc, other_first = add_doc(ops, "uploaded")
    ops.update_review_task(other_first, candidate_no=1)  # 다른 문서의 같은 번호는 허용
    dup = new_ulid()
    ops.create_review_task(review_id=dup, review_no="rv-dup", doc_id=doc_id, status="uploaded")
    with pytest.raises(IntegrityError):
        ops.update_review_task(dup, candidate_no=1)
    assert other_doc


def test_doc_plan_sqlite_file_without_the_new_columns_gets_them_and_keeps_its_rows(tmp_path: Path) -> None:
    """CLAUDE.md '모델·Alembic·고정 DDL을 함께': 열이 없는 낡은 파일을 SqlOpsRepo가 열면 열과 고유 인덱스를 더한다."""
    path = tmp_path / "old.sqlite"
    url = f"sqlite:///{path.as_posix()}"
    repo = SqlOpsRepo(url)
    doc_id, review_id = add_doc(repo)
    repo.close()
    new_doc = ["plan_method", "plan_version", "candidate_count", "plan_signals", "supplier_part_no_withheld", "plan_status",
               "plan_proposal", "plan_decided_by", "plan_decided_at"]
    new_task = ["candidate_no", "candidate_block_ids", "common_block_ids", "candidate_label"]
    with sqlite3.connect(path) as conn:
        conn.execute("DROP INDEX uq_review_task_doc_candidate")
        for column in new_doc:
            conn.execute(f"ALTER TABLE source_doc DROP COLUMN {column}")
        for column in new_task:
            conn.execute(f"ALTER TABLE review_task DROP COLUMN {column}")
    conn.close()
    reopened = SqlOpsRepo(url)
    try:
        record = reopened.get_source_doc(doc_id)
        assert record is not None and record["plan_status"] is None and record["supplier_part_no_withheld"] is False
        task = reopened.get_review_task(review_id)
        assert task is not None and task["candidate_no"] is None and task["status"] == "processing"
        assert reopened.record_plan(doc_id, review_id, multi_plan(2), [sibling(2)]) is True  # 새 열을 쓸 수 있다
        with reopened.write_session() as s:
            names = {row[1] for row in s.execute(text("SELECT * FROM pragma_index_list('review_task')")).all()}
        assert "uq_review_task_doc_candidate" in names
    finally:
        reopened.close()
