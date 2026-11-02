"""품목 출처(:Part.record_origin, CR-002)의 저장소 동작. InMemoryProductRepo로 N1·N3·N4·N6을 본다(Neo4j 판은
tests/integration/test_provenance_neo4j.py).

- N1: 시드 번호로 신규 등록하면 소유 확인(Python !=)이 part_no_collision으로 롤백하고 아무것도 바뀌지 않는다(D5)
- N3: parts_created_by_review는 record_origin=review만 고른다(D6). created_by_review로 거르면 None != 'seed'가 참이라 시드가 들어간다
- N4: 협력사 품번 연결은 처음 출처를 지킨다(D9)
- N6: record_origin은 메타 필드라 값·검색에 나오지 않는다(D16)
"""

from __future__ import annotations

import copy
from pathlib import Path

import pytest

from registry.ids import new_ulid
from registry.origin import ORIGIN_REVIEW, ORIGIN_SEED, ORIGINS
from registry.stores.memory_product_repo import InMemoryProductRepo, _Part
from registry.stores.product_repo import RegisterRequest
from tests.conftest import part_no_format
from tests.ontology_util import BASE

SEED_DIR = Path(__file__).resolve().parents[2] / "data" / "seed"
SEED_NO = "P-00000000001"  # 시드 품목. 협력사 품번 SupplierB HB-0830(source=seed)이 연결돼 있다
SEED_SUPPLIER_PART = {"supplier": "SupplierB", "supplier_part_no": "HB-0830"}


@pytest.fixture
def repo() -> InMemoryProductRepo:
    return InMemoryProductRepo.from_seed(BASE, SEED_DIR, fmt=part_no_format())


def request(review_id: str, part_no: str, *, link: bool = False,
            supplier_part: dict[str, str] | None = None) -> RegisterRequest:
    """검사를 모두 통과하는 최소 등록 요청(중복 재판정·재검증은 빈 결과)."""
    return RegisterRequest(
        review_id=review_id, doc_id=f"doc-{review_id}", part_no=part_no, class_code="HexBolt", link=link,
        values={"threadSize": "M12", "length": 50.0}, concepts=[], concept_props=[], blocking_key="Bolt|threadSize=M12",
        lock_key="Bolt|threadSize=M12", class_codes=["HexBolt"], supplier_part=supplier_part,
        pinned_version=BASE.version, dry_run=False, rescore=lambda _candidates: [], revalidate=lambda _cls, _values: [])


def register_new(repo: InMemoryProductRepo, review_id: str, supplier_part: dict[str, str] | None = None) -> str:
    part_no = repo.reserve_part_no(review_id)
    assert repo.register_part(request(review_id, part_no, supplier_part=supplier_part)).outcome == "committed"
    return part_no


def sources(repo: InMemoryProductRepo, part_no: str) -> list[tuple[str, str]]:
    detail = repo.get_part_detail(part_no)
    assert detail is not None
    return [(s["supplier_part_no"], s["source"]) for s in detail["supplier_parts"]]


# ---------------------------------------------------------------------------- 출처 쓰기·읽기


def test_seed_and_registered_parts_carry_origin(repo: InMemoryProductRepo) -> None:
    assert {p.record_origin for p in repo.parts.values()} == {ORIGIN_SEED}
    review_id = new_ulid()
    part_no = register_new(repo, review_id)
    assert (repo.parts[part_no].record_origin, repo.parts[part_no].created_by_review) == (ORIGIN_REVIEW, review_id)
    detail = repo.get_part_detail(part_no)
    assert detail is not None and (detail["record_origin"], detail["created_by_review"]) == (ORIGIN_REVIEW, review_id)
    seed_detail = repo.get_part_detail(SEED_NO)
    assert seed_detail is not None and seed_detail["record_origin"] == ORIGIN_SEED
    assert {p.record_origin for p in repo.parts.values()} <= set(ORIGINS)


def test_record_origin_is_keyword_only_and_required() -> None:
    """위치 인자로 넘긴 created_by_review가 출처 자리에 들어가지 않는다(필수 키워드 필드)."""
    with pytest.raises(TypeError):
        _Part("P-1", "HexBolt", {}, None, "R1")  # type: ignore[call-arg]
    part = _Part("P-1", "HexBolt", {}, None, "R1", record_origin=ORIGIN_REVIEW)
    assert (part.created_by_review, part.record_origin) == ("R1", ORIGIN_REVIEW)


# ---------------------------------------------------------------------------- N1


def test_n1_new_registration_on_seed_number_rolls_back(repo: InMemoryProductRepo) -> None:
    """정상 예약(R2)은 시드 번호를 내지 않으므로 요청을 직접 만든다. 시드는 소유자가 없으므로(None) 롤백한다."""
    seed_part = repo.parts[SEED_NO]
    before_part, before_refs = copy.deepcopy(seed_part), copy.deepcopy(repo.master.supplier_part_refs)
    before_docs, before_seed_reservations = copy.deepcopy(repo.master.source_docs), copy.deepcopy(repo.seed_reservations)
    review_id = new_ulid()
    result = repo.register_part(request(review_id, SEED_NO, supplier_part={**SEED_SUPPLIER_PART, "source": "document"}))
    assert (result.outcome, result.code) == ("rolled_back", "part_no_collision")
    # 시드 품목에는 소유 검토 건이 없다(CR-002 D3)
    assert seed_part.created_by_review is None
    assert result.data == {"part_no": SEED_NO, "created_by_review": None, "record_origin": ORIGIN_SEED}
    assert repo.parts[SEED_NO] == before_part  # 시드 값·출처 그대로
    assert repo.master.supplier_part_refs == before_refs and repo.master.source_docs == before_docs
    assert repo.seed_reservations == before_seed_reservations and repo.reservations == {}


# ---------------------------------------------------------------------------- N3


def test_n3_parts_created_by_review_selects_review_origin_only(repo: InMemoryProductRepo) -> None:
    review_id = new_ulid()
    registered = register_new(repo, review_id)
    broken = part_no_format().format(900)  # P2 위반(손으로 만듦): review인데 created_by_review가 없다
    repo.master.parts[broken] = _Part(broken, "HexBolt", {}, None, None, record_origin=ORIGIN_REVIEW)
    seed_without_owner = part_no_format().format(901)  # 시드 모양(created_by_review 없음)
    repo.master.parts[seed_without_owner] = _Part(seed_without_owner, "HexBolt", {}, None, None,
                                                  record_origin=ORIGIN_SEED)
    assert repo.parts_created_by_review() == [{"part_no": registered, "review_id": review_id},
                                              {"part_no": broken, "review_id": None}]


# ---------------------------------------------------------------------------- N4


def test_n4_relinking_seed_supplier_part_keeps_first_source(repo: InMemoryProductRepo) -> None:
    assert sources(repo, SEED_NO) == [("HB-0830", "seed")]
    for review_id in (new_ulid(), new_ulid()):  # 다른 검토 건 둘이 같은 품번에 다시 확인한다
        relink = request(review_id, SEED_NO, link=True, supplier_part={**SEED_SUPPLIER_PART, "source": "document"})
        assert repo.register_part(relink).outcome == "committed"
        assert repo.register_part(relink).outcome == "committed"  # 같은 검토 건의 재실행
        assert sources(repo, SEED_NO) == [("HB-0830", "seed")]
    assert repo.parts[SEED_NO].record_origin == ORIGIN_SEED


def test_n4_later_review_does_not_overwrite_first_review_link(repo: InMemoryProductRepo) -> None:
    first = new_ulid()
    part_no = register_new(repo, first, supplier_part={"supplier": "SupplierA", "supplier_part_no": "X-1",
                                                       "source": "input"})
    later = request(new_ulid(), part_no, link=True, supplier_part={"supplier": "SupplierA", "supplier_part_no": "X-1",
                                                                   "source": "document"})
    assert repo.register_part(later).outcome == "committed"
    assert sources(repo, part_no) == [("X-1", "input")]
    assert (repo.parts[part_no].record_origin, repo.parts[part_no].created_by_review) == (ORIGIN_REVIEW, first)


# ---------------------------------------------------------------------------- N6


def test_n6_record_origin_is_not_a_value(repo: InMemoryProductRepo) -> None:
    part_no = register_new(repo, new_ulid())
    for no in (SEED_NO, part_no):
        part, detail = repo.get_part(no), repo.get_part_detail(no)
        assert part is not None and detail is not None
        assert "record_origin" not in part["values"] and "record_origin" not in detail["values"]
    assert all("record_origin" not in c["values"] for c in repo.find_candidates(["HexBolt"], None))
    rows, _ = repo.list_parts(None, None, 1, 50)
    assert rows and all("record_origin" not in r["values"] for r in rows)
    assert repo.list_parts(None, ORIGIN_SEED, 1, 50) == ([], 0)  # 'seed'로 검색해도 시드가 걸리지 않는다
    assert repo.list_parts(None, ORIGIN_REVIEW, 1, 50) == ([], 0)


def test_separator_only_supplier_part_no_is_not_stored_or_found(repo: InMemoryProductRepo) -> None:
    """'-'·'/'처럼 비교 키가 빈 협력사 품번은 '없음'이다. 저장하지 않고, 다른 구분 기호로 남의 품번을 찾지 않는다."""
    part_no = register_new(repo, new_ulid(), {"supplier": "SupplierA", "supplier_part_no": "-", "source": "input"})
    assert sources(repo, part_no) == []
    for text in ("-", "/", ".", " "):
        assert repo.find_by_supplier_part("SupplierA", text) is None
