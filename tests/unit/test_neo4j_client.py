from __future__ import annotations

import pytest

from registry.stores.neo4j_client import Neo4jClient, Neo4jConfigError


@pytest.mark.parametrize("password", ["", "neo4j"])
def test_ping_rejects_weak_password_without_connecting(password: str) -> None:
    with Neo4jClient("bolt://127.0.0.1:1", "neo4j", password) as client:
        with pytest.raises(Neo4jConfigError):
            client.ping()
