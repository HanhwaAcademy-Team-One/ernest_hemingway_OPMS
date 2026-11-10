"""로그인 핵심(registry/auth.py·stores/auth_store.py, KAN-124): 해시, 계정 원천(운영 DB·파일), 세션(운영 DB), 시도 제한.
시각은 가짜 시계로 정한다. 운영 DB는 테스트마다 새 메모리 SQLite다."""

from __future__ import annotations

import json
import stat
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from sqlalchemy import select

from registry.auth import (
    Account, AccountFileError, AccountSource, AuthService, FileAccountStore, LoginFailed, LoginThrottled, hash_password,
    verify_password,
)
from registry.cli_auth import import_accounts
from registry.config import AuthSettings, ScryptSettings, load_settings
from registry.stores.auth_store import SqlAccountStore, SqlSessionStore
from registry.stores.ops_repo import AuthSessionRow, SqlOpsRepo
from tests.conftest import TEST_ENV

FAST = ScryptSettings(n=1024, r=8, p=1)  # 테스트 속도용. 운영 값(settings.yaml)은 test_operating_values가 본다
PASSWORD = "correct-horse-battery"


class Clock:
    def __init__(self) -> None:
        self.now = 1_800_000_000.0

    def __call__(self) -> float:
        return self.now


# 운영 값은 시도 제한을 사실상 끈다(11/11, settings.yaml). 잠금 장치 자체는 남아 있으므로 시험은 예전 운영 값으로 그 동작을 본다
LOCK_LIMITS = {"max_failures_per_user": 5, "max_failures_per_account": 50, "max_failures_per_ip": 30}


def auth_settings(**changes: object) -> AuthSettings:
    base = load_settings(environ=TEST_ENV, dotenv_path=None).auth
    return base.model_copy(update={"scrypt": FAST, **LOCK_LIMITS, **changes})


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def ops() -> Iterator[SqlOpsRepo]:
    repo = SqlOpsRepo("sqlite://")
    yield repo
    repo.close()


Make = Callable[..., AuthService]


@pytest.fixture(params=["db", "file"])
def make(request: pytest.FixtureRequest, ops: SqlOpsRepo, tmp_path: Path, clock: Clock) -> Make:
    """계정 원천 둘(운영 DB 표·계정 파일)로 같은 시험을 돌린다. 세션은 늘 운영 DB다."""

    def build(**changes: object) -> AuthService:
        settings = auth_settings(**changes)
        accounts: AccountSource = (SqlAccountStore(ops, clock=clock) if request.param == "db"
                                   else FileAccountStore(tmp_path / "auth" / "users.json"))
        accounts.upsert(Account("장혁", "admin", True, hash_password(PASSWORD, FAST)))
        accounts.upsert(Account("kim", "reviewer", True, hash_password(PASSWORD, FAST)))
        return AuthService(settings, accounts, SqlSessionStore(ops, settings, clock=clock), throttle_clock=clock)

    return build


@pytest.fixture
def service(make: Make) -> AuthService:
    return make()


def test_operating_values_follow_owasp_scrypt_and_cookie_prefix() -> None:
    conf = load_settings(environ=TEST_ENV, dotenv_path=None).auth
    assert (conf.scrypt.n, conf.scrypt.r, conf.scrypt.p) == (2 ** 17, 8, 1)
    assert conf.cookie_name.startswith("__Host-")
    # 시도 횟수 제한은 끈다(11/11 사용자 결정): 동시 로그인 계산 수 × 구간으로도 닿을 수 없는 값이다
    reachable = conf.max_concurrent_logins * conf.failure_window_seconds * 10  # 한 계산 0.1초를 넉넉히 잡은 구간 안 최대 시도
    assert min(conf.max_failures_per_user, conf.max_failures_per_account, conf.max_failures_per_ip) > reachable
    assert conf.session_touch_seconds < conf.session_idle_minutes * 60


def test_scrypt_n_must_be_a_power_of_two() -> None:
    with pytest.raises(ValueError, match="2의 거듭제곱"):
        ScryptSettings(n=1000, r=8, p=1)


def test_touch_interval_must_be_shorter_than_the_idle_timeout() -> None:
    base = load_settings(environ=TEST_ENV, dotenv_path=None).auth.model_dump()
    with pytest.raises(ValueError, match="session_touch_seconds"):
        AuthSettings.model_validate({**base, "session_touch_seconds": base["session_idle_minutes"] * 60})


def test_hash_carries_its_parameters_and_a_fresh_salt() -> None:
    first, second = hash_password(PASSWORD, FAST), hash_password(PASSWORD, FAST)
    assert first.startswith("scrypt$1024$8$1$") and first != second
    assert verify_password(PASSWORD, first) and verify_password(PASSWORD, second)
    assert not verify_password(PASSWORD + "x", first)


@pytest.mark.parametrize("broken", ["", "plain", "md5$1$2$3$4$5", "scrypt$x$8$1$aa$bb", "scrypt$1024$8$1$!!$??"])
def test_broken_hashes_never_verify(broken: str) -> None:
    assert verify_password(PASSWORD, broken) is False


# ---------------------------------------------------------------- 계정 원천


def test_account_file_is_private_and_reloaded_when_changed(tmp_path: Path) -> None:
    store = FileAccountStore(tmp_path / "auth" / "users.json")
    assert store.accounts() == ()  # 파일이 없으면 아무도 없다
    store.upsert(Account("Lee", "reviewer", True, "h1"))
    assert stat.S_IMODE(store.path.stat().st_mode) == 0o600
    assert store.find("lee") is not None  # 대소문자 무시
    other = FileAccountStore(store.path)  # 다른 프로세스(CLI)가 쓴다
    other.upsert(Account("LEE", "admin", False, "h2"))
    found = store.find("Lee")
    assert found is not None and (found.username, found.role, found.active) == ("LEE", "admin", False)
    assert len(store.accounts()) == 1


def test_db_accounts_are_unique_ignoring_case_and_keep_the_latest_spelling(ops: SqlOpsRepo, clock: Clock) -> None:
    store = SqlAccountStore(ops, clock=clock)
    assert store.accounts() == ()
    store.upsert(Account("Lee", "reviewer", True, "h1"))
    other = SqlAccountStore(ops, clock=clock)  # 다른 프로세스(CLI)가 쓴다
    other.upsert(Account("LEE", "admin", False, "h2"))
    found = store.find("lee")
    assert found is not None and (found.username, found.role, found.active, found.password_hash) == ("LEE", "admin", False, "h2")
    assert len(store.accounts()) == 1


@pytest.mark.parametrize("text", ["[]", '{"version": 2, "accounts": []}', '{"version": 1, "accounts": [{"username": "a"}]}',
                                  '{"version": 1, "accounts": [{"username": "a", "role": "root", "active": true, '
                                  '"password_hash": "h"}]}'])
def test_malformed_account_file_is_an_error(tmp_path: Path, text: str) -> None:
    path = tmp_path / "users.json"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(AccountFileError):
        FileAccountStore(path).accounts()


def test_account_file_is_json_without_passwords(tmp_path: Path) -> None:
    store = FileAccountStore(tmp_path / "users.json")
    store.upsert(Account("kim", "reviewer", True, hash_password(PASSWORD, FAST)))
    data = json.loads(store.path.read_text(encoding="utf-8"))
    assert PASSWORD not in json.dumps(data)
    assert {row["username"] for row in data["accounts"]} == {"kim"}


def test_import_moves_file_accounts_into_the_db_once(ops: SqlOpsRepo, tmp_path: Path, clock: Clock) -> None:
    source = FileAccountStore(tmp_path / "users.json")
    source.upsert(Account("장혁", "admin", True, hash_password(PASSWORD, FAST)))
    source.upsert(Account("kim", "reviewer", False, "h-kim"))
    target = SqlAccountStore(ops, clock=clock)
    target.upsert(Account("KIM", "admin", True, "already-there"))
    assert import_accounts(source, target, apply=False) == (["장혁"], ["kim"])
    assert target.find("장혁") is None  # 확인만 했다
    assert import_accounts(source, target, apply=True) == (["장혁"], ["kim"])
    moved = target.find("장혁")
    assert moved is not None and verify_password(PASSWORD, moved.password_hash)  # 해시를 그대로 옮겨 비밀번호가 같다
    kept = target.find("kim")
    assert kept is not None and kept.password_hash == "already-there"  # 있는 계정은 덮어쓰지 않는다
    assert import_accounts(source, target, apply=True) == ([], ["장혁", "kim"])


# ---------------------------------------------------------------- 로그인·세션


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


def test_last_use_is_written_at_most_once_per_touch_interval(service: AuthService, clock: Clock) -> None:
    """요청마다 운영 DB에 쓰지 않는다. 그래서 유휴 만료는 최대 touch 간격만큼 일찍(마지막으로 쓴 시각 기준) 걸린다."""
    idle, touch = service.settings.session_idle_minutes * 60, service.settings.session_touch_seconds
    _, token = service.login("kim", PASSWORD, "10.0.0.1")
    clock.now += touch - 1
    assert service.current(token) is not None  # 이 사용은 기록하지 않았다
    clock.now += idle - touch + 2
    assert service.current(token) is None  # 로그인 시각 기준으로 유휴 시간이 지났다


def test_sessions_survive_a_server_restart(service: AuthService, ops: SqlOpsRepo, clock: Clock) -> None:
    _, token = service.login("kim", PASSWORD, "10.0.0.1")
    restarted = AuthService(service.settings, service.accounts, SqlSessionStore(ops, service.settings, clock=clock))
    user = restarted.current(token)
    assert user is not None and user.username == "kim"


def test_logout_revokes_only_that_session(service: AuthService) -> None:
    _, first = service.login("kim", PASSWORD, "10.0.0.1")
    _, second = service.login("kim", PASSWORD, "10.0.0.2")
    service.logout(first)
    assert service.current(first) is None and service.current(second) is not None


def test_revoking_an_account_ends_all_its_sessions_only(service: AuthService) -> None:
    kim = [service.login("kim", PASSWORD, f"10.0.0.{n}")[1] for n in range(3)]
    _, admin = service.login("장혁", PASSWORD, "10.0.0.9")
    assert service.sessions.revoke_account("KIM") == 3
    assert all(service.current(t) is None for t in kim) and service.current(admin) is not None


def test_sessions_are_capped_per_account_dropping_the_least_recently_used(make: Make, clock: Clock) -> None:
    svc = make(max_sessions_per_account=2, session_touch_seconds=1)
    tokens = [svc.login("kim", PASSWORD, "10.0.0.1")[1] for _ in range(2)]
    _, admin = svc.login("장혁", PASSWORD, "10.0.0.1")
    clock.now += 2
    assert svc.current(tokens[0]) is not None  # 첫 세션을 방금 썼다
    third = svc.login("kim", PASSWORD, "10.0.0.1")[1]
    assert len(svc.sessions) == 3  # kim 둘 + 관리자 하나(다른 계정은 밀려나지 않는다)
    assert svc.current(tokens[1]) is None and svc.current(tokens[0]) and svc.current(third) and svc.current(admin)


def test_expired_sessions_are_purged_on_the_next_login(service: AuthService, clock: Clock) -> None:
    for n in range(3):
        service.login("kim", PASSWORD, f"10.0.0.{n}")
    clock.now += service.settings.session_absolute_hours * 3600 + 1
    service.login("장혁", PASSWORD, "10.0.0.9")
    assert len(service.sessions) == 1


def test_sessions_store_only_a_hash_of_the_token(service: AuthService, ops: SqlOpsRepo) -> None:
    _, token = service.login("kim", PASSWORD, "10.0.0.1")
    with ops.read_session() as s:
        rows = s.scalars(select(AuthSessionRow)).all()
    assert len(rows) == 1 and rows[0].token_hash != token and token not in rows[0].token_hash


# ---------------------------------------------------------------- 시도 제한


def test_operating_settings_never_lock_anyone_out(ops: SqlOpsRepo, clock: Clock) -> None:
    """11/11 사용자 결정: 운영 값으로는 예전 상한(5·50·30)을 넘게 틀려도 잠기지 않는다(같은 주소·같은 이름·이름을 바꿔 가며)."""
    settings = load_settings(environ=TEST_ENV, dotenv_path=None).auth.model_copy(update={"scrypt": FAST})
    accounts = SqlAccountStore(ops, clock=clock)
    accounts.upsert(Account("kim", "reviewer", True, hash_password(PASSWORD, FAST)))
    svc = AuthService(settings, accounts, SqlSessionStore(ops, settings, clock=clock), throttle_clock=clock)
    for n in range(60):
        with pytest.raises(LoginFailed):
            svc.login("kim" if n % 2 else f"nobody{n}", "wrong-password!", "10.0.0.1")
    user, _ = svc.login("kim", PASSWORD, "10.0.0.1")
    assert user.username == "kim"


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


def test_attempts_spread_over_many_addresses_still_hit_the_account_limit(make: Make) -> None:
    svc = make(max_failures_per_user=2, max_failures_per_account=4)
    for n in range(4):  # 주소마다 한 번씩 틀린다(주소별 상한 2에는 닿지 않는다)
        with pytest.raises(LoginFailed):
            svc.login("kim", "wrong-password!", f"198.51.100.{n}")
    with pytest.raises(LoginThrottled):
        svc.login("kim", PASSWORD, "10.0.0.1")


def test_ip_lock_is_looser_than_the_user_lock(make: Make) -> None:
    svc = make(max_failures_per_user=2, max_failures_per_ip=3)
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


def test_tracked_failure_keys_are_capped(make: Make) -> None:
    svc = make(max_tracked_keys=4)
    for n in range(10):
        with pytest.raises(LoginFailed):
            svc.login(f"user{n}", "wrong-password!", f"10.0.0.{n}")
    assert len(svc.throttle._failures) == 4
