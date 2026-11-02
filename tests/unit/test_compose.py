"""docker-compose.yml의 PostgreSQL 서비스 규칙(CR-009 G5). 파일만 읽는다(Docker 없음)."""

from __future__ import annotations

import re
from typing import Any

import pytest
import yaml

from registry.config import PROJECT_ROOT
from tests.conftest import compose_postgres_image, compose_postgres_initdb_args, compose_services

PG_SERVICES = ("postgres", "postgres-eval")


def _compose() -> dict[str, Any]:
    return yaml.safe_load((PROJECT_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))


def test_postgres_services_share_one_pinned_image() -> None:
    services = compose_services()
    assert {services[name]["image"] for name in PG_SERVICES} == {compose_postgres_image()}
    # 주·부 번호를 모두 적은 고정 태그(latest·주 번호만 금지). 변형 접미사(-bookworm 등)는 받는다
    assert re.fullmatch(r"postgres:\d+\.\d+(-[a-z0-9]+)?", compose_postgres_image())


@pytest.mark.parametrize("name", PG_SERVICES)
def test_postgres_ports_bind_loopback_only(name: str) -> None:
    ports = compose_services()[name]["ports"]
    assert ports and all(str(port).startswith("127.0.0.1:") for port in ports)


def test_postgres_ports_are_overridable_with_defaults() -> None:
    services = compose_services()
    assert services["postgres"]["ports"] == ["127.0.0.1:${POSTGRES_PORT:-5432}:5432"]
    assert services["postgres-eval"]["ports"] == ["127.0.0.1:${POSTGRES_EVAL_PORT:-5433}:5432"]


@pytest.mark.parametrize("name", PG_SERVICES)
def test_postgres_initdb_uses_builtin_c_utf8(name: str) -> None:
    args = compose_services()[name]["environment"]["POSTGRES_INITDB_ARGS"]
    assert args == compose_postgres_initdb_args()
    assert args.split() == ["--encoding=UTF8", "--locale-provider=builtin", "--locale=C.UTF-8"]


@pytest.mark.parametrize(("name", "variable"), [("postgres", "POSTGRES_PASSWORD"),
                                                ("postgres-eval", "POSTGRES_EVAL_PASSWORD")])
def test_postgres_password_is_required_variable(name: str, variable: str) -> None:
    password = compose_services()[name]["environment"]["POSTGRES_PASSWORD"]
    assert re.fullmatch(r"\$\{" + variable + r":\?[^}]+\}", password), password


def test_postgres_volumes_are_named_volumes() -> None:
    """Windows 폴더 바인드 마운트는 PostgreSQL 데이터 폴더 권한 검사에 걸린다(G5). PostgreSQL 18 이미지의 볼륨 지점에 둔다."""
    compose = _compose()
    mounts = {name: compose["services"][name]["volumes"] for name in PG_SERVICES}
    assert mounts == {"postgres": ["registry-postgres:/var/lib/postgresql"],
                      "postgres-eval": ["registry-postgres-eval:/var/lib/postgresql"]}
    assert set(compose["volumes"]) == {"registry-postgres", "registry-postgres-eval"}


def test_postgres_services_have_healthcheck_and_distinct_databases() -> None:
    services = compose_services()
    assert {services[name]["environment"]["POSTGRES_DB"] for name in PG_SERVICES} == {"registry", "registry_eval"}
    for name in PG_SERVICES:
        assert "pg_isready" in " ".join(services[name]["healthcheck"]["test"])
        assert services[name]["environment"]["POSTGRES_USER"] == "registry"
