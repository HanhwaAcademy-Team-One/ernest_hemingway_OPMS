"""품목 출처(:Part.record_origin, CR-002)의 Neo4j 판. testcontainers Neo4j.

- N2: 시드 번호로 신규 등록하면 Python 소유 확인이 part_no_collision으로 롤백한다. SET p += $values가 확인보다 앞이어도 시드 값은 그대로다
- N5: seed load가 출처를 쓰고, 출처가 seed가 아닌(또는 없는) 기존 :Part가 있으면 SeedError로 아무것도 쓰지 않는다(D7)
- 두 구현 비교: Neo4jProductRepo와 InMemoryProductRepo가 등록·연결 뒤에도 같은 상세·출처를 낸다(D9·D6, N3)
- N6: record_origin은 메타 필드라 값·검색에 나오지 않는다(D16)
- 이전 전 품목: 출처 없는 :Part의 상세는 예외 없이 record_origin None이다(D10. 오류로 바꾸는 것은 API 층)
"""

from __future__ import annotations

from typing import Any

import pytest

from registry.config import PROJECT_ROOT
from registry.ids import new_ulid
from registry.ontology import loader
from registry.ops_commands import MIGRATE_PARTS
from registry.origin import ORIGIN_REVIEW, ORIGIN_SEED
from registry.stores.memory_product_repo import InMemoryProductRepo, _Part
from registry.stores.neo4j_client import Neo4jClient
from registry.stores.part_migration import LEGACY_SEED_REVIEW_ID
from registry.stores.product_repo import Neo4jProductRepo, RegisterRequest
from registry.stores.seed import SEED_SOURCE, SeedError, supplier_part_key
from tests.conftest import part_no_format
from tests.ontology_util import BASE

pytestmark = pytest.mark.neo4j

SEED_DIR = PROJECT_ROOT / "data" / "seed"
CLEAN = loader.GitState(commit="0" * 40, dirty=False)
SEED_NO = "P-00000000001"  # 협력사 품번 SupplierB HB-0830(source=seed)이 연결된 시드 품목
SEED_SUPPLIER_PART = {"supplier": "SupplierB", "supplier_part_no": "HB-0830"}

Repos = tuple[Neo4jProductRepo, InMemoryProductRepo]


def run(client: Neo4jClient, query: str, **params: Any) -> None:
    client.write(lambda tx: tx.run(query, **params).consume())


def one(client: Neo4jClient, query: str, **params: Any) -> Any:
    record = client.read(lambda tx: tx.run(query, **params).single())
    return None if record is None else record[0]


def counts(client: Neo4jClient) -> tuple[int, int]:
    return one(client, "MATCH (n) RETURN count(n)"), one(client, "MATCH ()-[r]->() RETURN count(r)")


def properties(client: Neo4jClient, part_no: str) -> dict[str, Any]:
    return dict(one(client, "MATCH (p:Part {part_no: $p}) RETURN properties(p)", p=part_no))


def hand_made_part(client: Neo4jClient, part_no: str, **props: Any) -> None:
    """손으로 만드는 :Part(이전 전 데이터, P2 위반 재현). 속성은 파라미터 맵으로 넣는다."""
    run(client, "MATCH (c:Class {code: 'HexBolt'}) CREATE (p:Part {part_no: $p})-[:INSTANCE_OF]->(c) SET p += $props",
        p=part_no, props=props)


def request(review_id: str, part_no: str, *, link: bool = False,
            supplier_part: dict[str, str] | None = None) -> RegisterRequest:
    """검사를 모두 통과하는 최소 등록 요청(중복 재판정·재검증은 빈 결과)."""
    return RegisterRequest(
        review_id=review_id, doc_id=f"doc-{review_id}", part_no=part_no, class_code="HexBolt", link=link,
        values={"threadSize": "M12", "length": 50.0}, concepts=[], concept_props=[], blocking_key="Bolt|threadSize=M12",
        lock_key="Bolt|threadSize=M12", class_codes=["HexBolt"], supplier_part=supplier_part,
        pinned_version=BASE.version, dry_run=False, rescore=lambda _candidates: [], revalidate=lambda _cls, _values: [])


def comparable(detail: dict[str, Any] | None) -> dict[str, Any]:
    """created_at(시각)을 빼고 doc_ids를 정렬한 상세(두 구현 비교용)."""
    assert detail is not None
    return {**{k: v for k, v in detail.items() if k != "created_at"}, "doc_ids": sorted(detail["doc_ids"])}


@pytest.fixture
def synced(clean_neo4j: Neo4jClient) -> Neo4jClient:
    loader.sync(clean_neo4j, BASE, git=CLEAN, applied_by="test", allow_dirty=False, app_env="test")
    return clean_neo4j


@pytest.fixture
def seeded(synced: Neo4jClient) -> Neo4jClient:
    loader.seed_load(synced, BASE, SEED_DIR, fmt=part_no_format())
    return synced


@pytest.fixture
def repos(seeded: Neo4jClient) -> Repos:
    fmt = part_no_format()
    return Neo4jProductRepo(seeded, fmt=fmt), InMemoryProductRepo.from_seed(BASE, SEED_DIR, fmt=fmt)


# ---------------------------------------------------------------------------- N2


def test_n2_new_registration_on_seed_number_rolls_back(seeded: Neo4jClient) -> None:
    repo = Neo4jProductRepo(seeded, fmt=part_no_format())
    before_props, before_detail, before_counts = properties(seeded, SEED_NO), repo.get_part_detail(SEED_NO), counts(seeded)
    result = repo.register_part(request(new_ulid(), SEED_NO, supplier_part={**SEED_SUPPLIER_PART, "source": "document"}))
    assert (result.outcome, result.code) == ("rolled_back", "part_no_collision")
    # 시드 품목에는 소유 검토 건이 없다(CR-002 D3)
    assert "created_by_review" not in before_props
    assert result.data == {"part_no": SEED_NO, "created_by_review": None, "record_origin": ORIGIN_SEED}
    assert properties(seeded, SEED_NO) == before_props  # SET p += $values는 롤백됐다
    assert repo.get_part_detail(SEED_NO) == before_detail and counts(seeded) == before_counts


# ---------------------------------------------------------------------------- N5


def test_n5_seed_load_writes_origin_and_is_idempotent(seeded: Neo4jClient) -> None:
    def shape() -> list[dict[str, Any]]:
        return seeded.read(lambda tx: [r.data() for r in tx.run(
            "MATCH (p:Part) OPTIONAL MATCH (:SupplierPart)-[r:REFERS_TO]->(p) "
            "RETURN p.part_no AS part_no, p.record_origin AS origin, 'created_by_review' IN keys(p) AS has_creator, "
            "collect(r.source) AS sources, collect(keys(r)) AS link_keys ORDER BY part_no")])

    first = shape()
    # 새 모양: created_by_review 속성이 없고, 시드 협력사 품번 연결에도 review_id가 없다(D3·D8)
    assert first == [
        {"part_no": "P-00000000001", "origin": ORIGIN_SEED, "has_creator": False, "sources": [SEED_SOURCE],
         "link_keys": [["source"]]},
        {"part_no": "P-00000000002", "origin": ORIGIN_SEED, "has_creator": False, "sources": [], "link_keys": []},
        {"part_no": "P-00000000003", "origin": ORIGIN_SEED, "has_creator": False, "sources": [], "link_keys": []}]
    before = counts(seeded)
    loader.seed_load(seeded, BASE, SEED_DIR, fmt=part_no_format())
    assert shape() == first and counts(seeded) == before


@pytest.mark.parametrize(("props", "message"), [
    ({"record_origin": ORIGIN_REVIEW, "created_by_review": "R-other"}, "출처가 review"),
    ({"created_by_review": LEGACY_SEED_REVIEW_ID}, MIGRATE_PARTS),  # 이전 전(출처 없음)
])
def test_n5_seed_load_refuses_part_of_other_origin(synced: Neo4jClient, props: dict[str, Any], message: str) -> None:
    hand_made_part(synced, "P-00000000002", length=99.0, **props)
    before_counts, before_props = counts(synced), properties(synced, "P-00000000002")
    with pytest.raises(SeedError) as raised:
        loader.seed_load(synced, BASE, SEED_DIR, fmt=part_no_format())
    [error] = raised.value.errors
    assert error.startswith("P-00000000002:") and message in error
    assert counts(synced) == before_counts and properties(synced, "P-00000000002") == before_props  # 아무것도 쓰지 않았다


def test_n5_seed_load_reports_origin_problem_with_other_errors(synced: Neo4jClient) -> None:
    """출처 문제(D7)를 모은 뒤 다른 SeedError(협력사 품번 점유)가 나도 모은 목록이 사라지지 않고 한 번에 보고된다.
    점유 오류는 시드 첫 품목(P-00000000001)에서, 출처 문제는 그 뒤 품목(P-00000000002)에서 난다."""
    other = part_no_format().format(900)
    hand_made_part(synced, other, record_origin=ORIGIN_REVIEW, created_by_review=new_ulid())
    run(synced, "MATCH (p:Part {part_no: $p}) CREATE (:SupplierPart {key: $key, supplier_part_no: 'HB-0830'})"
                "-[:REFERS_TO {source: 'input', review_id: p.created_by_review}]->(p)",
        p=other, key=supplier_part_key("SupplierB", "HB-0830"))
    hand_made_part(synced, "P-00000000002", record_origin=ORIGIN_REVIEW, created_by_review="R-other")
    before = counts(synced)
    with pytest.raises(SeedError) as raised:
        loader.seed_load(synced, BASE, SEED_DIR, fmt=part_no_format())
    errors = raised.value.errors
    assert [e.split(":")[0] for e in errors] == ["P-00000000001", "P-00000000002"], errors
    assert other in errors[0] and "출처가 review" in errors[1]
    assert counts(synced) == before  # 아무것도 쓰지 않았다


# ---------------------------------------------------------------------------- 두 구현 비교


def link_flow(repo: Neo4jProductRepo | InMemoryProductRepo, first: str, later: str, last: str) -> str:
    """신규 등록(협력사 품번 input) → 시드 협력사 품번을 다른 검토 건이 재확인(document) → 나중 검토 건이 같은 연결(document)."""
    new_sp = {"supplier": "SupplierA", "supplier_part_no": "X-1"}
    part_no = repo.reserve_part_no(first)
    for req in (request(first, part_no, supplier_part={**new_sp, "source": "input"}),
                request(later, SEED_NO, link=True, supplier_part={**SEED_SUPPLIER_PART, "source": "document"}),
                request(last, part_no, link=True, supplier_part={**new_sp, "source": "document"})):
        done = repo.register_part(req)
        assert done.outcome == "committed", done
    return part_no


def test_detail_matches_memory_after_registration_and_relinks(repos: Repos) -> None:
    """시드 직후만이 아니라 신규 등록과 연결 뒤에도 두 구현의 상세(출처 포함)가 같다(D9: 처음 출처를 지킨다)."""
    neo, mem = repos
    first, later, last = new_ulid(), new_ulid(), new_ulid()
    part_no = link_flow(neo, first, later, last)
    assert link_flow(mem, first, later, last) == part_no
    for no in (SEED_NO, part_no):
        assert comparable(neo.get_part_detail(no)) == comparable(mem.get_part_detail(no))
    seed_detail, new_detail = neo.get_part_detail(SEED_NO), neo.get_part_detail(part_no)
    assert seed_detail is not None and new_detail is not None
    assert [(s["supplier_part_no"], s["source"]) for s in seed_detail["supplier_parts"]] == [("HB-0830", SEED_SOURCE)]
    assert [(s["supplier_part_no"], s["source"]) for s in new_detail["supplier_parts"]] == [("X-1", "input")]
    assert (new_detail["record_origin"], new_detail["created_by_review"]) == (ORIGIN_REVIEW, first)
    assert seed_detail["record_origin"] == ORIGIN_SEED
    review_ids = neo.client.read(lambda tx: [r["review_id"] for r in tx.run(
        "MATCH (:SupplierPart {key: $key})-[r:REFERS_TO]->() RETURN r.review_id AS review_id",
        key=supplier_part_key("SupplierA", "X-1"))])
    assert review_ids == [first]  # 처음 연결한 검토 건


def test_n3_parts_created_by_review_matches_memory(repos: Repos) -> None:
    """record_origin=review만 고른다. P2 위반(review인데 created_by_review 없음)도 두 구현이 같게 낸다."""
    neo, mem = repos
    review_id = new_ulid()
    for repo in repos:
        part_no = repo.reserve_part_no(review_id)
        assert repo.register_part(request(review_id, part_no)).outcome == "committed"
    broken, legacy = part_no_format().format(900), part_no_format().format(901)
    hand_made_part(neo.client, broken, record_origin=ORIGIN_REVIEW)
    mem.master.parts[broken] = _Part(broken, "HexBolt", {}, None, None, record_origin=ORIGIN_REVIEW)
    hand_made_part(neo.client, legacy, created_by_review="R-legacy")  # 이전 전(출처 없음)은 추정하지 않고 빠진다
    expected = [{"part_no": part_no_format().format(4), "review_id": review_id}, {"part_no": broken, "review_id": None}]
    assert neo.parts_created_by_review() == mem.parts_created_by_review() == expected


# ---------------------------------------------------------------------------- 이전 전 품목·N6


def test_part_without_origin_detail_returns_none_origin(seeded: Neo4jClient) -> None:
    repo = Neo4jProductRepo(seeded, fmt=part_no_format())
    legacy = part_no_format().format(902)
    hand_made_part(seeded, legacy, created_by_review=LEGACY_SEED_REVIEW_ID)
    detail = repo.get_part_detail(legacy)
    assert detail is not None and detail["record_origin"] is None
    assert detail["created_by_review"] == LEGACY_SEED_REVIEW_ID


def test_n6_record_origin_is_not_a_value(repos: Repos) -> None:
    neo, _ = repos
    review_id = new_ulid()
    part_no = neo.reserve_part_no(review_id)
    assert neo.register_part(request(review_id, part_no)).outcome == "committed"
    for no in (SEED_NO, part_no):
        part, detail = neo.get_part(no), neo.get_part_detail(no)
        assert part is not None and detail is not None
        assert "record_origin" not in part["values"] and "record_origin" not in detail["values"]
    assert all("record_origin" not in c["values"] for c in neo.find_candidates(["HexBolt"], None))
    rows, _ = neo.list_parts(None, None, 1, 50)
    assert len(rows) == 4 and all("record_origin" not in r["values"] for r in rows)
    assert neo.list_parts(None, ORIGIN_SEED, 1, 50) == ([], 0)  # 'seed'로 검색해도 시드가 걸리지 않는다
    assert neo.list_parts(None, ORIGIN_REVIEW, 1, 50) == ([], 0)
