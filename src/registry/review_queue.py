"""검토 대기 목록의 순수 함수(CR-004 D1·D2·D10·D11·D14·D15). 새로 판단하지 않고 서버가 이미 계산한 값을 묶는다.

- payload의 allowed_actions·approve_blockers·duplicates는 lifecycle·decision이 계산해 운영 DB에 저장한 값이다
- 이슈 코드의 kind·짧은 이름은 issues.py 등록부에서 읽는다(등록부에 없는 옛 코드는 이름 = 코드, kind = state)
- effective_group은 SQL 유효 묶음(stores.ops_repo._effective_group)의, matches는 SQL 재확인 조건
  (stores.ops_repo._recheck_condition)의 정의 문서이자 동등 테스트 기준이다
- group_of나 그것이 읽는 규칙(issues.py의 kind, lifecycle의 차단 판단, agent_review의 판정)을 바꾸는 변경은 배포 때
  `registry migrate review-queue --apply`가 필수다(D12, v2 25 R3). 저장된 review_task.queue_group이 새 규칙보다 늦는다
- 에이전트 승인(CR-012)은 agent_review.assess의 판정을 묶음으로 옮길 뿐이다. 여기서 다시 판단하지 않는다
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, get_args, overload

from registry.agent_review import assess
from registry.contracts import (QUEUE_TAB_GROUPS, DuplicatePreview, QueueGroup, ReasonItem, RecheckHint,
                                ReviewReasons)
from registry.issues import ISSUE_CODES
from registry.lifecycle import STAGE_ORDER

QUEUE_GROUPS: tuple[QueueGroup, ...] = get_args(QueueGroup)  # 서버가 정한 묶음 순서(D11 ①~⑤, CR-012 에이전트 승인)
PENDING_EDITS: QueueGroup = "pending_edits"
# 저장분이 있으면 pending_edits로 덮이는 묶음. ③(저장분)은 에이전트 승인·④⑤보다 앞이고 ①②보다 뒤다(D11).
# 사람이 고친 값을 저장한 건은 더 이상 에이전트 승인으로 보이지 않는다(CR-012)
DRAFT_OVERRIDDEN_GROUPS: frozenset[str] = QUEUE_TAB_GROUPS["approvable"]

# 대표 이슈의 무리 순서(D14): 승인 차단 → feedback → 그 밖의 error → warning
_BLOCKING, _FEEDBACK, _OTHER_ERROR, _WARNING = range(4)


def group_of(payload: Mapping[str, Any]) -> QueueGroup:
    """저장할 묶음(D11 ①②④⑤, CR-012). ③ pending_edits는 저장분에 따라 바뀌므로 읽을 때 effective_group이 덮는다.
    ① 추출 전(allowed_actions에 approve 없음) ② 승인 차단 오류 에이전트 승인(agent_review.assess) ④ confirmed 후보
    (신규 불가, 연결로만 승인) ⑤ 승인 가능. 에이전트 승인은 ①②가 아닐 때만 될 수 있지만 순서로도 지킨다."""
    if "approve" not in (payload.get("allowed_actions") or []):
        return "class_pending"
    if payload.get("approve_blockers"):
        return "blocked"
    if assess(payload).verdict == "agent_approved":
        return "agent_approved"
    if any(d.get("verdict") == "confirmed" for d in payload.get("duplicates") or []):
        return "link_required"
    return "approvable"


@overload
def effective_group(group: QueueGroup, pending: bool) -> QueueGroup: ...


@overload
def effective_group(group: None, pending: bool) -> None: ...


def effective_group(group: QueueGroup | None, pending: bool) -> QueueGroup | None:
    """저장 묶음 + 저장분 유무 → 보이는 묶음. 승인 가능 쪽(④⑤)이고 저장분이 있으면 pending_edits. 묶음이 없으면(이전 전) None."""
    if group is not None and pending and group in DRAFT_OVERRIDDEN_GROUPS:
        return PENDING_EDITS
    return group


def _stage_rank(stage: Any) -> int:
    return STAGE_ORDER.index(stage) if stage in STAGE_ORDER else len(STAGE_ORDER)


def reason_items(issues: Sequence[Mapping[str, Any]], approve_blockers: Sequence[str]) -> list[ReasonItem]:
    """payload issues를 코드별로 묶는다(D14). 등급은 그 코드에 error가 하나라도 있으면 error.
    순서: approve_blockers에 든 코드 → feedback → 그 밖의 error → warning, 같은 무리 안에서는 처음 나온 단계 순."""
    blocking = {key.split(":", 1)[0] for key in approve_blockers}
    found: dict[str, dict[str, Any]] = {}
    for issue in issues:
        entry = found.setdefault(issue["code"], {"count": 0, "error": False, "stage": len(STAGE_ORDER)})
        entry["count"] += 1
        entry["error"] = entry["error"] or issue.get("level") == "error"
        entry["stage"] = min(entry["stage"], _stage_rank(issue.get("stage")))
    ranked: list[tuple[int, int, int, ReasonItem]] = []
    for order, (code, entry) in enumerate(found.items()):
        registered = ISSUE_CODES.get(code)
        kind = registered.kind if registered else "state"
        level = "error" if entry["error"] else "warning"
        group = (_BLOCKING if code in blocking else _FEEDBACK if kind == "feedback"
                 else _OTHER_ERROR if level == "error" else _WARNING)
        item = ReasonItem(code=code, label=registered.label if registered else code, level=level, kind=kind,
                          count=entry["count"])
        ranked.append((group, entry["stage"], order, item))
    return [item for *_, item in sorted(ranked, key=lambda r: r[:3])]


def _preview(duplicates: Sequence[Mapping[str, Any]]) -> DuplicatePreview | None:
    """payload duplicates[0](점수 내림차순)의 요약(D15). Neo4j를 읽지 않는다."""
    if not duplicates:
        return None
    top = duplicates[0]
    return DuplicatePreview(part_no=top["part_no"], label=top["label"], score=top["score"], verdict=top["verdict"],
                            via=top["via"])


def review_reasons(payload: Mapping[str, Any], pending_edit_count: int, *,
                   stored_group: str | None = None) -> ReviewReasons:
    """검토 대기 건이 멈춘 이유(D10). 현재 라운드 payload와 저장분 수로 계산한다. 화면은 group·approvable만 보고 묶는다.
    group은 저장된 review_task.queue_group(stored_group) + 저장분으로 정한다. 탭·묶음 필터·개수(SQL 유효 묶음)와 같은 원천이라
    규칙이 바뀌고 migrate review-queue 전이어도 카드와 탭이 어긋나지 않는다(B2-FIX-B, 25 S3). 저장값이 없거나 묶음 이름이
    아니면(이전 전, D12) payload로 계산한다(사유는 채우기 전에도 보인다).
    agent_assessment는 같은 payload의 에이전트 판정이다(CR-012, 저장하지 않고 읽을 때 계산)."""
    issues = payload.get("issues") or []
    blockers = payload.get("approve_blockers") or []
    duplicates = payload.get("duplicates") or []
    reasons = reason_items(issues, blockers)
    base: QueueGroup = stored_group if stored_group in QUEUE_GROUPS else group_of(payload)  # type: ignore[assignment]
    group = effective_group(base, pending_edit_count > 0)
    return ReviewReasons(group=group, approvable=group in QUEUE_TAB_GROUPS["approvable"], blocker_count=len(blockers),
                         pending_edit_count=pending_edit_count, reasons=reasons,
                         returned=any(r.kind == "feedback" for r in reasons), duplicate_count=len(duplicates),
                         top_duplicate=_preview(duplicates), agent_assessment=assess(payload))


def recheck_hint(found: tuple[list[str], int] | None) -> RecheckHint | None:
    """OpsRepo.recheck_hints의 값 하나를 계약 모델로(D9). 사건이 없으면 None."""
    if not found or found[1] <= 0:
        return None
    part_nos, total = found
    return RecheckHint(part_nos=list(part_nos), total=total)


def matches(scope: Mapping[str, Any], event: Mapping[str, Any]) -> bool:
    """검토 건 B(scope: review_task 행의 review_id·dedupe_family·dedupe_blocking_key·dedupe_watermark)에게 신규 등록 사건
    (event: new_part_event 행의 id·review_id·family_root·blocking_key)이 재확인 대상인가(D1·D2).
    같은 계열이고, 워터마크 뒤이고, 자기 자신이 아니고, B의 블로킹 키가 없거나 사건의 키와 같다.
    범위나 워터마크가 없으면(dedupe가 돈 적 없음) 표시하지 않는다. SQL 조건과 같은 결과임을 표본 테스트가 고정한다."""
    family, watermark = scope.get("dedupe_family"), scope.get("dedupe_watermark")
    if family is None or watermark is None:
        return False
    if event["review_id"] == scope["review_id"] or event["family_root"] != family or event["id"] <= watermark:
        return False
    key = scope.get("dedupe_blocking_key")
    return key is None or event.get("blocking_key") == key
