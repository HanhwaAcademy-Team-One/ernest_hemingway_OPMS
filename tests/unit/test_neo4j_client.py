from __future__ import annotations

from typing import Any

import pytest

from registry.ontology import ddl
from registry.stores.neo4j_client import AWAIT_INDEXES, Neo4jClient, Neo4jConfigError


class _FakeSession:
    def __init__(self, log: list[str]) -> None:
        self.log = log

    def __enter__(self) -> _FakeSession:
        return self

    def __exit__(self, *exc: object) -> None:
        pass

    def run(self, statement: str) -> Any:
        self.log.append(statement)
        return self

    def consume(self) -> None:
        pass


class _FakeDriver:
    def __init__(self) -> None:
        self.log: list[str] = []

    def session(self) -> _FakeSession:
        return _FakeSession(self.log)

    def close(self) -> None:
        pass


def test_schema_waits_for_indexes_after_ddl() -> None:
    """DDL을 다 실행한 뒤 db.awaitIndexes()를 인자 없이(서버 기본 대기) 부른다."""
    with Neo4jClient("bolt://127.0.0.1:1", "neo4j", "secret-pw") as client:
        fake = _FakeDriver()
        client._driver = fake  # type: ignore[assignment]
        client.schema(ddl.ALL)
    assert fake.log == [*ddl.ALL, AWAIT_INDEXES]
    assert AWAIT_INDEXES == "CALL db.awaitIndexes()"


@pytest.mark.parametrize("password", ["", "neo4j"])
def test_ping_rejects_weak_password_without_connecting(password: str) -> None:
    with Neo4jClient("bolt://127.0.0.1:1", "neo4j", password) as client:
        with pytest.raises(Neo4jConfigError):
            client.ping()
