"""`registry auth` 로그인 계정 관리(KAN-124). 공개 가입이 없으므로 계정은 관리자가 이 명령으로만 만든다.

계정 파일은 settings AUTH_USERS_FILE(기본 data/auth/users.json, git 밖, 0600)이다. 서버는 파일이 바뀌면 다시 읽으므로
켜 둔 채로 써도 된다: 끄거나(disable) 비밀번호를 바꾸면(passwd) 그 계정의 기존 세션은 다음 요청부터 401이다.
비밀번호는 화면에 보이지 않게 두 번 받는다. 스크립트용으로 --password-stdin(표준 입력 첫 줄)을 둔다. 출력에 해시를 싣지 않는다.
"""

from __future__ import annotations

import sys
from typing import Annotated, Any

import typer
from pydantic import TypeAdapter, ValidationError

from registry.auth import ROLES, Account, AccountFileError, AccountStore, hash_password
from registry.config import Settings, get_settings
from registry.contracts import AUTH_PASSWORD_MAX, Reviewer

auth_app = typer.Typer(no_args_is_help=True, help="로그인 계정(KAN-124). 공개 가입 없이 관리자가 만든다")

_USERNAME = TypeAdapter(Reviewer)
RoleOption = Annotated[str, typer.Option(help=f"역할: {', '.join(ROLES)}(admin만 온톨로지 제안 판단 가능)")]
PasswordStdin = Annotated[bool, typer.Option("--password-stdin", help="비밀번호를 표준 입력 첫 줄에서 읽는다(스크립트용)")]


def _die(message: str) -> Any:
    typer.echo(message, err=True)
    raise typer.Exit(1)


def _store(settings: Settings) -> AccountStore:
    return AccountStore(settings.auth_users_file())


def _username(name: str) -> str:
    """검토자 이름과 같은 검사(1~200자, 금지 문자, 예약어 auto·agent). 로그인 이름이 곧 검토자 이름이다."""
    try:
        return _USERNAME.validate_python(name)
    except ValidationError as exc:
        return _die(f"계정 이름으로 쓸 수 없습니다: {exc.errors()[0]['msg']}")


def _password(settings: Settings, from_stdin: bool) -> str:
    if from_stdin:
        password = sys.stdin.readline().rstrip("\r\n")
    else:
        password = typer.prompt("비밀번호", hide_input=True, confirmation_prompt="비밀번호 확인")
    if len(password) < settings.auth.password_min_length:
        _die(f"비밀번호는 {settings.auth.password_min_length}자 이상이어야 합니다")
    if len(password) > AUTH_PASSWORD_MAX:
        _die(f"비밀번호는 {AUTH_PASSWORD_MAX}자 이하여야 합니다")
    return password


def _existing(store: AccountStore, name: str) -> Account:
    try:
        found = store.find(name)
    except AccountFileError as exc:
        return _die(f"계정 파일을 읽지 못했습니다({store.path}): {exc}")
    return found if found is not None else _die(f"계정이 없습니다: {name}")


@auth_app.command("add-user")
def add_user(name: str, role: RoleOption = "reviewer", password_stdin: PasswordStdin = False) -> None:
    """계정을 만든다. 이름은 승인·반려 기록에 검토자 이름으로 남는다."""
    settings = get_settings()
    if role not in ROLES:
        _die(f"역할은 {', '.join(ROLES)} 중 하나입니다")
    username = _username(name)
    store = _store(settings)
    try:
        if store.find(username) is not None:
            _die(f"이미 있는 계정입니다(대소문자 무시): {username}")
    except AccountFileError as exc:
        _die(f"계정 파일을 읽지 못했습니다({store.path}): {exc}")
    password = _password(settings, password_stdin)
    store.upsert(Account(username, role, True, hash_password(password, settings.auth.scrypt)))  # type: ignore[arg-type]
    typer.echo(f"계정을 만들었습니다: {username} ({role}) → {store.path}")


@auth_app.command("passwd")
def passwd(name: str, password_stdin: PasswordStdin = False) -> None:
    """비밀번호를 바꾼다. 그 계정의 기존 세션은 다음 요청부터 끊긴다."""
    settings = get_settings()
    store = _store(settings)
    account = _existing(store, name)
    password = _password(settings, password_stdin)
    store.upsert(Account(account.username, account.role, account.active, hash_password(password, settings.auth.scrypt)))
    typer.echo(f"비밀번호를 바꿨습니다: {account.username}")


def _set_active(name: str, active: bool) -> None:
    store = _store(get_settings())
    account = _existing(store, name)
    store.upsert(Account(account.username, account.role, active, account.password_hash))
    typer.echo(f"{'켰습니다' if active else '껐습니다'}: {account.username}")


@auth_app.command("disable")
def disable(name: str) -> None:
    """계정을 끈다(지우지 않는다). 그 계정의 기존 세션은 다음 요청부터 끊긴다."""
    _set_active(name, False)


@auth_app.command("enable")
def enable(name: str) -> None:
    """끈 계정을 다시 켠다."""
    _set_active(name, True)


@auth_app.command("list")
def list_users() -> None:
    """계정 목록(이름·역할·사용 여부). 해시는 보이지 않는다."""
    store = _store(get_settings())
    try:
        accounts = store.accounts()
    except AccountFileError as exc:
        _die(f"계정 파일을 읽지 못했습니다({store.path}): {exc}")
    if not accounts:
        typer.echo(f"계정이 없습니다({store.path}). registry auth add-user 이름 으로 만듭니다")
    for account in accounts:
        typer.echo(f"{account.username}\t{account.role}\t{'사용' if account.active else '꺼짐'}")
