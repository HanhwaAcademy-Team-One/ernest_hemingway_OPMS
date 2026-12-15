"""Neo4jProductRepo가 SUPPLIES를 쓰는 문장의 순서·파라미터를 Neo4j 없이 본다(test_lock_queries와 같은 방식, KAN-supplier-price 6절).

- 쓰기는 협력사 품번 연결 뒤·문서 출처 연결 앞이고, 그 앞에 :DedupeLock(supplies:{협력사}|{품번})을 잡는다
- 같은 값이면 쓰지 않고(keep), 다르면 accept_change일 때만 UPDATE_SUPPLY, 아니면 쓰기 문장 없이 price_conflict로 롤백한다
- :Supplier·:Part를 만드는 문장은 없다(CREATE_SUPPLY·UPDATE_SUPPLY는 MATCH로만 찾는다)
- 재실행 경로(ALREADY_REGISTERED)도 관계를 쓰기 전에 :OntologyVersion 잠금을 먼저 잡는다(I4)
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from typing import Any

import pytest

from registry.ontology import queries as ontology_queries
from registry.stores import product_queries as q
from registry.stores.product_repo import Neo4jProductRepo, RegisterRequest, SupplyWrite
from tests.conftest import part_no_format

PINNED = "0.3.0"
PART_NO = part_no_format().format(1)
EXISTING = {"supplier": "SupplierA", "part_no": PART_NO, "unit_price": "120", "currency": "KRW", "source": "document",
            "review_id": "R0"}


class Result:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self.rows = rows

    def single(self) -> dict[str, Any] | None:
        return self.rows[0] if self.rows else None

    def consume(self) -> None:
        return None

    def __iter__(self) -> Iterator[dict[str, Any]]:
        return iter(self.rows)


class RecordingTx:
    def __init__(self, answers: dict[str, list[dict[str, Any]]]) -> None:
        self.answers = answers
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def run(self, query: str, **params: Any) -> Result:
        if query not in self.answers:
            pytest.fail(f"테스트가 모르는 문장:\n{query}")
        self.calls.append((query, params))
        return Result(self.answers[query])

    @property
    def queries(self) -> list[str]:
        return [query for query, _ in self.calls]


def answers(existing: dict[str, Any] | None, *, supplier_present: bool = True, already: bool = False) -> dict[str, list[dict[str, Any]]]:
    return {
        q.ALREADY_REGISTERED: [{"part_no": PART_NO}] if already else [],
        ontology_queries.LOCK_CURRENT_VERSION: [],
        ontology_queries.CURRENT_VERSION_ONLY: [{"version": PINNED}],
        q.TAKE_DEDUPE_LOCK: [],
        q.GET_PART: [{"part_no": PART_NO, "class_code": "HexBolt", "values": {"threadSize": "M12"}}],
        q.LINK_SUPPLIER_PART: [{"taken": []}],
        q.FIND_SUPPLY: [] if existing is None else [existing],
        q.CREATE_SUPPLY: [{"unit_price": "120"}] if supplier_present else [],
        q.UPDATE_SUPPLY: [{"unit_price": "130"}],
        q.MERGE_OUTBOX_EVENT: [{"event_id": "E1"}],
        q.LINK_SOURCE_DOC: [],
        q.MARK_RESERVATION_USED: [{"part_no": PART_NO}],
        q.VOID_ACTIVE_RESERVATION: [],
    }


def request(supplies: SupplyWrite | None, *, dry_run: bool = False) -> RegisterRequest:
    return RegisterRequest(
        review_id="R1", doc_id="D1", part_no=PART_NO, class_code="HexBolt", link=True, values={"threadSize": "M12"},
        concepts=[], concept_props=[], blocking_key="Bolt|threadSize=M12", lock_key="Bolt|threadSize=M12",
        class_codes=["HexBolt"], supplier_part={"supplier": "SupplierA", "supplier_part_no": "X-1", "source": "input"},
        pinned_version=PINNED, dry_run=dry_run, rescore=lambda _c: [], revalidate=lambda _cls, _values: [], supplies=supplies)


def run(tx: RecordingTx, supplies: SupplyWrite | None) -> Any:
    repo = Neo4jProductRepo(None, fmt=part_no_format())  # type: ignore[arg-type]  # 열린 트랜잭션 본문만 부른다
    return repo._register(tx, request(supplies))


def test_create_takes_supply_lock_after_supplier_part_and_before_source_doc() -> None:
    tx = RecordingTx(answers(None))
    result = run(tx, SupplyWrite.of("SupplierA", "120.0", "krw"))
    assert result.outcome == "committed"
    order = [q.LINK_SUPPLIER_PART, q.TAKE_DEDUPE_LOCK, q.FIND_SUPPLY, q.CREATE_SUPPLY, q.MERGE_OUTBOX_EVENT, q.LINK_SOURCE_DOC]
    positions = [tx.queries.index(query) for query in order]
    assert positions == sorted(positions)
    lock = next(params for query, params in tx.calls if query == q.TAKE_DEDUPE_LOCK)
    assert lock == {"key": f"supplies:SupplierA|{PART_NO}"}
    create = next(params for query, params in tx.calls if query == q.CREATE_SUPPLY)
    assert create == {"supplier": "SupplierA", "part_no": PART_NO, "unit_price": "120", "currency": "KRW",
                      "source": "document", "review_id": "R1"}


def test_no_supplies_means_no_supply_statements() -> None:
    tx = RecordingTx(answers(None))
    assert run(tx, None).outcome == "committed"
    assert not {q.TAKE_DEDUPE_LOCK, q.FIND_SUPPLY, q.CREATE_SUPPLY, q.UPDATE_SUPPLY, q.MERGE_OUTBOX_EVENT} & set(tx.queries)


def test_same_value_writes_nothing() -> None:
    tx = RecordingTx(answers(EXISTING))
    assert run(tx, SupplyWrite.of("SupplierA", "120", "KRW", source="input")).outcome == "committed"
    assert q.CREATE_SUPPLY not in tx.queries and q.UPDATE_SUPPLY not in tx.queries
    assert q.MERGE_OUTBOX_EVENT not in tx.queries  # keep은 이벤트가 없다


def test_different_value_without_accept_rolls_back_before_any_supply_write() -> None:
    from registry.stores.product_repo import Rollback

    tx = RecordingTx(answers(EXISTING))
    with pytest.raises(Rollback) as exc:
        run(tx, SupplyWrite.of("SupplierA", "130", "KRW"))
    assert (exc.value.result.outcome, exc.value.result.code) == ("rolled_back", "price_conflict")
    assert q.CREATE_SUPPLY not in tx.queries and q.UPDATE_SUPPLY not in tx.queries and q.LINK_SOURCE_DOC not in tx.queries
    assert q.MERGE_OUTBOX_EVENT not in tx.queries  # price_conflict는 이벤트가 없다


def test_accept_change_uses_update_and_never_rewrites_origin() -> None:
    tx = RecordingTx(answers(EXISTING))
    assert run(tx, SupplyWrite.of("SupplierA", "130", "KRW", accept_change=True)).outcome == "committed"
    assert q.UPDATE_SUPPLY in tx.queries and q.CREATE_SUPPLY not in tx.queries
    assert "source" not in q.UPDATE_SUPPLY and "review_id" not in q.UPDATE_SUPPLY  # 처음 출처 유지
    assert tx.queries.index(q.UPDATE_SUPPLY) < tx.queries.index(q.MERGE_OUTBOX_EVENT) < tx.queries.index(q.LINK_SOURCE_DOC)
    event = next(params for query, params in tx.calls if query == q.MERGE_OUTBOX_EVENT)
    assert event["event_key"] == f"supply.price_changed:SupplierA|{PART_NO}:R1" and event["type"] == "supply.price_changed"
    assert event["origin"] == "review" and json.loads(event["payload"])["previous_unit_price"] == "120"


def test_missing_supplier_rolls_back_instead_of_creating_it() -> None:
    from registry.stores.product_repo import Rollback

    tx = RecordingTx(answers(None, supplier_present=False))
    with pytest.raises(Rollback) as exc:
        run(tx, SupplyWrite.of("SupplierA", "120", "KRW"))
    assert exc.value.result.code == "revalidation_failed" and exc.value.result.data["reason"] == "supplier_missing"


def test_supply_statements_never_create_nodes() -> None:
    """SUPPLIES의 쓰기 문장은 :Supplier·:Part를 MERGE·CREATE하지 않는다(MATCH로만 찾는다). 관계만 MERGE한다."""
    for statement in (q.CREATE_SUPPLY, q.UPDATE_SUPPLY):
        assert re.search(r"\b(?:MERGE|CREATE)\s*\(\s*\w*\s*:(?:Supplier|Part)\b", statement) is None
        assert statement.count("MATCH") >= 1
    assert "MERGE (s)-[r:SUPPLIES]->(p)" in q.CREATE_SUPPLY and "ON CREATE SET" in q.CREATE_SUPPLY


def test_already_registered_path_takes_the_version_lock_before_the_relationship_write() -> None:
    tx = RecordingTx(answers(None, already=True))
    result = run(tx, SupplyWrite.of("SupplierA", "120", "KRW"))
    assert result.outcome == "committed"
    assert tx.queries.index(ontology_queries.LOCK_CURRENT_VERSION) < tx.queries.index(q.CREATE_SUPPLY)
    assert q.LINK_SOURCE_DOC not in tx.queries and q.LINK_SUPPLIER_PART not in tx.queries  # 3~6단계는 그대로 건너뛴다


def test_already_registered_path_without_supplies_takes_no_lock() -> None:
    tx = RecordingTx(answers(None, already=True))
    assert run(tx, None).outcome == "committed"
    assert ontology_queries.LOCK_CURRENT_VERSION not in tx.queries

