"""registry seed load와 Neo4jOntologySource(PRD 10.4절 7번, 10.5절). testcontainers Neo4j."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

import pytest

from registry.ontology import loader
from registry.ontology.source import Neo4jOntologySource, OntologyVersionNotFound
from registry.part_no import PartNoFormatMismatch
from registry.stores.neo4j_client import Neo4jClient
from registry.stores.product_repo import Neo4jProductRepo
from registry.stores.seed import SeedError
from tests.conftest import part_no_format
from tests.ontology_util import BASE, compile_dir, copy_fixture, edit_yaml, set_version

pytestmark = pytest.mark.neo4j

SEED_DIR = Path(__file__).resolve().parents[2] / "data" / "seed"
# CR-001 이전의 시드 번호. 현재 접두어(P-)로 시작하지 않아 예약 없이 적재된다(D-a2)
OTHER_PREFIX_SEED = {0: "B-10234", 1: "B-10235", 2: "F-2001"}
CLEAN = loader.GitState(commit="0" * 40, dirty=False)


def _sync(client: Neo4jClient, compiled: Any) -> None:
    loader.sync(client, compiled, git=CLEAN, applied_by="test", allow_dirty=False, app_env="test")


def _counts(client: Neo4jClient) -> tuple[int, int]:
    return (client.read(lambda tx: tx.run("MATCH (n) RETURN count(n)").single()[0]),
            client.read(lambda tx: tx.run("MATCH ()-[r]->() RETURN count(r)").single()[0]))


def _one(client: Neo4jClient, query: str) -> dict[str, Any]:
    return client.read(lambda tx: tx.run(query).single().data())


@pytest.fixture
def synced(clean_neo4j: Neo4jClient) -> Neo4jClient:
    _sync(clean_neo4j, BASE)
    return clean_neo4j


def test_seed_load_writes_parts_and_is_idempotent(synced: Neo4jClient) -> None:
    loader.seed_load(synced, BASE, SEED_DIR, fmt=part_no_format())
    first = _counts(synced)
    loader.seed_load(synced, BASE, SEED_DIR, fmt=part_no_format())
    assert _counts(synced) == first

    part = _one(synced, "MATCH (p:Part {part_no: 'P-00000000001'})-[:INSTANCE_OF]->(c:Class) "
                        "RETURN c.code AS cls, p.blocking_key AS bk, p.length AS length, p.created_by_review AS by, "
                        "p.record_origin AS origin")
    # 시드 품목에는 소유 검토 건이 없고 출처는 record_origin이다(CR-002 D3, 승인된 사양 변경)
    assert part == {"cls": "HexBolt", "bk": "Bolt|threadSize=M8", "length": 30.0, "by": None, "origin": "seed"}
    link = _one(synced, "MATCH (s:Supplier {code: 'SupplierB'})<-[:OF_SUPPLIER]-(sp:SupplierPart)-[r:REFERS_TO]->"
                        "(p:Part) RETURN sp.key AS key, sp.supplier_part_no AS no, r.source AS source, p.part_no AS part")
    assert link == {"key": "SupplierB|HB0830", "no": "HB-0830", "source": "seed", "part": "P-00000000001"}
    values = synced.read(lambda tx: [r.data() for r in tx.run(
        "MATCH (:Part {part_no: 'P-00000000003'})-[h:HAS_VALUE]->(x:Concept) RETURN h.prop AS prop, x.code AS code ORDER BY prop")])
    assert values == [{"prop": "material", "code": "SUS304"}, {"prop": "surfaceTreatment", "code": "ZincPlated"},
                      {"prop": "threadDirection", "code": "RightHand"}]  # 정식 시드에 나사 방향(KAN-126)
    assert _one(synced, "MATCH (s:Sequence {name: 'part'}) RETURN s.next AS next") == {"next": 4}  # 시드 1~3번 다음
    assert _one(synced, "MATCH (p:Part) RETURN count(p) AS n") == {"n": 3}


def test_changed_concept_value_relinks_has_value(synced: Neo4jClient, tmp_path: Path) -> None:
    loader.seed_load(synced, BASE, SEED_DIR, fmt=part_no_format())
    seed = Path(shutil.copytree(SEED_DIR, tmp_path / "seed"))
    edit_yaml(seed / "parts.yaml", lambda d: d["parts"][0]["props"].__setitem__("material", "SUS316"))
    loader.seed_load(synced, BASE, seed, fmt=part_no_format())
    rows = synced.read(lambda tx: [r["code"] for r in tx.run(
        "MATCH (:Part {part_no: 'P-00000000001'})-[:HAS_VALUE {prop: 'material'}]->(x:Concept) RETURN x.code AS code")])
    assert rows == ["SUS316"]


def test_invalid_seed_writes_nothing(synced: Neo4jClient, tmp_path: Path) -> None:
    seed = Path(shutil.copytree(SEED_DIR, tmp_path / "seed"))
    edit_yaml(seed / "parts.yaml", lambda d: d["parts"][2]["props"].pop("flangeDiameter"))
    before = _counts(synced)
    with pytest.raises(SeedError, match="missing_required"):
        loader.seed_load(synced, BASE, seed, fmt=part_no_format())
    assert _counts(synced) == before


def test_neo4j_ontology_source_reads_current_and_caches(synced: Neo4jClient, tmp_path: Path) -> None:
    source = Neo4jOntologySource(synced)
    assert source.current_version() == "0.3.0"
    snapshot = source.load("0.3.0")
    assert snapshot == BASE and source.load("0.3.0") is snapshot

    src = copy_fixture(tmp_path / "ontology")
    edit_yaml(src / "constraints.yaml", lambda d: d["constraints"]["Bolt"]["length"].__setitem__("max", 200))
    set_version(src, "0.4.0")
    _sync(synced, compile_dir(src))
    assert source.current_version() == "0.4.0"  # 검토 중 sync를 알아챈다
    assert source.load("0.3.0") is snapshot  # 고정한 옛 버전은 그대로
    assert source.load("0.4.0").classes["HexBolt"].properties["length"].max == 200
    with pytest.raises(OntologyVersionNotFound):
        source.load("9.9.9")


def test_neo4j_ontology_source_without_sync(clean_neo4j: Neo4jClient) -> None:
    with pytest.raises(OntologyVersionNotFound, match="ontology sync"):
        Neo4jOntologySource(clean_neo4j).current_version()


# ---------------------------------------------------------------------------- CR-001 시드 예약(T0, D-a·D-a2·V1)


def _seed_with(tmp_path: Path, part_nos: dict[int, str]) -> Path:
    """data/seed를 복사해 parts.yaml의 i번째 품번을 바꾼다."""
    seed = Path(shutil.copytree(SEED_DIR, tmp_path / "seed"))

    def change(data: Any) -> None:
        for i, part_no in part_nos.items():
            data["parts"][i]["part_no"] = part_no
    edit_yaml(seed / "parts.yaml", change)
    return seed


def _reservations(client: Neo4jClient) -> list[dict[str, Any]]:
    return client.read(lambda tx: [r.data() for r in tx.run(
        "MATCH (r:PartReservation) RETURN r.part_no AS part_no, r.origin AS origin, r.status AS status, "
        "r.review_id AS review_id, r.used_at IS NOT NULL AS has_used_at ORDER BY part_no")])


def _sequence(client: Neo4jClient) -> dict[str, Any]:
    return _one(client, "MATCH (s:Sequence {name: 'part'}) "
                        "RETURN s.next AS next, s.prefix AS prefix, s.digits AS digits")


def test_seed_in_current_format_gets_used_seed_reservations(synced: Neo4jClient, tmp_path: Path) -> None:
    fmt = part_no_format()
    seed = _seed_with(tmp_path, {1: OTHER_PREFIX_SEED[1]})  # 현재 형식 1·3번과 다른 접두어 하나
    loader.seed_load(synced, BASE, seed, fmt=fmt)
    expected = [{"part_no": fmt.format(n), "origin": "seed", "status": "used", "review_id": None, "has_used_at": True}
                for n in (1, 3)]
    assert _reservations(synced) == expected  # 다른 접두어는 예약 없이(D-a2)
    assert _sequence(synced) == {"next": 4, "prefix": fmt.prefix, "digits": fmt.digits}
    first = _counts(synced)
    loader.seed_load(synced, BASE, seed, fmt=fmt)  # 다시 해도 같다(MERGE)
    assert _counts(synced) == first and _reservations(synced) == expected and _sequence(synced)["next"] == 4
    assert Neo4jProductRepo(synced, fmt=fmt).reserve_part_no("R1") == fmt.format(4)


def test_seed_with_other_prefix_has_no_reservation_and_records_format(synced: Neo4jClient, tmp_path: Path) -> None:
    fmt = part_no_format()
    loader.seed_load(synced, BASE, _seed_with(tmp_path, OTHER_PREFIX_SEED), fmt=fmt)
    assert _reservations(synced) == []
    assert _sequence(synced) == {"next": 1, "prefix": fmt.prefix, "digits": fmt.digits}


def test_seed_keeps_a_larger_sequence(synced: Neo4jClient) -> None:
    fmt = part_no_format()
    synced.write(lambda tx: tx.run("CREATE (:Sequence {name: 'part', next: 10, prefix: $prefix, digits: $digits})",
                                   prefix=fmt.prefix, digits=fmt.digits).consume())
    loader.seed_load(synced, BASE, SEED_DIR, fmt=fmt)  # 시드 최대 순번 3
    assert _sequence(synced)["next"] == 10  # next = max(next, 최대 순번 + 1)


def test_seed_with_same_prefix_but_wrong_format_writes_nothing(synced: Neo4jClient, tmp_path: Path) -> None:
    """V1: 현재 접두어로 시작하는데 형식이 틀리면 실패하고 아무것도 쓰지 않는다. 메시지에 기대 형식 예를 보인다."""
    fmt = part_no_format()
    wrong = f"{fmt.prefix}{'0' * (fmt.digits - 2)}1"  # 자릿수 하나 모자람
    seed = _seed_with(tmp_path, {1: wrong})
    before = _counts(synced)
    with pytest.raises(SeedError, match=wrong) as caught:
        loader.seed_load(synced, BASE, seed, fmt=fmt)
    assert fmt.format(1) in str(caught.value)
    assert _counts(synced) == before


def test_seed_clashing_with_review_reservation_writes_nothing(synced: Neo4jClient, tmp_path: Path) -> None:
    fmt = part_no_format()
    issued = Neo4jProductRepo(synced, fmt=fmt).reserve_part_no("R1")  # 검토 건이 먼저 받은 번호
    seed = _seed_with(tmp_path, {0: issued})
    before = (_counts(synced), _reservations(synced), _sequence(synced))
    with pytest.raises(SeedError, match=issued):
        loader.seed_load(synced, BASE, seed, fmt=fmt)
    assert (_counts(synced), _reservations(synced), _sequence(synced)) == before


def test_seed_load_refuses_a_different_recorded_format(synced: Neo4jClient) -> None:
    fmt = part_no_format()
    synced.write(lambda tx: tx.run("CREATE (:Sequence {name: 'part', next: 1, prefix: $prefix, digits: $digits})",
                                   prefix=fmt.prefix, digits=fmt.digits + 1).consume())
    before = _counts(synced)
    with pytest.raises(PartNoFormatMismatch):
        loader.seed_load(synced, BASE, SEED_DIR, fmt=fmt)
    assert _counts(synced) == before
