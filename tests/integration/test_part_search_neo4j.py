"""부품 속성 검색(CR-005 U2)을 실제 Neo4j로: 쿼리 계획(PROFILE), 메모리 저장소와의 동등성, 블로킹 좁힘 불변식(PS20)."""

from __future__ import annotations

from typing import Any

import pytest

from registry import part_search as ps
from registry.config import Settings
from registry.ontology import loader
from registry.origin import ORIGIN_SEED
from registry.stores import product_queries as q
from registry.stores.memory_product_repo import InMemoryProductRepo
from registry.stores.neo4j_client import Neo4jClient
from registry.stores.product_repo import CandidateScope, Neo4jProductRepo
from tests.conftest import part_no_format
from tests.part_search_util import (MODES, PARTS, REQUESTS, PartRow, eq, memory_repo, outcome, request, search_snapshot,
                                    with_search)

pytestmark = pytest.mark.neo4j

SEARCH = search_snapshot()
CLEAN = loader.GitState(commit="0" * 40, dirty=False)
BOLT_FAMILY = ("Bolt", "HexBolt", "HexFlangeBolt")
# 테스트 데이터의 등록 시각을 메모리 저장소와 같게 맞춘다(UPSERT_PART는 datetime()으로 만든다)
SET_CREATED_AT = "MATCH (p:Part {part_no: $part_no}) SET p.created_at = datetime($at)"
REMOVE_CREATED_AT = "MATCH (p:Part {part_no: $part_no}) REMOVE p.created_at"


def _put(tx: Any, row: PartRow) -> None:
    tx.run(q.UPSERT_PART, class_code=row.class_code, part_no=row.part_no, values=row.values, review_id=None,
           origin=ORIGIN_SEED, blocking_key=SEARCH.blocking_key(row.class_code, row.values)).consume()
    if row.created_at is None:
        tx.run(REMOVE_CREATED_AT, part_no=row.part_no).consume()
    else:
        tx.run(SET_CREATED_AT, part_no=row.part_no, at=row.created_at).consume()


@pytest.fixture
def repos(clean_neo4j: Neo4jClient) -> tuple[Neo4jProductRepo, InMemoryProductRepo]:
    loader.sync(clean_neo4j, SEARCH, git=CLEAN, applied_by="test", allow_dirty=False, app_env="test")
    for row in PARTS:
        if row.class_code in SEARCH.classes:  # 계열 없는 Washer는 컴파일이 막아 그래프에 없다(메모리 단위 테스트만)
            clean_neo4j.write(lambda tx, row=row: _put(tx, row))
    return Neo4jProductRepo(clean_neo4j, fmt=part_no_format()), memory_repo(SEARCH)


def operators(plan: dict[str, Any]) -> list[tuple[str, str]]:
    own = [(plan["operatorType"], str(plan.get("args", {}).get("Details", "")))]
    return own + [op for child in plan.get("children", []) for op in operators(child)]


def profile(client: Neo4jClient, query: str, **params: Any) -> list[tuple[str, str]]:
    return client.read(lambda tx: operators(tx.run("PROFILE " + query, **params).consume().profile))


def no_scan(ops: list[tuple[str, str]]) -> bool:
    return not any(op.startswith(("NodeByLabelScan", "AllNodesScan")) for op, _ in ops)


def test_blocked_query_seeks_the_blocking_key_index(repos: tuple[Neo4jProductRepo, InMemoryProductRepo]) -> None:
    ops = profile(repos[0].client, q.SEARCH_CANDIDATES_BLOCKED, class_codes=list(BOLT_FAMILY),
                  blocking_keys=["Bolt|threadSize=M8", "Bolt|threadSize=M10"], limit=10)
    assert any(op.startswith("NodeIndexSeek") and "p:Part(blocking_key)" in details for op, details in ops), ops
    assert no_scan(ops), ops


def test_scope_query_starts_from_the_class_code_index(repos: tuple[Neo4jProductRepo, InMemoryProductRepo]) -> None:
    ops = profile(repos[0].client, q.SEARCH_CANDIDATES_SCOPE, class_codes=list(BOLT_FAMILY), limit=10)
    assert any(op.startswith("NodeUniqueIndexSeek") and "pc:Class(code)" in details for op, details in ops), ops
    assert no_scan(ops), ops


SCOPES: list[list[CandidateScope]] = [
    [CandidateScope(BOLT_FAMILY, ("Bolt|threadSize=M8",))],
    [CandidateScope(("Nut",), ("Nut|material=SUS304|threadSize=M8", "Nut|material=SUS316|threadSize=M8"))],
    [CandidateScope(BOLT_FAMILY, None), CandidateScope(("Nut",), None)],
    [CandidateScope(("HexBolt",), None), CandidateScope(BOLT_FAMILY, None)],  # 겹치는 scope
    [CandidateScope(("HexBolt",), ("Bolt|threadSize=m8",)), CandidateScope(("Nut",), ("Bolt|threadSize=M8",))],
    [CandidateScope(("Fastener",), None)],
]


def by_part_no(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """created_at(표시 문자열)은 저장소마다 표기가 다를 수 있어 빼고, 정렬에 쓰는 created_ms는 그대로 비교한다."""
    return sorted(({k: v for k, v in r.items() if k != "created_at"} for r in rows), key=lambda r: r["part_no"])


@pytest.mark.parametrize("scopes", SCOPES)
def test_search_candidates_matches_memory(repos: tuple[Neo4jProductRepo, InMemoryProductRepo],
                                          scopes: list[CandidateScope]) -> None:
    neo, mem = repos
    neo_rows, mem_rows = neo.search_candidates(scopes, 100), mem.search_candidates(scopes, 100)
    assert by_part_no(neo_rows) == by_part_no(mem_rows)
    assert len({r["part_no"] for r in neo_rows}) == len(neo_rows)
    assert all(r["created_at"] for r in neo_rows if r["created_ms"] is not None)


def test_created_ms_is_epoch_millis_and_missing_time_is_none(repos: tuple[Neo4jProductRepo, InMemoryProductRepo]) -> None:
    rows = {r["part_no"]: r for r in repos[0].search_candidates([CandidateScope(BOLT_FAMILY, None)], 100)}
    assert rows["T-B2"]["created_ms"] - rows["T-B1"]["created_ms"] == 500
    assert rows["T-B6"]["created_ms"] is None and rows["T-B6"]["created_at"] is None
    assert not set(rows["T-B1"]["values"]) & {"created_at", "blocking_key", "part_no", "record_origin"}


def test_search_candidates_stops_at_limit_after_duplicates(repos: tuple[Neo4jProductRepo, InMemoryProductRepo]) -> None:
    neo, _ = repos
    assert len(neo.search_candidates([CandidateScope(BOLT_FAMILY, None), CandidateScope(("Nut",), None)], 3)) == 3
    # 앞 scope가 HexBolt 5건을 읽은 뒤 겹치는 scope에서 새 품목(T-B3)까지 6건을 채운다(중복 때문에 덜 읽지 않는다)
    rows = neo.search_candidates([CandidateScope(("HexBolt",), None), CandidateScope(BOLT_FAMILY, None)], 6)
    assert sorted(r["part_no"] for r in rows) == ["T-B1", "T-B2", "T-B3", "T-B4", "T-B5", "T-B6"]


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize(("class_code", "crits"), REQUESTS, ids=lambda v: v if isinstance(v, str) else None)
def test_narrowed_plan_equals_full_scan_on_neo4j(repos: tuple[Neo4jProductRepo, InMemoryProductRepo], settings: Settings,
                                                 class_code: str, crits: list[Any], mode: str) -> None:
    neo, mem = repos
    full_settings = with_search(settings, max_blocking_keys=0)
    narrowed = ps.search(SEARCH, neo, request(class_code, crits, mode), settings)
    full = ps.search(SEARCH, neo, request(class_code, crits, mode), full_settings)
    assert outcome(narrowed) == outcome(full)
    assert narrowed.scanned <= full.scanned
    assert outcome(narrowed) == outcome(ps.search(SEARCH, mem, request(class_code, crits, mode), settings))


def test_too_broad_on_neo4j(repos: tuple[Neo4jProductRepo, InMemoryProductRepo], settings: Settings) -> None:
    with pytest.raises(ps.SearchTooBroad) as caught:
        ps.search(SEARCH, repos[0], request("Bolt", [eq("length", "30")], "all"), with_search(settings, max_scan=5))
    assert caught.value.narrow_by == [{"prop_key": "threadSize", "label": "나사 규격"}]
    result = ps.search(SEARCH, repos[0], request("Bolt", [eq("length", "30")], "all"), with_search(settings, max_scan=6))
    assert result.scanned == 6 and [i["part_no"] for i in result.items] == ["T-B4", "T-B2", "T-B1"]
