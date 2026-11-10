"""운영 DB 단위 테스트의 대표를 PostgreSQL로 다시 돈다(CR-009 C9-U1, G13 부모 없는 쓰기 찾기 포함).

원본 모듈의 테스트 함수와 픽스처를 그대로 가져오고 `ops` 픽스처만 HEAD로 올린 컨테이너 DB의 SqlOpsRepo로 바꾼다.
기대값은 바꾸지 않는다. SQLite 파일을 직접 여는 테스트(sqlite3·파일 경로 픽스처 db)만 SQLITE_ONLY로 뺀다(사유를 적는다).
테스트 안에서 SqlOpsRepo를 따로 만드는 경우는 그 테스트가 정한 SQLite를 그대로 쓴다.
"""

from __future__ import annotations

import inspect
from collections.abc import Iterator
from types import ModuleType

import pytest
from _pytest.fixtures import FixtureFunctionDefinition

from registry.stores.ops_repo import SqlOpsRepo
from tests.unit import (
    test_claim_review, test_doc_plan_ops, test_ops_activity, test_ops_review_queue, test_ops_web, test_plan_audit,
    test_proposal_decide, test_proposal_store,
)

pytestmark = pytest.mark.postgres

MODULES: tuple[ModuleType, ...] = (test_ops_web, test_ops_review_queue, test_proposal_store, test_claim_review,
                                   test_proposal_decide, test_doc_plan_ops, test_plan_audit, test_ops_activity)  # KAN-130 S2
REPLACED_FIXTURES = frozenset({"ops", "db"})  # ops는 아래 PostgreSQL 판, db(SQLite 파일 경로)는 쓰지 않는다
SAME_FIXTURES = frozenset({"store"})  # 여러 모듈에 같은 정의(SqlProposalStore(ops))로 있는 픽스처. 처음 것을 쓴다
# SQLite에서만 뜻이 있는 테스트(이름 → 사유)
SQLITE_ONLY: dict[str, str] = {
    # G13·G33: 검토 건 없이 payload만 쓰는 경로는 Studio(SQLite에 남는다)뿐이다. PostgreSQL은 외래 키로 거부한다
    # (tests/postgres/test_ops_pg.py::test_foreign_keys_are_enforced가 그 차이를 고정한다)
    "test_record_payload_without_review_task_writes_only_the_payload": "Studio 전용 경로(외래 키)",
    # 아래는 test_proposal_decide(C9-U1 db 검토 R3). 경합 둘은 SQLite BEGIN IMMEDIATE 문장을 갈고리로 쓴다:
    # PostgreSQL 판은 tests/postgres/test_proposal_decide_pg.py(G7 잠금 대기를 pg_locks로 확인)
    "test_two_people_deciding_at_once_one_wins": "SQLite BEGIN 갈고리. PostgreSQL 판은 test_proposal_decide_pg.py",
    "test_seq_follows_the_lock_when_decisions_chain": "SQLite BEGIN 갈고리. PostgreSQL 판은 test_proposal_decide_pg.py",
    # 트랜잭션 시작 문장(BEGIN IMMEDIATE·BEGIN)을 문장 기록으로 센다. psycopg의 BEGIN은 커서 문장이 아니라 보이지 않는다.
    # PostgreSQL의 '쓰기 한 트랜잭션·읽기 한 세션'은 tests/postgres/test_ops_pg.py(첫 문장 advisory 잠금, 스냅샷)가 본다
    "test_decide_is_one_write_transaction": "SQLite BEGIN 문장 기록",
    "test_state_reads_record_and_last_decision_in_one_session": "SQLite BEGIN 문장 기록",
    "test_decision_audit_is_set_queries_in_one_session": "SQLite BEGIN 문장 기록",
    "test_page_filters_orders_counts_and_attaches_last_decisions": "끝의 SQLite BEGIN 문장 기록(나머지 단언은 SQLite 판과 같다)",
    # 부모 없는 판단 행은 SQLite에서만 생긴다(PostgreSQL은 외래 키로 거부, test_ops_pg.py::test_foreign_keys_are_enforced)
    "test_decision_audit_reports_orphan_decision_rows": "SQLite만 외래 키를 강제하지 않는다",
}


def _imported() -> dict[str, object]:
    found: dict[str, object] = {}
    for module in MODULES:
        for name, obj in vars(module).items():
            if isinstance(obj, FixtureFunctionDefinition) and name not in REPLACED_FIXTURES:
                if name in SAME_FIXTURES and name in found:
                    continue
                assert name not in found, f"픽스처 이름이 겹친다: {name}"
                found[name] = obj
            elif name.startswith("test_") and inspect.isfunction(obj) and getattr(obj, "__module__", "") == module.__name__:
                params = set(inspect.signature(obj).parameters)
                if name in SQLITE_ONLY or "db" in params:
                    continue
                assert name not in found, f"테스트 이름이 겹친다: {name}"
                found[name] = obj
    return found


globals().update(_imported())


@pytest.fixture
def ops(pg_ops: SqlOpsRepo) -> Iterator[SqlOpsRepo]:
    yield pg_ops


def test_contract_suite_is_not_empty() -> None:
    assert sum(1 for name in globals() if name.startswith("test_")) > 60
