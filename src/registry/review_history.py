"""결정 이력(CR-004 D16~D18, A-20). 원천은 운영 DB review_action(결정)과 review_payload(다음 라운드의 이슈)뿐이다.

- 결과(outcome)는 기록에서 유도한다(D17). 라운드 r의 결정 다음 payload(r+1)가 있으면 review 단계 invalid_decision → not_applied,
  예약·등록 단계(lifecycle.INVALIDATION["resume"]) 이슈 → returned, 그 밖은 applied. 다음 payload가 없으면 검토 건 상태로
  registered·rejected·needs_review → applied, failed → failed, 그 밖은 pending
- 저장된 결정은 계약 타입으로 걸러 항목을 만든다(D18). 맞지 않는 필드는 null·빈 값으로 두고, action이 HistoryAction이 아니면
  항목을 빼고 omitted로 센다. 메모는 COMMENT_MAX_LEN자로 자르고 comment_truncated로 알린다
- 메모·이름은 로그에 남기지 않는다. 경고 로그는 action_id만 싣는다(6.5절)

history_entries는 순수 함수이고, history_view는 운영 DB를 읽어 조립만 한다(라벨·판단 없음). 체크포인터는 읽지 않는다.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from typing import Any, get_args

from pydantic import TypeAdapter, ValidationError

from registry.contracts import (
    COMMENT_MAX_LEN, HistoryAction, HistoryOutcome, IssueView, RejectReason, ReviewHistoryEntry, ReviewHistoryView,
    Scalar,
)
from registry.issues import ISSUE_CODES
from registry.lifecycle import INVALIDATION
from registry.stores.ops_repo import OpsRepo

log = logging.getLogger(__name__)

HISTORY_ACTIONS: frozenset[str] = frozenset(get_args(HistoryAction))
RETURNED_STAGES: frozenset[str] = frozenset(INVALIDATION["resume"])  # 결정 뒤 예약·등록에서 되돌아온 이슈의 단계
# 다음 payload 없이 이 상태면 마지막 결정이 반영돼 끝난 것이다(등록·반려·자동 보류)
SETTLED_STATUSES: frozenset[str] = frozenset({"registered", "rejected", "needs_review"})

_REJECT_REASON: TypeAdapter[RejectReason] = TypeAdapter(RejectReason)
_VALUES: TypeAdapter[dict[str, Scalar]] = TypeAdapter(dict[str, Scalar])


def _issues(raw: Any) -> list[Mapping[str, Any]]:
    """payload issues에서 dict 모양만(옛 행·직접 입력의 다른 모양은 판단에 쓰지 않는다)."""
    return [i for i in raw if isinstance(i, Mapping)] if isinstance(raw, list) else []


def outcome_of(next_issues: Sequence[Mapping[str, Any]] | None, status: str) -> HistoryOutcome:
    """결정 하나의 결과(D17). next_issues는 다음 라운드 payload의 issues, 그 payload가 없으면 None."""
    if next_issues is None:
        if status in SETTLED_STATUSES:
            return "applied"
        return "failed" if status == "failed" else "pending"
    if any(i.get("stage") == "review" and i.get("code") == "invalid_decision" for i in next_issues):
        return "not_applied"
    if any(i.get("stage") in RETURNED_STAGES for i in next_issues):
        return "returned"
    return "applied"


def _is_feedback(code: Any) -> bool:
    found = ISSUE_CODES.get(code) if isinstance(code, str) else None
    return found is not None and found.kind == "feedback"  # 등록부에 없는 옛 코드는 state로 본다(D14와 같다)


def returned_issues_of(next_issues: Sequence[Mapping[str, Any]] | None) -> list[IssueView]:
    """다음 라운드 payload의 feedback 이슈(issues.py 등록부). 계약에 맞지 않는 이슈는 뺀다."""
    out: list[IssueView] = []
    for issue in next_issues or []:
        if not _is_feedback(issue.get("code")):
            continue
        try:
            out.append(IssueView.model_validate(issue))
        except ValidationError:
            continue
    return out


def _valid(adapter: TypeAdapter[Any], value: Any) -> Any:
    try:
        return adapter.validate_python(value)
    except ValidationError:
        return None


def _optional_str(value: Any) -> str | None:
    return value if isinstance(value, str) else None


def _comment(value: Any) -> tuple[str, bool]:
    if not isinstance(value, str):
        return "", False
    return value[:COMMENT_MAX_LEN], len(value) > COMMENT_MAX_LEN


def _entry(action: Mapping[str, Any], next_issues: list[Mapping[str, Any]] | None, status: str) -> ReviewHistoryEntry:
    decision = action.get("payload")
    decision = decision if isinstance(decision, Mapping) else {}
    comment, truncated = _comment(decision.get("comment"))
    reviewer = action.get("reviewer")
    return ReviewHistoryEntry(
        action_id=str(action["action_id"]), review_round=action["review_round"], action=action["action"],
        reviewer=reviewer if isinstance(reviewer, str) else "", decided_at=str(action.get("created_at") or ""),
        comment=comment, comment_truncated=truncated,
        reject_reason=_valid(_REJECT_REASON, decision.get("reject_reason")),
        class_code=_optional_str(decision.get("class_code")), link_to=_optional_str(decision.get("link_to")),
        accept_conflicts=decision.get("accept_conflicts") is True,
        confirm_doc_supplier_part_no=decision.get("confirm_doc_supplier_part_no") is True,
        confirm_doc_supplier=decision.get("confirm_doc_supplier") is True,
        accept_price_change=decision.get("accept_price_change") is True,
        edits=_valid(_VALUES, decision.get("edits")) or {},
        quote_edits=_valid(_VALUES, decision.get("quote_edits")) or {},
        discarded_edits=_valid(_VALUES, decision.get("discarded_edits")) or {},
        outcome=outcome_of(next_issues, status), returned_issues=returned_issues_of(next_issues),
    )


def _round_key(action: Mapping[str, Any]) -> tuple[int, str]:
    rnd = action.get("review_round")
    return (rnd if isinstance(rnd, int) else 0), str(action.get("created_at") or "")


def history_entries(actions: Sequence[Mapping[str, Any]], payload_issues: Mapping[int, Any],
                    status: str) -> tuple[list[ReviewHistoryEntry], int]:
    """review_action 행들(list_review_actions)과 라운드별 payload issues로 이력 항목을 만든다. (항목 라운드순, 뺀 수)."""
    entries: list[ReviewHistoryEntry] = []
    omitted = 0
    for action in sorted(actions, key=_round_key):
        if action.get("action") not in HISTORY_ACTIONS:
            omitted += 1
            log.warning("결정 이력에서 계약 밖 조치를 뺐다: action_id=%s", action.get("action_id"))
            continue
        rnd = action.get("review_round")
        nxt = payload_issues.get(rnd + 1) if isinstance(rnd, int) else None
        try:
            entries.append(_entry(action, None if nxt is None else _issues(nxt), status))
        except (ValidationError, KeyError, TypeError, ValueError):
            omitted += 1
            log.warning("결정 이력에서 계약에 맞지 않는 기록을 뺐다: action_id=%s", action.get("action_id"))
    return entries, omitted


def decision_rounds(actions: Sequence[Mapping[str, Any]]) -> list[int]:
    """결과 유도에 읽을 payload 라운드: 결정(HistoryAction)이 있는 라운드 + 1(v2, 모든 라운드의 블록을 읽지 않게)."""
    return sorted({a["review_round"] + 1 for a in actions
                   if a.get("action") in HISTORY_ACTIONS and isinstance(a.get("review_round"), int)})


def history_view(ops: OpsRepo, review_id: str) -> ReviewHistoryView | None:
    """A-20. 검토 건이 없으면 None(라우트가 404). 상태와 무관하게(등록·반려·실패 포함) 읽는다.
    검토 건·결정·payload issues는 한 읽기 트랜잭션에서 읽는다(OpsRepo.review_history_rows, B2-FIX)."""
    rows = ops.review_history_rows(review_id, decision_rounds)
    if rows is None:
        return None
    task, actions = rows["task"], rows["actions"]
    entries, omitted = history_entries(actions, rows["payload_issues"], task["status"])
    return ReviewHistoryView(
        review_id=task["review_id"], review_no=task["review_no"], status=task["status"],
        part_no=task["part_no"] if task["status"] == "registered" else None, entries=entries, omitted=omitted,
    )
