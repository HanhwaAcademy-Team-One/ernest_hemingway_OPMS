"""관계 연결과 화면 값(CR-003 4.6절, E2·E23·E33). 읽을 때 계산하는 순수 함수다. 쓰지 않는다.

- request_state: A-17을 받을지(거부·기존 행·새 작업). can_request_proposal은 그 결과가 '새 작업'일 때만 참이다(E2)
- auto_request_allowed: 서버의 자동 요청(KAN-88, E2 개정)을 할지. 제안이 없는 검토 건에서 request_state가 '새 작업'일 때
- visible: 화면에 보일 제안. 자동 시도 실패(마지막 요청자가 자동이고 failed·invalid)는 없는 것처럼 뺀다(KAN-88).
  검토자가 요청하지 않은 실패를 보이지 않고, 버튼(can_request_proposal)은 켜진 채라 검토자가 직접 요청할 수 있다
- class_suggestion: 사람이 승인한 제안의 목표 클래스가 현재 스냅샷의 리프면 권한다. draft는 대상이 아니다(E23).
  '사람이 승인한'은 human_approved 한 곳이 정한다: approved·applied, 또는 superseded이면서 decided_by가 공백 아닌 것(U5)
- proposal_state: 목록 배지(A-03·A-11)
- class_assignment: 사람이 지정한 분류. 결정 이력(review_action)에서 유도한다(E33)

저장된 payload는 interrupt 시점 값이라 sync 뒤를 모른다. 그래서 payload에 넣지 않고 여기서 매번 계산한다(E24).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

from registry.contracts import ClassAssignment, ClassSuggestion, ProposalState
from registry.lifecycle import CLASS_ONLY_ACTIONS
from registry.ontology.compiled import CompiledOntology
from registry.proposals.records import (  # target_of는 records에 있다(지문 규칙과 함께, C10-0 db 검토 R2)
    AUTO_REQUESTER, IN_FLIGHT_STATUSES, REQUEUE_STATUSES, SUGGESTION_BASE_STATUSES, ProposalRecord, ProposalStatus,
    target_of,
)

RefuseReason = Literal["not_in_review", "extracted", "no_low_confidence"]
RequestOutcome = Literal["refused", "existing", "new"]

LOW_CONFIDENCE = ("map_class", "low_confidence")  # (단계, 이슈 코드). 제안을 요청할 수 있는 검토 건의 표지
CLASS_PREFIX = "Class:"  # new_codes 항목의 클래스 접두(records.ProposalRecord.new_codes)
SET_CLASS = "set_class"  # review_action.action 값(ReviewAction)
# 자동 요청(KAN-88)의 requested_by는 records.AUTO_REQUESTER다(저장소의 목록 숨김도 같은 값을 써서 records에 둔다).
# 화면의 '요청 …' 자리에 사람 이름 대신 그대로 보인다(이름은 본인 확인 없는 감사 참고값이다)
SUPERSEDED: ProposalStatus = "superseded"  # 승인에서 왔을 때만 class_suggestion 대상이다(human_approved)

# 제안 상태 → 목록 요약. 표에 없는 상태는 이름 그대로다(failed·invalid·approved·rejected)
_STATE_OF: Mapping[ProposalStatus, ProposalState] = {
    **{s: "requested" for s in IN_FLIGHT_STATUSES},
    "draft": "ready",
    "applied": "applied",
    "superseded": "applied",  # 같은 코드가 다른 승인 제안으로 이미 반영됐다(mark-synced)
}


@dataclass(frozen=True)
class RequestState:
    outcome: RequestOutcome
    reason: RefuseReason | None = None  # outcome == "refused"
    existing: ProposalRecord | None = None  # outcome == "existing"


def before_extraction(payload: Mapping[str, Any]) -> bool:
    """추출 전: 허용 조치가 set_class·reject뿐이다(lifecycle.allowed_actions가 정한 값을 그대로 읽는다)."""
    return set(payload.get("allowed_actions") or ()) <= set(CLASS_ONLY_ACTIONS)


def has_low_confidence(payload: Mapping[str, Any]) -> bool:
    stage, code = LOW_CONFIDENCE
    return any(i.get("stage") == stage and i.get("code") == code for i in payload.get("issues") or ())


def request_state(task: Mapping[str, Any], payload: Mapping[str, Any], proposals: Sequence[ProposalRecord],
                  proposal_key: str) -> RequestState:
    """4.1절 3. 검토 대기·추출 전·map_class 저신뢰가 모두 참이고, 같은 키의 행이 없거나 failed·invalid면 새 작업이다
    (invalid는 KAN-88에서 더했다)."""
    if task.get("status") != "in_review":
        return RequestState("refused", reason="not_in_review")
    if not before_extraction(payload):
        return RequestState("refused", reason="extracted")
    if not has_low_confidence(payload):
        return RequestState("refused", reason="no_low_confidence")
    same = next((p for p in proposals if p.proposal_key == proposal_key), None)
    if same is not None and same.status not in REQUEUE_STATUSES:
        return RequestState("existing", existing=same)
    return RequestState("new")


def auto_request_allowed(task: Mapping[str, Any], payload: Mapping[str, Any], proposals: Sequence[ProposalRecord],
                         proposal_key: str) -> bool:
    """자동 요청(KAN-88)을 할까. 이 검토 건의 제안이 하나도 없고(검토 건마다 처음 한 번. 실패한 제안도 다시 하지 않는다)
    A-17과 같은 판정(request_state)이 '새 작업'일 때만 참이다. 그 밖(실패 재요청, 다음 라운드)은 검토자가 버튼으로 한다.
    proposals는 숨기기 전의 모든 행이다(visible을 거치지 않는다). 그래야 숨긴 자동 실패도 '처음 한 번'에 든다."""
    return not proposals and request_state(task, payload, proposals, proposal_key).outcome == "new"


def auto_failure(proposal: ProposalRecord) -> bool:
    """자동 시도 실패인가(KAN-88): 마지막 요청자가 자동이고 결과가 failed·invalid다. 검토자가 버튼으로 다시 요청하면
    마지막 요청자가 그 사람이 되므로 그 뒤의 실패는 보인다."""
    return proposal.status in REQUEUE_STATUSES and proposal.last_requested_by == AUTO_REQUESTER


def visible(proposals: Sequence[ProposalRecord]) -> list[ProposalRecord]:
    """화면에 보일 제안(순서 그대로). 자동 시도 실패를 뺀다. 저장소의 목록(page)도 같은 규칙으로 뺀다."""
    return [p for p in proposals if not auto_failure(p)]


def human_approved(proposal: ProposalRecord) -> bool:
    """사람이 승인한 제안인가. approved·applied는 그렇다. superseded는 draft·invalid에서도 오므로 decided_by가 공백 아닌
    문자열일 때만이다(decided_by는 approve·reject 때만 쓰이고 rejected는 superseded가 될 수 없다, U5 db U4 F1)."""
    if proposal.status not in SUGGESTION_BASE_STATUSES:
        return False
    if proposal.status != SUPERSEDED:
        return True
    return isinstance(proposal.decided_by, str) and bool(proposal.decided_by.strip())


def class_suggestion(task: Mapping[str, Any], payload: Mapping[str, Any], proposals: Sequence[ProposalRecord],
                     current: CompiledOntology) -> ClassSuggestion | None:
    """E23 네 조건. proposals는 이 검토 건의 제안(최신 먼저), current는 현재 스냅샷. 라벨은 현재 스냅샷에서 읽는다."""
    if task.get("status") != "in_review" or not before_extraction(payload):
        return None
    for proposal in proposals:
        if not human_approved(proposal):
            continue
        target = target_of(proposal)
        if not target or f"{CLASS_PREFIX}{target}" not in proposal.new_codes or not current.is_leaf(target):
            continue
        info = current.class_info(target) or {}
        return ClassSuggestion(class_code=target, label=str(info.get("label") or target),
                               ontology_version=current.version, proposal_id=proposal.proposal_id)
    return None


def proposal_state(proposals: Sequence[ProposalRecord], suggestion: ClassSuggestion | None) -> ProposalState | None:
    """최신 제안의 요약. class_suggestion이 있으면 applied다(상태 기록이 늦어도 반영은 끝났다). 보일 제안이 없으면 None
    (자동 시도 실패만 있으면 배지가 없다, KAN-88)."""
    if suggestion is not None:
        return "applied"
    shown = visible(proposals)
    if not shown:
        return None
    status = shown[0].status
    return _STATE_OF.get(status, status)  # type: ignore[return-value]  # 나머지 상태는 ProposalState와 이름이 같다


def class_assignment(actions: Sequence[Mapping[str, Any]], payload: Mapping[str, Any]) -> ClassAssignment | None:
    """마지막 set_class 결정의 class_code가 payload의 지금 클래스와 같으면 사람이 지정한 분류다."""
    last = next((a for a in reversed(actions) if a.get("action") == SET_CLASS), None)
    if last is None:
        return None
    code = (last.get("payload") or {}).get("class_code")
    current = (payload.get("class") or {}).get("code")
    if not code or code != current:
        return None
    return ClassAssignment(class_code=str(code), reviewer=str(last.get("reviewer") or ""),
                           review_round=int(last["review_round"]))
