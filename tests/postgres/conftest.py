"""PostgreSQL 테스트 픽스처(CR-009 G34). tests/postgres는 기본 testpaths 밖이고 마커 postgres를 단다.

실행: `uv run pytest -q -m postgres tests/postgres`(Docker 필요). 이 파일은 Docker·testcontainers 없이 import돼도 실패하지 않는다
(testcontainers는 픽스처 안에서 읽는다). 컨테이너는 compose의 postgres 이미지와 같은 initdb 인자로 만든다(G14).

픽스처(C9-U1): empty_postgres는 컨테이너 DB인지 확인한 뒤 스키마만 비운다. clean_postgres는 비운 뒤 `migrate schema --apply`와
같은 함수(schema.apply: Alembic upgrade head + 운영 표지 표)를 돈다. pg_ops는 그 DB의 SqlOpsRepo(서버 조립과 같은 옵션)다.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

from registry import dburl, schema
from registry.config import PostgresSettings, load_settings
from registry.stores.ops_repo import SqlOpsRepo
from tests.conftest import TEST_ENV, compose_postgres_image, compose_postgres_initdb_args

# 테스트 컨테이너 안에서만 쓰는 값(운영 .env와 무관). 사용자 환경 변수 POSTGRES_*를 읽지 않게 명시한다
TEST_USER = "registry"
TEST_PASSWORD = "registry-test-pw"
TEST_DB = "registry"

# 테스트 컨테이너 DB를 비우는 고정 DDL(문자열 조립 없음). 운영 DB에는 쓰지 않는다(컨테이너 URL 확인 뒤에만)
RESET_SCHEMAS = (
    "DROP SCHEMA IF EXISTS langgraph CASCADE",
    "DROP SCHEMA IF EXISTS public CASCADE",
    "CREATE SCHEMA public",
)


@dataclass(frozen=True)
class PostgresTestDB:
    url: str  # postgresql+psycopg://… (비밀번호 포함. 출력하지 않는다)

    def engine(self) -> Engine:
        return create_engine(self.url)


@pytest.fixture(scope="session")
def postgres() -> Iterator[PostgresTestDB]:
    """testcontainers PostgreSQL을 세션 단위로 띄운다. @pytest.mark.postgres 테스트만 쓴다."""
    from testcontainers.community.postgres import PostgresContainer

    container = PostgresContainer(image=compose_postgres_image(), username=TEST_USER, password=TEST_PASSWORD,
                                  dbname=TEST_DB, driver="psycopg")
    container.with_env("POSTGRES_INITDB_ARGS", compose_postgres_initdb_args())
    with container:
        url = container.get_connection_url()
        assert dburl.is_postgres(url)
        yield PostgresTestDB(url=url)


@pytest.fixture
def pg_settings() -> PostgresSettings:
    """배포 settings.yaml의 postgres 절(풀·연결 시한)."""
    return load_settings(environ=TEST_ENV, dotenv_path=None).postgres


@pytest.fixture
def empty_postgres(postgres: PostgresTestDB) -> Iterator[Engine]:
    """테스트마다 컨테이너 DB의 스키마를 비운다(개정 없음). 연결이 컨테이너 DB인지 확인한 뒤에만 지운다."""
    engine = postgres.engine()
    try:
        if engine.url.render_as_string(hide_password=False) != postgres.url:
            raise RuntimeError(f"테스트 컨테이너가 아닌 DB는 지우지 않는다: {dburl.shown(str(engine.url))}")
        with engine.begin() as conn:
            for statement in RESET_SCHEMAS:
                conn.execute(text(statement))
        yield engine
    finally:
        engine.dispose()


@pytest.fixture
def clean_postgres(postgres: PostgresTestDB, empty_postgres: Engine, pg_settings: PostgresSettings) -> Engine:
    """비운 컨테이너 DB에 `migrate schema --apply`와 같은 함수를 돈다(HEAD + registry_ops_marker)."""
    report = schema.apply(postgres.url, pg_settings)
    assert report.applied and not report.problems, report.lines()
    return empty_postgres


@pytest.fixture
def pg_ops(postgres: PostgresTestDB, clean_postgres: Engine, pg_settings: PostgresSettings) -> Iterator[SqlOpsRepo]:
    """HEAD로 올린 컨테이너 DB의 운영 DB 저장소(서버 조립과 같은 옵션)."""
    repo = SqlOpsRepo(postgres.url, pg=pg_settings, application_name="registry-api", pool="server")
    yield repo
    repo.close()
