"""`registry migrate ops-db`·`migrate checkpoints`의 인자 검증과 출력(CR-009 G30·G31·G36). Docker 없이.

원본이 SQLite 파일이 아니거나 없으면, 대상(DATABASE_URL)이 PostgreSQL이 아니면 종료 코드 2. 대상에 붙지 못하면 종료 코드 1이고
출력·오류에 비밀번호가 없다. 네트워크에 붙지 않는다(대상 연결 실패는 엔진 생성을 바꿔 흉내 낸다. 이 환경에서 닫힌 루프백 포트로의
접속은 바로 실패하지 않고 멈춘다).
"""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy.exc import OperationalError
from typer.testing import CliRunner

from registry import cli, schema
from registry.config import Settings, load_settings
from registry.context import open_graph_at
from tests.conftest import TEST_ENV
from tests.migration_util import make_ops_sqlite

PASSWORD = "Sup3r-secret-pw"
CLOSED_PG = f"postgresql+psycopg://registry:{PASSWORD}@127.0.0.1:1/registry"  # 접속하지 않는다(아래 _unreachable)


def _settings(url: str) -> Settings:
    return load_settings(environ={**TEST_ENV, "DATABASE_URL": url}, dotenv_path=None)


@pytest.fixture
def ops_file(tmp_path: Path) -> Path:
    path = tmp_path / "ops.sqlite"
    make_ops_sqlite(path, fill=False)
    return path


@pytest.fixture
def checkpoint_file(tmp_path: Path) -> Path:
    path = tmp_path / "checkpoints.sqlite"
    with open_graph_at(path) as graph:
        graph.checkpointer.get_tuple({"configurable": {"thread_id": "x"}})  # type: ignore[union-attr]  # 표를 만든다
    return path


def _invoke(monkeypatch: pytest.MonkeyPatch, url: str, *args: str) -> tuple[int, str]:
    monkeypatch.setattr(cli, "get_settings", lambda: _settings(url))
    result = CliRunner().invoke(cli.app, ["migrate", *args])
    assert not isinstance(result.exception, AssertionError)
    return result.exit_code, result.output


@pytest.mark.parametrize("command", ["ops-db", "checkpoints"])
def test_target_that_is_not_postgres_is_an_argument_error(monkeypatch: pytest.MonkeyPatch, ops_file: Path,
                                                          checkpoint_file: Path, command: str) -> None:
    source = ops_file if command == "ops-db" else checkpoint_file
    code, output = _invoke(monkeypatch, f"sqlite:///{ops_file.as_posix()}", command, "--from", str(source), "--apply")
    assert code == 2 and "PostgreSQL이 아니다" in output


@pytest.mark.parametrize("source", ["postgresql+psycopg://u:pw-in-source@127.0.0.1:1/db", "sqlite://"])
def test_ops_db_source_that_is_not_a_sqlite_file_is_an_argument_error(monkeypatch: pytest.MonkeyPatch, source: str) -> None:
    code, output = _invoke(monkeypatch, CLOSED_PG, "ops-db", "--from", source)
    assert code == 2 and "SQLite" in output
    assert "pw-in-source" not in output and PASSWORD not in output


@pytest.mark.parametrize("command", ["ops-db", "checkpoints"])
def test_missing_source_file_is_an_argument_error(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, command: str) -> None:
    code, output = _invoke(monkeypatch, CLOSED_PG, command, "--from", str(tmp_path / "missing.sqlite"))
    assert code == 2 and "없다" in output
    assert not (tmp_path / "missing.sqlite").exists()


def test_checkpoints_source_must_hold_checkpoint_tables(monkeypatch: pytest.MonkeyPatch, ops_file: Path) -> None:
    code, output = _invoke(monkeypatch, CLOSED_PG, "checkpoints", "--from", str(ops_file))
    assert code == 2 and "체크포인트 파일이 아니다" in output


@pytest.mark.parametrize("command", ["ops-db", "checkpoints"])
def test_unreachable_target_fails_without_showing_the_password(monkeypatch: pytest.MonkeyPatch, ops_file: Path,
                                                               checkpoint_file: Path, command: str) -> None:
    """드라이버 메시지가 비밀번호를 되풀이해도 출력에는 가려진다(schema._safe_error, G36)."""
    def unreachable(url: str, pg: object) -> None:
        raise OperationalError("connect", {}, Exception(f'connection failed: password "{PASSWORD}" host 127.0.0.1'))

    monkeypatch.setattr(schema, "migrate_engine", unreachable)
    source = ops_file if command == "ops-db" else checkpoint_file
    code, output = _invoke(monkeypatch, CLOSED_PG, command, "--from", str(source))
    assert code == 1 and "이전하지 않음" in output
    assert PASSWORD not in output


def test_ops_commands_show_the_one_time_order() -> None:
    from registry import ops_commands

    assert ops_commands.MIGRATE_FROM_SQLITE == (
        "registry migrate ops-db --from sqlite:///data/ops.sqlite --apply → "
        "registry migrate checkpoints --from data/checkpoints.sqlite --apply → registry reconcile")
    assert "ops-db" not in ops_commands.MIGRATE_ORDER  # 운영 순서와 별개(한 번만 하는 이전)
