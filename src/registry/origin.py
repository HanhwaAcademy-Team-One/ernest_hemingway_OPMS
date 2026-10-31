"""기록의 출처(이 기록을 만든 경로)의 닫힌 목록(CR-002 D2). 순수 상수와 검사만 두고 I/O는 하지 않는다.

- 예약의 origin(:PartReservation)과 :Part.record_origin이 이 목록 하나를 쓴다. 다른 곳은 이 상수만 쓴다
- part_no.py에서 옮겨 왔다. 정의 위치가 둘로 보이지 않게 part_no.py는 다시 내보내지 않는다
- REFERS_TO.source(협력사 품번을 어디서 얻었나, stores/seed.SEED_SOURCE)는 다른 어휘라 여기 두지 않는다(D8)
"""

from __future__ import annotations

ORIGIN_REVIEW = "review"  # 검토 건이 만든 기록. origin이 없는 이전 예약도 이것으로 본다(CR-001)
ORIGIN_SEED = "seed"  # seed load가 만든 기록(review_id 없음. 예약은 used뿐, T0)
ORIGIN_IMPORT = "import"  # 자리만 둔다(ERP 기존 품번 들여오기, CR-002 D14)
ORIGINS: tuple[str, ...] = (ORIGIN_REVIEW, ORIGIN_SEED, ORIGIN_IMPORT)


def check_origin(origin: str) -> None:
    """출처는 ORIGINS만. 쓰기 전에 부른다."""
    if origin not in ORIGINS:
        raise ValueError(f"출처는 {ORIGINS} 중 하나여야 한다: {origin!r}")
