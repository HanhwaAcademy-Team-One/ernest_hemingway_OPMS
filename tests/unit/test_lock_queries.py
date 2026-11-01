"""Neo4j 잠금 순서의 정적 확인(CR-008 6.3절, 불변식 I4). Neo4j 없이 쿼리 문자열과 트랜잭션 본문이 낸 문장 순서를 본다.

관계를 만들거나 지우면 양 끝 노드에 배타 잠금이 걸린다. 그래서
- 예약(reserve_in)·폐기(void_active_in) 트랜잭션은 관계 패턴을 쓰지 않는다(공유 노드 :Class·:Concept·:Supplier를 잠그지 않는다)
- 등록(_register)은 관계를 쓰는 첫 문장보다 :OntologyVersion 잠금(LOCK_CURRENT_VERSION)을 먼저 낸다
가짜 트랜잭션이 본문이 실제로 낸 문장을 모으므로, 본문에 새 문장이 생기면 이 테스트가 그 문장을 함께 검사한다(모르는 문장은 실패).
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from typing import Any

import pytest

from registry.ontology import queries as ontology_queries
from registry.origin import ORIGIN_REVIEW
from registry.stores import product_queries as q
from registry.stores.product_repo import Neo4jProductRepo, RegisterRequest, void_active_in
from tests.conftest import part_no_format

RELATIONSHIP = re.compile(r"-\[|\]-|<-|->|\)\s*--\s*\(")
WRITE_CLAUSE = re.compile(r"\b(CREATE|MERGE|DELETE)\b", re.IGNORECASE)
PINNED = "0.3.0"


def has_relationship(query: str) -> bool:
    return RELATIONSHIP.search(query) is not None


def writes_relationship(query: str) -> bool:
    """관계 패턴과 쓰기 절(CREATE·MERGE·DELETE)이 함께 있는 문장(관계를 만들거나 지운다)."""
    return has_relationship(query) and WRITE_CLAUSE.search(query) is not None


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
    """본문이 낸 문장을 차례로 모으고 정해 둔 행을 돌려준다. 모르는 문장이면 실패한다."""

    def __init__(self, answers: dict[str, list[dict[str, Any]]]) -> None:
        self.answers = answers
        self.queries: list[str] = []

    def run(self, query: str, **_params: Any) -> Result:
        if query not in self.answers:
            pytest.fail(f"테스트가 모르는 문장(답을 더하고 잠금 규칙을 확인한다):\n{query}")
        self.queries.append(query)
        return Result(self.answers[query])


def reservation_answers(recorded: bool, existing: bool) -> dict[str, list[dict[str, Any]]]:
    fmt = part_no_format()
    return {
        q.LOCK_PART_SEQUENCE: [{"next": 1, "prefix": fmt.prefix if recorded else None,
                                "digits": fmt.digits if recorded else None}],
        q.HAS_ISSUED_RESERVATIONS: [{"issued": False}],
        q.RECORD_PART_NO_FORMAT: [],
        q.GET_REVIEW_RESERVATION: [{"part_no": fmt.format(1), "status": "active"}] if existing else [],
        q.FIRST_FREE_PART_NO: [{"offset": 0, "part_no": fmt.format(1)}],
        q.SET_PART_SEQUENCE: [],
        q.CREATE_RESERVATION: [],
        q.VOID_ACTIVE_RESERVATION: [{"part_no": fmt.format(1)}],
    }


@pytest.mark.parametrize(("recorded", "existing"), [(True, False), (False, False), (True, True)])
def test_reservation_and_void_write_no_relationships(recorded: bool, existing: bool) -> None:
    tx = RecordingTx(reservation_answers(recorded, existing))
    repo = Neo4jProductRepo(None, fmt=part_no_format())  # type: ignore[arg-type]  # 열린 트랜잭션 본문만 부른다
    repo.reserve_in(tx, "R1")
    void_active_in(tx, "R1", "rejected")
    assert tx.queries and q.LOCK_PART_SEQUENCE == tx.queries[0]
    assert [query for query in tx.queries if has_relationship(query) or "DELETE" in query.upper()] == []


def test_reservation_queries_listed_in_design_have_no_relationship_pattern() -> None:
    """6.3절이 이름으로 든 예약·폐기 문장(본문이 고르는 갈래와 상관없이)."""
    names = ["LOCK_PART_SEQUENCE", "HAS_ISSUED_RESERVATIONS", "RECORD_PART_NO_FORMAT", "GET_REVIEW_RESERVATION",
             "FIRST_FREE_PART_NO", "SET_PART_SEQUENCE", "CREATE_RESERVATION", "VOID_ACTIVE_RESERVATION"]
    found = {name: getattr(q, name) for name in names}
    assert [name for name, query in found.items() if has_relationship(query) or "DELETE" in query.upper()] == []


def test_checker_sees_relationship_writes() -> None:
    """검사기가 비어 있지 않다: 등록 문장의 관계 쓰기는 잡고, 관계를 읽기만 하는 문장은 쓰기로 보지 않는다."""
    assert all(writes_relationship(query) for query in
               (q.UPSERT_PART, q.RELINK_CONCEPT_VALUES, q.LINK_SUPPLIER_PART, q.LINK_SOURCE_DOC))
    assert not writes_relationship(q.GET_PART) and has_relationship(q.GET_PART)
    assert not writes_relationship(q.ALREADY_REGISTERED)


def register_request(*, link: bool) -> RegisterRequest:
    return RegisterRequest(
        review_id="R1", doc_id="D1", part_no=part_no_format().format(1), class_code="HexBolt", link=link,
        values={"threadSize": "M12", "material": "SUS304"}, concepts=[{"prop": "material", "code": "SUS304"}],
        concept_props=["material"], blocking_key="Bolt|threadSize=M12", lock_key="Bolt|threadSize=M12",
        class_codes=["HexBolt"], supplier_part={"supplier": "SupplierA", "supplier_part_no": "X-1", "source": "input"},
        pinned_version=PINNED, dry_run=False, rescore=lambda _candidates: [], revalidate=lambda _cls, _values: [])


def register_answers() -> dict[str, list[dict[str, Any]]]:
    part_no = part_no_format().format(1)
    return {
        q.ALREADY_REGISTERED: [],
        ontology_queries.LOCK_CURRENT_VERSION: [],
        ontology_queries.CURRENT_VERSION_ONLY: [{"version": PINNED}],
        q.TAKE_DEDUPE_LOCK: [],
        q.FIND_CANDIDATES_BLOCKED: [],
        q.UPSERT_PART: [{"created_by_review": "R1", "record_origin": ORIGIN_REVIEW}],
        q.RELINK_CONCEPT_VALUES: [{"linked": 1}],
        q.LINK_SUPPLIER_PART: [{"taken": []}],
        q.LINK_SOURCE_DOC: [],
        q.GET_PART: [{"part_no": part_no, "class_code": "HexBolt", "values": {"threadSize": "M12"}}],
        q.MARK_RESERVATION_USED: [{"part_no": part_no}],
        q.VOID_ACTIVE_RESERVATION: [],
    }


@pytest.mark.parametrize("link", [False, True])
def test_register_takes_version_lock_before_any_relationship_write(link: bool) -> None:
    tx = RecordingTx(register_answers())
    repo = Neo4jProductRepo(None, fmt=part_no_format())  # type: ignore[arg-type]
    result = repo._register(tx, register_request(link=link))
    assert result.outcome == "committed"
    lock = tx.queries.index(ontology_queries.LOCK_CURRENT_VERSION)
    # 잠금 앞에는 읽기만 있다(재실행 확인 ALREADY_REGISTERED). 관계 쓰기를 포함한 CREATE·MERGE·DELETE는 모두 잠금 뒤다
    assert all(WRITE_CLAUSE.search(query) is None for query in tx.queries[:lock])
    assert any(writes_relationship(query) for query in tx.queries[lock:])
    assert q.LOCK_PART_SEQUENCE not in tx.queries  # 등록은 :Sequence를 잡지 않는다(예약과 공유 잠금이 없다)
