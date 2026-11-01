"""CR-010 제안 웹 판단(decide) 경합을 PostgreSQL에서(C9-U1 db 검토 R3, CR-010 v2 10.2절).

SQLite 판(tests/unit/test_proposal_decide.py의 두 경합 테스트)은 BEGIN IMMEDIATE 문장을 갈고리로 써서 그대로 가져오지 않는다.
PostgreSQL의 직렬성 논증은 G7 쓰기 잠금(advisory, 쓰기 트랜잭션 첫 문장)이다. B가 그 잠금을 기다리는지는 pg_locks로 확인하고,
A를 멈추는 지점은 같다(순번 읽기 max(seq) 직전, 행을 UPDATE한 뒤). sleep에 기대지 않는다.
나머지 decide 단위 테스트(롤백·한 세션·page 등)는 test_ops_contract_pg.py의 MODULES로 그대로 다시 돈다.
"""

from __future__ import annotations

import threading
from typing import Any

import pytest
from sqlalchemy import Engine, event

from registry.stores.ops_repo import SqlOpsRepo
from registry.stores.proposal_store import SqlProposalStore
from tests.postgres.test_ops_pg import WAIT, advisory_waiters, wait_until
from tests.unit.test_proposal_decide import decide, decision_rows, digest_of, drafted

pytestmark = pytest.mark.postgres


def _race(ops: SqlOpsRepo, monitor: Engine, a_call: Any, b_call: Any) -> dict[str, Any]:
    """A가 순번 읽기 직전에 멈춘 동안(UPDATE로 행을 잠그고 쓰기 잠금을 쥔 채) B를 시작하고, B가 G7 잠금을 기다리는 것을
    pg_locks로 본 뒤 A를 놓는다. B는 A가 커밋한 뒤에 돈다."""
    a_paused, release = threading.Event(), threading.Event()

    def hook(_conn: Any, _cursor: Any, statement: str, *_: Any) -> None:
        if threading.current_thread().name == "A" and statement.startswith("SELECT") \
                and "max(ontology_proposal_decision.seq)" in statement:
            a_paused.set()
            assert release.wait(WAIT)

    out: dict[str, Any] = {}
    event.listen(ops.engine, "before_cursor_execute", hook)
    try:
        a = threading.Thread(name="A", target=lambda: out.__setitem__("A", a_call()))
        b = threading.Thread(name="B", target=lambda: out.__setitem__("B", b_call()))
        a.start()
        assert a_paused.wait(WAIT)
        b.start()
        wait_until(lambda: advisory_waiters(monitor) == 1, "B가 운영 DB 쓰기 잠금(advisory)을 기다린다")
        release.set()
        a.join(WAIT)
        b.join(WAIT)
    finally:
        release.set()
        event.remove(ops.engine, "before_cursor_execute", hook)
    assert set(out) == {"A", "B"}, "작업 스레드가 끝나지 않았다"
    return out


def test_two_people_deciding_at_once_one_wins(pg_ops: SqlOpsRepo, clean_postgres: Engine) -> None:
    """같은 기대 상태(draft)로 A는 accept, B는 decline. B는 A의 커밋 뒤 조건부 UPDATE에 져 None. 판단 행은 A의 것 하나."""
    store = SqlProposalStore(pg_ops)
    pid = drafted(store, pg_ops)
    digest = digest_of(store, pid)
    out = _race(pg_ops, clean_postgres, lambda: decide(store, pid, digest=digest),
                lambda: decide(store, pid, "decline", "draft", comment="반려", digest=digest))
    assert out["A"] is not None and out["A"].seq == 1 and out["B"] is None
    assert store.get(pid).status == "accepted"  # type: ignore[union-attr]
    assert decision_rows(pg_ops) == 1


def test_seq_follows_the_lock_when_decisions_chain(pg_ops: SqlOpsRepo, clean_postgres: Engine) -> None:
    """B가 A의 도착 상태(accepted)를 기대하고 decline한다. B는 A의 커밋 뒤에 UPDATE에 이기고 다음 순번(seq 2)을 받는다."""
    store = SqlProposalStore(pg_ops)
    pid = drafted(store, pg_ops)
    digest = digest_of(store, pid)
    out = _race(pg_ops, clean_postgres, lambda: decide(store, pid, digest=digest),
                lambda: decide(store, pid, "decline", "accepted", comment="반려", digest=digest))
    assert (out["A"].seq, out["B"].seq) == (1, 2)
    assert store.get(pid).status == "declined"  # type: ignore[union-attr]
    assert decision_rows(pg_ops) == 2
