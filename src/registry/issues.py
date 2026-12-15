"""이슈 코드 등록부와 이슈 생성(PRD 6절). 이슈의 수명과 그로부터 나오는 판단은 lifecycle.py에 둔다.

kind는 이슈가 무엇을 알리는지다.
- "state": 지금 값·상태의 문제. 고치기 전에는 그대로이므로 error면 승인을 막는다
- "feedback": 직전 요청(재개 값, 승인 뒤 예약·등록)이 안 된 이유. payload.issues에는 보이지만 승인을 막지 않는다
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from registry.config import get_settings
from registry.state import Issue, Level, Stage

IssueKind = Literal["state", "feedback"]


@dataclass(frozen=True)
class IssueCode:
    kind: IssueKind
    stages: tuple[Stage, ...]  # 이 코드를 낼 수 있는 단계(6절 코드표의 '단계')
    label: str = ""  # 검토 대기 목록의 짧은 이름(CR-004 D14). 등록부의 모든 코드가 비지 않은 이름을 갖는다(테스트가 고정)


def _state(label: str, *stages: Stage) -> IssueCode:
    return IssueCode("state", stages, label)


def _feedback(label: str, *stages: Stage) -> IssueCode:
    return IssueCode("feedback", stages, label)


# 6절 코드표. 새 코드는 여기와 등급 출처(settings.issue_levels 또는 온톨로지) 한 곳에 더한다. 첫 인자는 짧은 이름(label)
ISSUE_CODES: dict[str, IssueCode] = {
    "low_confidence": _state("분류 불확실", "map_class"),
    "evidence_mismatch": _state("근거 불일치", "extract"),
    "ambiguous": _state("값 모호", "extract", "normalize"),
    "inferred": _state("추정값", "normalize"),
    "unit_unconvertible": _state("단위 변환 불가", "normalize"),
    "unit_assumed": _state("단위 가정", "normalize"),
    "missing_required": _state("필수값 누락", "validate"),
    "out_of_range": _state("범위 밖", "validate"),
    "format": _state("형식 오류", "validate"),
    "unresolved_concept": _state("개념 미해소", "validate"),
    "not_in_allowed": _state("허용 값 아님", "validate"),
    "cross_rule": _state("속성 간 규칙 위반", "validate"),
    "unknown_property": _state("모르는 속성", "validate"),
    "class_inconsistent": _state("클래스 불일치", "validate"),
    "duplicate_confirmed": _state("확정 중복", "dedupe"),
    "supplier_part_mismatch": _state("협력사 품번 불일치", "dedupe"),
    "supplier_unknown": _state("협력사 없음", "dedupe"),
    "currency_unknown": _state("통화 불명", "validate"),
    "price_not_positive": _state("단가가 양수 아님", "validate"),
    "amount_mismatch": _state("금액 불일치", "validate"),
    "supplier_unmatched": _state("협력사 미등록", "dedupe"),
    "invalid_decision": _feedback("결정 반영 안 됨", "review"),
    "ontology_changed": _feedback("규칙 버전 변경", "review", "register"),
    "class_removed": _state("클래스 삭제됨", "review"),
    "link_not_found": _feedback("연결 품번 없음", "reserve"),
    "link_conflict": _feedback("연결 속성 충돌", "reserve"),
    "duplicate_unresolved": _feedback("확정 중복 미해결", "reserve"),
    "supplier_part_taken": _feedback("협력사 품번 사용 중", "reserve", "register"),
    "part_no_collision": _feedback("품번 충돌", "register"),
    "price_conflict": _feedback("단가 충돌", "register"),
    "duplicate_appeared": _feedback("새 중복 등장", "register"),
    "revalidation_failed": _feedback("등록 재검증 실패", "register"),
}


def issue_kind(code: str) -> IssueKind:
    return ISSUE_CODES[code].kind


# feedback 이슈의 메시지. 화면은 message를 그대로 '직전 요청이 반영되지 않았습니다' 아래에 보이므로 담당자가 읽을 문장으로 쓴다.
# (code, 사유) -> 템플릿. 사유가 하나뿐인 코드는 None
FEEDBACK_MESSAGES: dict[tuple[str, str | None], str] = {
    ("invalid_decision", "contract"): "검토 결정의 형식이 올바르지 않아 반영하지 않았습니다. 화면을 새로 고친 뒤 다시 결정해 주세요",
    ("invalid_decision", "action"): "지금은 {action}을(를) 할 수 없습니다. 할 수 있는 조치: {allowed}",
    ("invalid_decision", "unknown_edit"): "{props}은(는) 이 클래스의 속성이 아니라 수정을 반영하지 않았습니다",
    ("invalid_decision", "not_leaf"): "{class_label}({class_code})은(는) 하위 분류가 있어 고를 수 없습니다",
    ("invalid_decision", "unknown_class"): "{class_code}은(는) 없는 분류입니다",
    ("invalid_decision", "stale_round"): "지난 검토 화면(라운드 {review_round})에서 내린 결정이라 반영하지 않았습니다. "
                                         "최신 화면(라운드 {current_round})을 보고 다시 결정해 주세요",
    ("ontology_changed", "review"): "검토 중 규칙 버전이 {before}에서 {after}(으)로 바뀌어, 새 규칙으로 다시 확인한 화면입니다",
    ("ontology_changed", "register"): "등록하는 사이 규칙 버전이 {before}에서 {after}(으)로 바뀌어 등록하지 않았습니다. "
                                      "다시 승인하면 새 규칙으로 확인합니다",
    ("link_not_found", None): "연결하려던 품번 {part_no}이(가) 부품 마스터에 없습니다. 연결할 품번을 다시 골라 주세요",
    ("link_not_found", "bad_format"): "{part_no}은(는) 품번 형식({example})이 아닙니다. 연결할 품번을 다시 확인해 주세요",
    ("link_conflict", None): "연결하려던 품번 {part_no}과(와) 핵심 속성이 다릅니다({props}). "
                             "같은 부품이 맞으면 차이를 확인했다고 표시하고 다시 승인해 주세요",
    ("duplicate_unresolved", None): "같은 부품으로 확정된 기존 품번 {part_no}이(가) 있어 신규로 등록할 수 없습니다. "
                                    "{part_no}에 연결하거나 반려해 주세요",
    ("supplier_part_taken", None): "협력사 품번 {supplier_part_no}은(는) 이미 {part_no}에 연결돼 있습니다. "
                                   "{part_no}에 연결하거나 반려해 주세요",
    ("part_no_collision", None): "새 품번 {part_no}이(가) 이미 다른 검토 건에 쓰여 등록하지 않았습니다. 다시 승인하면 새 번호를 받습니다",
    ("price_conflict", None): "협력사 {supplier}의 {part_no} 단가가 이미 {existing_unit_price} {existing_currency}(으)로 있어 "
                              "{unit_price} {currency}(으)로 바꾸지 않았습니다. 바꾸는 것이 맞으면 단가 변경을 허용하고 다시 승인해 주세요",
    ("duplicate_appeared", None): "검토하는 사이 같은 부품이 {part_no}(으)로 먼저 등록돼 신규 등록하지 않았습니다. "
                                  "새 후보를 확인하고 연결해 주세요",
    ("revalidation_failed", None): "등록 직전 검사에서 {props} 값이 규칙에 맞지 않아 등록하지 않았습니다. 값을 고친 뒤 다시 승인해 주세요",
}

ACTION_LABELS = {"approve": "승인", "edit": "수정 반영", "set_class": "클래스 지정", "reject": "반려",
                 "recheck": "중복 다시 확인"}


def feedback_message(code: str, reason: str | None = None, **fields: Any) -> str:
    """feedback 이슈의 담당자용 메시지. 템플릿이 없거나 필드가 빠지면 KeyError."""
    return FEEDBACK_MESSAGES[(code, reason)].format(**fields)


def make_issue(stage: Stage, code: str, prop_key: str | None, message: str,
               level: Level | None = None, data: dict[str, Any] | None = None) -> Issue:
    """level을 주지 않으면 settings.issue_levels에서 찾는다. 온톨로지 등급 코드는 호출하는 쪽이 level을 준다."""
    if code not in ISSUE_CODES:
        raise KeyError(f"등록부에 없는 이슈 코드: {code}")
    if stage not in ISSUE_CODES[code].stages:
        raise ValueError(f"{code}은(는) {stage} 단계에서 내지 않는다(가능: {ISSUE_CODES[code].stages})")
    if level is None:
        levels = get_settings().issue_levels
        if code not in levels:
            raise KeyError(f"settings.issue_levels에 없는 이슈 코드: {code}(온톨로지 등급이면 level을 넘긴다)")
        level = levels[code]
    return {"stage": stage, "level": level, "prop_key": prop_key, "code": code, "message": message, "data": data}
