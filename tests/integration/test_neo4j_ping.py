from __future__ import annotations

import pytest

from registry.stores.neo4j_client import Neo4jClient
from tests.conftest import Neo4jTestDB

pytestmark = pytest.mark.neo4j


def test_ping_container(neo4j: Neo4jTestDB) -> None:
    with neo4j.client() as client:
        client.ping()


def test_clean_neo4j_starts_empty_and_writes(clean_neo4j: Neo4jClient) -> None:
    count = lambda tx: tx.run("MATCH (n) RETURN count(n) AS c").single(strict=True)["c"]  # noqa: E731
    assert clean_neo4j.read(count) == 0
    clean_neo4j.write(lambda tx: tx.run("CREATE (:Probe)").consume())
    assert clean_neo4j.read(count) == 1


def test_clean_neo4j_removes_previous_test_data(clean_neo4j: Neo4jClient) -> None:
    probes = clean_neo4j.read(lambda tx: tx.run("MATCH (p:Probe) RETURN count(p) AS c").single(strict=True)["c"])
    assert probes == 0
