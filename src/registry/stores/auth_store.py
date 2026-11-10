"""로그인 계정·세션의 운영 DB 저장소(KAN-124, 개정 0004_auth). 규칙(해시·만료 판단·시도 제한)은 registry/auth.py에 있다.

- SqlAccountStore: auth_account 표. 운영 백엔드의 계정 원천이다(데모 백엔드는 운영 DB가 임시라 계정 파일, context.account_source)
- SqlSessionStore: auth_session 표. 브라우저 토큰의 SHA-256만 둔다. 서버를 다시 켜도 세션이 남는다
  - 마지막 사용 시각은 settings auth.session_touch_seconds보다 오래됐을 때만 고쳐 쓴다(요청마다 쓰기 잠금을 잡지 않게).
    그래서 유휴 만료는 그만큼 늦게 걸릴 수 있다(설정 검증이 유휴 시간보다 짧게 강제한다)
  - 계정 하나의 세션이 auth.max_sessions_per_account를 넘으면 그 계정에서 가장 오래 쓰지 않은 것부터 지운다(다른 계정은 건드리지 않는다)
  - 만료된 세션은 새로 로그인할 때 한꺼번에 지운다
세션은 SqlOpsRepo의 write_session()·read_session() 도우미로만 연다(CR-008 8.4절, tests/unit/test_ops_concurrency.py).
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from datetime import UTC, datetime

from sqlalchemy import delete, func, or_, select, update

from registry.auth import Account, Role, account_key, hash_fingerprint
from registry.config import AuthSettings
from registry.stores.ops_repo import AuthAccountRow, AuthSessionRow, SqlOpsRepo

Clock = Callable[[], float]  # 벽시계 초(time.time). 세션이 재시작을 넘어 남으므로 단조 시계를 쓰지 않는다


def iso(seconds: float) -> str:
    """고정 폭 UTC ISO(마이크로초). 문자열 비교가 시각 비교다."""
    return datetime.fromtimestamp(seconds, UTC).isoformat(timespec="microseconds")


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _account(row: AuthAccountRow) -> Account:
    role: Role = row.role  # type: ignore[assignment]  # 쓰는 쪽(upsert)이 ROLES만 넣는다
    return Account(row.username, role, row.active, row.password_hash)


class SqlAccountStore:
    """auth_account 표. AccountSource(registry/auth.py)를 따른다."""

    def __init__(self, ops: SqlOpsRepo, clock: Clock) -> None:
        self._ops = ops
        self._clock = clock

    def describe(self) -> str:
        return "운영 DB auth_account"

    def accounts(self) -> tuple[Account, ...]:
        with self._ops.read_session() as s:
            rows = s.scalars(select(AuthAccountRow).order_by(AuthAccountRow.username_key)).all()
            return tuple(_account(r) for r in rows)

    def find(self, username: str) -> Account | None:
        with self._ops.read_session() as s:
            row = s.get(AuthAccountRow, account_key(username))
            return _account(row) if row is not None else None

    def upsert(self, account: Account) -> None:
        now = iso(self._clock())
        with self._ops.write_session() as s:
            row = s.get(AuthAccountRow, account_key(account.username), with_for_update=True)
            if row is None:
                s.add(AuthAccountRow(username_key=account_key(account.username), username=account.username,
                                     role=account.role, active=account.active, password_hash=account.password_hash,
                                     created_at=now, updated_at=now))
                return
            row.username, row.role, row.active = account.username, account.role, account.active
            row.password_hash, row.updated_at = account.password_hash, now


class SqlSessionStore:
    """auth_session 표. 시각은 주입된 벽시계(테스트는 가짜 시계)."""

    def __init__(self, ops: SqlOpsRepo, settings: AuthSettings, clock: Clock) -> None:
        self._ops = ops
        self._idle = settings.session_idle_minutes * 60
        self._absolute = settings.session_absolute_hours * 3600
        self._touch = settings.session_touch_seconds
        self._max_per_account = settings.max_sessions_per_account
        self._clock = clock

    @property
    def absolute_seconds(self) -> int:
        return self._absolute

    def _expired(self, now: float) -> object:
        return or_(AuthSessionRow.last_seen_at < iso(now - self._idle), AuthSessionRow.created_at < iso(now - self._absolute))

    def issue(self, account: Account, token: str) -> None:
        """새 토큰을 저장한다(토큰은 부르는 쪽이 만든다). 만료된 세션을 지우고 계정별 상한을 지킨다."""
        now = self._clock()
        key = account_key(account.username)
        with self._ops.write_session() as s:
            s.execute(delete(AuthSessionRow).where(self._expired(now)))  # type: ignore[arg-type]
            s.add(AuthSessionRow(token_hash=token_hash(token), username_key=key,
                                 fingerprint=hash_fingerprint(account.password_hash), created_at=iso(now), last_seen_at=iso(now)))
            s.flush()
            keep = select(AuthSessionRow.token_hash).where(AuthSessionRow.username_key == key) \
                .order_by(AuthSessionRow.last_seen_at.desc(), AuthSessionRow.token_hash).limit(self._max_per_account)
            s.execute(delete(AuthSessionRow).where(AuthSessionRow.username_key == key,
                                                   AuthSessionRow.token_hash.not_in(keep.scalar_subquery())))

    def touch(self, token: str) -> tuple[str, str] | None:
        """살아 있으면 (계정 키, 해시 지문). 만료됐으면 지우고 None. 마지막 사용 시각은 touch 간격이 지났을 때만 쓴다."""
        now = self._clock()
        key = token_hash(token)
        with self._ops.read_session() as s:
            row = s.get(AuthSessionRow, key)
            if row is None:
                return None
            found = (row.username_key, row.fingerprint, row.created_at, row.last_seen_at)
        username_key, fingerprint, created_at, last_seen_at = found
        if last_seen_at < iso(now - self._idle) or created_at < iso(now - self._absolute):
            self.revoke(token)
            return None
        if last_seen_at < iso(now - self._touch):
            with self._ops.write_session() as s:
                s.execute(update(AuthSessionRow).where(AuthSessionRow.token_hash == key).values(last_seen_at=iso(now)))
        return username_key, fingerprint

    def revoke(self, token: str) -> None:
        with self._ops.write_session() as s:
            s.execute(delete(AuthSessionRow).where(AuthSessionRow.token_hash == token_hash(token)))

    def revoke_account(self, username: str) -> int:
        """그 계정의 세션을 모두 지운다(비밀번호 변경·계정 끄기). 지운 수."""
        with self._ops.write_session() as s:
            result = s.execute(delete(AuthSessionRow).where(AuthSessionRow.username_key == account_key(username)))
            return int(result.rowcount or 0)  # type: ignore[attr-defined]

    def __len__(self) -> int:
        with self._ops.read_session() as s:
            return int(s.scalar(select(func.count()).select_from(AuthSessionRow)) or 0)
