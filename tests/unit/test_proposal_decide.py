"""제안 웹 판단 저장(CR-010 4.6절, SqlProposalStore의 decide·state·decisions·last_decisions·page·decision_audit).

순서가 중요한 경합은 Event로 순서를 정한다(sleep 없음, tests/unit/test_ops_concurrency.py와 같은 방식).
'한 읽기 세션'·'llm_output을 읽지 않음'은 파일 SQLite에서 엔진이 낸 문장을 모아 본다(BEGIN 하나, 문장에 llm_output 없음).
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Engine, event, select

from registry.proposals.digest import content_digest
from registry.proposals.records import DigestMismatch, ProposalStatus, is_replay, proposal_key
from registry.stores import proposal_store
from registry.stores.ops_repo import BEGIN_READ, BEGIN_WRITE, OntologyProposalDecisionRow, OntologyProposalRow, SqlOpsRepo
from registry.stores.proposal_store import SqlProposalStore

WAIT = 10.0  # Event·join 시간 제한(초). 실패 판정용이고 순서는 Event가 정한다
BODY = {"classes": [{"code": "HexNut", "parent": "Nut", "label_ko": "육각너트"}], "properties": [], "reason": "너트"}
CHECK: dict[str, Any] = {"errors": [], "warnings": [], "impacts": []}


def _pid(n: int) -> str:
    return f"P{n:025d}"


@pytest.fixture
def ops(tmp_path: Path) -> Iterator[SqlOpsRepo]:
    repo = SqlOpsRepo(f"sqlite:///{(tmp_path / 'ops.sqlite').as_posix()}")
    yield repo
    repo.close()


@pytest.fixture
def store(ops: SqlOpsRepo) -> SqlProposalStore:
    return SqlProposalStore(ops)


def drafted(store: SqlProposalStore, ops: SqlOpsRepo, n: int = 1, *, status: ProposalStatus = "draft",
            requested_at: str | None = None) -> str:
    """draft 제안 하나(검토 건 n). status를 주면 그 상태로 맞춘다(전이 경로는 다른 테스트가 본다)."""
    doc_id, review_id = f"D{n:025d}", f"R{n:025d}"
    ops.add_source_doc(doc_id=doc_id, doc_no=ops.next_display_no("doc"), filename="f.txt", path="p", sha256="0" * 64,
                       size_bytes=1, supplier=None)
    ops.create_review_task(review_id=review_id, review_no=ops.next_display_no("rv"), doc_id=doc_id, status="in_review")
    row, _ = store.request(proposal_id=_pid(n), proposal_key=proposal_key(review_id, 1, "0.3.0", "1.0.0"),
                           review_id=review_id, doc_id=doc_id, review_round=1, base_version="0.3.0",
                           prompt_version="1.0.0", requested_by="kim")
    assert store.transition(row.proposal_id, from_={"queued"}, to="running")
    assert store.transition(row.proposal_id, from_={"running"}, to="draft", draft=BODY, check_result=CHECK,
                            new_codes=["Class:HexNut"], target_class="HexNut", llm_output={"raw": "x" * 100})
    if status != "draft" or requested_at is not None:
        with ops.write_session() as s:
            target = s.get(OntologyProposalRow, row.proposal_id)
            assert target is not None
            target.status = status
            if requested_at is not None:
                target.requested_at = requested_at
    return row.proposal_id


def digest_of(store: SqlProposalStore, pid: str) -> str:
    record = store.get(pid)
    assert record is not None
    return content_digest(record)


def decide(store: SqlProposalStore, pid: str, decision: str = "accept", expected: str = "draft", *,
           reviewer: str = "kim", comment: str = "", digest: str | None = None,
           basis: str | None = "0.3.0") -> Any:
    return store.decide(pid, decision=decision, expected=expected, reviewer=reviewer,  # type: ignore[arg-type]
                        comment=comment, expected_digest=digest or digest_of(store, pid), basis_version=basis)


def decision_rows(ops: SqlOpsRepo) -> int:
    return ops.row_counts()["ontology_proposal_decision"]


class Statements:
    """엔진이 낸 SQL 문장(before_cursor_execute)."""

    def __init__(self, engine: Engine) -> None:
        self.rows: list[str] = []
        self.engine = engine

    def of(self, call: Callable[[], object]) -> list[str]:
        def seen(_conn: Any, _cursor: Any, statement: str, *_: Any) -> None:
            self.rows.append(" ".join(statement.split()))

        self.rows.clear()
        event.listen(self.engine, "before_cursor_execute", seen)
        try:
            call()
        finally:
            event.remove(self.engine, "before_cursor_execute", seen)
        return list(self.rows)


# ---------------------------------------------------------------- decide


def test_decide_moves_the_state_and_writes_one_decision_row(store: SqlProposalStore, ops: SqlOpsRepo,
                                                            monkeypatch: pytest.MonkeyPatch) -> None:
    pid = drafted(store, ops)
    before = store.get(pid)
    assert before is not None
    digest = content_digest(before)
    monkeypatch.setattr(proposal_store, "_now", lambda: "2026-11-02T03:00:00+00:00")
    got = decide(store, pid, comment="근거 확인", digest=digest)
    assert got is not None
    assert (got.seq, got.decision, got.from_status, got.to_status, got.channel) == (1, "accept", "draft", "accepted", "web")
    assert (got.reviewer, got.comment, got.content_digest, got.basis_version) == ("kim", "근거 확인", digest, "0.3.0")
    assert got.decided_at == "2026-11-02T03:00:00+00:00" and len(got.decision_id) == 26
    after = store.get(pid)
    assert after is not None
    assert (after.status, after.updated_at) == ("accepted", "2026-11-02T03:00:00+00:00")
    # CLI 전용 필드는 건드리지 않는다(J4: human_approved 불변식). 본문도 그대로라 지문이 같다
    assert (after.decided_by, after.decided_at, after.decision_reason) == (None, None, None)
    assert content_digest(after) == digest
    assert decision_rows(ops) == 1
    assert store.decisions(pid, 10) == [got]


def test_decide_with_a_stale_expected_status_writes_nothing(store: SqlProposalStore, ops: SqlOpsRepo) -> None:
    """조건부 UPDATE에 지면(지금 상태 ≠ expected) None이고 아무것도 쓰지 않는다(API는 409 PROPOSAL_STATE_CHANGED)."""
    pid = drafted(store, ops)
    digest = digest_of(store, pid)
    assert decide(store, pid, "decline", "draft", comment="보류") is not None  # 다른 사람이 먼저 반려
    before = store.get(pid)
    assert decide(store, pid, "accept", "draft", digest=digest) is None
    assert store.get(pid) == before and decision_rows(ops) == 1
    assert decide(store, _pid(99), digest=digest) is None  # 없는 제안


@pytest.mark.parametrize(("decision", "expected"), [
    ("accept", "accepted"), ("decline", "declined"), ("accept", "invalid"), ("decline", "approved"),
    ("accept", "queued"), ("approve", "draft"),
])
def test_decide_refuses_a_start_status_outside_web_decisions(store: SqlProposalStore, ops: SqlOpsRepo, decision: str,
                                                             expected: str) -> None:
    pid = drafted(store, ops)
    before = store.get(pid)
    with pytest.raises(ValueError):
        decide(store, pid, decision, expected)
    assert store.get(pid) == before and decision_rows(ops) == 0


def test_decide_refuses_a_blank_reviewer(store: SqlProposalStore, ops: SqlOpsRepo) -> None:
    pid = drafted(store, ops)
    with pytest.raises(ValueError, match="reviewer"):
        decide(store, pid, reviewer="  ")
    assert decision_rows(ops) == 0


def test_digest_mismatch_rolls_back_the_state_change(store: SqlProposalStore, ops: SqlOpsRepo) -> None:
    """UPDATE 뒤 다시 읽은 행의 지문이 기대와 다르면 DigestMismatch, 상태·updated_at 그대로, 판단 행 0(db v2 R1)."""
    pid = drafted(store, ops)
    seen = digest_of(store, pid)  # 화면이 본 지문
    with ops.write_session() as s:  # 그 사이 관리자 수정본이 생겼다(apply --edited 후 --revert와 같은 결과)
        row = s.get(OntologyProposalRow, pid)
        assert row is not None
        row.edited = {**BODY, "reason": "관리자 수정"}
    before = store.get(pid)
    assert before is not None
    with pytest.raises(DigestMismatch) as caught:
        decide(store, pid, digest=seen)
    assert caught.value.expected == seen and caught.value.current == content_digest(before)
    assert store.get(pid) == before and decision_rows(ops) == 0
    assert decide(store, pid, digest=content_digest(before)) is not None  # 지금 지문으로는 된다


def test_judged_statuses_are_refused_by_transition(store: SqlProposalStore, ops: SqlOpsRepo) -> None:
    """accepted·declined로 가는 전이는 decide만 한다(J3). transition은 표 안이어도 거부한다."""
    pid = drafted(store, ops)
    for to in ("accepted", "declined"):
        with pytest.raises(ValueError, match="decide"):
            store.transition(pid, from_={"draft"}, to=to)  # type: ignore[arg-type]
    assert store.get(pid).status == "draft"  # type: ignore[union-attr]


@pytest.mark.parametrize(("start", "to"), [("accepted", "approved"), ("accepted", "rejected"), ("declined", "rejected"),
                                           ("accepted", "superseded"), ("declined", "superseded")])
def test_judged_statuses_leave_through_transition(store: SqlProposalStore, ops: SqlOpsRepo, start: ProposalStatus,
                                                  to: ProposalStatus) -> None:
    """CLI apply·reject·mark-synced의 출발 상태가 넓어진다(4.5절). 판단 기록은 그대로 남는다."""
    pid = drafted(store, ops)
    assert decide(store, pid, "accept" if start == "accepted" else "decline", comment="메모") is not None
    fields = {"decided_by": "admin"} if to in ("approved", "rejected") else {}
    assert store.transition(pid, from_={start}, to=to, **fields)
    assert store.get(pid).status == to  # type: ignore[union-attr]
    assert len(store.decisions(pid, 10)) == 1


def test_decisions_in_the_same_second_are_ordered_by_seq(store: SqlProposalStore, ops: SqlOpsRepo,
                                                          monkeypatch: pytest.MonkeyPatch) -> None:
    """같은 초 안의 accept → decline → accept는 seq 1·2·3이다. 마지막 판단은 시각·ULID가 아니라 max(seq)다(J4)."""
    monkeypatch.setattr(proposal_store, "_now", lambda: "2026-11-02T03:00:00+00:00")
    pid = drafted(store, ops)
    steps = [("accept", "draft"), ("decline", "accepted"), ("accept", "declined")]
    made = [decide(store, pid, d, e, comment=f"{n}번") for n, (d, e) in enumerate(steps)]
    assert [m.seq for m in made] == [1, 2, 3]
    assert {m.decided_at for m in made} == {"2026-11-02T03:00:00+00:00"}
    assert [(m.from_status, m.to_status) for m in made] == [("draft", "accepted"), ("accepted", "declined"),
                                                            ("declined", "accepted")]
    assert [d.seq for d in store.decisions(pid, 10)] == [3, 2, 1]
    assert [d.seq for d in store.decisions(pid, 2)] == [3, 2]
    state = store.state(pid)
    assert state is not None and state[0].status == "accepted" and state[1] == made[2]
    with pytest.raises(ValueError, match="limit"):
        store.decisions(pid, 0)


def test_replaying_the_same_decision_writes_nothing(store: SqlProposalStore, ops: SqlOpsRepo) -> None:
    """버튼 두 번: 둘째 decide는 조건부 UPDATE에 져 None이고 행 1. state() + is_replay가 '같은 판단 반복'이다(J10)."""
    pid = drafted(store, ops)
    digest = digest_of(store, pid)
    first = decide(store, pid, comment="확인", digest=digest)
    assert decide(store, pid, comment="확인", digest=digest) is None
    assert decision_rows(ops) == 1
    state = store.state(pid)
    assert state is not None
    record, last = state
    assert last == first
    assert is_replay(record.status, last, decision="accept", reviewer="kim", comment="확인", digest=digest)
    assert not is_replay(record.status, last, decision="accept", reviewer="kim", comment="다른 메모", digest=digest)


def test_two_people_deciding_at_once_one_wins(ops: SqlOpsRepo, store: SqlProposalStore) -> None:
    """A가 UPDATE로 행을 잠근 뒤(순번 읽기 직전) 멈춘 동안 B가 같은 기대 상태로 decline한다. B는 쓰기 잠금을 기다리고,
    A가 커밋한 뒤 조건부 UPDATE에 져 None이다. 판단 행은 A의 것 하나(seq 1)."""
    pid = drafted(store, ops)
    digest = digest_of(store, pid)
    a_locked, b_begins, release = threading.Event(), threading.Event(), threading.Event()

    def hook(_conn: Any, _cursor: Any, statement: str, *_: Any) -> None:
        name = threading.current_thread().name
        if name == "A" and statement.startswith("SELECT") and "max(ontology_proposal_decision.seq)" in statement:
            a_locked.set()
            assert release.wait(WAIT)
        if name == "B" and statement == BEGIN_WRITE:
            b_begins.set()

    out: dict[str, Any] = {}
    event.listen(ops.engine, "before_cursor_execute", hook)
    try:
        a = threading.Thread(name="A", target=lambda: out.__setitem__("A", decide(store, pid, digest=digest)))
        b = threading.Thread(name="B", target=lambda: out.__setitem__("B", decide(
            store, pid, "decline", "draft", comment="반려", digest=digest)))
        a.start()
        assert a_locked.wait(WAIT)
        b.start()
        assert b_begins.wait(WAIT)  # B는 쓰기 잠금을 청했다(A가 쥐고 있어 기다린다)
        release.set()
        a.join(WAIT)
        b.join(WAIT)
    finally:
        release.set()
        event.remove(ops.engine, "before_cursor_execute", hook)
    assert out["A"] is not None and out["A"].seq == 1 and out["B"] is None
    assert store.get(pid).status == "accepted"  # type: ignore[union-attr]
    assert decision_rows(ops) == 1


def test_seq_follows_the_lock_when_decisions_chain(ops: SqlOpsRepo, store: SqlProposalStore) -> None:
    """A(accept, draft)가 순번 읽기 직전에 멈춘 동안 B가 A의 도착 상태를 기대하고 decline한다. B는 A의 커밋 뒤에 UPDATE에
    이기고 A의 행 다음 순번(seq 2)을 받는다(순번은 행 잠금 뒤에 정한다)."""
    pid = drafted(store, ops)
    digest = digest_of(store, pid)
    a_locked, b_begins, release = threading.Event(), threading.Event(), threading.Event()

    def hook(_conn: Any, _cursor: Any, statement: str, *_: Any) -> None:
        name = threading.current_thread().name
        if name == "A" and statement.startswith("SELECT") and "max(ontology_proposal_decision.seq)" in statement:
            a_locked.set()
            assert release.wait(WAIT)
        if name == "B" and statement == BEGIN_WRITE:
            b_begins.set()

    out: dict[str, Any] = {}
    event.listen(ops.engine, "before_cursor_execute", hook)
    try:
        a = threading.Thread(name="A", target=lambda: out.__setitem__("A", decide(store, pid, digest=digest)))
        b = threading.Thread(name="B", target=lambda: out.__setitem__("B", decide(
            store, pid, "decline", "accepted", comment="반려", digest=digest)))
        a.start()
        assert a_locked.wait(WAIT)
        b.start()
        assert b_begins.wait(WAIT)
        release.set()
        a.join(WAIT)
        b.join(WAIT)
    finally:
        release.set()
        event.remove(ops.engine, "before_cursor_execute", hook)
    assert (out["A"].seq, out["B"].seq) == (1, 2)
    assert store.get(pid).status == "declined"  # type: ignore[union-attr]


def test_decide_is_one_write_transaction(ops: SqlOpsRepo, store: SqlProposalStore) -> None:
    """BEGIN IMMEDIATE 하나 안에 UPDATE → 다시 읽기(llm_output 없음) → max(seq) → INSERT 순서다."""
    pid = drafted(store, ops)
    digest = digest_of(store, pid)
    statements = Statements(ops.engine).of(lambda: decide(store, pid, digest=digest))
    assert statements[0] == BEGIN_WRITE
    assert sum(s.startswith("BEGIN") for s in statements) == 1
    kinds = [s.split()[0] for s in statements[1:] if s.split()[0] not in ("COMMIT", "ROLLBACK")]
    assert kinds == ["UPDATE", "SELECT", "SELECT", "INSERT"], statements
    assert not any("llm_output" in s for s in statements)


# ---------------------------------------------------------------- 읽기


def test_state_reads_record_and_last_decision_in_one_session(ops: SqlOpsRepo, store: SqlProposalStore) -> None:
    pid = drafted(store, ops)
    assert store.state(_pid(99)) is None
    record, last = store.state(pid)  # type: ignore[misc]
    full = store.get(pid)
    assert full is not None and full.llm_output is not None
    assert last is None and record == full.__class__(**{**full.__dict__, "llm_output": None})
    made = decide(store, pid)
    statements = Statements(ops.engine).of(lambda: store.state(pid))
    assert [s for s in statements if s.startswith("BEGIN")] == [BEGIN_READ]
    assert not any("llm_output" in s for s in statements)
    assert store.state(pid)[1] == made  # type: ignore[index]


def test_last_decisions_is_one_query(ops: SqlOpsRepo, store: SqlProposalStore) -> None:
    a, b, c = (drafted(store, ops, n) for n in (1, 2, 3))
    decide(store, a)
    decide(store, a, "decline", "accepted", comment="보류")
    last_b = decide(store, b)
    statements = Statements(ops.engine).of(lambda: store.last_decisions([a, b, c, _pid(99)]))
    assert len([s for s in statements if s.startswith("SELECT")]) == 1
    found = store.last_decisions([a, b, c, _pid(99)])
    assert set(found) == {a, b} and found[a].seq == 2 and found[a].decision == "decline" and found[b] == last_b
    assert Statements(ops.engine).of(lambda: store.last_decisions([])) == []  # 빈 목록은 DB를 부르지 않는다


def test_page_filters_orders_counts_and_attaches_last_decisions(ops: SqlOpsRepo, store: SqlProposalStore) -> None:
    """정렬은 requested_at DESC, proposal_id DESC(list()와 같다). 총수·행·마지막 판단이 한 읽기 세션이다(db R1)."""
    same = "2026-11-02T01:00:00+00:00"
    ids = [drafted(store, ops, 1, requested_at="2026-11-02T00:00:00+00:00"),
           drafted(store, ops, 2, requested_at=same), drafted(store, ops, 3, requested_at=same),
           drafted(store, ops, 4, status="invalid", requested_at="2026-11-02T02:00:00+00:00"),
           drafted(store, ops, 5, status="applied", requested_at="2026-11-02T03:00:00+00:00")]
    last = decide(store, ids[1])
    with ops.write_session() as s:  # 수정본이 있으면 요약 본문은 수정본이다
        row = s.get(OntologyProposalRow, ids[0])
        assert row is not None
        row.edited = {**BODY, "reason": "수정본"}
    default = {"draft", "invalid", "accepted", "declined"}
    rows, total, decisions = store.page(default, 0, 10)  # type: ignore[arg-type]
    assert total == 4
    assert [r.proposal_id for r in rows] == [ids[3], ids[2], ids[1], ids[0]]
    assert [r.proposal_id for r in rows] == [r.proposal_id for r in store.list(default)]  # type: ignore[arg-type]
    assert decisions == {ids[1]: last}
    assert rows[3].body == {**BODY, "reason": "수정본"} and rows[0].check_result == CHECK
    assert (rows[2].status, rows[2].target_class, rows[2].requested_by) == ("accepted", "HexNut", "kim")
    second, total2, decisions2 = store.page(default, 2, 1)  # type: ignore[arg-type]
    assert ([r.proposal_id for r in second], total2, decisions2) == ([ids[1]], 4, {ids[1]: last})
    assert store.page({"applied"}, 0, 10)[1] == 1
    assert store.page(set(), 0, 10) == ([], 0, {})
    statements = Statements(ops.engine).of(lambda: store.page(default, 0, 10))  # type: ignore[arg-type]
    assert [s for s in statements if s.startswith("BEGIN")] == [BEGIN_READ]
    assert not any("llm_output" in s for s in statements)  # 큰 JSON 열을 읽지 않는다(db R2)


@pytest.mark.parametrize(("statuses", "offset", "limit"), [({"done"}, 0, 10), ({"draft"}, -1, 10), ({"draft"}, 0, 0)])
def test_page_refuses_bad_arguments(store: SqlProposalStore, statuses: set[str], offset: int, limit: int) -> None:
    with pytest.raises(ValueError):
        store.page(statuses, offset, limit)  # type: ignore[arg-type]


# ---------------------------------------------------------------- reconcile 14(decision_audit)


def _force(ops: SqlOpsRepo, pid: str, **values: Any) -> None:
    with ops.write_session() as s:
        row = s.get(OntologyProposalRow, pid)
        assert row is not None
        for key, value in values.items():
            setattr(row, key, value)


def _force_decision(ops: SqlOpsRepo, decision_id: str, **values: Any) -> None:
    with ops.write_session() as s:
        row = s.get(OntologyProposalDecisionRow, decision_id)
        assert row is not None
        for key, value in values.items():
            setattr(row, key, value)


def test_decision_audit_reports_each_kind(ops: SqlOpsRepo, store: SqlProposalStore) -> None:
    """① 판단 없음·도착 상태 불일치 ② 닫힌 값 밖·짝 틀림 ③ 판단 뒤 지문이 바뀐 accepted ④ accepted 대기(정보)."""
    ok = drafted(store, ops, 1, requested_at="2026-11-02T00:00:01+00:00")
    decide(store, ok)
    changed = drafted(store, ops, 2, requested_at="2026-11-02T00:00:02+00:00")
    decide(store, changed)
    _force(ops, changed, edited={**BODY, "reason": "판단 뒤 수정"})  # ③
    missing = drafted(store, ops, 3, status="accepted", requested_at="2026-11-02T00:00:03+00:00")  # ① 판단 없음
    mismatch = drafted(store, ops, 4, requested_at="2026-11-02T00:00:04+00:00")
    decide(store, mismatch, "decline", comment="보류")
    _force(ops, mismatch, status="accepted")  # ① 마지막 판단은 declined
    bad_channel = drafted(store, ops, 5, requested_at="2026-11-02T00:00:05+00:00")
    row = decide(store, bad_channel)
    _force_decision(ops, row.decision_id, channel="cli")  # ② 닫힌 값 밖
    bad_pair = drafted(store, ops, 6, requested_at="2026-11-02T00:00:06+00:00")
    row = decide(store, bad_pair, "decline", comment="보류")
    _force_decision(ops, row.decision_id, decision="accept")  # ② 짝 틀림(accept인데 declined)
    old_version = drafted(store, ops, 7, requested_at="2026-11-02T00:00:07+00:00")
    row = decide(store, old_version)
    _force_decision(ops, row.decision_id, content_digest="v0:" + "0" * 64)  # 판이 달라 비교하지 않음
    plain = drafted(store, ops, 8, requested_at="2026-11-02T00:00:08+00:00")  # draft는 대상이 아니다

    audit = store.decision_audit(waiting_limit=2)
    kinds = {(p.kind, p.proposal_id) for p in audit.problems}
    assert kinds == {("digest_changed", changed), ("no_decision", missing), ("status_mismatch", mismatch),
                     ("bad_value", bad_channel), ("bad_value", bad_pair)}
    assert plain not in {p.proposal_id for p in audit.problems} and ok not in {p.proposal_id for p in audit.problems}
    # bad_pair는 declined이고 마지막 판단의 to_status도 declined라 ①에는 걸리지 않는다
    assert audit.waiting_total == 6  # accepted: ok·changed·missing·mismatch·bad_channel·old_version
    assert audit.waiting == (ok, changed)  # 처음 요청 시각순, 앞 2건
    assert audit.other_digest_version == 1
    assert store.decision_audit(waiting_limit=0).waiting == ()
    with pytest.raises(ValueError):
        store.decision_audit(waiting_limit=-1)


def test_decision_audit_is_set_queries_in_one_session(ops: SqlOpsRepo, store: SqlProposalStore) -> None:
    """제안마다 조회하지 않는다(db R6): 제안이 늘어도 SELECT 수가 같다. llm_output은 읽지 않는다."""
    for n in range(1, 4):
        decide(store, drafted(store, ops, n))
    statements = Statements(ops.engine).of(lambda: store.decision_audit(10))
    assert [s for s in statements if s.startswith("BEGIN")] == [BEGIN_READ]
    selects = [s for s in statements if s.startswith("SELECT")]
    assert len(selects) == 2
    assert not any("llm_output" in s for s in statements)
    with ops.read_session() as s:  # 판단 행이 실제로 있다(검사 대상이 비어 있지 않다)
        assert len(s.scalars(select(OntologyProposalDecisionRow)).all()) == 3


def test_decision_audit_reports_orphan_decision_rows(ops: SqlOpsRepo, store: SqlProposalStore) -> None:
    """부모 제안 행이 없는 판단 행(SQLite는 외래 키를 강제하지 않는다)은 orphan으로 보고한다(C10-0 db 검토 R1)."""
    pid = drafted(store, ops, 1)
    decide(store, pid)
    with ops.write_session() as s:
        s.add(OntologyProposalDecisionRow(
            decision_id="O" * 26, proposal_id="X" * 26, seq=1, decision="accept", from_status="draft",
            to_status="accepted", reviewer="kim", comment="", channel="web", content_digest="v1:" + "0" * 64,
            basis_version=None, decided_at="2026-11-02T00:00:00+00:00"))
    audit = store.decision_audit(waiting_limit=5)
    assert [(p.kind, p.proposal_id, p.status, p.decision_id) for p in audit.problems] == [
        ("orphan", "X" * 26, None, "O" * 26)]
    assert audit.waiting == (pid,)


def test_decision_audit_reads_bodies_of_accepted_rows_only(ops: SqlOpsRepo, store: SqlProposalStore) -> None:
    """declined 행의 본문 열은 NULL로 읽는다(지문은 accepted만 비교, C10-0 db 검토 사소 1). 질의는 여전히 둘이다."""
    accepted = drafted(store, ops, 1)
    decide(store, accepted)
    declined = drafted(store, ops, 2)
    decide(store, declined, "decline", comment="보류")
    _force(ops, declined, edited={**BODY, "reason": "판단 뒤 수정"})  # declined는 ③ 대상이 아니다
    statements = Statements(ops.engine).of(lambda: store.decision_audit(10))
    judged = next(s for s in statements if s.startswith("SELECT") and "max(" in s and "ontology_proposal.status IN" in s)
    assert "CASE WHEN" in judged and judged.count("CASE WHEN") == 4
    assert store.decision_audit(10).problems == ()


def test_page_rows_carry_the_content_digest(ops: SqlOpsRepo, store: SqlProposalStore) -> None:
    """목록 요약의 지문은 content_digest(행)와 같다(수정본의 목표 클래스 포함). 마지막 판단의 current(J15)에 쓴다."""
    pid = drafted(store, ops, 1)
    _force(ops, pid, edited={**BODY, "target_class": "Nut", "reason": "수정"})
    rows, total, _ = store.page({"draft"}, 0, 10)
    assert total == 1 and rows[0].content_digest == digest_of(store, pid)
