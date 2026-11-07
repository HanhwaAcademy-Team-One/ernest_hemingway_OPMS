"""제안 저장(CR-003 SqlProposalStore, E20·E22·E36): insert-or-get, 실패 뒤 재요청, 전이 표, 시작 정리, JSON 왕복."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import create_engine, event, false, insert
from sqlalchemy.orm import ORMExecuteState, Session

from registry.proposals.records import AUTO_REQUESTER, ERROR_MESSAGES, ProposalRecord, ProposalStatus, proposal_key
from registry.stores.ops_repo import OntologyProposalRow, SqlOpsRepo
from registry.stores.proposal_store import SqlProposalStore


def _pid(n: int) -> str:
    return f"P{n:025d}"  # ULID 자리(26자). 번호가 클수록 나중


def add_task(ops: SqlOpsRepo, n: int) -> tuple[str, str]:
    doc_id, review_id = f"D{n:025d}", f"R{n:025d}"
    ops.add_source_doc(doc_id=doc_id, doc_no=ops.next_display_no("doc"), filename=f"f{n}.txt", path=f"p{n}",
                       sha256=f"{n:064d}", size_bytes=3, supplier=None)
    ops.create_review_task(review_id=review_id, review_no=ops.next_display_no("rv"), doc_id=doc_id, status="in_review")
    return doc_id, review_id


@pytest.fixture
def ops() -> Iterator[SqlOpsRepo]:
    repo = SqlOpsRepo("sqlite://")
    yield repo
    repo.close()


@pytest.fixture
def store(ops: SqlOpsRepo) -> SqlProposalStore:
    return SqlProposalStore(ops)


def request(store: SqlProposalStore, ops: SqlOpsRepo, n: int = 1, *, pid: int | None = None, round_: int = 1,
            by: str = "김검토", base: str = "0.3.0") -> tuple[ProposalRecord, bool]:
    doc_id, review_id = f"D{n:025d}", f"R{n:025d}"
    if ops.get_review_task(review_id) is None:
        add_task(ops, n)
    return store.request(proposal_id=_pid(pid if pid is not None else n), review_id=review_id, doc_id=doc_id,
                         proposal_key=proposal_key(review_id, round_, base, "1.0.0"), review_round=round_,
                         base_version=base, prompt_version="1.0.0", requested_by=by)


def fail(store: SqlProposalStore, proposal_id: str, **fields: Any) -> None:
    assert store.transition(proposal_id, from_={"queued"}, to="running")
    assert store.transition(proposal_id, from_={"running"}, to="failed", error_code="llm_error",
                            error=ERROR_MESSAGES["llm_error"], **fields)


# ---- insert-or-get


def test_first_request_creates_a_queued_row(store: SqlProposalStore, ops: SqlOpsRepo) -> None:
    row, created = request(store, ops)
    assert created
    assert (row.status, row.request_count, row.requested_by, row.last_requested_by) == ("queued", 1, "김검토", "김검토")
    assert row.proposal_key == f"R{1:025d}|r1|0.3.0|1.0.0"
    assert row.new_codes == () and row.draft is None and row.check_result is None and row.error_code is None
    assert store.get(row.proposal_id) == row


def test_same_key_returns_the_same_row_without_new_work(store: SqlProposalStore, ops: SqlOpsRepo) -> None:
    first, _ = request(store, ops)
    again, created = request(store, ops, pid=99, by="이검토")  # 이중 클릭·동시 요청: 새 proposal_id는 쓰이지 않는다
    assert not created
    assert again == first  # 요청 횟수·마지막 요청자도 그대로(재요청은 실패 뒤에만)
    assert store.get(_pid(99)) is None
    assert ops.row_counts()["ontology_proposal"] == 1


# CR-010 J14: declined도 같은 키면 기존 행을 돌려준다. invalid는 KAN-88부터 failed처럼 다시 요청된다
# (test_invalid_row_is_requeued_like_a_failed_one)
@pytest.mark.parametrize("status", ["running", "draft", "accepted", "declined", "approved", "applied", "rejected",
                                    "superseded"])
def test_same_key_in_any_non_requeue_status_is_returned(store: SqlProposalStore, ops: SqlOpsRepo,
                                                       status: ProposalStatus) -> None:
    row, _ = request(store, ops)
    with ops.write_session() as s:  # 상태만 맞춘다(전이 경로는 다른 테스트가 본다)
        s.get(OntologyProposalRow, row.proposal_id).status = status  # type: ignore[union-attr]
    again, created = request(store, ops, pid=2)
    assert not created and again.status == status and again.request_count == 1


def test_other_round_or_base_version_is_a_new_key(store: SqlProposalStore, ops: SqlOpsRepo) -> None:
    request(store, ops)
    assert request(store, ops, pid=2, round_=2)[1]
    assert request(store, ops, pid=3, base="0.4.0")[1]
    assert ops.row_counts()["ontology_proposal"] == 3


def test_concurrent_insert_of_the_same_key_is_caught_and_read_back(tmp_path: Path) -> None:
    """존재 확인이 다른 연결의 같은 키를 보지 못하고(PostgreSQL read committed의 경합) INSERT가 고유 제약에 막힌다.
    IntegrityError를 잡아 다시 읽고 (그 행, False)다. SQLite 파일은 쓰기 트랜잭션이 BEGIN IMMEDIATE라(CR-008 P6) 다른 연결이
    그 사이에 끼어 커밋할 수 없으므로, 다른 연결이 먼저 커밋한 뒤 존재 확인이 그 행을 놓친 것으로 흉내 낸다."""
    url = f"sqlite:///{(tmp_path / 'ops.sqlite').as_posix()}"
    ops = SqlOpsRepo(url)
    store = SqlProposalStore(ops)
    doc_id, review_id = add_task(ops, 1)
    key = proposal_key(review_id, 1, "0.3.0", "1.0.0")
    other = create_engine(url)
    with other.begin() as conn:  # 다른 프로세스의 요청이 먼저 커밋했다
        conn.execute(insert(OntologyProposalRow).values(
            proposal_id=_pid(7), proposal_key=key, review_id=review_id, doc_id=doc_id, review_round=1,
            base_version="0.3.0", prompt_version="1.0.0", status="queued", requested_by="다른 사람",
            last_requested_by="다른 사람", new_codes=[]))
    other.dispose()

    missed: list[str] = []

    def miss(state: ORMExecuteState) -> None:  # 첫 ORM 문장 = _insert의 존재 확인. 그 행을 보지 못하게 한다
        missed.append(str(state.statement))
        state.statement = state.statement.where(false())  # type: ignore[attr-defined]  # Select

    event.listen(Session, "do_orm_execute", miss, once=True)
    try:
        row, created = store.request(proposal_id=_pid(1), proposal_key=key, review_id=review_id, doc_id=doc_id,
                                     review_round=1, base_version="0.3.0", prompt_version="1.0.0", requested_by="나")
    finally:
        event.remove(Session, "do_orm_execute", miss)
        ops.close()
    assert len(missed) == 1 and "proposal_key" in missed[0]  # 존재 확인을 놓쳐 INSERT가 고유 제약에 막힌 경로다
    assert not created
    assert (row.proposal_id, row.requested_by) == (_pid(7), "다른 사람")


def test_integrity_error_other_than_the_key_is_not_hidden(tmp_path: Path) -> None:
    """같은 키의 행이 없는데 INSERT가 막히면(같은 proposal_id) 숨기지 않는다."""
    ops = SqlOpsRepo("sqlite://")
    store = SqlProposalStore(ops)
    request(store, ops)
    _, review_id = add_task(ops, 2)
    with pytest.raises(LookupError, match="만들지 못했다"):
        store.request(proposal_id=_pid(1), proposal_key=proposal_key(review_id, 1, "0.3.0", "1.0.0"),
                      review_id=review_id, doc_id=f"D{2:025d}", review_round=1, base_version="0.3.0",
                      prompt_version="1.0.0", requested_by="나")
    ops.close()


# ---- failed → queued 재요청(E22)


def test_failed_row_is_requeued_with_results_and_errors_cleared(store: SqlProposalStore, ops: SqlOpsRepo) -> None:
    row, _ = request(store, ops)
    fail(store, row.proposal_id, check_result={"errors": []}, llm_output={"raw": 1}, draft={"classes": []},
         new_codes=["Class:HexNut"], target_class="HexNut", trace_id="t-1")
    failed = store.get(row.proposal_id)
    assert failed is not None and failed.status == "failed" and failed.error == ERROR_MESSAGES["llm_error"]

    again, created = request(store, ops, pid=2, by="이검토")
    assert created
    assert again.proposal_id == row.proposal_id
    assert again.status == "queued"
    assert (again.error_code, again.error, again.draft, again.check_result, again.llm_output) == (None,) * 5
    assert (again.new_codes, again.target_class, again.trace_id) == ((), None, None)
    assert (again.request_count, again.last_requested_by, again.requested_by) == (2, "이검토", "김검토")
    assert again.requested_at == row.requested_at  # 처음 요청 시각은 그대로


def invalidate(store: SqlProposalStore, proposal_id: str, *, from_: ProposalStatus = "queued") -> None:
    assert store.transition(proposal_id, from_={from_}, to="running")
    assert store.transition(proposal_id, from_={"running"}, to="invalid", check_result={"errors": [{"code": "empty"}]},
                            draft={"classes": []}, llm_output={"raw": 1})


def test_invalid_row_is_requeued_like_a_failed_one(store: SqlProposalStore, ops: SqlOpsRepo) -> None:
    """KAN-88: 검사 탈락도 같은 키로 다시 요청하면 결과를 비우고 queued로 돌아간다."""
    row, _ = request(store, ops)
    invalidate(store, row.proposal_id)
    again, created = request(store, ops, pid=2, by="이검토")
    assert created and again.proposal_id == row.proposal_id and again.status == "queued"
    assert (again.draft, again.check_result, again.llm_output) == (None, None, None)
    assert (again.request_count, again.last_requested_by, again.requested_by) == (2, "이검토", "김검토")


def test_page_hides_failures_of_the_automatic_request(store: SqlProposalStore, ops: SqlOpsRepo) -> None:
    """KAN-88: 마지막 요청자가 자동이고 failed·invalid인 행은 웹 목록(A-33)의 행과 총수에서 빠진다. list(CLI)는 그대로다."""
    auto_invalid, _ = request(store, ops, 1, by=AUTO_REQUESTER)
    invalidate(store, auto_invalid.proposal_id)
    auto_failed, _ = request(store, ops, 2, by=AUTO_REQUESTER)
    fail(store, auto_failed.proposal_id)
    auto_draft, _ = request(store, ops, 3, by=AUTO_REQUESTER)
    assert store.transition(auto_draft.proposal_id, from_={"queued"}, to="running")
    assert store.transition(auto_draft.proposal_id, from_={"running"}, to="draft", check_result={})
    person, _ = request(store, ops, 4)
    invalidate(store, person.proposal_id)
    retried, _ = request(store, ops, 5, by=AUTO_REQUESTER)  # 자동 실패 뒤 버튼으로 다시 요청했고 또 탈락했다
    invalidate(store, retried.proposal_id)
    assert request(store, ops, 5, pid=50, by="이검토")[1]
    invalidate(store, retried.proposal_id)

    rows, total, _ = store.page({"draft", "invalid", "failed"}, 0, 10)
    shown = {auto_draft.proposal_id, person.proposal_id, retried.proposal_id}
    assert {r.proposal_id for r in rows} == shown and total == 3
    assert len(store.list({"draft", "invalid", "failed"})) == 5


def test_concurrent_requeue_wins_only_once(store: SqlProposalStore, ops: SqlOpsRepo) -> None:
    """두 요청이 모두 failed를 읽은 뒤 조건부 UPDATE를 한다. rowcount == 1인 첫째만 새 작업이다."""
    row, _ = request(store, ops)
    fail(store, row.proposal_id)
    first, won_first = store._requeue(row.proposal_id, "가")
    second, won_second = store._requeue(row.proposal_id, "나")
    assert (won_first, won_second) == (True, False)
    assert second.request_count == first.request_count == 2 and second.last_requested_by == "가"
    third, created = request(store, ops, pid=3, by="다")  # 공개 경로: 이미 queued라 기존 행
    assert not created and third.request_count == 2


# ---- 전이


def test_transition_follows_the_table_and_writes_fields(store: SqlProposalStore, ops: SqlOpsRepo) -> None:
    row, _ = request(store, ops)
    pid = row.proposal_id
    assert store.transition(pid, from_={"queued"}, to="running")
    assert store.transition(pid, from_={"running"}, to="draft", draft={"classes": [{"code": "HexNut"}]},
                            check_result={"errors": [], "warnings": [], "impacts": []},
                            llm_output={"reason": "너트"}, new_codes=("Property:nutHeight", "Class:HexNut"),
                            target_class="HexNut", trace_id="run-1")
    assert store.transition(pid, from_={"draft"}, to="approved", decided_by="admin", decided_at="2026-11-01T00:00:00+00:00",
                            target_version="0.4.0", edited=None)
    assert store.transition(pid, from_={"approved"}, to="applied", applied_version="0.4.0")
    done = store.get(pid)
    assert done is not None
    assert (done.status, done.target_version, done.applied_version, done.decided_by) == ("applied", "0.4.0", "0.4.0",
                                                                                         "admin")
    assert done.new_codes == ("Class:HexNut", "Property:nutHeight")  # 정렬해 저장한다
    assert done.check_result == {"errors": [], "warnings": [], "impacts": []}


def test_transition_from_other_status_is_a_no_op(store: SqlProposalStore, ops: SqlOpsRepo) -> None:
    row, _ = request(store, ops)
    assert store.transition(row.proposal_id, from_={"queued"}, to="failed", error_code="reset",
                            error=ERROR_MESSAGES["reset"])
    before = store.get(row.proposal_id)
    assert not store.transition(row.proposal_id, from_={"queued", "running"}, to="failed", error_code="internal")
    assert not store.transition(_pid(42), from_={"queued"}, to="running")  # 없는 행
    assert store.get(row.proposal_id) == before


@pytest.mark.parametrize("from_, to", [
    ({"queued"}, "draft"), ({"draft"}, "applied"), ({"rejected"}, "draft"), ({"applied"}, "superseded"),
    ({"draft", "failed"}, "approved"),  # 하나라도 표 밖이면 거부
    ({"failed"}, "running"),
])
def test_transition_outside_the_table_is_refused(store: SqlProposalStore, ops: SqlOpsRepo,
                                                 from_: set[ProposalStatus], to: ProposalStatus) -> None:
    row, _ = request(store, ops)
    with pytest.raises(ValueError, match="전이 표 밖"):
        store.transition(row.proposal_id, from_=from_, to=to)
    assert store.get(row.proposal_id) == row


def test_transition_rejects_unknown_status_fields_and_error_codes(store: SqlProposalStore, ops: SqlOpsRepo) -> None:
    row, _ = request(store, ops)
    pid = row.proposal_id
    with pytest.raises(ValueError, match="알 수 없는 상태"):
        store.transition(pid, from_={"queued"}, to="done")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="알 수 없는 상태"):
        store.transition(pid, from_=set(), to="running")
    with pytest.raises(KeyError, match="바꿀 수 없는 컬럼"):
        store.transition(pid, from_={"queued"}, to="running", proposal_key="x")
    with pytest.raises(KeyError, match="바꿀 수 없는 컬럼"):
        store.transition(pid, from_={"queued"}, to="running", request_count=5)
    with pytest.raises(ValueError, match="닫힌 오류 코드"):
        store.transition(pid, from_={"queued"}, to="failed", error_code="boom")
    assert store.get(pid) == row


# ---- 시작 정리(E36)


def test_fail_stale_moves_only_queued_and_running(store: SqlProposalStore, ops: SqlOpsRepo) -> None:
    queued, _ = request(store, ops, 1)
    running, _ = request(store, ops, 2)
    drafted, _ = request(store, ops, 3)
    store.transition(running.proposal_id, from_={"queued"}, to="running")
    store.transition(drafted.proposal_id, from_={"queued"}, to="running")
    store.transition(drafted.proposal_id, from_={"running"}, to="draft", check_result={"errors": []})

    assert store.fail_stale(error_code="server_restarted") == 2
    for pid in (queued.proposal_id, running.proposal_id):
        row = store.get(pid)
        assert row is not None
        assert (row.status, row.error_code, row.error) == ("failed", "server_restarted",
                                                           ERROR_MESSAGES["server_restarted"])
    kept = store.get(drafted.proposal_id)
    assert kept is not None and kept.status == "draft" and kept.error_code is None
    assert store.fail_stale(error_code="server_restarted") == 0  # 다시 돌려도 같다
    with pytest.raises(ValueError, match="닫힌 오류 코드"):
        store.fail_stale(error_code="crash")  # type: ignore[arg-type]
    assert request(store, ops, 1, pid=9)[1]  # 사용자는 다시 누를 수 있다(E2)


# ---- JSON 왕복과 조회


def test_json_columns_round_trip(store: SqlProposalStore, ops: SqlOpsRepo) -> None:
    row, _ = request(store, ops)
    draft = {"classes": [{"code": "HexNut", "label_ko": "육각너트", "terms": ["육각 너트", "Hex nut"],
                          "key_properties": [{"prop": "threadSize", "blocking": True, "weight": None}]}],
             "reason": "줄\n바꿈과 é"}
    check = {"errors": [{"code": "lint:L1", "target": "Class:HexNut", "message": "계열 루트 없음"}], "warnings": [],
             "impacts": ["Class:Bolt.sibling_markers"]}
    output = {"evidence": [{"block_id": "b1", "quote": "M8 육각너트"}], "nested": {"n": 1.5, "flag": False}}
    store.transition(row.proposal_id, from_={"queued"}, to="running")
    store.transition(row.proposal_id, from_={"running"}, to="invalid", draft=draft, check_result=check,
                     llm_output=output, new_codes=["Class:HexNut"], target_class="HexNut")
    other = SqlProposalStore(ops).get(row.proposal_id)  # 새 세션에서 읽는다
    assert other is not None
    assert (other.draft, other.check_result, other.llm_output) == (draft, check, output)
    assert other.new_codes == ("Class:HexNut",) and other.status == "invalid"
    store.transition(row.proposal_id, from_={"invalid"}, to="rejected", decided_by="admin",
                     decision_reason="부품이 아님", edited={"classes": []})
    rejected = store.get(row.proposal_id)
    assert rejected is not None and rejected.edited == {"classes": []} and rejected.decision_reason == "부품이 아님"


def test_queries_are_latest_first(store: SqlProposalStore, ops: SqlOpsRepo) -> None:
    a, _ = request(store, ops, 1, pid=1)
    b, _ = request(store, ops, 1, pid=2, round_=2)
    c, _ = request(store, ops, 2, pid=3)
    for record, codes in ((a, ["Class:HexNut"]), (b, ["Class:HexNut", "Property:nutHeight"]), (c, ["Class:Washer"])):
        store.transition(record.proposal_id, from_={"queued"}, to="running")
        store.transition(record.proposal_id, from_={"running"}, to="draft", check_result={}, new_codes=codes)
    store.transition(c.proposal_id, from_={"draft"}, to="rejected")

    ids = lambda rows: [r.proposal_id for r in rows]  # noqa: E731
    assert ids(store.for_review(a.review_id)) == [b.proposal_id, a.proposal_id]
    assert store.for_review("R-none") == []
    grouped = store.for_reviews([a.review_id, c.review_id, "R-none"])
    assert {k: ids(v) for k, v in grouped.items()} == {a.review_id: [b.proposal_id, a.proposal_id],
                                                       c.review_id: [c.proposal_id], "R-none": []}
    assert store.for_reviews([]) == {}
    assert ids(store.with_codes(["Property:nutHeight", "Class:Bolt"])) == [b.proposal_id]
    assert ids(store.with_codes(["Class:HexNut"])) == [b.proposal_id, a.proposal_id]
    assert store.with_codes([]) == []
    assert ids(store.list()) == [c.proposal_id, b.proposal_id, a.proposal_id]
    assert ids(store.list({"draft"})) == [b.proposal_id, a.proposal_id]
    assert ids(store.list({"rejected", "failed"})) == [c.proposal_id]
    assert store.list(set()) == []


def test_store_does_not_create_the_database_until_used(tmp_path: Path) -> None:
    db = tmp_path / "nested" / "ops.sqlite"
    ops = SqlOpsRepo(f"sqlite:///{db.as_posix()}")
    store = SqlProposalStore(ops)
    assert not db.parent.exists()  # build_backend가 파일을 만들지 않는다
    assert store.list() == []
    assert db.exists()
    ops.close()


# ---- 처리한 사람(decided_by) 규칙(U5 db 보강 2)


def drafted(store: SqlProposalStore, ops: SqlOpsRepo, n: int = 1) -> str:
    row, _ = request(store, ops, n)
    assert store.transition(row.proposal_id, from_={"queued"}, to="running")
    assert store.transition(row.proposal_id, from_={"running"}, to="draft", new_codes=["Class:HexNut"])
    return row.proposal_id


def test_decided_by_only_on_approve_or_reject(store: SqlProposalStore, ops: SqlOpsRepo) -> None:
    """decided_by는 approved·rejected로 갈 때만 쓸 수 있고 공백이 아닌 문자열이어야 한다. 그 밖은 거부(ValueError)."""
    pid = drafted(store, ops)
    with pytest.raises(ValueError, match="decided_by"):
        store.transition(pid, from_={"draft"}, to="superseded", decided_by="admin")
    for blank in ("", "   "):
        with pytest.raises(ValueError, match="공백"):
            store.transition(pid, from_={"draft"}, to="approved", decided_by=blank)
    with pytest.raises(ValueError, match="지울 수"):
        store.transition(pid, from_={"draft"}, to="approved", decided_by=None)
    assert store.get(pid).status == "draft"  # type: ignore[union-attr]  # 거부는 쓰지 않는다
    assert store.transition(pid, from_={"draft"}, to="approved", decided_by="admin", target_version="0.4.0")
    with pytest.raises(ValueError, match="decided_by"):
        store.transition(pid, from_={"approved"}, to="applied", decided_by="sync")  # mark-synced는 처리한 사람을 바꾸지 않는다
    with pytest.raises(ValueError, match="지울 수"):
        store.transition(pid, from_={"approved"}, to="applied", decided_by=None)
    with pytest.raises(ValueError, match="decided_by"):
        store.transition(pid, from_={"approved"}, to="draft", decided_by="other")  # revert는 지우기만 한다


def test_revert_clears_decision(store: SqlProposalStore, ops: SqlOpsRepo) -> None:
    """approved → draft(apply --revert)만 decided_by를 지울 수 있다. decided_at·target_version도 함께 비운다."""
    pid = drafted(store, ops)
    assert store.transition(pid, from_={"draft"}, to="approved", decided_by="admin",
                            decided_at="2026-11-01T00:00:00+00:00", target_version="0.4.0")
    assert store.transition(pid, from_={"approved"}, to="draft", decided_by=None, decided_at=None, target_version=None)
    row = store.get(pid)
    assert row is not None and (row.status, row.decided_by, row.decided_at, row.target_version) == (
        "draft", None, None, None)
    with pytest.raises(ValueError, match="지울 수"):  # 반려에서 지우는 것도 거부
        store.transition(pid, from_={"draft"}, to="rejected", decided_by=None)


def test_revert_clears_decision_without_being_asked(store: SqlProposalStore, ops: SqlOpsRepo) -> None:
    """approved → draft는 필드를 넘기지 않아도 저장소가 decided_by·decided_at·target_version을 비운다(U7 R1)."""
    pid = drafted(store, ops)
    assert store.transition(pid, from_={"draft"}, to="approved", decided_by="admin",
                            decided_at="2026-11-01T00:00:00+00:00", target_version="0.4.0")
    assert store.transition(pid, from_={"approved"}, to="draft")
    row = store.get(pid)
    assert row is not None and (row.status, row.decided_by, row.decided_at, row.target_version) == (
        "draft", None, None, None)
    assert row.new_codes == ("Class:HexNut",)  # 승인 기록만 비운다


@pytest.mark.parametrize("field", ["decided_at", "target_version"])
def test_revert_refuses_to_keep_decision_fields(store: SqlProposalStore, ops: SqlOpsRepo, field: str) -> None:
    """approved → draft에 decided_at·target_version 값을 넘기면 거부하고 쓰지 않는다(U7 R1)."""
    pid = drafted(store, ops)
    assert store.transition(pid, from_={"draft"}, to="approved", decided_by="admin",
                            decided_at="2026-11-01T00:00:00+00:00", target_version="0.4.0")
    with pytest.raises(ValueError, match="revert"):
        store.transition(pid, from_={"approved"}, to="draft", **{field: "x"})
    row = store.get(pid)
    assert row is not None and (row.status, row.decided_by, row.target_version) == ("approved", "admin", "0.4.0")


def test_revert_does_not_mix_other_origins(store: SqlProposalStore, ops: SqlOpsRepo) -> None:
    """running → draft(실행기)와 approved → draft(revert)는 한 전이에 섞지 않는다. running → draft는 그대로다."""
    pid = drafted(store, ops)
    with pytest.raises(ValueError, match="섞지 않는다"):
        store.transition(pid, from_={"running", "approved"}, to="draft")
    other, _ = request(store, ops, 2)
    assert store.transition(other.proposal_id, from_={"queued"}, to="running")
    assert store.transition(other.proposal_id, from_={"running"}, to="draft", new_codes=["Class:Washer"])


def test_superseded_and_applied_keep_decided_by(store: SqlProposalStore, ops: SqlOpsRepo) -> None:
    """mark-synced·reconcile은 decided_by를 넘기지 않으므로 승인한 사람이 남는다."""
    pid = drafted(store, ops)
    assert store.transition(pid, from_={"draft"}, to="approved", decided_by="admin")
    assert store.transition(pid, from_={"approved"}, to="superseded", superseded_by=_pid(9))
    row = store.get(pid)
    assert row is not None and (row.status, row.decided_by, row.superseded_by) == ("superseded", "admin", _pid(9))
