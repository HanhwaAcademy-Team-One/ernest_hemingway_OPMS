"""`registry auth` 로그인 계정 관리(KAN-124). 공개 가입이 없으므로 계정은 관리자가 이 명령으로만 만든다.

계정 원천은 서버와 같은 context.account_source가 고른다: 운영 백엔드는 운영 DB 표 auth_account(DATABASE_URL),
데모 백엔드(REGISTRY_BACKEND=gold)는 계정 파일 AUTH_USERS_FILE(기본 data/auth/users.json, git 밖, 0600)이다.
서버를 켠 채로 써도 된다. 비밀번호를 바꾸거나(passwd) 계정을 끄면(disable) 그 계정의 기존 세션은 다음 요청부터 401이다
(운영 DB면 세션 행도 지운다). 비밀번호는 화면에 보이지 않게 두 번 받는다. 스크립트용으로 --password-stdin(표준 입력 첫 줄)을 둔다.
출력에 해시를 싣지 않는다. 예전 계정 파일을 운영 DB로 옮기는 것은 import-file이다(--apply 없이 먼저 확인).
"""

from __future__ import annotations

import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any

import typer
from pydantic import TypeAdapter, ValidationError

from registry.auth import ROLES, Account, AccountFileError, AccountSource, FileAccountStore, account_key, hash_password
from registry.config import Settings, get_settings
from registry.context import GOLD_BACKEND, account_source, ops_repo
from registry.contracts import AUTH_PASSWORD_MAX, Reviewer
from registry.stores.auth_store import SqlSessionStore

auth_app = typer.Typer(no_args_is_help=True, help="로그인 계정(KAN-124). 공개 가입 없이 관리자가 만든다")

_USERNAME = TypeAdapter(Reviewer)
RoleOption = Annotated[str, typer.Option(help=f"역할: {', '.join(ROLES)}(admin만 온톨로지 제안 판단 가능)")]
PasswordStdin = Annotated[bool, typer.Option("--password-stdin", help="비밀번호를 표준 입력 첫 줄에서 읽는다(스크립트용)")]


def _die(message: str) -> Any:
    typer.echo(message, err=True)
    raise typer.Exit(1)


@dataclass(frozen=True)
class _Accounts:
    """명령 하나가 쓰는 계정 원천과(운영 DB면) 세션 저장소."""

    source: AccountSource
    sessions: SqlSessionStore | None
    settings: Settings


@contextmanager
def _open(settings: Settings | None = None) -> Iterator[_Accounts]:
    settings = settings or get_settings()
    if settings.REGISTRY_BACKEND == GOLD_BACKEND:
        yield _Accounts(account_source(settings, None), None, settings)
        return
    ops = ops_repo(settings)
    try:
        yield _Accounts(account_source(settings, ops), SqlSessionStore(ops, settings.auth, clock=time.time), settings)
    finally:
        ops.close()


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


def _find(store: AccountSource, name: str) -> Account | None:
    try:
        return store.find(name)
    except AccountFileError as exc:
        return _die(f"계정 원천을 읽지 못했습니다({store.describe()}): {exc}")


def _existing(store: AccountSource, name: str) -> Account:
    found = _find(store, name)
    return found if found is not None else _die(f"계정이 없습니다: {name}")


def _revoke(acc: _Accounts, username: str) -> None:
    """운영 DB면 그 계정의 세션을 지운다(계정 파일이면 세션의 해시 지문 검사가 끊는다)."""
    if acc.sessions is not None:
        count = acc.sessions.revoke_account(username)
        if count:
            typer.echo(f"기존 세션 {count}개를 끊었습니다")


@auth_app.command("add-user")
def add_user(name: str, role: RoleOption = "reviewer", password_stdin: PasswordStdin = False) -> None:
    """계정을 만든다. 이름은 승인·반려 기록에 검토자 이름으로 남는다."""
    if role not in ROLES:
        _die(f"역할은 {', '.join(ROLES)} 중 하나입니다")
    username = _username(name)
    with _open() as acc:
        if _find(acc.source, username) is not None:
            _die(f"이미 있는 계정입니다(대소문자 무시): {username}")
        password = _password(acc.settings, password_stdin)
        acc.source.upsert(Account(username, role, True, hash_password(password, acc.settings.auth.scrypt)))  # type: ignore[arg-type]
        typer.echo(f"계정을 만들었습니다: {username} ({role}) → {acc.source.describe()}")


@auth_app.command("passwd")
def passwd(name: str, password_stdin: PasswordStdin = False) -> None:
    """비밀번호를 바꾼다. 그 계정의 기존 세션은 끊긴다."""
    with _open() as acc:
        account = _existing(acc.source, name)
        password = _password(acc.settings, password_stdin)
        acc.source.upsert(Account(account.username, account.role, account.active,
                                  hash_password(password, acc.settings.auth.scrypt)))
        _revoke(acc, account.username)
        typer.echo(f"비밀번호를 바꿨습니다: {account.username}")


def _set_active(name: str, active: bool) -> None:
    with _open() as acc:
        account = _existing(acc.source, name)
        acc.source.upsert(Account(account.username, account.role, active, account.password_hash))
        if not active:
            _revoke(acc, account.username)
        typer.echo(f"{'켰습니다' if active else '껐습니다'}: {account.username}")


@auth_app.command("disable")
def disable(name: str) -> None:
    """계정을 끈다(지우지 않는다). 그 계정의 기존 세션은 끊긴다."""
    _set_active(name, False)


@auth_app.command("enable")
def enable(name: str) -> None:
    """끈 계정을 다시 켠다."""
    _set_active(name, True)


@auth_app.command("list")
def list_users() -> None:
    """계정 목록(이름·역할·사용 여부). 해시는 보이지 않는다."""
    with _open() as acc:
        try:
            accounts = acc.source.accounts()
        except AccountFileError as exc:
            _die(f"계정 원천을 읽지 못했습니다({acc.source.describe()}): {exc}")
        if not accounts:
            typer.echo(f"계정이 없습니다({acc.source.describe()}). registry auth add-user 이름 으로 만듭니다")
        for account in accounts:
            typer.echo(f"{account.username}\t{account.role}\t{'사용' if account.active else '꺼짐'}")


FileArg = Annotated[Path | None, typer.Argument(help="옮길 계정 파일(기본 settings AUTH_USERS_FILE)")]
ApplyOption = Annotated[bool, typer.Option("--apply", help="실제로 옮긴다(없으면 무엇을 옮길지만 보인다)")]


def import_accounts(source: FileAccountStore, target: AccountSource, *, apply: bool) -> tuple[list[str], list[str]]:
    """계정 파일의 계정을 운영 DB로 옮긴다. 이미 있는 이름(대소문자 무시)은 건너뛴다(덮어쓰지 않는다). (옮길 이름, 건너뛸 이름)."""
    present = {account_key(a.username) for a in target.accounts()}
    moved, skipped = [], []
    for account in source.accounts():
        if account_key(account.username) in present:
            skipped.append(account.username)
            continue
        moved.append(account.username)
        if apply:
            target.upsert(account)
    return moved, skipped


@auth_app.command("import-file")
def import_file(path: FileArg = None, apply: ApplyOption = False) -> None:
    """KAN-124 첫 구현의 계정 파일을 운영 DB(auth_account)로 옮긴다. 해시를 그대로 옮기므로 비밀번호는 바뀌지 않는다.
    이미 있는 이름은 건너뛴다. 파일은 지우지 않는다(확인한 뒤 사람이 지운다)."""
    settings = get_settings()
    if settings.REGISTRY_BACKEND == GOLD_BACKEND:
        _die("데모 백엔드(REGISTRY_BACKEND=gold)는 계정 파일을 그대로 쓴다. 옮길 곳이 없다")
    source = FileAccountStore(path or settings.auth_users_file())
    with _open(settings) as acc:
        try:
            moved, skipped = import_accounts(source, acc.source, apply=apply)
        except AccountFileError as exc:
            _die(f"계정 파일을 읽지 못했습니다({source.path}): {exc}")
        verb = "옮겼습니다" if apply else "옮길 계정"
        typer.echo(f"{verb}({len(moved)}): {', '.join(moved) or '-'}")
        typer.echo(f"이미 있어 건너뜀({len(skipped)}): {', '.join(skipped) or '-'}")
        if not apply and moved:
            typer.echo("실제로 옮기려면 --apply를 붙인다")

