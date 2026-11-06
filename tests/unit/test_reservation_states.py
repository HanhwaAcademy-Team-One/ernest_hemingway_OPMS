"""품번 예약 상태 기계(CR-001 3절 #neo4j). InMemoryProductRepo로 전이 표 T0~T7과 허용하지 않는 전이 표를 행마다 확인한다.

T5·T6의 위치(register·review 노드)와 T8~T10(reconcile·migrate)은 다른 단위의 테스트가 본다. 여기서는 저장소 동작만 본다.
전이 테스트는 끝날 때마다 불변식 1~6(assert_invariants)을 확인한다.
"""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path

import pytest

from registry.config import PROJECT_ROOT
from registry.origin import ORIGIN_REVIEW, check_origin
from registry.part_no import (
    PartNoExhausted, PartNoFormat, PartNoFormatMismatch, PartNoFormatUnrecorded,
)
from registry.stores.memory_product_repo import InMemoryProductRepo, _Part, _Reservation
from registry.stores.product_repo import (
    RESERVE_SCAN_WINDOW, RegisterRequest, ReservationWindowFull, format_to_record,
)
from registry.stores.seed import SeedError
from tests.conftest import part_no_format
from tests.ontology_util import BASE, edit_yaml

SEED_DIR = PROJECT_ROOT / "data" / "seed"
# CR-001 이전의 시드 번호. 현재 접두어(P-)로 시작하지 않아 예약 없이 적재된다(D-a2). 순번 1부터 보는 전이 테스트의 저장소에 쓴다
OTHER_PREFIX_SEED = {0: "B-10234", 1: "B-10235", 2: "F-2001"}


# ---------------------------------------------------------------------------- 도우미


@dataclass(frozen=True)
class Snapshot:
    """불변식 5·6을 비교하려고 남기는 이전 상태: 번호별 예약 상태와 :Part 번호."""

    statuses: dict[str, str]
    parts: frozenset[str]


def statuses(repo: InMemoryProductRepo) -> dict[str, str]:
    out = {r.part_no: r.status for rs in repo.reservations.values() for r in rs}
    return out | {no: r.status for no, r in repo.seed_reservations.items()}


def snapshot(repo: InMemoryProductRepo) -> Snapshot:
    return Snapshot(statuses(repo), frozenset(repo.parts))


def assert_invariants(repo: InMemoryProductRepo, before: Snapshot | None = None,
                      unreserved_parts: frozenset[str] = frozenset()) -> None:
    """불변식 1~6. unreserved_parts는 테스트가 일부러 예약 없이 만든 :Part(손상 재현)라 불변식 4에서 뺀다."""
    review = [(rid, r) for rid, rs in repo.reservations.items() for r in rs]
    numbers = [r.part_no for _, r in review] + list(repo.seed_reservations)
    assert len(numbers) == len(set(numbers)), "번호마다 예약은 하나다(part_no 고유)"
    for rid, rs in repo.reservations.items():
        assert all(r.origin == "review" for r in rs), rid
        assert sum(r.status == "active" for r in rs) <= 1, f"불변식 1: {rid}"
        assert sum(r.status == "used" for r in rs) <= 1, f"불변식 2: {rid}"
        assert all(r.status in ("active", "used", "void") for r in rs), rid
    for part_no, r in repo.seed_reservations.items():
        assert (r.part_no, r.origin, r.status) == (part_no, "seed", "used"), f"불변식 3: {part_no}"
    used = {r.part_no for _, r in review if r.status == "used"} | set(repo.seed_reservations)
    for part_no in repo.parts:
        if repo.fmt.matches(part_no) and part_no not in unreserved_parts:
            assert part_no in used, f"불변식 4: {part_no}"
    if before is None:
        return
    now = statuses(repo)
    for part_no, status in before.statuses.items():
        assert part_no in now, f"예약은 지우지 않는다: {part_no}"
        if status != "active":
            assert now[part_no] == status, f"불변식 5: {part_no} {status} → {now[part_no]}"
    for part_no in set(now) - set(before.statuses):
        assert part_no not in before.parts, f"불변식 6: {part_no}는 :Part가 있던 번호다"


def request(review_id: str, part_no: str, *, link: bool = False, dry_run: bool = False,
            doc_id: str | None = None) -> RegisterRequest:
    """검사를 모두 통과하는 최소 등록 요청(중복 재판정·재검증은 빈 결과). doc_id를 주면 같은 문서의 다른 검토 건을 흉내 낸다."""
    return RegisterRequest(
        review_id=review_id, doc_id=doc_id or f"doc-{review_id}", part_no=part_no, class_code="HexBolt", link=link,
        values={"threadSize": "M12", "length": 50.0}, concepts=[], concept_props=[], blocking_key="Bolt|threadSize=M12",
        lock_key="Bolt|threadSize=M12", class_codes=["HexBolt"], supplier_part=None, pinned_version=BASE.version,
        dry_run=dry_run, rescore=lambda _candidates: [], revalidate=lambda _cls, _values: [])


def review_reservation(repo: InMemoryProductRepo, review_id: str, part_no: str) -> tuple[str, str, str | None]:
    r = next(r for r in repo.reservations[review_id] if r.part_no == part_no)
    return r.origin, r.status, r.void_reason


@pytest.fixture
def fmt() -> PartNoFormat:
    return part_no_format()


@pytest.fixture
def repo(fmt: PartNoFormat, tmp_path: Path) -> InMemoryProductRepo:
    """다른 접두어의 시드(B-, F-)만 있는 저장소. 현재 접두어가 아니라 시드 예약이 없고 순번이 1이다(D-a2)."""
    return InMemoryProductRepo.from_seed(BASE, seed_with(tmp_path, OTHER_PREFIX_SEED), fmt=fmt)


def seed_with(tmp_path: Path, part_nos: dict[int, str]) -> Path:
    """data/seed를 복사해 parts.yaml의 i번째 품번을 바꾼다."""
    seed = Path(shutil.copytree(SEED_DIR, tmp_path / "seed"))

    def change(data: dict) -> None:  # type: ignore[type-arg]
        for i, part_no in part_nos.items():
            data["parts"][i]["part_no"] = part_no
    edit_yaml(seed / "parts.yaml", change)
    return seed


# ---------------------------------------------------------------------------- 전이 표 T0~T7


def test_t0_seed_in_current_format_gets_used_seed_reservation(fmt: PartNoFormat, tmp_path: Path) -> None:
    seed = seed_with(tmp_path, {1: OTHER_PREFIX_SEED[1]})  # 현재 형식 1·3번과 다른 접두어 하나
    repo = InMemoryProductRepo.from_seed(BASE, seed, fmt=fmt)
    assert sorted(repo.seed_reservations) == [fmt.format(1), fmt.format(3)]
    assert all(r.used_at is not None for r in repo.seed_reservations.values())
    assert repo.next_sequence == 4  # max(1, 최대 순번 3 + 1)
    other = OTHER_PREFIX_SEED[1]
    assert other in repo.parts and other not in repo.seed_reservations  # 다른 접두어는 예약 없이(D-a2)
    assert_invariants(repo)
    before = snapshot(repo)
    assert repo.reserve_part_no("01NEW") == fmt.format(4)  # 시드 번호를 건너뛴다
    assert_invariants(repo, before)


def test_t0_seed_with_other_prefix_has_no_reservation(repo: InMemoryProductRepo) -> None:
    assert repo.seed_reservations == {} and repo.next_sequence == 1
    assert set(OTHER_PREFIX_SEED.values()) <= set(repo.parts)
    assert_invariants(repo)


def test_t1_reserve_creates_active_review_reservation(repo: InMemoryProductRepo, fmt: PartNoFormat) -> None:
    before = snapshot(repo)
    part_no = repo.reserve_part_no("01A")
    assert part_no == fmt.format(1) and repo.next_sequence == 2
    assert review_reservation(repo, "01A", part_no) == ("review", "active", None)
    assert_invariants(repo, before)


def test_t2_same_review_gets_the_same_active_number(repo: InMemoryProductRepo) -> None:
    first = repo.reserve_part_no("01A")
    before = snapshot(repo)
    assert repo.reserve_part_no("01A") == first and repo.next_sequence == 2
    assert len(repo.reservations["01A"]) == 1
    assert_invariants(repo, before)


def test_t3_new_registration_commit_marks_used(repo: InMemoryProductRepo) -> None:
    part_no = repo.reserve_part_no("01A")
    before = snapshot(repo)
    assert repo.register_part(request("01A", part_no)).outcome == "committed"
    assert review_reservation(repo, "01A", part_no) == ("review", "used", None)
    assert repo.reservations["01A"][0].used_at is not None
    assert_invariants(repo, before)
    # 재실행(ALREADY_REGISTERED)은 전환 없이 committed
    assert repo.register_part(request("01A", part_no)).outcome == "committed"
    assert_invariants(repo, before)


def test_t3_dry_run_keeps_active(repo: InMemoryProductRepo) -> None:
    part_no = repo.reserve_part_no("01A")
    assert repo.register_part(request("01A", part_no, dry_run=True)).outcome == "dry_run"
    assert review_reservation(repo, "01A", part_no) == ("review", "active", None)
    assert part_no not in repo.parts
    assert_invariants(repo)


def test_t4_link_commit_voids_active_as_linked(repo: InMemoryProductRepo) -> None:
    part_no = repo.reserve_part_no("01A")  # 신규로 예약한 뒤 되돌아와 기존 품번에 연결
    before = snapshot(repo)
    assert repo.register_part(request("01A", OTHER_PREFIX_SEED[0], link=True)).outcome == "committed"
    assert review_reservation(repo, "01A", part_no) == ("review", "void", "linked")
    assert_invariants(repo, before)


def test_t4_link_dry_run_keeps_active(repo: InMemoryProductRepo) -> None:
    part_no = repo.reserve_part_no("01A")
    assert repo.register_part(request("01A", OTHER_PREFIX_SEED[0], link=True, dry_run=True)).outcome == "dry_run"
    assert review_reservation(repo, "01A", part_no) == ("review", "active", None)


def test_t4_link_without_active_does_nothing(repo: InMemoryProductRepo) -> None:
    before = snapshot(repo)
    assert repo.register_part(request("01A", OTHER_PREFIX_SEED[0], link=True)).outcome == "committed"
    assert repo.reservations.get("01A") in (None, [])
    assert_invariants(repo, before)


def sibling_linked_repo(repo: InMemoryProductRepo) -> tuple[str, str]:
    """CR-012 M15의 상황: 같은 문서의 검토 건 01A가 기존 품번을 먼저 잇고, 01B는 신규 품번 P2를 예약해 둔 채다. (P1, P2)."""
    linked = OTHER_PREFIX_SEED[0]
    assert repo.register_part(request("01A", linked, link=True, doc_id="docX")).outcome == "committed"
    return linked, repo.reserve_part_no("01B")


def test_m15_link_to_a_part_already_linked_by_a_sibling_voids_the_reservation(repo: InMemoryProductRepo) -> None:
    """등록 확인 키가 (doc_id, part_no)라 같은 문서의 다른 검토 건이 먼저 이은 품번에 연결하면 '이미 등록됨' 경로로 들어간다.
    그 경로에서도 연결이면 이 검토 건의 active 예약을 void(linked)로 바꾼다(M15). 예약이 남지 않는다."""
    linked, reserved = sibling_linked_repo(repo)
    before = snapshot(repo)
    result = repo.register_part(request("01B", linked, link=True, doc_id="docX"))
    assert result.outcome == "committed" and result.final_values == repo.parts[linked].values
    assert review_reservation(repo, "01B", reserved) == ("review", "void", "linked")
    assert_invariants(repo, before)


def test_m15_real_rerun_of_the_same_link_is_unchanged(repo: InMemoryProductRepo) -> None:
    linked, reserved = sibling_linked_repo(repo)
    assert repo.register_part(request("01B", linked, link=True, doc_id="docX")).outcome == "committed"
    before = snapshot(repo)
    assert repo.register_part(request("01B", linked, link=True, doc_id="docX")).outcome == "committed"  # 같은 검토 건 두 번째
    assert review_reservation(repo, "01B", reserved) == ("review", "void", "linked") and len(repo.reservations["01B"]) == 1
    assert_invariants(repo, before)


def test_m15_dry_run_keeps_the_reservation_active(repo: InMemoryProductRepo) -> None:
    linked, reserved = sibling_linked_repo(repo)
    assert repo.register_part(request("01B", linked, link=True, dry_run=True, doc_id="docX")).outcome == "dry_run"
    assert review_reservation(repo, "01B", reserved) == ("review", "active", None)


def test_m15_new_registration_rerun_does_not_touch_the_used_reservation(repo: InMemoryProductRepo) -> None:
    part_no = repo.reserve_part_no("01A")
    assert repo.register_part(request("01A", part_no, doc_id="docX")).outcome == "committed"
    assert repo.register_part(request("01A", part_no, doc_id="docX")).outcome == "committed"  # 신규 등록의 재실행
    assert review_reservation(repo, "01A", part_no) == ("review", "used", None)


def test_t5_collision_rolls_back_then_void_gives_a_new_number(repo: InMemoryProductRepo, fmt: PartNoFormat) -> None:
    """예약 뒤 같은 번호의 :Part가 다른 경로로 생기면(손상 재현) 등록은 part_no_collision으로 롤백되고, 폐기 뒤 새 번호를 받는다."""
    part_no = repo.reserve_part_no("01A")
    repo.master.parts[part_no] = _Part(part_no, "HexBolt", {}, None, created_by_review="01OTHER",
                                    record_origin=ORIGIN_REVIEW)
    foreign = frozenset({part_no})
    before = snapshot(repo)
    result = repo.register_part(request("01A", part_no))
    assert (result.outcome, result.code, result.data["part_no"]) == ("rolled_back", "part_no_collision", part_no)
    assert review_reservation(repo, "01A", part_no) == ("review", "active", None)  # 롤백은 전환하지 않는다
    assert repo.void_active_reservation("01A", "part_no_collision") == part_no  # T5(register 노드가 부른다)
    assert review_reservation(repo, "01A", part_no) == ("review", "void", "part_no_collision")
    assert repo.reserve_part_no("01A") == fmt.format(2)
    assert_invariants(repo, before, unreserved_parts=foreign)


def test_t6_reject_voids_active_and_is_idempotent(repo: InMemoryProductRepo) -> None:
    part_no = repo.reserve_part_no("01A")
    before = snapshot(repo)
    assert repo.void_active_reservation("01A", "rejected") == part_no
    assert review_reservation(repo, "01A", part_no) == ("review", "void", "rejected")
    assert repo.reservations["01A"][0].voided_at is not None
    assert repo.void_active_reservation("01A", "rejected") is None  # 다시 실행하면 None
    assert_invariants(repo, before)


def test_t7_reserve_after_used_returns_the_used_number(repo: InMemoryProductRepo) -> None:
    part_no = repo.reserve_part_no("01A")
    repo.register_part(request("01A", part_no))
    before = snapshot(repo)
    assert repo.reserve_part_no("01A") == part_no  # D-c: 새 번호를 내지 않는다
    assert repo.next_sequence == 2 and len(repo.reservations["01A"]) == 1
    assert review_reservation(repo, "01A", part_no) == ("review", "used", None)
    assert_invariants(repo, before)


# ---------------------------------------------------------------------------- 허용하지 않는 전이 표


def test_used_and_void_are_not_voided_again(repo: InMemoryProductRepo) -> None:
    used = repo.reserve_part_no("01USED")
    repo.register_part(request("01USED", used))
    void = repo.reserve_part_no("01VOID")
    repo.void_active_reservation("01VOID", "rejected")
    before = snapshot(repo)
    assert repo.void_active_reservation("01USED", "rejected") is None  # used → void
    assert repo.void_active_reservation("01VOID", "part_no_collision") is None  # void → void
    assert review_reservation(repo, "01USED", used) == ("review", "used", None)
    assert review_reservation(repo, "01VOID", void) == ("review", "void", "rejected")
    assert_invariants(repo, before)


def test_void_reservation_cannot_become_used(repo: InMemoryProductRepo) -> None:
    """D-b: 예약이 void인데 신규 등록하면 part_no_collision(reason=reservation_not_active)으로 롤백하고 :Part를 만들지 않는다."""
    part_no = repo.reserve_part_no("01A")
    repo.void_active_reservation("01A", "rejected")
    before = snapshot(repo)
    result = repo.register_part(request("01A", part_no))
    assert (result.outcome, result.code) == ("rolled_back", "part_no_collision")
    assert result.data == {"part_no": part_no, "reason": "reservation_not_active"}
    assert part_no not in repo.parts and review_reservation(repo, "01A", part_no) == ("review", "void", "rejected")
    assert_invariants(repo, before)


def test_registration_without_reservation_cannot_become_used(repo: InMemoryProductRepo, fmt: PartNoFormat) -> None:
    before = snapshot(repo)
    result = repo.register_part(request("01A", fmt.format(1)))
    assert (result.outcome, result.code, result.data["reason"]) == ("rolled_back", "part_no_collision",
                                                                    "reservation_not_active")
    assert fmt.format(1) not in repo.parts and "01A" not in repo.reservations
    assert_invariants(repo, before)


def test_reservation_of_another_review_cannot_become_used(repo: InMemoryProductRepo) -> None:
    part_no = repo.reserve_part_no("01A")
    result = repo.register_part(request("01B", part_no))
    assert (result.code, result.data["reason"]) == ("part_no_collision", "reservation_not_active")
    assert review_reservation(repo, "01A", part_no) == ("review", "active", None)


def test_void_and_used_numbers_never_become_active_again(repo: InMemoryProductRepo, fmt: PartNoFormat) -> None:
    used = repo.reserve_part_no("01A")
    repo.register_part(request("01A", used))
    void = repo.reserve_part_no("01B")
    repo.void_active_reservation("01B", "rejected")
    repo.next_sequence = 1  # 순번이 되돌려져도
    before = snapshot(repo)
    assert repo.reserve_part_no("01B") == fmt.format(3)  # void 다음 예약은 새 번호
    assert repo.reserve_part_no("01C") == fmt.format(4)
    assert statuses(repo)[used] == "used" and statuses(repo)[void] == "void"
    assert_invariants(repo, before)


def test_new_number_skips_part_without_reservation(repo: InMemoryProductRepo, fmt: PartNoFormat) -> None:
    """R2: 예약 없이 들어온 :Part의 번호는 건너뛴다(불변식 6)."""
    repo.master.parts[fmt.format(1)] = _Part(fmt.format(1), "HexBolt", {}, None, created_by_review="01OLD",
                                          record_origin=ORIGIN_REVIEW)
    before = snapshot(repo)
    assert repo.reserve_part_no("01A") == fmt.format(2) and repo.next_sequence == 3
    assert_invariants(repo, before, unreserved_parts=frozenset({fmt.format(1)}))


def test_seed_reservations_never_change(fmt: PartNoFormat) -> None:
    repo = InMemoryProductRepo.from_seed(BASE, SEED_DIR, fmt=fmt)  # 시드 1~3번이 현재 형식
    before = snapshot(repo)
    result = repo.register_part(request("01A", fmt.format(1)))  # 시드 번호로 신규 등록 시도
    assert result.code == "part_no_collision"
    assert repo.void_active_reservation("01A", "rejected") is None
    assert repo.register_part(request("01B", fmt.format(1), link=True)).outcome == "committed"  # 시드 품번에 연결
    seed_reservation = repo.seed_reservations[fmt.format(1)]
    assert (seed_reservation.origin, seed_reservation.status) == ("seed", "used")
    assert_invariants(repo, before)


@pytest.mark.parametrize("reason", ["because", "duplicate_appeared", "", "LINKED"])
def test_unknown_void_reason_writes_nothing(repo: InMemoryProductRepo, reason: str) -> None:
    part_no = repo.reserve_part_no("01A")
    with pytest.raises(ValueError, match="폐기 사유"):
        repo.void_active_reservation("01A", reason)
    assert review_reservation(repo, "01A", part_no) == ("review", "active", None)


@pytest.mark.parametrize("origin", ["manual", "", "Seed"])
def test_unknown_origin_is_rejected(origin: str) -> None:
    with pytest.raises(ValueError, match="출처"):
        check_origin(origin)


def test_format_mismatch_refuses_reservation(repo: InMemoryProductRepo, fmt: PartNoFormat) -> None:
    repo.sequence_digits = fmt.digits + 1  # :Sequence에 다른 형식이 기록돼 있다
    with pytest.raises(PartNoFormatMismatch):
        repo.reserve_part_no("01A")
    assert repo.reservations.get("01A") is None and repo.next_sequence == 1


def test_unrecorded_format_with_history_refuses_reservation(repo: InMemoryProductRepo) -> None:
    repo.reserve_part_no("01OLD")
    repo.sequence_prefix = repo.sequence_digits = None  # 형식 기록 전의 이전 데이터
    with pytest.raises(PartNoFormatUnrecorded, match="eval prepare"):
        repo.reserve_part_no("01A")
    assert repo.reservations.get("01A") is None and repo.next_sequence == 2


def test_unrecorded_format_without_history_records_the_setting(repo: InMemoryProductRepo, fmt: PartNoFormat) -> None:
    repo.sequence_prefix = repo.sequence_digits = None
    assert repo.reserve_part_no("01A") == fmt.format(1)
    assert (repo.sequence_prefix, repo.sequence_digits) == (fmt.prefix, fmt.digits)


def test_reserve_stops_at_the_format_max(repo: InMemoryProductRepo, fmt: PartNoFormat) -> None:
    repo.next_sequence = fmt.max
    assert repo.reserve_part_no("01LAST") == fmt.format(fmt.max)
    with pytest.raises(PartNoExhausted):
        repo.reserve_part_no("01OVER")
    assert repo.next_sequence == fmt.max + 1 and not repo.reservations.get("01OVER")


def test_window_cut_at_max_is_exhausted_not_window_full(repo: InMemoryProductRepo, fmt: PartNoFormat) -> None:
    """상한 근처에서 남은 번호가 모두 예약돼 있으면 순번 손상(ReservationWindowFull)이 아니라 소진(PartNoExhausted)이다."""
    start = fmt.max - 9
    for n in range(start, fmt.max + 1):
        repo.reservations[f"01OLD{n}"] = [_Reservation(fmt.format(n), "void")]
    repo.next_sequence = start
    with pytest.raises(PartNoExhausted) as caught:
        repo.reserve_part_no("01NEW")
    assert not isinstance(caught.value, ReservationWindowFull) and repo.next_sequence == start


def test_window_full_below_max_is_still_window_full(repo: InMemoryProductRepo, fmt: PartNoFormat) -> None:
    for n in range(1, RESERVE_SCAN_WINDOW + 1):
        repo.reservations[f"01OLD{n}"] = [_Reservation(fmt.format(n), "void")]
    with pytest.raises(ReservationWindowFull):
        repo.reserve_part_no("01NEW")


# ---------------------------------------------------------------------------- 형식 기록 판단(CR-001 5절)


def test_format_record_decision_records_when_unrecorded_and_unissued(fmt: PartNoFormat) -> None:
    assert format_to_record(fmt, None, None, 1, lambda: False) is True


@pytest.mark.parametrize(("sequence_next", "issued"), [(1, True), (2, False), (5, True)])
def test_format_record_decision_refuses_unrecorded_with_history(fmt: PartNoFormat, sequence_next: int,
                                                                 issued: bool) -> None:
    with pytest.raises(PartNoFormatUnrecorded):
        format_to_record(fmt, None, None, sequence_next, lambda: issued)


def test_format_record_decision_partial_record_is_mismatch(fmt: PartNoFormat) -> None:
    with pytest.raises(PartNoFormatMismatch):
        format_to_record(fmt, fmt.prefix, None, 1, lambda: False)
    with pytest.raises(PartNoFormatMismatch):
        format_to_record(fmt, None, fmt.digits, 1, lambda: False)


def test_format_record_decision_different_record_is_mismatch(fmt: PartNoFormat) -> None:
    with pytest.raises(PartNoFormatMismatch):
        format_to_record(fmt, "Q-", fmt.digits, 7, lambda: True)
    with pytest.raises(PartNoFormatMismatch):
        format_to_record(fmt, fmt.prefix, fmt.digits + 1, 7, lambda: True)


def test_format_record_decision_same_record_passes(fmt: PartNoFormat) -> None:
    assert format_to_record(fmt, fmt.prefix, fmt.digits, 7, lambda: True) is False


# ---------------------------------------------------------------------------- 시드 형식(D-a2·V1)


def test_seed_with_same_prefix_but_wrong_format_fails(fmt: PartNoFormat, tmp_path: Path) -> None:
    wrong = f"{fmt.prefix}{'0' * fmt.digits}1"  # 자릿수 하나 더
    seed = seed_with(tmp_path, {1: wrong})
    with pytest.raises(SeedError, match=wrong) as caught:
        InMemoryProductRepo.from_seed(BASE, seed, fmt=fmt)
    assert fmt.format(1) in str(caught.value)  # 기대 형식 예를 보인다
