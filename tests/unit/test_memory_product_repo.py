"""시드 검사(plan_seed)와 InMemoryProductRepo(PRD 10.6절). Neo4j 없이."""

from __future__ import annotations

import dataclasses
import shutil
from pathlib import Path

import pytest

from registry.stores.memory_product_repo import InMemoryProductRepo, _Reservation, epoch_millis
from registry.stores.product_repo import RESERVE_SCAN_WINDOW, CandidateScope, ReservationWindowFull
from registry.stores.seed import SeedError, plan_seed
from tests.conftest import part_no_format
from tests.ontology_util import BASE, edit_yaml

SEED_DIR = Path(__file__).resolve().parents[2] / "data" / "seed"
FIRST_NEW = 4  # 시드 3건이 현재 형식의 1~3번을 쓰므로 새 예약은 4번부터


@pytest.fixture
def repo() -> InMemoryProductRepo:
    return InMemoryProductRepo.from_seed(BASE, SEED_DIR, fmt=part_no_format())


@pytest.fixture
def seed(tmp_path: Path) -> Path:
    return Path(shutil.copytree(SEED_DIR, tmp_path / "seed"))


def test_find_by_supplier_part_uses_comparison_key(repo: InMemoryProductRepo) -> None:
    for text in ("HB-0830", "hb0830", "hb 0830"):
        assert repo.find_by_supplier_part("SupplierB", text) == "P-00000000001"
    assert repo.find_by_supplier_part("SupplierA", "HB-0830") is None


def test_find_candidates_filters_by_class_codes_and_blocking_key(repo: InMemoryProductRepo) -> None:
    family = BASE.descendants("Bolt")
    assert [c["part_no"] for c in repo.find_candidates(family, "Bolt|threadSize=M8")] == ["P-00000000001", "P-00000000003"]
    assert [c["part_no"] for c in repo.find_candidates(family, None)] == ["P-00000000001", "P-00000000002", "P-00000000003"]
    assert [c["part_no"] for c in repo.find_candidates(["HexBolt"], "Bolt|threadSize=M8")] == ["P-00000000001"]
    assert repo.find_candidates(family, "Bolt|threadSize=M12") == []


def test_get_part_returns_canonical_values(repo: InMemoryProductRepo) -> None:
    part = repo.get_part("P-00000000003")
    assert part == {"part_no": "P-00000000003", "class_code": "HexFlangeBolt",
                    "values": {"threadSize": "M8", "pitch": 1.25, "threadDirection": "RightHand", "length": 25.0, "material": "SUS304",
                               "surfaceTreatment": "ZincPlated", "strengthGrade": "A2-70", "flangeDiameter": 17.0}}
    assert repo.get_part("B-99999") is None


def test_reservation_is_idempotent_and_void_gives_new_number(repo: InMemoryProductRepo) -> None:
    first = repo.reserve_part_no("01REVIEW")
    assert first == repo.fmt.format(FIRST_NEW)
    assert repo.reserve_part_no("01REVIEW") == first  # 같은 review_id면 같은 번호
    assert repo.reserve_part_no("01OTHER") == repo.fmt.format(FIRST_NEW + 1)
    repo.void_active_reservation("01REVIEW", "part_no_collision")
    assert repo.reserve_part_no("01REVIEW") == repo.fmt.format(FIRST_NEW + 2)  # 폐기한 번호는 다시 쓰지 않는다
    assert [r.status for r in repo.reservations["01REVIEW"]] == ["void", "active"]


def test_void_records_reason_and_time_and_never_reuses(repo: InMemoryProductRepo) -> None:
    """D20: 번호마다 예약 하나, 폐기는 voided_at·void_reason을 남기고 번호는 다시 쓰지 않는다."""
    numbers = []
    for _ in range(3):
        part_no = repo.reserve_part_no("01REVIEW")
        numbers.append(part_no)
        repo.void_active_reservation("01REVIEW", "part_no_collision")
    assert numbers == [repo.fmt.format(FIRST_NEW + i) for i in range(3)]
    history = repo.reservations["01REVIEW"]
    assert [r.part_no for r in history] == numbers and all(r.status == "void" for r in history)
    assert all(r.void_reason == "part_no_collision" and r.voided_at is not None for r in history)
    assert all(r.voided_at >= r.created_at for r in history if r.voided_at)
    assert repo.reserve_part_no("01REVIEW") == repo.fmt.format(FIRST_NEW + 3)


def test_sequence_reset_skips_reserved_numbers(repo: InMemoryProductRepo) -> None:
    """순번이 되돌려져도 이미 예약된 번호(시드의 used, active·void)는 다시 내지 않는다(Neo4j의 part_no 고유와 같은 의미)."""
    a = repo.reserve_part_no("01A")
    b = repo.reserve_part_no("01B")
    repo.void_active_reservation("01B", "part_no_collision")
    repo.next_sequence = 1
    assert (a, b) == (repo.fmt.format(FIRST_NEW), repo.fmt.format(FIRST_NEW + 1))
    assert repo.reserve_part_no("01C") == repo.fmt.format(FIRST_NEW + 2)


def test_large_sequence_reset_finds_next_free_number(repo: InMemoryProductRepo) -> None:
    """예약 200개, 순번 1: 첫 빈 번호 201번을 내고 순번은 그 다음(202)이 된다."""
    for n in range(1, 201):
        repo.reservations[f"01OLD{n}"] = [_Reservation(repo.fmt.format(n), "void")]
    repo.next_sequence = 1
    assert repo.reserve_part_no("01NEW") == repo.fmt.format(201)
    assert repo.next_sequence == 202


def test_reserve_stops_when_scan_window_is_full(repo: InMemoryProductRepo) -> None:
    """순번부터 창 전체가 예약돼 있으면 예약하지 않고 멈춘다(순번·예약 그대로)."""
    for n in range(1, RESERVE_SCAN_WINDOW + 1):
        repo.reservations[f"01OLD{n}"] = [_Reservation(repo.fmt.format(n), "void")]
    repo.next_sequence = 1
    with pytest.raises(ReservationWindowFull, match="Sequence"):
        repo.reserve_part_no("01NEW")
    assert repo.next_sequence == 1 and not repo.reservations.get("01NEW")


def test_void_reason_must_be_in_void_reasons(repo: InMemoryProductRepo) -> None:
    repo.reserve_part_no("01REVIEW")
    with pytest.raises(ValueError, match="폐기 사유"):
        repo.void_active_reservation("01REVIEW", "because")
    assert repo.reservations["01REVIEW"][0].status == "active"


def test_seed_plan_rows(seed: Path) -> None:
    plan = plan_seed(BASE, seed)
    b10234 = next(r for r in plan.parts if r.part_no == "P-00000000001")
    assert b10234.blocking_key == "Bolt|threadSize=M8"
    assert b10234.concepts == [{"prop": "material", "code": "SUS304"}, {"prop": "surfaceTreatment", "code": "ZincPlated"},
                            {"prop": "threadDirection", "code": "RightHand"}]  # 나사 방향(KAN-126)
    assert b10234.supplier_parts == [{"supplier": "SupplierB", "supplier_part_no": "HB-0830", "key": "SupplierB|HB0830"}]
    assert plan.suppliers == {"SupplierA": "가상 협력사 A", "SupplierB": "가상 협력사 B"}


def test_seed_with_unknown_supplier_fails(seed: Path) -> None:
    edit_yaml(seed / "parts.yaml", lambda d: d["parts"][0]["supplier_parts"][0].__setitem__("supplier", "SupplierZ"))
    with pytest.raises(SeedError, match="SupplierZ"):
        plan_seed(BASE, seed)


def test_seed_that_fails_validation_fails(seed: Path) -> None:
    edit_yaml(seed / "parts.yaml", lambda d: d["parts"][1]["props"].__setitem__("material", "Stainless"))
    with pytest.raises(SeedError, match="not_in_allowed"):
        plan_seed(BASE, seed)


def test_seed_with_non_leaf_class_fails(seed: Path) -> None:
    edit_yaml(seed / "parts.yaml", lambda d: d["parts"][1].__setitem__("class", "Bolt"))
    with pytest.raises(SeedError, match="리프 클래스가 아니다"):
        plan_seed(BASE, seed)


def test_from_seed_stamps_every_part_with_the_same_moment(monkeypatch: pytest.MonkeyPatch) -> None:
    """시드는 한 순간에 적재된 것으로 본다. now()가 호출마다 달라져도(느린 실행) 시드 부품의 created_at은 모두 같아서,
    검색 정렬의 둘째 키(created_ms)가 같은 점수의 순서를 흔들지 않는다(CI에서 P-00000000001·003의 순서가 바뀌던 불안정 시험)."""
    import datetime as dt

    from registry.stores import memory_product_repo as mod

    ticks = iter(range(10_000))

    class _Clock(dt.datetime):
        @classmethod
        def now(cls, tz: dt.tzinfo | None = None) -> _Clock:  # type: ignore[override]
            return cls(2026, 11, 11, 9, 0, 0, tzinfo=tz) + dt.timedelta(milliseconds=3 * next(ticks))

    monkeypatch.setattr(mod, "datetime", _Clock)
    seeded = InMemoryProductRepo.from_seed(BASE, SEED_DIR, fmt=part_no_format())
    stamps = {part.created_at for part in seeded.parts.values()}
    assert len(seeded.parts) >= 2 and len(stamps) == 1


def test_from_seed_uses_the_injected_part_no_format() -> None:
    """형식은 생성자로 받는다(CR-001). 다른 형식을 주면 그 형식으로 예약하고, 기본값은 없다(설정을 몰래 읽지 않는다)."""
    from registry.part_no import PartNoFormat

    custom = InMemoryProductRepo.from_seed(BASE, SEED_DIR, fmt=PartNoFormat(prefix="Q-", digits=8))
    assert custom.reserve_part_no("01REVIEW") == "Q-00000001"
    with pytest.raises(TypeError):
        InMemoryProductRepo.from_seed(BASE, SEED_DIR)  # type: ignore[call-arg]


def test_reserve_skips_numbers_taken_by_parts(repo: InMemoryProductRepo) -> None:
    """R2: 순번 자리에 예약 없는 :Part가 있으면 건너뛴다."""
    taken = repo.fmt.format(FIRST_NEW)
    repo.master.parts[taken] = dataclasses.replace(repo.master.parts["P-00000000001"], part_no=taken)
    assert repo.reserve_part_no("01REVIEW") == repo.fmt.format(FIRST_NEW + 1)


# ---------------------------------------------------------------- 검색 후보(CR-005 PS10)

BOLT_FAMILY = ("Bolt", "HexBolt", "HexFlangeBolt")


def part_nos(rows: list[dict[str, object]]) -> list[str]:
    return sorted(str(r["part_no"]) for r in rows)


def test_search_candidates_is_class_and_key_intersection(repo: InMemoryProductRepo) -> None:
    assert part_nos(repo.search_candidates([CandidateScope(("HexBolt",), ("Bolt|threadSize=M8",))], 10)) == [
        "P-00000000001"]
    assert part_nos(repo.search_candidates([CandidateScope(BOLT_FAMILY, ("Bolt|threadSize=M8", "Bolt|threadSize=M10"))],
                                           10)) == ["P-00000000001", "P-00000000002", "P-00000000003"]
    assert repo.search_candidates([CandidateScope(BOLT_FAMILY, ("Bolt|threadSize=m8",))], 10) == []
    assert repo.search_candidates([CandidateScope(("Nut",), None)], 10) == []


def test_search_candidates_unions_scopes_without_duplicates(repo: InMemoryProductRepo) -> None:
    scopes = [CandidateScope(("HexBolt",), None), CandidateScope(BOLT_FAMILY, None),
              CandidateScope(("HexFlangeBolt",), ("Bolt|threadSize=M8",))]
    rows = repo.search_candidates(scopes, 10)
    assert part_nos(rows) == ["P-00000000001", "P-00000000002", "P-00000000003"] and len(rows) == 3


def test_search_candidates_stops_at_limit(repo: InMemoryProductRepo) -> None:
    assert len(repo.search_candidates([CandidateScope(BOLT_FAMILY, None)], 2)) == 2
    assert len(repo.search_candidates([CandidateScope(("HexBolt",), None), CandidateScope(("HexFlangeBolt",), None)],
                                      3)) == 3


def test_search_candidates_rows_drop_meta_fields_and_carry_times(repo: InMemoryProductRepo) -> None:
    repo.master.parts["P-00000000001"].created_at = "2026-10-01T09:00:00.1239+00:00"
    [row] = repo.search_candidates([CandidateScope(("HexBolt",), ("Bolt|threadSize=M8",))], 10)
    assert set(row) == {"part_no", "class_code", "values", "created_at", "created_ms"}
    assert row["values"] == repo.get_part("P-00000000001")["values"]  # type: ignore[index]
    assert not set(row["values"]) & {"created_at", "blocking_key", "part_no"}
    assert row["created_at"] == "2026-10-01T09:00:00.1239+00:00"
    assert row["created_ms"] == epoch_millis("2026-10-01T09:00:00.123+00:00")


@pytest.mark.parametrize(("text", "expected"), [
    ("1970-01-01T00:00:01Z", 1000), ("1970-01-01T00:00:00.0019+00:00", 1),  # 밀리초 아래는 버린다(Neo4j epochMillis)
    ("1970-01-01T09:00:00+09:00", 0), ("1970-01-01T00:00:02", 2000),  # 시간대가 없으면 UTC
    ("2026-10-01T09:00:00.5Z", 1790845200500), ("", None), (None, None), ("어제", None),
])
def test_epoch_millis(text: str | None, expected: int | None) -> None:
    assert epoch_millis(text) == expected


def test_find_by_supplier_part_matches_unicode_hyphens(repo: InMemoryProductRepo) -> None:
    for text in ("HB‐0830", "HB–0830", "HB−0830"):
        assert repo.find_by_supplier_part("SupplierB", text) == "P-00000000001"


def test_seed_with_separator_only_supplier_part_no_fails(seed: Path) -> None:
    """'-'처럼 비교 키가 빈 협력사 품번은 협력사 품번이 아니다. 시드는 조용히 빼지 않고 오류로 알린다."""
    edit_yaml(seed / "parts.yaml", lambda d: d["parts"][0]["supplier_parts"][0].__setitem__("supplier_part_no", "-"))
    with pytest.raises(SeedError, match="협력사 품번"):
        plan_seed(BASE, seed)
