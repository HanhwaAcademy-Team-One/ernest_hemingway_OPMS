"""온톨로지 버전 열람의 Neo4j 카탈로그(CR-007 V3~V7·V19·V26). testcontainers Neo4j.

카탈로그 부분(U1)과 웹 API 종단(A-29~A-32, U2. 설계서 가번호 A-19~A-22).
스냅샷을 고치거나 노드를 지우는 문장은 테스트 컨테이너(clean_neo4j) 안에서만 실행한다.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any, TypeVar

import pytest

from registry.config import load_settings
from registry.context import neo4j_ontology_versions
from registry.ontology import loader
from registry.ontology.catalog import (
    SLICE_BOUND, MemoryOntologyCatalog, Neo4jOntologyCatalog, SnapshotCache, SnapshotUnreadable, VersionNotFound,
)
from registry.ontology.compile import COMPILER_VERSION
from registry.ontology.compiled import CompiledOntology
from registry.stores.neo4j_client import Neo4jClient
from registry.stores.proposal_store import SqlProposalStore
from tests.api_util import Api, api_factory
from tests.conftest import TEST_ENV
from tests.ontology_util import BASE, compile_dir, copy_fixture, set_version
from tests.proposal_util import stage_applied

pytestmark = pytest.mark.neo4j

T = TypeVar("T")
CLEAN = loader.GitState(commit="0" * 40, dirty=False)
ISO_UTC = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\+00:00$")
VERSIONS = ("0.3.0", "0.9.0", "0.10.0")  # 문자열 순("0.10.0" < "0.9.0")과 semver 순이 다르다
TERM_LINES = ("class,HexBolt,육각 머리 볼트,ko\n", "class,HexBolt,머리 육각 볼트,ko\n")  # 버전마다 patch 변경
SET_SNAPSHOT = "MATCH (v:OntologyVersion {version: $version}) SET v.snapshot = $snapshot"
ADD_ODD_VERSION = "CREATE (:OntologyVersion {version: $version, hash: $hash, current: false})"
DROP_VERSION = "MATCH (v:OntologyVersion {version: $version}) DELETE v"
COUNT_NODES = "MATCH (n) RETURN count(n) AS n"
CURRENT = "MATCH (v:OntologyVersion {current: true}) RETURN v.version AS version"
API = "/api/v1/ontology/versions"


class _CountingClient:
    """Neo4jClient.read 호출 수를 센다(캐시 적중 확인). 쓰기 메서드는 두지 않는다(카탈로그가 부르면 AttributeError)."""

    def __init__(self, client: Neo4jClient) -> None:
        self.client = client
        self.reads = 0

    def read(self, fn: Callable[..., T], **kwargs: Any) -> T:
        self.reads += 1
        return self.client.read(fn, **kwargs)


def _sync(client: Neo4jClient, compiled: CompiledOntology) -> None:
    loader.sync(client, compiled, git=CLEAN, applied_by="test", allow_dirty=False, app_env="test")


def _catalog(client: Neo4jClient | _CountingClient) -> Neo4jOntologyCatalog:
    cache = SnapshotCache(size=4, failure_ttl_seconds=30, wait_seconds=10)
    return Neo4jOntologyCatalog(client, cache)  # type: ignore[arg-type]


@pytest.fixture
def synced(clean_neo4j: Neo4jClient, tmp_path: Path) -> tuple[Neo4jClient, dict[str, CompiledOntology]]:
    """0.3.0(픽스처 원본) → 0.9.0 → 0.10.0 순서로 sync한 컨테이너와 버전별 컴파일 결과."""
    src = copy_fixture(tmp_path / "ontology")
    compiled = {VERSIONS[0]: compile_dir(src)}
    _sync(clean_neo4j, compiled[VERSIONS[0]])
    for version, line in zip(VERSIONS[1:], TERM_LINES, strict=True):
        with (src / "vocab" / "terms.csv").open("a", encoding="utf-8") as fh:
            fh.write(line)
        set_version(src, version)
        compiled[version] = compile_dir(src)
        _sync(clean_neo4j, compiled[version])
    return clean_neo4j, compiled


def test_page_is_semver_descending_with_metadata(synced: tuple[Neo4jClient, dict[str, CompiledOntology]]) -> None:
    client, compiled = synced
    rows, total = _catalog(client).page(0, 20)
    assert total == 3
    assert [(m.version, m.previous_version, m.current) for m in rows] == [
        ("0.10.0", "0.9.0", True), ("0.9.0", "0.3.0", False), ("0.3.0", None, False)]
    for meta in rows:
        assert meta.hash == compiled[meta.version].hash
        assert ISO_UTC.match(meta.applied_at or ""), meta.applied_at
        assert (meta.applied_by, meta.git_commit, meta.git_dirty, meta.compiler_version) == (
            "test", "0" * 40, False, COMPILER_VERSION)


def test_page_slices_and_out_of_range(synced: tuple[Neo4jClient, dict[str, CompiledOntology]]) -> None:
    catalog = _catalog(synced[0])
    assert [(m.version, m.previous_version) for m in catalog.page(1, 1)[0]] == [("0.9.0", "0.3.0")]
    assert [(m.version, m.previous_version) for m in catalog.page(2, 1)[0]] == [("0.3.0", None)]
    assert catalog.page(3, 5) == ([], 3)
    assert catalog.page(SLICE_BOUND, 100) == ([], 3)
    assert catalog.page(SLICE_BOUND * 8, 100) == ([], 3)


def test_empty_database_page(clean_neo4j: Neo4jClient) -> None:
    catalog = _catalog(clean_neo4j)
    assert catalog.page(0, 20) == ([], 0)
    assert catalog.get("0.3.0") is None


def test_get_matches_page_rows(synced: tuple[Neo4jClient, dict[str, CompiledOntology]]) -> None:
    catalog = _catalog(synced[0])
    rows, _ = catalog.page(0, 20)
    assert [catalog.get(m.version) for m in rows] == rows
    assert catalog.get("1.0.0") is None


def test_snapshot_loads_once_and_is_cached(synced: tuple[Neo4jClient, dict[str, CompiledOntology]]) -> None:
    client, compiled = synced
    counting = _CountingClient(client)
    catalog = _catalog(counting)
    meta = catalog.get("0.9.0")
    assert meta is not None and counting.reads == 1
    assert catalog.snapshot(meta) == compiled["0.9.0"] and counting.reads == 2
    assert catalog.snapshot(meta) is catalog.snapshot(meta) and counting.reads == 2


def test_unreadable_snapshots_are_reported_and_negatively_cached(
        synced: tuple[Neo4jClient, dict[str, CompiledOntology]]) -> None:
    client, compiled = synced
    tampered = compiled["0.9.0"].to_json().replace("육각볼트", "변조볼트")
    unknown = compiled["0.3.0"].to_json().replace('"rules":', '"surprise":1,"rules":', 1)
    client.write(lambda tx: tx.run(SET_SNAPSHOT, version="0.9.0", snapshot=tampered).consume())
    client.write(lambda tx: tx.run(SET_SNAPSHOT, version="0.3.0", snapshot=unknown).consume())
    counting = _CountingClient(client)
    catalog = _catalog(counting)
    for version, reason in (("0.9.0", "hash_mismatch"), ("0.3.0", "parse_failed")):
        meta = catalog.get(version)
        assert meta is not None
        for _ in range(2):
            with pytest.raises(SnapshotUnreadable) as info:
                catalog.snapshot(meta)
            assert info.value.reason == reason and info.value.meta == meta
    assert counting.reads == 4  # get 둘 + 스냅샷 읽기 둘(두 번째 실패는 음성 캐시)
    current = catalog.get("0.10.0")
    assert current is not None and catalog.snapshot(current) == compiled["0.10.0"]


def test_snapshot_of_vanished_version_is_not_found(synced: tuple[Neo4jClient, dict[str, CompiledOntology]]) -> None:
    client, _ = synced
    catalog = _catalog(client)
    meta = catalog.get("0.9.0")
    assert meta is not None
    client.write(lambda tx: tx.run(DROP_VERSION, version="0.9.0").consume())
    with pytest.raises(VersionNotFound):
        catalog.snapshot(meta)
    assert catalog.get("0.10.0").previous_version == "0.3.0"  # type: ignore[union-attr]


def test_odd_versions_order_like_memory_catalog(synced: tuple[Neo4jClient, dict[str, CompiledOntology]]) -> None:
    """비semver·앞자리 0·자리 부족 버전(정상 sync로는 생기지 않음)의 순서와 previous_version이 메모리 구현과 같다."""
    client, _ = synced
    odd = ("dev", "01.2.3", "1.2.3", "1", "2.x.0")
    for version in odd:
        client.write(lambda tx, v=version: tx.run(ADD_ODD_VERSION, version=v, hash=BASE.hash).consume())
    neo4j = _catalog(client)
    memory = MemoryOntologyCatalog([BASE.model_copy(update={"version": v}) for v in (*VERSIONS, *odd)],
                                   current=VERSIONS[-1])
    neo_rows, neo_total = neo4j.page(0, 20)
    mem_rows, mem_total = memory.page(0, 20)
    assert neo_total == mem_total == 8
    assert [(m.version, m.previous_version) for m in neo_rows] == [(m.version, m.previous_version) for m in mem_rows]
    for version in (*VERSIONS, *odd):
        neo_meta, mem_meta = neo4j.get(version), memory.get(version)
        assert neo_meta is not None and mem_meta is not None
        assert neo_meta.previous_version == mem_meta.previous_version, version


def test_catalog_is_read_only(synced: tuple[Neo4jClient, dict[str, CompiledOntology]]) -> None:
    client, _ = synced
    before = (client.read(lambda tx: tx.run(COUNT_NODES).single()["n"]),
              client.read(lambda tx: tx.run(CURRENT).single()["version"]))
    catalog = _catalog(_CountingClient(client))  # read만 있는 대역: 쓰기를 부르면 AttributeError
    rows, _ = catalog.page(0, 20)
    for meta in rows:
        catalog.get(meta.version)
        catalog.snapshot(meta)
    after = (client.read(lambda tx: tx.run(COUNT_NODES).single()["n"]),
             client.read(lambda tx: tx.run(CURRENT).single()["version"]))
    assert before == after


# ---------------------------------------------------------------- 웹 API 종단(U2, A-29~A-32)


@pytest.fixture
def web(synced: tuple[Neo4jClient, dict[str, CompiledOntology]], tmp_path: Path) -> Iterator[Api]:
    """운영 조립(context.neo4j_ontology_versions)과 같은 카탈로그·비교 서비스. 운영 DB는 임시 SQLite."""
    client, _ = synced
    for make in api_factory(tmp_path):
        yield make(ontology_versions=neo4j_ontology_versions(load_settings(environ=TEST_ENV, dotenv_path=None), client))


def test_web_api_end_to_end(synced: tuple[Neo4jClient, dict[str, CompiledOntology]], web: Api) -> None:
    client, compiled = synced
    store = web.services.proposals.store
    assert isinstance(store, SqlProposalStore)
    late = stage_applied(store, web.ops, codes=("Class:HexBolt",), applied_version="0.10.0")  # 늦게 표시됨
    page = web.client.get(API).json()
    assert [(v["version"], v["previous_version"], v["current"]) for v in page["items"]] == [
        ("0.10.0", "0.9.0", True), ("0.9.0", "0.3.0", False), ("0.3.0", None, False)]
    assert all(ISO_UTC.match(v["applied_at"]) for v in page["items"]) and page["total"] == 3
    lowest = web.client.get(f"{API}/0.3.0").json()  # 기준이 없는 가장 낮은 버전: 실제 도입 버전이다
    assert [(r["proposal_id"], r["introduced"], r["applied_version"]) for r in lowest["proposals"]] == [
        (late.proposal_id, True, "0.10.0")]
    current = web.client.get(f"{API}/0.10.0").json()  # 기록 버전이지만 이전 버전에 이미 있었다
    assert [(r["proposal_id"], r["introduced"]) for r in current["proposals"]] == [(late.proposal_id, False)]
    assert current["counts"]["classes"] == len(compiled["0.10.0"].classes)
    schema = web.client.get(f"{API}/0.9.0/schema").json()
    assert (schema["version"], schema["hash"]) == ("0.9.0", compiled["0.9.0"].hash)
    diff = web.client.get(f"{API}/0.3.0/diff/0.10.0").json()
    assert (diff["required_bump"], diff["actual_bump"], diff["bump_sufficient"], diff["content_equal"]) == (
        "patch", "minor", True, False)
    assert [(s["section"], s["changed"]) for s in diff["sections"]][0] == ("class", 1)
    assert [r["proposal_id"] for r in diff["proposals"]] == [late.proposal_id]
    assert web.client.get(f"{API}/9.9.9").status_code == 404


def test_web_api_unreadable_snapshot(synced: tuple[Neo4jClient, dict[str, CompiledOntology]], web: Api) -> None:
    client, compiled = synced
    tampered = compiled["0.9.0"].to_json().replace("육각볼트", "변조볼트")
    client.write(lambda tx: tx.run(SET_SNAPSHOT, version="0.9.0", snapshot=tampered).consume())
    view = web.client.get(f"{API}/0.9.0").json()
    assert (view["counts"], view["snapshot_problem"]) == (None, "hash_mismatch")
    for path in (f"{API}/0.9.0/schema", f"{API}/0.9.0/diff/0.10.0"):
        res = web.client.get(path)
        assert res.status_code == 409 and res.json()["error"]["details"]["reason"] == "hash_mismatch", path
        assert res.json()["error"]["details"]["git_commit"] == "0" * 40
    assert web.client.get(f"{API}/0.10.0").json()["proposals"] == []  # 이전 버전을 못 읽어도 200


def test_web_api_is_read_only(synced: tuple[Neo4jClient, dict[str, CompiledOntology]], web: Api) -> None:
    client, _ = synced
    before = (client.read(lambda tx: tx.run(COUNT_NODES).single()["n"]),
              client.read(lambda tx: tx.run(CURRENT).single()["version"]))
    for path in (API, f"{API}/0.9.0", f"{API}/0.9.0/schema", f"{API}/0.3.0/diff/0.10.0", f"{API}/0.10.0/diff/0.3.0"):
        assert web.client.get(path).status_code == 200, path
    after = (client.read(lambda tx: tx.run(COUNT_NODES).single()["n"]),
             client.read(lambda tx: tx.run(CURRENT).single()["version"]))
    assert before == after
