"""로그인 핵심(registry/auth.py, KAN-124): 해시, 계정 파일, 세션 만료, 시도 제한. 시각은 가짜 시계로 정한다."""

from __future__ import annotations

import json
import os
import stat
from pathlib import Path

import pytest

from registry.auth import (
    Account, AccountFileError, AccountStore, AuthService, LoginFailed, LoginThrottled, hash_password, verify_password,
)
from registry.config import AuthSettings, ScryptSettings, load_settings
from tests.conftest import TEST_ENV

FAST = ScryptSettings(n=1024, r=8, p=1)  # 테스트 속도용. 운영 값(settings.yaml)은 test_operating_values가 본다
PASSWORD = "correct-horse-battery"


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def auth_settings(**changes: object) -> AuthSettings:
    """시험용 인증 설정. 잠금 장치를 보는 시험이 많아 잠금은 켠 채로 준다(운영 값은 꺼짐, test_operating_lockout_is_off)."""
    base = load_settings(environ=TEST_ENV, dotenv_path=None).auth
    return base.model_copy(update={"scrypt": FAST, "lockout_enabled": True, **changes})


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def service(tmp_path: Path, clock: Clock) -> AuthService:
    svc = AuthService(auth_settings(), tmp_path / "auth" / "users.json", clock=clock)
    svc.accounts.upsert(Account("장혁", "admin", True, hash_password(PASSWORD, FAST)))
    svc.accounts.upsert(Account("kim", "reviewer", True, hash_password(PASSWORD, FAST)))
    return svc


def test_operating_values_follow_owasp_scrypt_and_cookie_prefix() -> None:
    conf = load_settings(environ=TEST_ENV, dotenv_path=None).auth
    assert (conf.scrypt.n, conf.scrypt.r, conf.scrypt.p) == (2 ** 17, 8, 1)
    assert conf.cookie_name.startswith("__Host-")
    assert conf.max_failures_per_ip > conf.max_failures_per_user  # 회사망 한 주소에 여럿이 있다


def test_scrypt_n_must_be_a_power_of_two() -> None:
    with pytest.raises(ValueError, match="2의 거듭제곱"):
        ScryptSettings(n=1000, r=8, p=1)


def test_hash_carries_its_parameters_and_a_fresh_salt() -> None:
    first, second = hash_password(PASSWORD, FAST), hash_password(PASSWORD, FAST)
    assert first.startswith("scrypt$1024$8$1$") and first != second
    assert verify_password(PASSWORD, first) and verify_password(PASSWORD, second)
    assert not verify_password(PASSWORD + "x", first)


@pytest.mark.parametrize("broken", ["", "plain", "md5$1$2$3$4$5", "scrypt$x$8$1$aa$bb", "scrypt$1024$8$1$!!$??"])
def test_broken_hashes_never_verify(broken: str) -> None:
    assert verify_password(PASSWORD, broken) is False


def test_account_file_is_private_and_reloaded_when_changed(tmp_path: Path) -> None:
    store = AccountStore(tmp_path / "auth" / "users.json")
    assert store.accounts() == ()  # 파일이 없으면 아무도 없다
    store.upsert(Account("Lee", "reviewer", True, "h1"))
    if os.name != "nt":  # Windows에는 POSIX 권한이 없다(st_mode는 읽기 전용 비트만 반영해 0o666이다)
        assert stat.S_IMODE(store.path.stat().st_mode) == 0o600
    assert store.find("lee") is not None  # 대소문자 무시
    other = AccountStore(store.path)  # 다른 프로세스(CLI)가 쓴다
    other.upsert(Account("LEE", "admin", False, "h2"))
    found = store.find("Lee")
    assert found is not None and (found.username, found.role, found.active) == ("LEE", "admin", False)
    assert len(store.accounts()) == 1


@pytest.mark.parametrize("text", ["[]", '{"version": 2, "accounts": []}', '{"version": 1, "accounts": [{"username": "a"}]}',
                                  '{"version": 1, "accounts": [{"username": "a", "role": "root", "active": true, '
                                  '"password_hash": "h"}]}'])
def test_malformed_account_file_is_an_error(tmp_path: Path, text: str) -> None:
    path = tmp_path / "users.json"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(AccountFileError):
        AccountStore(path).accounts()


@pytest.mark.parametrize("data", [b"{broken", b"", b"\xff\xfe\x00", b"null"])
def test_account_file_that_is_not_json_is_the_same_error(tmp_path: Path, data: bytes) -> None:
    """보안 점검 11/11: JSON·UTF-8이 아닌 파일도 AccountFileError 하나다. 다른 예외로 새면 서버 시작이 멈추고 요청이 500이 된다."""
    path = tmp_path / "users.json"
    path.write_bytes(data)
    with pytest.raises(AccountFileError):
        AccountStore(path).accounts()


def test_account_file_that_cannot_be_read_is_the_same_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """권한이 없어 읽지 못해도(다른 사용자·sudo로 만든 파일) 같은 오류다. 메시지에 파일 내용(해시)을 싣지 않는다."""
    store = AccountStore(tmp_path / "users.json")
    store.upsert(Account("kim", "reviewer", True, "secret-hash"))

    def denied(self: Path, *args: object, **kwargs: object) -> str:
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(Path, "read_text", denied)
    with pytest.raises(AccountFileError) as caught:
        AccountStore(store.path).accounts()
    assert "secret-hash" not in str(caught.value)


def test_broken_account_file_recovers_when_it_is_fixed(service: AuthService) -> None:
    """깨진 동안은 아무도 통과하지 못하고(닫힌 쪽), 파일을 고치면 서버를 다시 켜지 않아도 돌아온다."""
    _, token = service.login("kim", PASSWORD, "10.0.0.1")
    good = service.accounts.path.read_bytes()
    service.accounts.path.write_bytes(b"{broken")
    with pytest.raises(AccountFileError):
        service.current(token)
    with pytest.raises(AccountFileError):
        service.login("kim", PASSWORD, "10.0.0.1")
    service.accounts.path.write_bytes(good)
    user = service.current(token)
    assert user is not None and user.username == "kim"


def test_login_issues_a_new_token_each_time(service: AuthService) -> None:
    user, token = service.login("장혁", PASSWORD, "10.0.0.1")
    _, again = service.login("장혁", PASSWORD, "10.0.0.1")
    assert (user.username, user.role) == ("장혁", "admin") and token != again
    assert service.current(token) == service.current(again) == user


def test_login_uses_the_stored_spelling_of_the_name(service: AuthService) -> None:
    user, _ = service.login("KIM", PASSWORD, "10.0.0.1")
    assert user.username == "kim"


@pytest.mark.parametrize(("name", "password"), [("장혁", "wrong-password!"), ("nobody", PASSWORD)])
def test_wrong_password_and_unknown_user_fail_the_same_way(service: AuthService, name: str, password: str) -> None:
    with pytest.raises(LoginFailed):
        service.login(name, password, "10.0.0.1")


def test_disabled_account_cannot_log_in_and_loses_its_sessions(service: AuthService) -> None:
    _, token = service.login("kim", PASSWORD, "10.0.0.1")
    account = service.accounts.find("kim")
    assert account is not None
    service.accounts.upsert(Account(account.username, account.role, False, account.password_hash))
    assert service.current(token) is None
    with pytest.raises(LoginFailed):
        service.login("kim", PASSWORD, "10.0.0.1")


def test_password_change_ends_existing_sessions(service: AuthService) -> None:
    _, token = service.login("kim", PASSWORD, "10.0.0.1")
    service.accounts.upsert(Account("kim", "reviewer", True, hash_password("another-password", FAST)))
    assert service.current(token) is None
    assert service.current(service.login("kim", "another-password", "10.0.0.1")[1]) is not None


def test_role_change_applies_to_live_sessions(service: AuthService) -> None:
    _, token = service.login("kim", PASSWORD, "10.0.0.1")
    account = service.accounts.find("kim")
    assert account is not None
    service.accounts.upsert(Account("kim", "admin", True, account.password_hash))
    user = service.current(token)
    assert user is not None and user.role == "admin"


def test_idle_and_absolute_expiry(service: AuthService, clock: Clock) -> None:
    idle = service.settings.session_idle_minutes * 60
    _, token = service.login("kim", PASSWORD, "10.0.0.1")
    clock.now += idle  # 경계: 딱 그만큼은 아직 살아 있다
    assert service.current(token) is not None
    clock.now += idle + 1
    assert service.current(token) is None
    _, busy = service.login("kim", PASSWORD, "10.0.0.1")
    for _ in range(service.settings.session_absolute_hours * 60 // service.settings.session_idle_minutes):
        clock.now += idle - 1  # 계속 쓰더라도
        service.current(busy)
    clock.now += idle - 1
    assert service.current(busy) is None  # 절대 만료


def test_logout_revokes_only_that_session(service: AuthService) -> None:
    _, first = service.login("kim", PASSWORD, "10.0.0.1")
    _, second = service.login("kim", PASSWORD, "10.0.0.2")
    service.logout(first)
    assert service.current(first) is None and service.current(second) is not None


def test_session_count_is_capped_dropping_the_least_recently_used(tmp_path: Path, clock: Clock) -> None:
    svc = AuthService(auth_settings(max_sessions=2), tmp_path / "users.json", clock=clock)
    svc.accounts.upsert(Account("kim", "reviewer", True, hash_password(PASSWORD, FAST)))
    tokens = [svc.login("kim", PASSWORD, "10.0.0.1")[1] for _ in range(2)]
    clock.now += 1
    assert svc.current(tokens[0]) is not None  # 첫 세션을 방금 썼다
    third = svc.login("kim", PASSWORD, "10.0.0.1")[1]
    assert len(svc.sessions) == 2
    assert svc.current(tokens[1]) is None and svc.current(tokens[0]) and svc.current(third)


def test_user_lock_applies_before_hashing_and_lifts_after_the_window(service: AuthService, clock: Clock) -> None:
    limit = service.settings.max_failures_per_user
    for _ in range(limit):
        with pytest.raises(LoginFailed):
            service.login("kim", "wrong-password!", "10.0.0.1")
    with pytest.raises(LoginThrottled) as locked:
        service.login("kim", PASSWORD, "10.0.0.1")  # 맞는 비밀번호여도 그 주소에서 그 이름은 잠겼다
    assert 0 < locked.value.retry_after_seconds <= service.settings.failure_window_seconds + 1
    assert service.login("장혁", PASSWORD, "10.0.0.1")  # 다른 이름은 그대로
    clock.now += service.settings.failure_window_seconds
    assert service.login("kim", PASSWORD, "10.0.0.1")


def test_someone_who_knows_the_admin_name_cannot_lock_the_admin_out(service: AuthService) -> None:
    """보안 점검 11/10: 이름만으로 잠그면 이름을 아는 사람이 일부러 틀려 발표 중 관리자를 내쫓을 수 있다."""
    for _ in range(service.settings.max_failures_per_user):
        with pytest.raises(LoginFailed):
            service.login("장혁", "wrong-password!", "203.0.113.7")  # 공격자 주소
    with pytest.raises(LoginThrottled):
        service.login("장혁", PASSWORD, "203.0.113.7")
    assert service.login("장혁", PASSWORD, "10.0.0.1")  # 관리자 자리는 그대로 로그인한다


def test_attempts_spread_over_many_addresses_still_hit_the_account_limit(tmp_path: Path, clock: Clock) -> None:
    svc = AuthService(auth_settings(max_failures_per_user=2, max_failures_per_account=4), tmp_path / "u.json", clock=clock)
    svc.accounts.upsert(Account("kim", "reviewer", True, hash_password(PASSWORD, FAST)))
    for n in range(4):  # 주소마다 한 번씩 틀린다(주소별 상한 2에는 닿지 않는다)
        with pytest.raises(LoginFailed):
            svc.login("kim", "wrong-password!", f"198.51.100.{n}")
    with pytest.raises(LoginThrottled):
        svc.login("kim", PASSWORD, "10.0.0.1")


def test_ip_lock_is_looser_than_the_user_lock(tmp_path: Path, clock: Clock) -> None:
    svc = AuthService(auth_settings(max_failures_per_user=2, max_failures_per_ip=3), tmp_path / "u.json", clock=clock)
    svc.accounts.upsert(Account("kim", "reviewer", True, hash_password(PASSWORD, FAST)))
    for name in ("a", "b", "c"):  # 이름을 바꿔 가며 같은 주소에서 틀린다
        with pytest.raises(LoginFailed):
            svc.login(name, "wrong-password!", "10.0.0.1")
    with pytest.raises(LoginThrottled):
        svc.login("kim", PASSWORD, "10.0.0.1")
    assert svc.login("kim", PASSWORD, "10.0.0.2")


def test_success_clears_the_user_failures(service: AuthService) -> None:
    for _ in range(service.settings.max_failures_per_user - 1):
        with pytest.raises(LoginFailed):
            service.login("kim", "wrong-password!", "10.0.0.1")
    service.login("kim", PASSWORD, "10.0.0.1")
    with pytest.raises(LoginFailed):
        service.login("kim", "wrong-password!", "10.0.0.1")  # 다시 처음부터 센다(잠기지 않는다)


def test_tracked_failure_keys_are_capped(tmp_path: Path, clock: Clock) -> None:
    svc = AuthService(auth_settings(max_tracked_keys=4), tmp_path / "u.json", clock=clock)
    for n in range(10):
        with pytest.raises(LoginFailed):
            svc.login(f"user{n}", "wrong-password!", f"10.0.0.{n}")
    assert len(svc.throttle._failures) == 4


def test_account_file_is_json_without_passwords(service: AuthService) -> None:
    data = json.loads(service.accounts.path.read_text(encoding="utf-8"))
    assert PASSWORD not in json.dumps(data)
    assert {row["username"] for row in data["accounts"]} == {"장혁", "kim"}


def test_operating_lockout_is_off(tmp_path: Path, clock: Clock) -> None:
    """11/11 사용자 결정: 운영 값은 잠금 꺼짐. 몇 번을 틀려도 잠기지 않고 맞는 비밀번호로 바로 들어간다."""
    assert load_settings(environ=TEST_ENV, dotenv_path=None).auth.lockout_enabled is False
    svc = AuthService(auth_settings(lockout_enabled=False), tmp_path / "u.json", clock=clock)
    svc.accounts.upsert(Account("kim", "reviewer", True, hash_password(PASSWORD, FAST)))
    for _ in range(60):
        with pytest.raises(LoginFailed):
            svc.login("kim", "wrong-password-x", "198.51.100.1")
    svc.check_throttle("kim", "198.51.100.1")  # 잠기지 않았다
    assert svc.login("kim", PASSWORD, "198.51.100.1")[0].username == "kim"
