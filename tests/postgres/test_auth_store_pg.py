"""로그인 계정·세션 표 on PostgreSQL(KAN-124, 개정 0004_auth, 마커 postgres): 단위(메모리 SQLite)와 같은 결과인지.
방언 차이가 날 수 있는 곳: 계정별 상한의 DELETE … NOT IN (SELECT … LIMIT), 대소문자 무시 기본 키, 고정 폭 ISO 시각 비교."""

from __future__ import annotations

import pytest

from registry.auth import Account, AuthService, hash_password
from registry.stores.auth_store import SqlAccountStore, SqlSessionStore
from registry.stores.ops_repo import SqlOpsRepo
from tests.unit.test_auth_core import FAST, PASSWORD, Clock, auth_settings

pytestmark = pytest.mark.postgres


def _service(ops: SqlOpsRepo, clock: Clock, **changes: object) -> AuthService:
    settings = auth_settings(**changes)
    accounts = SqlAccountStore(ops, clock=clock)
    return AuthService(settings, accounts, SqlSessionStore(ops, settings, clock=clock), throttle_clock=clock)


def test_accounts_and_sessions_round_trip_and_survive_a_new_store(pg_ops: SqlOpsRepo) -> None:
    clock = Clock()
    svc = _service(pg_ops, clock)
    svc.accounts.upsert(Account("Kim", "reviewer", True, hash_password(PASSWORD, FAST)))
    user, token = svc.login("KIM", PASSWORD, "10.0.0.1")
    assert user.username == "Kim"
    again = _service(pg_ops, clock)  # 서버 재시작
    current = again.current(token)
    assert current is not None and current.username == "Kim"
    assert again.sessions.revoke_account("kim") == 1
    assert again.current(token) is None


def test_per_account_cap_and_expiry_purge_on_postgres(pg_ops: SqlOpsRepo) -> None:
    clock = Clock()
    svc = _service(pg_ops, clock, max_sessions_per_account=2, session_touch_seconds=1)
    svc.accounts.upsert(Account("kim", "reviewer", True, hash_password(PASSWORD, FAST)))
    svc.accounts.upsert(Account("lee", "reviewer", True, hash_password(PASSWORD, FAST)))
    first, second = (svc.login("kim", PASSWORD, "10.0.0.1")[1] for _ in range(2))
    _, other = svc.login("lee", PASSWORD, "10.0.0.1")
    clock.now += 2
    assert svc.current(first) is not None
    third = svc.login("kim", PASSWORD, "10.0.0.1")[1]
    assert svc.current(second) is None and svc.current(first) and svc.current(third) and svc.current(other)
    clock.now += svc.settings.session_absolute_hours * 3600 + 1
    svc.login("lee", PASSWORD, "10.0.0.1")
    assert len(svc.sessions) == 1
