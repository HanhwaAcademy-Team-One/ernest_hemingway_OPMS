"""Neo4j 잠금 순서(CR-008 6.3절, 불변식 I4). testcontainers Neo4j.

세션 A가 신규 등록 트랜잭션을 끝까지(:OntologyVersion 잠금, :DedupeLock, :Part의 INSTANCE_OF→:Class, HAS_VALUE→:Concept,
:Supplier·:SupplierPart, :SourceDoc, 자기 예약 used) 진행해 커밋하지 않고 쥔 동안, 세션 B의 다른 검토 건 예약(reserve_part_no)과
폐기(void_active_reservation)가 짧은 트랜잭션 시간 제한 안에 커밋된다. 기다리게 되면 시간 제한으로 실패한다(관리 트랜잭션의 재시도 없음).
대조로, 같은 공유 잠금(:OntologyVersion)을 잡는 다른 검토 건의 등록은 시간 제한으로 실패한다(A가 잠금을 실제로 쥐고 있다).
순서는 테스트가 정하고 sleep을 쓰지 않는다.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import pytest
from neo4j import Driver, GraphDatabase
from neo4j.exceptions import Neo4jError

from registry.config import PROJECT_ROOT
from registry.ontology import ddl, loader
from registry.stores.neo4j_client import Neo4jClient
from registry.stores.product_repo import Neo4jProductRepo, RegisterRequest
from tests.conftest import Neo4jTestDB, part_no_format
from tests.ontology_util import BASE

pytestmark = pytest.mark.neo4j

CLEAN = loader.GitState(commit="0" * 40, dirty=False)
SEED_DIR = PROJECT_ROOT / "data" / "seed"
SHORT_TX_S = 5.0  # B의 트랜잭션 시간 제한. 잠금을 기다리면 이 시간 뒤 실패한다(기다리는 시간이 아니라 실패 판정 상한)


class HeldTx:
    """write 본문을 명시적 트랜잭션에서 돌리고 커밋하지 않은 채 쥔다(잠금 유지). 나갈 때 커밋하지 않았으면 롤백한다."""

    def __init__(self, driver: Driver) -> None:
        self.session = driver.session()
        self.tx = self.session.begin_transaction()

    def write(self, fn: Any, **kwargs: Any) -> Any:
        return fn(self.tx, **kwargs)

    def commit(self) -> None:
        self.tx.commit()

    def close(self) -> None:
        if not self.tx.closed():
            self.tx.close()
        self.session.close()


class ShortTx:
    """write마다 시간 제한이 있는 명시적 트랜잭션 하나(재시도 없음)."""

    def __init__(self, driver: Driver) -> None:
        self.driver = driver

    def write(self, fn: Any, **kwargs: Any) -> Any:
        with self.driver.session() as session:
            tx = session.begin_transaction(timeout=SHORT_TX_S)
            try:
                result = fn(tx, **kwargs)
                tx.commit()
                return result
            finally:
                if not tx.closed():
                    tx.close()


@contextmanager
def holding(driver: Driver) -> Iterator[HeldTx]:
    held = HeldTx(driver)
    try:
        yield held
    finally:
        held.close()


@pytest.fixture
def seeded(clean_neo4j: Neo4jClient) -> Neo4jClient:
    clean_neo4j.schema(ddl.ALL)
    loader.sync(clean_neo4j, BASE, git=CLEAN, applied_by="test", allow_dirty=False, app_env="test")
    loader.seed_load(clean_neo4j, BASE, SEED_DIR, fmt=part_no_format())
    return clean_neo4j


@pytest.fixture
def driver(neo4j: Neo4jTestDB) -> Iterator[Driver]:
    with GraphDatabase.driver(neo4j.uri, auth=(neo4j.user, neo4j.password)) as drv:
        yield drv


def new_part_request(review_id: str, part_no: str) -> RegisterRequest:
    """공유 노드 셋(:Class·:Concept·:Supplier)에 모두 관계를 만드는 신규 등록(중복 재판정·재검증은 빈 결과)."""
    return RegisterRequest(
        review_id=review_id, doc_id=f"doc-{review_id}", part_no=part_no, class_code="HexBolt", link=False,
        values={"threadSize": "M12", "length": 50.0, "material": "SUS304"},
        concepts=[{"prop": "material", "code": "SUS304"}], concept_props=["material"],
        blocking_key="Bolt|threadSize=M12", lock_key="Bolt|threadSize=M12", class_codes=["HexBolt"],
        supplier_part={"supplier": "SupplierA", "supplier_part_no": "LOCK-ORDER-1", "source": "input"},
        pinned_version=BASE.version, dry_run=False, rescore=lambda _candidates: [], revalidate=lambda _cls, _values: [])


def reservation(client: Neo4jClient, review_id: str) -> list[tuple[str, str]]:
    return client.read(lambda tx: [(r["part_no"], r["status"]) for r in tx.run(
        "MATCH (r:PartReservation {review_id: $review_id}) RETURN r.part_no AS part_no, r.status AS status "
        "ORDER BY part_no", review_id=review_id)])


def test_reserve_and_void_commit_while_registration_holds_shared_nodes(seeded: Neo4jClient, driver: Driver) -> None:
    repo = Neo4jProductRepo(seeded, fmt=part_no_format())
    part_a = repo.reserve_part_no("R-A")
    part_v = repo.reserve_part_no("R-V")  # B가 폐기할 다른 검토 건의 active 예약
    other = Neo4jProductRepo(ShortTx(driver), fmt=repo.fmt)  # type: ignore[arg-type]
    with holding(driver) as held:
        registering = Neo4jProductRepo(held, fmt=repo.fmt)  # type: ignore[arg-type]
        result = registering.register_part(new_part_request("R-A", part_a))
        assert result.outcome == "committed"  # 본문은 끝났고 트랜잭션은 열린 채(잠금을 쥔다)
        part_b = other.reserve_part_no("R-B")  # :Sequence만 공유한다. 기다리면 SHORT_TX_S 뒤 실패
        assert other.void_active_reservation("R-V", "rejected") == part_v
        with pytest.raises(Neo4jError):  # 대조: 같은 공유 잠금(:OntologyVersion)을 잡는 다른 등록은 기다리다 시간 제한으로 실패한다
            other.register_part(new_part_request("R-C", part_v))
        held.commit()
    assert part_b not in (part_a, part_v)
    assert reservation(seeded, "R-A") == [(part_a, "used")]
    assert reservation(seeded, "R-B") == [(part_b, "active")]
    assert reservation(seeded, "R-V") == [(part_v, "void")]
    assert repo.get_part(part_a) is not None
