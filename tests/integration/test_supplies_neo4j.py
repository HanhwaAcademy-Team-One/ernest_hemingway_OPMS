"""(협력사, 부품) 단가 SUPPLIES·협력사 생성·reconcile 검사 16의 Neo4j 판(KAN-supplier-price 6절). testcontainers Neo4j.

- SUPPLIES MERGE: 같은 쌍에 관계 하나, 같은 값은 무변경, 다른 값은 price_conflict 롤백(처음 review_id 유지), accept_change는 값만 갱신
- 롤백은 협력사·부품 노드를 만들지 않고 아무것도 남기지 않는다(dry_run·재검증 실패·협력사 없음 포함)
- InMemoryProductRepo와 같은 작업 순서를 돌려 등록 결과·find_supply·list_supplies·list_suppliers·검사 16 읽기가 같다
- 같은 쌍의 동시 쓰기는 하나만 이기고 관계는 하나뿐이다
- seed load는 이미 있는 협력사 이름을 덮어쓰지 않는다(경고만)
"""

from __future__ import annotations

import shutil
import threading
from pathlib import Path
from typing import Any

import pytest

from registry.config import PROJECT_ROOT
from registry.ontology import ddl, loader
from registry.state import Issue
from registry.stores.memory_product_repo import InMemoryProductRepo
from registry.stores.neo4j_client import Neo4jClient
from registry.stores.product_repo import (
    Neo4jProductRepo, RegisterRequest, RegisterResult, SupplierNameConflict, SupplyWrite,
)
from registry.stores.registry_audit import InMemoryRegistryAudit, Neo4jRegistryAudit, audit_supplies
from registry.supply import InvalidSupplyValue
from tests.conftest import part_no_format
from tests.ontology_util import BASE, edit_yaml

pytestmark = pytest.mark.neo4j

SEED_DIR = PROJECT_ROOT / "data" / "seed"
CLEAN = loader.GitState(commit="0" * 40, dirty=False)
SEED_NO = "P-00000000001"

Repos = tuple[Neo4jProductRepo, InMemoryProductRepo]


@pytest.fixture
def seeded(clean_neo4j: Neo4jClient) -> Neo4jClient:
    clean_neo4j.schema(ddl.ALL)
    loader.sync(clean_neo4j, BASE, git=CLEAN, applied_by="test", allow_dirty=False, app_env="test")
    loader.seed_load(clean_neo4j, BASE, SEED_DIR, fmt=part_no_format())
    return clean_neo4j


@pytest.fixture
def repos(seeded: Neo4jClient) -> Repos:
    return (Neo4jProductRepo(seeded, fmt=part_no_format()),
            InMemoryProductRepo.from_seed(BASE, SEED_DIR, fmt=part_no_format()))


def one(client: Neo4jClient, query: str, **params: Any) -> Any:
    record = client.read(lambda tx: tx.run(query, **params).single())
    return None if record is None else record[0]


def counts(client: Neo4jClient) -> tuple[int, int]:
    return one(client, "MATCH (n) RETURN count(n)"), one(client, "MATCH ()-[r]->() RETURN count(r)")


def relation(client: Neo4jClient, supplier: str, part_no: str) -> dict[str, Any] | None:
    """SUPPLIES 관계의 속성 전부(검사하려는 모양을 그대로 본다)."""
    return client.read(lambda tx: next(iter(
        [dict(r["props"]) for r in tx.run("MATCH (:Supplier {code: $s})-[r:SUPPLIES]->(:Part {part_no: $p}) "
                                          "RETURN properties(r) AS props", s=supplier, p=part_no)]), None))


def issue_list() -> list[Issue]:
    return [Issue(stage="register", level="error", prop_key="length", code="x", message="x", data=None)]


def request(review_id: str, part_no: str, *, supplies: SupplyWrite | None, link: bool = True, doc_id: str | None = None,
            dry_run: bool = False, revalidate_errors: bool = False) -> RegisterRequest:
    return RegisterRequest(
        review_id=review_id, doc_id=doc_id or f"doc-{review_id}", part_no=part_no, class_code="HexBolt", link=link,
        values={"threadSize": "M12", "length": 50.0}, concepts=[], concept_props=[], blocking_key="Bolt|threadSize=M12",
        lock_key="Bolt|threadSize=M12", class_codes=["HexBolt"], supplier_part=None, pinned_version=BASE.version,
        dry_run=dry_run, rescore=lambda _candidates: [],
        revalidate=lambda _cls, _values: issue_list() if revalidate_errors else [], supplies=supplies)


def price(supplier: str = "SupplierA", value: str = "120", currency: str = "KRW", *, accept: bool = False) -> SupplyWrite:
    return SupplyWrite.of(supplier, value, currency, accept_change=accept)


def outcome(result: RegisterResult) -> tuple[str, str | None, dict[str, Any]]:
    return result.outcome, result.code, result.data


# ---------------------------------------------------------------------------- Neo4j 관계 모양


def test_supplies_is_one_relationship_per_pair_with_first_origin(seeded: Neo4jClient, repos: Repos) -> None:
    neo, _ = repos
    assert neo.register_part(request("R1", SEED_NO, supplies=price())).outcome == "committed"
    first = relation(seeded, "SupplierA", SEED_NO)
    assert first is not None and {k: first[k] for k in ("unitPrice", "currency", "source", "review_id")} == {
        "unitPrice": "120", "currency": "KRW", "source": "document", "review_id": "R1"}  # 단가는 문자열 하나
    assert "created_at" in first
    for review_id in ("R1", "R2"):  # 같은 검토 건의 재실행, 다른 검토 건의 같은 값
        assert neo.register_part(request(review_id, SEED_NO, supplies=SupplyWrite.of(
            "SupplierA", "120.00", "krw", source="input"))).outcome == "committed"
    assert relation(seeded, "SupplierA", SEED_NO) == first  # 처음 출처 그대로
    assert one(seeded, "MATCH ()-[r:SUPPLIES]->() RETURN count(r)") == 1


def test_price_is_not_a_part_property_nor_a_new_node(seeded: Neo4jClient, repos: Repos) -> None:
    neo, _ = repos
    before = one(seeded, "MATCH (p:Part {part_no: $p}) RETURN properties(p)", p=SEED_NO)
    nodes_before = one(seeded, "MATCH (n) RETURN count(n)")
    neo.register_part(request("R1", SEED_NO, supplies=price()))
    after = one(seeded, "MATCH (p:Part {part_no: $p}) RETURN properties(p)", p=SEED_NO)
    assert {k: v for k, v in after.items() if k != "updated_at"} == {k: v for k, v in before.items() if k != "updated_at"}
    # 새로 생긴 노드는 문서 출처(:SourceDoc), 같은 쌍의 쓰기를 직렬화하는 :DedupeLock, ERP outbox 이벤트(:OutboxEvent, 7절)뿐이다.
    # 협력사·부품 노드를 만들지 않는다
    assert one(seeded, "MATCH (n) RETURN count(n)") == nodes_before + 3
    assert one(seeded, "MATCH (e:OutboxEvent) RETURN count(e)") == 1
    assert one(seeded, "MATCH (l:DedupeLock {key: $k}) RETURN count(l)", k=f"supplies:SupplierA|{SEED_NO}") == 1


def test_conflict_rolls_back_and_keeps_first_review(seeded: Neo4jClient, repos: Repos) -> None:
    neo, _ = repos
    neo.register_part(request("R1", SEED_NO, supplies=price()))
    before, rel = counts(seeded), relation(seeded, "SupplierA", SEED_NO)
    result = neo.register_part(request("R2", SEED_NO, supplies=price(value="130")))
    assert (result.outcome, result.code) == ("rolled_back", "price_conflict")
    assert result.data == {"supplier": "SupplierA", "part_no": SEED_NO, "existing_unit_price": "120",
                           "existing_currency": "KRW", "unit_price": "130", "currency": "KRW"}
    assert counts(seeded) == before and relation(seeded, "SupplierA", SEED_NO) == rel  # 문서 연결도 남지 않는다
    assert one(seeded, "MATCH (d:SourceDoc {doc_id: 'doc-R2'}) RETURN count(d)") == 0


def test_accept_change_updates_value_only(seeded: Neo4jClient, repos: Repos) -> None:
    neo, _ = repos
    neo.register_part(request("R1", SEED_NO, supplies=price()))
    created_at = relation(seeded, "SupplierA", SEED_NO)["created_at"]  # type: ignore[index]
    assert neo.register_part(request("R2", SEED_NO, supplies=SupplyWrite.of(
        "SupplierA", "130", "usd", accept_change=True, source="input"))).outcome == "committed"
    rel = relation(seeded, "SupplierA", SEED_NO)
    assert rel is not None
    assert (rel["unitPrice"], rel["currency"], rel["source"], rel["review_id"], rel["created_at"]) == (
        "130", "USD", "document", "R1", created_at)  # 값만 바뀌고 처음 source·review_id·만든 시각은 그대로
    assert "updated_at" in rel and one(seeded, "MATCH ()-[r:SUPPLIES]->() RETURN count(r)") == 1


@pytest.mark.parametrize("kind", ["dry_run", "revalidation", "unknown_supplier"])
def test_rollbacks_leave_nothing_behind(seeded: Neo4jClient, repos: Repos, kind: str) -> None:
    neo, _ = repos
    before = counts(seeded)
    if kind == "dry_run":
        result = neo.register_part(request("R1", SEED_NO, supplies=price(), dry_run=True))
        assert result.outcome == "dry_run"
    elif kind == "revalidation":
        part_no = neo.reserve_part_no("R1")
        before = counts(seeded)
        result = neo.register_part(request("R1", part_no, link=False, supplies=price(), revalidate_errors=True))
        assert (result.outcome, result.code) == ("rolled_back", "revalidation_failed")
    else:
        result = neo.register_part(request("R1", SEED_NO, supplies=price("NoSuchSupplier")))
        assert (result.outcome, result.code) == ("rolled_back", "revalidation_failed")
        assert result.data == {"props": [], "reason": "supplier_missing", "supplier": "NoSuchSupplier"}
        assert one(seeded, "MATCH (s:Supplier {code: 'NoSuchSupplier'}) RETURN count(s)") == 0  # 협력사를 만들지 않는다
    assert counts(seeded) == before
    assert one(seeded, "MATCH ()-[r:SUPPLIES]->() RETURN count(r)") == 0


def test_already_registered_path_writes_the_supply_of_another_review(seeded: Neo4jClient, repos: Repos) -> None:
    neo, _ = repos
    assert neo.register_part(request("R1", SEED_NO, supplies=price("SupplierA", "120"), doc_id="shared")).outcome == "committed"
    assert neo.register_part(request("R2", SEED_NO, supplies=price("SupplierB", "99", "USD"), doc_id="shared")).outcome == "committed"
    assert relation(seeded, "SupplierB", SEED_NO)["review_id"] == "R2"  # type: ignore[index]
    before = counts(seeded)
    assert neo.register_part(request("R2", SEED_NO, supplies=price("SupplierB", "99", "USD"), doc_id="shared")).outcome == "committed"
    neo.create_supplier("NewCo", "신규 협력사")
    before = counts(seeded)
    dry = neo.register_part(request("R3", SEED_NO, supplies=price("NewCo", "5"), doc_id="shared", dry_run=True))
    assert dry.outcome == "dry_run" and counts(seeded) == before and neo.find_supply("NewCo", SEED_NO) is None
    conflict = neo.register_part(request("R4", SEED_NO, supplies=price("SupplierB", "5"), doc_id="shared"))
    assert (conflict.outcome, conflict.code) == ("rolled_back", "price_conflict")


# ---------------------------------------------------------------------------- 협력사 생성


def test_create_supplier_matches_memory(repos: Repos, seeded: Neo4jClient) -> None:
    neo, mem = repos
    for repo in (neo, mem):
        assert repo.create_supplier("NewCo", "신규 협력사") is True
        assert repo.create_supplier("NewCo", " 신규 협력사 ") is False
        with pytest.raises(SupplierNameConflict):
            repo.create_supplier("NewCo", "다른 이름")
        with pytest.raises(SupplierNameConflict):
            repo.create_supplier("SupplierA", "바꾼 이름")  # 시드 협력사의 이름도 덮어쓰지 않는다
        for code, name in (("", "x"), ("A|B", "x"), ("ok", "  ")):
            with pytest.raises(InvalidSupplyValue):
                repo.create_supplier(code, name)
    assert neo.list_suppliers() == mem.list_suppliers() == [
        {"code": "NewCo", "name": "신규 협력사"}, {"code": "SupplierA", "name": "가상 협력사 A"},
        {"code": "SupplierB", "name": "가상 협력사 B"}]
    assert one(seeded, "MATCH (s:Supplier {code: 'NewCo'}) RETURN count(s)") == 1  # 고유 제약 아래 하나


def test_create_supplier_fills_the_name_of_a_nameless_supplier(seeded: Neo4jClient, repos: Repos) -> None:
    """협력사 품번 연결(MERGE)이 이름 없이 만든 노드에는 이름을 채우고 새로 만든 것으로 세지 않는다."""
    neo, _ = repos
    seeded.write(lambda tx: tx.run("MERGE (:Supplier {code: 'Bare'})").consume())
    assert neo.create_supplier("Bare", "이름 채움") is False
    assert one(seeded, "MATCH (s:Supplier {code: 'Bare'}) RETURN s.name") == "이름 채움"
    with pytest.raises(SupplierNameConflict):
        neo.create_supplier("Bare", "또 다른 이름")


def test_supplier_made_by_add_can_have_a_supply_in_both(repos: Repos, seeded: Neo4jClient) -> None:
    neo, mem = repos
    for repo in (neo, mem):
        repo.create_supplier("NewCo", "신규 협력사")
        assert repo.register_part(request("R1", SEED_NO, supplies=price("NewCo", "7"))).outcome == "committed"
    assert neo.find_supply("NewCo", SEED_NO) == mem.find_supply("NewCo", SEED_NO)


# ---------------------------------------------------------------------------- 두 구현의 동치


def script(repo: Neo4jProductRepo | InMemoryProductRepo) -> list[tuple[str, str | None, dict[str, Any]]]:
    """같은 작업 순서. 결과는 (outcome, code, data)의 목록."""
    repo.create_supplier("NewCo", "신규 협력사")
    out = [
        outcome(repo.register_part(request("R1", SEED_NO, supplies=price("SupplierA", "120")))),
        outcome(repo.register_part(request("R2", SEED_NO, supplies=price("SupplierA", "120.0", "krw")))),  # 멱등
        outcome(repo.register_part(request("R3", SEED_NO, supplies=price("SupplierA", "130")))),  # 충돌
        outcome(repo.register_part(request("R4", SEED_NO, supplies=price("SupplierA", "120", "USD")))),  # 통화만 다름
        outcome(repo.register_part(request("R5", SEED_NO, supplies=price("SupplierA", "125", "KRW", accept=True)))),
        outcome(repo.register_part(request("R6", SEED_NO, supplies=price("SupplierB", "9.5", "USD")))),
        outcome(repo.register_part(request("R7", SEED_NO, supplies=price("NewCo", "1"), dry_run=True))),  # 되돌려져 R9가 새로 만든다
        outcome(repo.register_part(request("R8", SEED_NO, supplies=price("NoSuchSupplier")))),
        outcome(repo.register_part(request("R9", SEED_NO, supplies=price("NewCo", "7"), doc_id="shared"))),
        outcome(repo.register_part(request("R10", SEED_NO, supplies=price("NewCo", "8"), doc_id="shared"))),  # 재실행 경로의 충돌
    ]
    part_no = repo.reserve_part_no("R11")
    out.append(outcome(repo.register_part(request("R11", part_no, link=False, supplies=price("SupplierB", "3.50", "usd")))))
    part_no = repo.reserve_part_no("R12")
    out.append(outcome(repo.register_part(request("R12", part_no, link=False, supplies=price("SupplierB", "3"),
                                                  revalidate_errors=True))))
    return out


def comparable(repo: Neo4jProductRepo | InMemoryProductRepo) -> dict[str, Any]:
    return {
        "suppliers": repo.list_suppliers(),
        "supplies": repo.list_supplies(None, None, 1, 100),
        "page": repo.list_supplies(None, None, 2, 3),
        "by_supplier": repo.list_supplies("SupplierB", None, 1, 100),
        "by_part": repo.list_supplies(None, SEED_NO, 1, 100),
        "both": repo.list_supplies("NewCo", SEED_NO, 1, 100),
        "found": repo.find_supply("SupplierA", SEED_NO),
        "missing": (repo.find_supply("SupplierA", "P-00000000002"), repo.find_supply("NoSuch", SEED_NO)),
    }


def test_neo4j_and_memory_agree_on_every_step(repos: Repos) -> None:
    neo, mem = repos
    neo_out, mem_out = script(neo), script(mem)
    assert neo_out == mem_out
    assert [o[:2] for o in neo_out] == [
        ("committed", None), ("committed", None), ("rolled_back", "price_conflict"), ("rolled_back", "price_conflict"),
        ("committed", None), ("committed", None), ("dry_run", None), ("rolled_back", "revalidation_failed"),
        ("committed", None), ("rolled_back", "price_conflict"), ("committed", None), ("rolled_back", "revalidation_failed")]
    assert comparable(neo) == comparable(mem)
    found = neo.find_supply("SupplierA", SEED_NO)
    assert found is not None and (found["unit_price"], found["review_id"]) == ("125", "R1")


def test_check16_reads_agree(repos: Repos, seeded: Neo4jClient) -> None:
    neo, mem = repos
    script(neo), script(mem)
    # 출처가 없는 관계(검사 16a)도 두 구현이 같게 읽는다. Neo4j에는 속성을 지워서, 메모리에는 None으로
    seeded.write(lambda tx: tx.run("MATCH (:Supplier {code: 'SupplierB'})-[r:SUPPLIES]->(:Part {part_no: $p}) "
                                   "REMOVE r.review_id, r.source", p=SEED_NO).consume())
    mem.master.supplies[("SupplierB", SEED_NO)].update(review_id=None, source=None)
    neo_rows, mem_rows = Neo4jRegistryAudit(seeded).supply_provenance(), InMemoryRegistryAudit(mem).supply_provenance()
    assert neo_rows == mem_rows and len(neo_rows) == 4
    known = {"R1"}.__contains__
    assert audit_supplies(neo_rows, known) == audit_supplies(mem_rows, known)
    found = audit_supplies(neo_rows, known)
    assert [(r["supplier"], r["part_no"]) for r in found.missing_review] == [("SupplierB", SEED_NO)]
    assert [(r["supplier"], r["review_id"]) for r in found.unknown_review] == [("NewCo", "R9"), ("SupplierB", "R11")]


# ---------------------------------------------------------------------------- 동시 쓰기


def test_concurrent_writes_to_one_pair_leave_one_relationship(seeded: Neo4jClient, repos: Repos) -> None:
    """같은 쌍에 다른 값을 동시에 쓰면 하나만 이기고 관계는 하나다. 진 쪽은 price_conflict로 롤백한다(순서와 무관한 단언)."""
    neo, _ = repos
    values = ["120", "130", "140", "120", "130", "140"]
    results: dict[int, RegisterResult] = {}
    barrier = threading.Barrier(len(values))

    def work(i: int) -> None:
        barrier.wait()
        results[i] = neo.register_part(request(f"RC{i}", SEED_NO, supplies=price(value=values[i])))

    threads = [threading.Thread(target=work, args=(i,)) for i in range(len(values))]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=120)
    assert len(results) == len(values)
    assert one(seeded, "MATCH ()-[r:SUPPLIES]->() RETURN count(r)") == 1
    final = neo.find_supply("SupplierA", SEED_NO)
    assert final is not None and final["unit_price"] in set(values)
    for i, result in results.items():
        if values[i] == final["unit_price"]:
            assert result.outcome == "committed", (i, result)
        else:
            assert (result.outcome, result.code) == ("rolled_back", "price_conflict"), (i, result)
    winner = [i for i in results if f"RC{i}" == final["review_id"]]
    assert len(winner) == 1 and values[winner[0]] == final["unit_price"]  # 처음 쓴 검토 건이 출처로 남는다


# ---------------------------------------------------------------------------- seed load와 이름


@pytest.fixture
def seed_copy(tmp_path: Path) -> Path:
    return Path(shutil.copytree(SEED_DIR, tmp_path / "seed"))


def test_seed_load_does_not_overwrite_a_supplier_name(clean_neo4j: Neo4jClient) -> None:
    """registry supplier add로 만든 협력사와 같은 코드가 suppliers.yaml에 있으면 seed load가 이름을 덮지 않고 경고만 한다."""
    neo = Neo4jProductRepo(clean_neo4j, fmt=part_no_format())
    clean_neo4j.schema(ddl.ALL)
    loader.sync(clean_neo4j, BASE, git=CLEAN, applied_by="test", allow_dirty=False, app_env="test")
    assert neo.create_supplier("SupplierA", "내가 만든 이름") is True
    plan = loader.seed_load(clean_neo4j, BASE, SEED_DIR, fmt=part_no_format())
    assert one(clean_neo4j, "MATCH (s:Supplier {code: 'SupplierA'}) RETURN s.name") == "내가 만든 이름"
    assert one(clean_neo4j, "MATCH (s:Supplier {code: 'SupplierB'}) RETURN s.name") == "가상 협력사 B"  # 새 협력사는 yaml 이름으로
    assert [w for w in plan.warnings if "SupplierA" in w and "내가 만든 이름" in w and "가상 협력사 A" in w]
    again = loader.seed_load(clean_neo4j, BASE, SEED_DIR, fmt=part_no_format())  # 멱등. 같은 경고를 다시 낸다
    assert again.warnings == plan.warnings and one(clean_neo4j, "MATCH (s:Supplier) RETURN count(s)") == 2


def test_seed_load_same_name_has_no_warning_and_fills_nameless(seeded: Neo4jClient) -> None:
    again = loader.seed_load(seeded, BASE, SEED_DIR, fmt=part_no_format())
    assert [w for w in again.warnings if "협력사" in w and "유지한다" in w] == []
    seeded.write(lambda tx: tx.run("MATCH (s:Supplier {code: 'SupplierA'}) REMOVE s.name").consume())
    loader.seed_load(seeded, BASE, SEED_DIR, fmt=part_no_format())
    assert one(seeded, "MATCH (s:Supplier {code: 'SupplierA'}) RETURN s.name") == "가상 협력사 A"  # 이름 없는 노드에는 채운다


def test_seed_yaml_rename_does_not_rename_existing_supplier(seeded: Neo4jClient, seed_copy: Path) -> None:
    edit_yaml(seed_copy / "suppliers.yaml", lambda d: d["suppliers"]["SupplierA"].__setitem__("name", "바뀐 yaml 이름"))
    plan = loader.seed_load(seeded, BASE, seed_copy, fmt=part_no_format())
    assert one(seeded, "MATCH (s:Supplier {code: 'SupplierA'}) RETURN s.name") == "가상 협력사 A"
    assert any("SupplierA" in w and "바뀐 yaml 이름" in w for w in plan.warnings)
