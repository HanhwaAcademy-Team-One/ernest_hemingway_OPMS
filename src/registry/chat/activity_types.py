"""작업 내역(결정 이력) 읽기 통로의 반환 형식(KAN-130 S2). ChatReadSource.review_actions가 돌려주는 값이다.

계약 모델(registry.contracts)이 아니라 챗봇 내부 값이다(웹 계약에 없다). 저장소 드라이버·웹 층을 import하지 않는다(import 경계).
검토자 이름·메모는 사람이 입력한 신뢰할 수 없는 문자열이다: entry의 comment·edits는 스킬이 결과에 싣지 않는다.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from registry.contracts import ReviewHistoryEntry


@dataclass(frozen=True)
class ReviewActionItem:
    """결정 이력 한 줄과 그 검토 건. review_no는 표시용이고 키가 아니다(원칙 13)."""

    review_id: str
    review_no: str
    entry: ReviewHistoryEntry


@dataclass(frozen=True)
class ReviewActionPage:
    """조건에 맞는 결정 이력의 한 쪽(최신 결정부터).

    total·by_action·by_reviewer·reviews는 조건에 맞는 전체의 값이다(쪽과 무관). complete가 False면 결과(outcome) 조건을 가리려고
    읽은 결정 건수가 상한(scan_limit)에 닿아 최신 scanned건 안에서만 찾은 것이다(그때 total은 'N건 이상'이다).
    outcome 조건이 없으면 항상 complete다.
    """

    items: list[ReviewActionItem]
    total: int
    page: int
    size: int
    complete: bool
    scanned: int  # 결과를 따져 본 결정 건수(outcome 조건이 있을 때만 의미가 있다)
    reviews: int  # 조건에 맞는 서로 다른 검토 건 수
    by_action: dict[str, int] = field(default_factory=dict)  # 행동 값 → 건수
    by_reviewer: dict[str, int] = field(default_factory=dict)  # 검토자 이름 → 건수


__all__ = ["ReviewActionItem", "ReviewActionPage"]
