"""로그인 핵심(KAN-124, docs/changes/KAN-124-auth.md): 비밀번호 해시, 계정 원천, 로그인 시도 제한, 로그인 묶음.

FastAPI를 모른다. API(api/auth_guard.py·routes_auth.py)와 CLI(`registry auth`)가 함께 쓴다.

- 계정 원천(AccountSource)은 둘이다. 운영 백엔드는 운영 DB 표 auth_account(stores/auth_store.SqlAccountStore),
  데모 백엔드는 운영 DB가 임시 폴더라(닫으면 지운다) git 밖 JSON 파일(FileAccountStore, settings AUTH_USERS_FILE).
  어느 쪽인지는 context.account_source 한 곳이 정하고 서버와 CLI가 같은 함수를 쓴다. 공개 가입은 없고 `registry auth` 명령만 쓴다.
- 비밀번호는 표준 라이브러리 scrypt로 해시한다(새 의존성 없음). 해시 문자열에 파라미터를 함께 적는다.
- 세션은 운영 DB 표 auth_session(stores/auth_store.SqlSessionStore)이다. 브라우저에는 무작위 토큰만 주고 서버는 그 SHA-256만 둔다.
  세션은 로그인 때의 해시 지문을 기억해, 비밀번호를 바꾸면 기존 세션이 끊긴다(CLI는 그 계정의 세션도 지운다).
- 시도 제한은 해시를 계산하기 전에 건다(scrypt 한 번이 메모리 128MiB라 몰리면 서버가 버겁다). 시도 제한은 프로세스 메모리다
  (uvicorn workers 1 전제, app.py. 재시작하면 잠금이 풀린다).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import secrets
import threading
import time
from collections import OrderedDict, deque
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Protocol, get_args

from registry.config import AuthSettings, ScryptSettings
from registry.contracts import AuthRole

if TYPE_CHECKING:
    from registry.stores.auth_store import SqlSessionStore

log = logging.getLogger(__name__)

Role = AuthRole  # 계약(contracts.AuthRole)이 정본
ROLES: tuple[Role, ...] = get_args(Role)
Clock = Callable[[], float]

HASH_SCHEME = "scrypt"
FILE_VERSION = 1
_SALT_BYTES = 16
_KEY_BYTES = 32
_TOKEN_BYTES = 32


# ---------------------------------------------------------------- 비밀번호 해시


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _scrypt(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    # maxmem: 필요한 메모리(128·r·n)의 두 배. 기본값(32MiB)으로는 n=2^17을 계산하지 못한다
    return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=n, r=r, p=p, maxmem=2 * 128 * r * n, dklen=_KEY_BYTES)


def hash_password(password: str, params: ScryptSettings) -> str:
    """'scrypt$n$r$p$소금$해시'. 소금은 매번 새로 만든다."""
    salt = secrets.token_bytes(_SALT_BYTES)
    key = _scrypt(password, salt, params.n, params.r, params.p)
    return "$".join((HASH_SCHEME, str(params.n), str(params.r), str(params.p), _b64(salt), _b64(key)))


def verify_password(password: str, encoded: str) -> bool:
    """형식이 틀린 해시는 거짓이다(예외를 내지 않는다). 비교는 상수 시간."""
    try:
        scheme, n, r, p, salt, key = encoded.split("$")
        if scheme != HASH_SCHEME:
            return False
        expected = _unb64(key)
        actual = _scrypt(password, _unb64(salt), int(n), int(r), int(p))
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(actual, expected)


def hash_fingerprint(encoded: str) -> str:
    """세션이 기억하는 해시 지문. 비밀번호가 바뀌면 달라진다. 해시 자체를 세션에 두지 않는다."""
    return hashlib.sha256(encoded.encode("ascii")).hexdigest()


# ---------------------------------------------------------------- 계정 원천


@dataclass(frozen=True)
class Account:
    username: str
    role: Role
    active: bool
    password_hash: str


class AccountFileError(Exception):
    """계정 원천을 읽지 못했다(파일 형식 오류). 서버는 아무도 로그인시키지 않는다(fail closed)."""


def account_key(username: str) -> str:
    """계정 이름의 비교 키(대소문자 무시). 운영 DB의 기본 키이고 파일 원천의 비교에도 쓴다."""
    return username.casefold()


class AccountSource(Protocol):
    """계정을 읽고 쓰는 곳. 운영 DB(SqlAccountStore)와 계정 파일(FileAccountStore)이 따른다."""

    def describe(self) -> str: ...

    def accounts(self) -> tuple[Account, ...]: ...

    def find(self, username: str) -> Account | None: ...

    def upsert(self, account: Account) -> None: ...


def _parse_accounts(text: str) -> tuple[Account, ...]:
    data = json.loads(text)
    if not isinstance(data, dict) or data.get("version") != FILE_VERSION or not isinstance(data.get("accounts"), list):
        raise AccountFileError(f"계정 파일 형식이 아닙니다(version {FILE_VERSION}, accounts 목록)")
    accounts = []
    for row in data["accounts"]:
        if not isinstance(row, dict) or row.get("role") not in ROLES or not isinstance(row.get("active"), bool) \
                or not isinstance(row.get("username"), str) or not isinstance(row.get("password_hash"), str):
            raise AccountFileError("계정 행 형식이 틀렸습니다(username·role·active·password_hash)")
        accounts.append(Account(row["username"], row["role"], row["active"], row["password_hash"]))
    return tuple(accounts)


class FileAccountStore:
    """계정 파일 하나(데모 백엔드, 운영 DB로 옮기기 전의 원본). 읽기는 (inode, mtime, 크기)가 바뀔 때만 다시 한다.
    쓰기는 같은 폴더 임시 파일 → 교체(0600)라 쓸 때마다 inode가 바뀐다: 비밀번호를 바꿔 크기가 같고 mtime 해상도가 거친
    파일 시스템이어도 바뀐 것을 놓치지 않는다."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._lock = threading.Lock()
        self._stamp: tuple[int, int, int] | None = None
        self._accounts: tuple[Account, ...] = ()

    def describe(self) -> str:
        return f"계정 파일 {self.path}"

    def accounts(self) -> tuple[Account, ...]:
        """파일이 없으면 빈 목록(아무도 로그인하지 못한다). 형식이 틀리면 AccountFileError."""
        try:
            stat = self.path.stat()
        except FileNotFoundError:
            return ()
        stamp = (stat.st_ino, stat.st_mtime_ns, stat.st_size)
        with self._lock:
            if stamp != self._stamp:
                self._accounts = _parse_accounts(self.path.read_text(encoding="utf-8"))
                self._stamp = stamp
            return self._accounts

    def find(self, username: str) -> Account | None:
        key = account_key(username)
        return next((a for a in self.accounts() if account_key(a.username) == key), None)

    def save(self, accounts: tuple[Account, ...]) -> None:
        data = {"version": FILE_VERSION, "accounts": [
            {"username": a.username, "role": a.role, "active": a.active, "password_hash": a.password_hash}
            for a in accounts]}
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        tmp = self.path.with_name(f".{self.path.name}.{secrets.token_hex(4)}.tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(data, fh, ensure_ascii=False, indent=2)
                fh.write("\n")
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, self.path)
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise

    def upsert(self, account: Account) -> None:
        """같은 이름(대소문자 무시)이 있으면 바꾸고 없으면 더한다."""
        key = account_key(account.username)
        rest = tuple(a for a in self.accounts() if account_key(a.username) != key)
        self.save((*rest, account))


# ---------------------------------------------------------------- 로그인 시도 제한


class LoginThrottle:
    """키(계정 이름·주소)별 실패 시각. 구간 안 실패가 상한이면 잠긴다. 추적 키 수에 상한을 둔다."""

    def __init__(self, window_seconds: int, max_keys: int, clock: Clock) -> None:
        self._window = window_seconds
        self._max_keys = max_keys
        self._clock = clock
        self._lock = threading.Lock()
        self._failures: OrderedDict[str, deque[float]] = OrderedDict()

    def _recent(self, key: str, now: float) -> deque[float]:
        times = self._failures.get(key, deque())
        while times and now - times[0] >= self._window:
            times.popleft()
        return times

    def retry_after(self, limits: dict[str, int]) -> int | None:
        """잠긴 키가 있으면 풀릴 때까지 남은 초(올림, 최대값), 없으면 None. limits: 키 → 상한."""
        now = self._clock()
        waits = []
        with self._lock:
            for key, limit in limits.items():
                times = self._recent(key, now)
                if len(times) >= limit:
                    waits.append(int(times[-limit] + self._window - now) + 1)
        return max(waits) if waits else None

    def fail(self, *keys: str) -> None:
        now = self._clock()
        with self._lock:
            for key in keys:
                times = self._recent(key, now)
                times.append(now)
                self._failures[key] = times
                self._failures.move_to_end(key)
            while len(self._failures) > self._max_keys:
                self._failures.popitem(last=False)

    def clear(self, key: str) -> None:
        with self._lock:
            self._failures.pop(key, None)


# ---------------------------------------------------------------- 묶음


@dataclass(frozen=True)
class AuthUser:
    """요청을 보낸 로그인 사용자. 이름은 계정 원천의 표기 그대로다(검토자 이름으로 쓴다)."""

    username: str
    role: Role


class LoginFailed(Exception):
    """이름·비밀번호가 틀렸거나 계정이 꺼졌다. 어느 쪽인지 밖에 알리지 않는다."""


class LoginThrottled(Exception):
    def __init__(self, retry_after_seconds: int) -> None:
        super().__init__(f"로그인 시도가 너무 많다({retry_after_seconds}초 뒤)")
        self.retry_after_seconds = retry_after_seconds


class AuthService:
    """API가 쓰는 로그인 묶음. 앱 수명 주기(app.py)가 하나 만든다. 시도 제한의 시계는 단조 시계(throttle_clock)이고,
    세션 만료는 SqlSessionStore의 벽시계다(재시작을 넘어 남으므로)."""

    def __init__(self, settings: AuthSettings, accounts: AccountSource, sessions: SqlSessionStore,
                 throttle_clock: Clock = time.monotonic) -> None:
        self.settings = settings
        self.accounts = accounts
        self.sessions = sessions
        self.throttle = LoginThrottle(settings.failure_window_seconds, settings.max_tracked_keys, throttle_clock)
        self._dummy_hash: str | None = None

    def _dummy(self) -> str:
        """없는 계정에도 같은 비용의 해시를 계산해 응답 시간으로 계정 유무가 드러나지 않게 한다."""
        if self._dummy_hash is None:
            self._dummy_hash = hash_password(secrets.token_urlsafe(16), self.settings.scrypt)
        return self._dummy_hash

    def _limits(self, username: str, client_ip: str) -> dict[str, int]:
        """잠금 키 → 상한. 이름 하나를 '어디서든' 5번에 잠그면 이름을 아는 사람이 일부러 틀려 관리자를 내쫓을 수 있다(보안 점검 11/10).
        그래서 (이름, 주소)는 낮게, 이름 전체(여러 주소로 나눠 시도)와 주소 전체(이름을 바꿔 가며 시도)는 높게 잡는다."""
        name = account_key(username)
        return {f"user-ip:{name}\n{client_ip}": self.settings.max_failures_per_user,
                f"user:{name}": self.settings.max_failures_per_account,
                f"ip:{client_ip}": self.settings.max_failures_per_ip}

    def check_throttle(self, username: str, client_ip: str) -> None:
        """잠겼으면 LoginThrottled. 해시 계산·로그인 게이트보다 먼저 부른다(잠긴 시도가 자원을 쓰지 않게)."""
        wait = self.throttle.retry_after(self._limits(username, client_ip))
        if wait is not None:
            raise LoginThrottled(wait)

    def login(self, username: str, password: str, client_ip: str) -> tuple[AuthUser, str]:
        """성공하면 (사용자, 새 토큰). LoginThrottled(해시 계산 전에), LoginFailed, AccountFileError."""
        self.check_throttle(username, client_ip)
        limits = self._limits(username, client_ip)
        account = self.accounts.find(username)
        ok = verify_password(password, account.password_hash if account else self._dummy())
        if account is None or not ok or not account.active:
            self.throttle.fail(*limits)
            raise LoginFailed
        pair_key, name_key, _ = limits
        self.throttle.clear(pair_key)
        self.throttle.clear(name_key)
        token = secrets.token_urlsafe(_TOKEN_BYTES)  # 로그인할 때마다 새로 만든다(세션 고정 공격 방지)
        self.sessions.issue(account, token)
        return AuthUser(account.username, account.role), token

    def current(self, token: str) -> AuthUser | None:
        """세션이 살아 있고 계정이 켜져 있으며 비밀번호가 그대로면 사용자. 역할은 지금 계정 원천의 값이다."""
        found = self.sessions.touch(token)
        if found is None:
            return None
        username_key, fingerprint = found
        account = self.accounts.find(username_key)
        if account is None or not account.active or hash_fingerprint(account.password_hash) != fingerprint:
            self.sessions.revoke(token)
            return None
        return AuthUser(account.username, account.role)

    def logout(self, token: str) -> None:
        self.sessions.revoke(token)
