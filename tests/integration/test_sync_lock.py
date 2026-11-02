"""sync·등록 잠금(CR-003 E8). 현재 :OntologyVersion의 쓰기 잠금으로 sync와 register_part가 직렬화된다. testcontainers Neo4j.

순서는 테스트가 정한다. 한쪽 트랜잭션을 커밋하지 않은 채 쥐고(HeldTxClient), 다른 쪽을 스레드에서 시작한 뒤
SHOW TRANSACTIONS로 그 트랜잭션이 버전 잠금을 기다리는 것을 확인하고 나서 커밋한다. sleep에 기대지 않는다.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from typing import Any, TypeVar

import pytest
from neo4j import Driver, GraphDatabase

from registry.config import PROJECT_ROOT
from registry.ontology import ddl, loader, queries
from registry.ontology.compiled import CompiledOntology
from registry.stores.neo4j_client import Neo4jClient
from registry.stores.product_repo import Neo4jProductRepo, RegisterRequest, RegisterResult
from tests.conftest import Neo4jTestDB, part_no_format
from tests.ontology_util import BASE, compile_dir, copy_fixture, edit_yaml, set_version

pytestmark = pytest.mark.neo4j

T = TypeVar("T")
CLEAN = loader.GitState(commit="0" * 40, dirty=False)
SEED_DIR = PROJECT_ROOT / "data" / "seed"
WAIT_LIMIT_S = 60.0  # 잠금 대기를 관찰하는 상한(넘으면 실패. 이 시간만큼 기다리는 것이 아니다)
BLOCKED_ON_VERSION_LOCK = """
SHOW TRANSACTIONS YIELD status, currentQuery
WHERE status STARTS WITH 'Blocked' AND currentQuery CONTAINS 'OntologyVersion' AND currentQuery CONTAINS '_lock'
RETURN count(*) AS n
"""


class HeldTxClient:
    """write를 명시적 트랜잭션으로 열어 본문을 실행하고, 커밋하지 않은 채 결과를 돌려준다(잠금을 쥔 상태).
    본문이 예외를 내면 롤백한다. 커밋은 테스트가 commit()으로 한다. schema는 실제 클라이언트에 맡긴다."""

    def __init__(self, client: Neo4jClient, driver: Driver) -> None:
        self.client, self.driver = client, driver
        self.session: Any = None
        self.tx: Any = None

    def schema(self, statements: Iterable[str]) -> None:
        self.client.schema(statements)

    def write(self, fn: Callable[..., T], **kwargs: Any) -> T:
        self.session = self.driver.session()
        self.tx = self.session.begin_transaction()
        try:
            return fn(self.tx, **kwargs)
        except BaseException:
            self.close()
            raise

    def commit(self) -> None:
        self.tx.commit()
        self.close()

    def close(self) -> None:
        if self.tx is not None and not self.tx.closed():
            self.tx.close()
        if self.session is not None:
            self.session.close()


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


@pytest.fixture
def newer(tmp_path: Path) -> CompiledOntology:
    """0.4.0: 길이 상한을 40으로 낮춘 minor 버전(아래 등록 요청의 길이 50은 새 버전에서 범위 밖)."""
    src = copy_fixture(tmp_path / "ontology")
    edit_yaml(src / "constraints.yaml", lambda d: d["constraints"]["Bolt"]["length"].__setitem__("max", 40))
    set_version(src, "0.4.0")
    return compile_dir(src)


def request(review_id: str, part_no: str, *, link: bool = False) -> RegisterRequest:
    """0.3.0에 고정된 최소 등록 요청(중복 재판정·재검증은 빈 결과)."""
    return RegisterRequest(
        review_id=review_id, doc_id=f"doc-{review_id}", part_no=part_no, class_code="HexBolt", link=link,
        values={"threadSize": "M12", "length": 50.0}, concepts=[], concept_props=[], blocking_key="Bolt|threadSize=M12",
        lock_key="Bolt|threadSize=M12", class_codes=["HexBolt"], supplier_part=None, pinned_version=BASE.version,
        dry_run=False, rescore=lambda _candidates: [], revalidate=lambda _cls, _values: [])


@contextmanager
def releasing(held: HeldTxClient) -> Iterator[None]:
    """단정이 실패해도 쥔 트랜잭션을 닫아(롤백) 기다리던 스레드가 끝나게 한다. 커밋한 뒤에는 아무것도 하지 않는다."""
    try:
        yield
    finally:
        held.close()


def wait_until_blocked(driver: Driver, pending: Future[Any]) -> None:
    """스레드의 트랜잭션이 버전 잠금을 기다리는 상태가 될 때까지 SHOW TRANSACTIONS를 되풀이해 본다."""
    deadline = time.monotonic() + WAIT_LIMIT_S
    while time.monotonic() < deadline:
        if pending.done():
            pending.result()  # 기다리지 않고 끝났다면 그 결과·예외를 드러낸다
            pytest.fail("버전 잠금을 기다리지 않고 끝났다")
        with driver.session() as session:
            if session.run(BLOCKED_ON_VERSION_LOCK).single()["n"]:  # type: ignore[index]
                return
    pytest.fail("버전 잠금을 기다리는 트랜잭션이 보이지 않는다")


def current_version(client: Neo4jClient) -> str:
    return client.read(lambda tx: tx.run(queries.CURRENT_VERSION_ONLY).single()["version"])


def count(client: Neo4jClient, query: str, **params: Any) -> int:
    return int(client.read(lambda tx: tx.run(query, **params).single()[0]))


def test_lock_statement_returns_nothing() -> None:
    """잠금 문장의 반환값으로 판정하지 못하게 RETURN을 두지 않는다(판정은 다시 읽은 CURRENT_VERSION_ONLY로)."""
    assert "RETURN" not in queries.LOCK_CURRENT_VERSION.upper()


def test_register_waits_for_sync_and_rolls_back_with_reread_version(
        seeded: Neo4jClient, driver: Driver, newer: CompiledOntology) -> None:
    """sync가 먼저 잠그면 신규 등록은 sync 커밋까지 기다린 뒤 다시 읽은 버전(0.4.0)으로 ontology_changed 롤백한다.
    잠금 문장이 잡은 노드는 옛 0.3.0 노드라, 그 값으로 판정했다면 고정 버전과 같아 등록이 커밋됐을 것이다."""
    repo = Neo4jProductRepo(seeded, fmt=part_no_format())
    part_no = repo.reserve_part_no("R-SYNC-FIRST")
    held = HeldTxClient(seeded, driver)
    loader.sync(held, newer, git=CLEAN, applied_by="test", allow_dirty=False, app_env="test")  # type: ignore[arg-type]
    with ThreadPoolExecutor(max_workers=1) as pool:
        with releasing(held):
            pending = pool.submit(repo.register_part, request("R-SYNC-FIRST", part_no))
            wait_until_blocked(driver, pending)
            assert not pending.done()
            held.commit()
        result: RegisterResult = pending.result(timeout=WAIT_LIMIT_S)
    assert (result.outcome, result.code) == ("rolled_back", "ontology_changed")
    assert result.data == {"from": "0.3.0", "to": "0.4.0"}
    assert current_version(seeded) == "0.4.0"
    assert count(seeded, "MATCH (p:Part {part_no: $p}) RETURN count(p)", p=part_no) == 0
    assert count(seeded, "MATCH (l:DedupeLock) RETURN count(l)") == 0  # 버전 확인에서 멈춰 DedupeLock까지 가지 않았다


def test_link_register_waits_for_sync(seeded: Neo4jClient, driver: Driver, newer: CompiledOntology) -> None:
    """연결 경로(:DedupeLock 없음)도 같은 잠금을 기다린다. 잠금이 없으면 sync와 겹치는 노드가 없어 옛 버전으로 커밋된다."""
    repo = Neo4jProductRepo(seeded, fmt=part_no_format())
    held = HeldTxClient(seeded, driver)
    loader.sync(held, newer, git=CLEAN, applied_by="test", allow_dirty=False, app_env="test")  # type: ignore[arg-type]
    with ThreadPoolExecutor(max_workers=1) as pool:
        with releasing(held):
            pending = pool.submit(repo.register_part, request("R-LINK", "P-00000000001", link=True))
            wait_until_blocked(driver, pending)
            held.commit()
        result: RegisterResult = pending.result(timeout=WAIT_LIMIT_S)
    assert (result.outcome, result.code, result.data) == ("rolled_back", "ontology_changed", {"from": "0.3.0", "to": "0.4.0"})
    assert count(seeded, "MATCH (d:SourceDoc {doc_id: 'doc-R-LINK'}) RETURN count(d)") == 0


def test_sync_waits_for_register_and_reports_the_new_part(
        seeded: Neo4jClient, driver: Driver, newer: CompiledOntology) -> None:
    """등록이 먼저 잠그면 sync가 기다린다. sync는 잠근 뒤에 스냅샷·사용량을 읽으므로 방금 등록된 품목이 재검증 보고에 나온다."""
    repo = Neo4jProductRepo(seeded, fmt=part_no_format())
    part_no = repo.reserve_part_no("R-REGISTER-FIRST")
    held = HeldTxClient(seeded, driver)
    first = Neo4jProductRepo(held, fmt=repo.fmt).register_part(request("R-REGISTER-FIRST", part_no))  # type: ignore[arg-type]
    assert first.outcome == "committed"  # 아직 커밋 전(잠금을 쥔 상태)
    with ThreadPoolExecutor(max_workers=1) as pool:
        with releasing(held):
            pending = pool.submit(loader.sync, seeded, newer, git=CLEAN, applied_by="test", allow_dirty=False,
                                  app_env="test")
            wait_until_blocked(driver, pending)
            held.commit()
        report: loader.Report = pending.result(timeout=WAIT_LIMIT_S)
    assert current_version(seeded) == "0.4.0" and report.current_version == "0.3.0"
    assert any(part_no in line and "length(out_of_range)" in line for line in report.impacts)
    assert count(seeded, "MATCH (p:Part {part_no: $p})-[:INSTANCE_OF]->(:Class) RETURN count(p)", p=part_no) == 1
    assert count(seeded, "MATCH (v:OntologyVersion) WHERE v._lock IS NOT NULL RETURN count(v)") == 0  # 잠금은 속성을 남기지 않는다
