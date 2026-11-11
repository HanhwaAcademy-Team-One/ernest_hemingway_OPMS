"""로그인 핵심(KAN-124, docs/changes/KAN-124-auth.md): 계정 파일, 비밀번호 해시, 메모리 세션, 로그인 시도 제한.

FastAPI를 모른다. API(api/auth_guard.py·routes_auth.py)와 CLI(`registry auth`)가 함께 쓴다.

- 계정은 git 밖 JSON 파일(settings AUTH_USERS_FILE)에 있다. 공개 가입이 없고 `registry auth` 명령만 쓴다.
  서버는 파일이 바뀌면(mtime·크기) 다시 읽으므로 계정을 끄거나 비밀번호를 바꾸면 다음 요청부터 적용된다.
- 비밀번호는 표준 라이브러리 scrypt로 해시한다(새 의존성 없음). 해시 문자열에 파라미터를 함께 적는다.
- 세션은 서버 메모리에 있다(uvicorn workers 1 전제, app.py). 브라우저에는 무작위 토큰만 주고 서버는 그 SHA-256만 둔다.
  세션은 로그인 때의 해시 지문을 기억해, 비밀번호를 바꾸면 기존 세션이 끊긴다.
- 시도 제한은 해시를 계산하기 전에 건다(scrypt 한 번이 메모리 128MiB라 몰리면 서버가 버겁다).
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
from dataclasses import dataclass, replace
from pathlib import Path
from typing import get_args

from registry.config import AuthSettings, ScryptSettings
from registry.contracts import AuthRole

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


# ---------------------------------------------------------------- 계정 파일


@dataclass(frozen=True)
class Account:
    username: str
    role: Role
    active: bool
    password_hash: str


class AccountFileError(Exception):
    """계정 파일을 읽지 못했다(형식 오류). 서버는 아무도 로그인시키지 않는다(fail closed)."""


def _same_name(a: str, b: str) -> bool:
    return a.casefold() == b.casefold()


def _read_accounts(path: Path) -> tuple[Account, ...]:
    """파일을 읽어 계정 목록으로. 읽지 못하거나(권한·사라짐) JSON·UTF-8이 아니어도 AccountFileError 하나로 올린다:
    부르는 쪽(서버 시작 검사·로그인 확인·CLI)이 이 예외만 잡아 닫힌 쪽(아무도 로그인하지 못함)으로 처리한다(보안 점검 11/11).
    메시지에 파일 내용(해시)을 싣지 않는다."""
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise AccountFileError(f"계정 파일을 읽지 못했습니다({type(exc).__name__})") from exc
    try:
        data = json.loads(text)
    except ValueError as exc:  # json.JSONDecodeError
        raise AccountFileError("계정 파일이 JSON이 아닙니다") from exc
    return _parse_accounts(data)


def _parse_accounts(data: object) -> tuple[Account, ...]:
    if not isinstance(data, dict) or data.get("version") != FILE_VERSION or not isinstance(data.get("accounts"), list):
        raise AccountFileError(f"계정 파일 형식이 아닙니다(version {FILE_VERSION}, accounts 목록)")
    accounts = []
    for row in data["accounts"]:
        if not isinstance(row, dict) or row.get("role") not in ROLES or not isinstance(row.get("active"), bool) \
                or not isinstance(row.get("username"), str) or not isinstance(row.get("password_hash"), str):
            raise AccountFileError("계정 행 형식이 틀렸습니다(username·role·active·password_hash)")
        accounts.append(Account(row["username"], row["role"], row["active"], row["password_hash"]))
    return tuple(accounts)


class AccountStore:
    """계정 파일 하나. 읽기는 (inode, mtime, 크기)가 바뀔 때만 다시 한다. 쓰기는 같은 폴더 임시 파일 → 교체(0600)라
    쓸 때마다 inode가 바뀐다: 비밀번호를 바꿔 크기가 같고 mtime 해상도가 거친 파일 시스템이어도 바뀐 것을 놓치지 않는다."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._lock = threading.Lock()
        self._stamp: tuple[int, int, int] | None = None
        self._accounts: tuple[Account, ...] = ()

    def accounts(self) -> tuple[Account, ...]:
        """파일이 없으면 빈 목록(아무도 로그인하지 못한다). 읽지 못하거나 형식이 틀리면 AccountFileError."""
        try:
            stat = self.path.stat()
        except FileNotFoundError:
            return ()
        except OSError as exc:  # 권한 없음 등
            raise AccountFileError(f"계정 파일을 읽지 못했습니다({type(exc).__name__})") from exc
        stamp = (stat.st_ino, stat.st_mtime_ns, stat.st_size)
        with self._lock:
            if stamp != self._stamp:
                self._accounts = _read_accounts(self.path)
                self._stamp = stamp
            return self._accounts

    def find(self, username: str) -> Account | None:
        return next((a for a in self.accounts() if _same_name(a.username, username)), None)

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
        rest = tuple(a for a in self.accounts() if not _same_name(a.username, account.username))
        self.save((*rest, account))


# ---------------------------------------------------------------- 세션


@dataclass(frozen=True)
class AuthUser:
    """요청을 보낸 로그인 사용자. 이름은 계정 파일의 표기 그대로다(검토자 이름으로 쓴다)."""

    username: str
    role: Role


@dataclass(frozen=True)
class _Session:
    username: str
    fingerprint: str
    created_at: float
    last_seen: float


def _token_key(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class SessionStore:
    """토큰의 SHA-256 → 세션. 시각은 주입된 시계(테스트는 가짜 시계)."""

    def __init__(self, settings: AuthSettings, clock: Clock) -> None:
        self._idle = settings.session_idle_minutes * 60
        self._absolute = settings.session_absolute_hours * 3600
        self._max = settings.max_sessions
        self._clock = clock
        self._lock = threading.Lock()
        self._sessions: OrderedDict[str, _Session] = OrderedDict()  # 오래 쓰지 않은 것이 앞

    @property
    def absolute_seconds(self) -> int:
        return self._absolute

    def issue(self, account: Account) -> str:
        """새 토큰. 로그인할 때마다 새로 만든다(세션 고정 공격 방지)."""
        token = secrets.token_urlsafe(_TOKEN_BYTES)
        now = self._clock()
        with self._lock:
            self._sessions[_token_key(token)] = _Session(account.username, hash_fingerprint(account.password_hash),
                                                         now, now)
            while len(self._sessions) > self._max:
                self._sessions.popitem(last=False)
        return token

    def touch(self, token: str) -> tuple[str, str] | None:
        """살아 있으면 (계정 이름, 해시 지문)을 돌려주고 마지막 사용 시각을 갱신한다. 만료됐으면 지우고 None."""
        key = _token_key(token)
        now = self._clock()
        with self._lock:
            found = self._sessions.get(key)
            if found is None:
                return None
            if now - found.last_seen > self._idle or now - found.created_at > self._absolute:
                del self._sessions[key]
                return None
            self._sessions[key] = replace(found, last_seen=now)
            self._sessions.move_to_end(key)
            return found.username, found.fingerprint

    def revoke(self, token: str) -> None:
        with self._lock:
            self._sessions.pop(_token_key(token), None)

    def __len__(self) -> int:
        return len(self._sessions)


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


class LoginFailed(Exception):
    """이름·비밀번호가 틀렸거나 계정이 꺼졌다. 어느 쪽인지 밖에 알리지 않는다."""


class LoginThrottled(Exception):
    def __init__(self, retry_after_seconds: int) -> None:
        super().__init__(f"로그인 시도가 너무 많다({retry_after_seconds}초 뒤)")
        self.retry_after_seconds = retry_after_seconds


class AuthService:
    """API가 쓰는 로그인 묶음. 앱 수명 주기(app.py)가 하나 만든다(프로세스 하나 전제)."""

    def __init__(self, settings: AuthSettings, users_file: Path, clock: Clock = time.monotonic) -> None:
        self.settings = settings
        self.accounts = AccountStore(users_file)
        self.sessions = SessionStore(settings, clock)
        self.throttle = LoginThrottle(settings.failure_window_seconds, settings.max_tracked_keys, clock)
        self._dummy_hash: str | None = None

    def _dummy(self) -> str:
        """없는 계정에도 같은 비용의 해시를 계산해 응답 시간으로 계정 유무가 드러나지 않게 한다."""
        if self._dummy_hash is None:
            self._dummy_hash = hash_password(secrets.token_urlsafe(16), self.settings.scrypt)
        return self._dummy_hash

    def _limits(self, username: str, client_ip: str) -> dict[str, int]:
        """잠금 키 → 상한. 이름 하나를 '어디서든' 5번에 잠그면 이름을 아는 사람이 일부러 틀려 관리자를 내쫓을 수 있다(보안 점검 11/10).
        그래서 (이름, 주소)는 낮게, 이름 전체(여러 주소로 나눠 시도)와 주소 전체(이름을 바꿔 가며 시도)는 높게 잡는다."""
        name = username.casefold()
        return {f"user-ip:{name}\n{client_ip}": self.settings.max_failures_per_user,
                f"user:{name}": self.settings.max_failures_per_account,
                f"ip:{client_ip}": self.settings.max_failures_per_ip}

    def check_throttle(self, username: str, client_ip: str) -> None:
        """잠겼으면 LoginThrottled. 해시 계산·로그인 게이트보다 먼저 부른다(잠긴 시도가 자원을 쓰지 않게).
        잠금이 꺼져 있으면(settings auth.lockout_enabled) 아무것도 하지 않는다."""
        if not self.settings.lockout_enabled:
            return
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
            if self.settings.lockout_enabled:  # 꺼져 있으면 실패를 세지 않는다(메모리도 쓰지 않는다)
                self.throttle.fail(*limits)
            raise LoginFailed
        pair_key, name_key, _ = limits
        self.throttle.clear(pair_key)
        self.throttle.clear(name_key)
        return AuthUser(account.username, account.role), self.sessions.issue(account)

    def current(self, token: str) -> AuthUser | None:
        """세션이 살아 있고 계정이 켜져 있으며 비밀번호가 그대로면 사용자. 역할은 지금 계정 파일의 값이다."""
        found = self.sessions.touch(token)
        if found is None:
            return None
        username, fingerprint = found
        account = self.accounts.find(username)
        if account is None or not account.active or hash_fingerprint(account.password_hash) != fingerprint:
            self.sessions.revoke(token)
            return None
        return AuthUser(account.username, account.role)

    def logout(self, token: str) -> None:
        self.sessions.revoke(token)
