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
from registry.stores.neo4j_client import Neo4jClient, ReadTimedOut
from registry.stores.product_repo import CandidateScope, Neo4jProductRepo, SearchTimedOut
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
        if row.class_code in SEARCH.classes:  # 계열 없는 Spacer는 컴파일이 막아 그래프에 없다(메모리 단위 테스트만)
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
    # 플래너가 통계에 따라 고유 인덱스 탐색(NodeUniqueIndexSeek)이나 인덱스 훑기(NodeIndexScan)를 고른다. 둘 다 :Class(code) 인덱스에서 시작하고
    # 레이블 전체 훑기(NodeByLabelScan·AllNodesScan)가 아니라는 것이 이 시험의 뜻이다
    assert any(op.startswith(("NodeUniqueIndexSeek", "NodeIndexScan")) and "pc:Class(code)" in details for op, details in ops), ops
    assert no_scan(ops), ops


SCOPES: list[list[CandidateScope]] = [
    [CandidateScope(BOLT_FAMILY, ("Bolt|threadSize=M8",))],
    [CandidateScope(("Standoff",), ("Standoff|material=SUS304|threadSize=M8", "Standoff|material=SUS316|threadSize=M8"))],
    [CandidateScope(BOLT_FAMILY, None), CandidateScope(("Standoff",), None)],
    [CandidateScope(("HexBolt",), None), CandidateScope(BOLT_FAMILY, None)],  # 겹치는 scope
    [CandidateScope(("HexBolt",), ("Bolt|threadSize=m8",)), CandidateScope(("Standoff",), ("Bolt|threadSize=M8",))],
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
    assert len(neo.search_candidates([CandidateScope(BOLT_FAMILY, None), CandidateScope(("Standoff",), None)], 3)) == 3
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


# ---------------------------------------------------------------- B2-FIX-B: 타입 가드·읽기 시한


def test_string_created_at_does_not_break_search(repos: tuple[Neo4jProductRepo, InMemoryProductRepo],
                                                 settings: Settings) -> None:
    """created_at이 문자열인 품목이 하나 섞여도(이전·수동 입력) 검색 전체가 실패하지 않는다. 그 품목은 created_ms가 null이라
    같은 점수에서 맨 뒤로 가고, created_at은 원문 그대로 보인다."""
    neo, _ = repos
    neo.client.write(lambda tx: tx.run("MATCH (p:Part {part_no: 'T-B1'}) SET p.created_at = $at",
                                       at="2026-10-01T09:00:00Z").consume())
    rows = {r["part_no"]: r for r in neo.search_candidates([CandidateScope(BOLT_FAMILY, None)], 100)}
    assert rows["T-B1"]["created_ms"] is None and rows["T-B1"]["created_at"] == "2026-10-01T09:00:00Z"
    assert rows["T-B2"]["created_ms"] is not None  # 다른 품목은 그대로
    result = ps.search(SEARCH, neo, request("Bolt", [eq("length", "30")], "all"), settings)
    assert [i["part_no"] for i in result.items] == ["T-B4", "T-B2", "T-B1"]  # T-B1은 시각이 없는 것처럼 맨 뒤


def test_read_timed_raises_read_timed_out(clean_neo4j: Neo4jClient) -> None:
    """서버 쪽 트랜잭션 시한을 넘으면 ReadTimedOut(드라이버가 다시 시도하지 않는 클라이언트 오류)."""
    slow = "UNWIND range(1, 10000000000) AS x WITH x WHERE x < 0 RETURN count(x) AS n"
    with pytest.raises(ReadTimedOut) as caught:
        clean_neo4j.read_timed(lambda tx: tx.run(slow).single(), 0.5)
    assert caught.value.timeout_seconds == 0.5
    assert clean_neo4j.read_timed(lambda tx: tx.run("RETURN 1 AS ok").single()["ok"], 5) == 1


def test_search_candidates_times_out_as_search_timed_out(clean_neo4j: Neo4jClient,
                                                         monkeypatch: pytest.MonkeyPatch) -> None:
    """시한을 건 저장소는 후보 읽기의 시한 초과를 SearchTimedOut으로 바꾼다(느린 쿼리를 같은 매개변수로 끼워 실제 서버에서)."""
    slow = ("UNWIND range(1, 10000000000) AS x WITH x WHERE x < 0 AND size($class_codes) > 0 "
            "RETURN x AS part_no LIMIT $limit")
    monkeypatch.setattr(q, "SEARCH_CANDIDATES_SCOPE", slow)
    repo = Neo4jProductRepo(clean_neo4j, fmt=part_no_format(), search_timeout_seconds=0.5)
    with pytest.raises(SearchTimedOut) as caught:
        repo.search_candidates([CandidateScope(BOLT_FAMILY, None)], 10)
    assert caught.value.timeout_seconds == 0.5
