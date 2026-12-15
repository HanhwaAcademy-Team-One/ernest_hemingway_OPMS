"""이슈의 수명(무효화 표)과 그로부터 나오는 판단(PRD 6절). 분기·payload·화면은 이 모듈의 함수만 쓴다."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Any, get_args

from registry.issues import issue_kind
from registry.state import Issue, Stage

if TYPE_CHECKING:
    from registry.stores.ops_repo import TaskStatus

STAGE_ORDER: tuple[Stage, ...] = get_args(Stage)

FULL_ACTIONS = ["approve", "edit", "set_class", "reject"]
CLASS_ONLY_ACTIONS = ["set_class", "reject"]
RECHECK = "recheck"  # 중복 다시 확인(CR-004 D6·D7). allowed_actions에는 넣지 않고 resume_actions_for가 더한다

_RESUME: tuple[Stage, ...] = ("reserve", "register")

# 재개(웹 A-06·A-07·A-12·A-13·A-19, CLI resume, service.resume_run)가 '처리 중'으로 들어가는 상태(CR-008 P18, B2-FIX S1).
# 검토 대기 하나뿐이다. needs_review(auto 보류)는 interrupt에서 멈춘 것이 아니라 재개 대상이 아니다
RESUME_FROM: frozenset[TaskStatus] = frozenset({"in_review"})

# 무효화 표: 사건 이름 -> 비울 단계. review 단계는 review가 재개 때마다 자기 단계로 교체하므로 넣지 않는다.
# 새 사건을 더하면 tests/unit/test_lifecycle.py의 표 기반 테스트에도 한 줄 더한다
INVALIDATION: dict[str, tuple[Stage, ...]] = {
    # 직전 품번 예약·등록 시도의 결과. payload에는 비우기 전 값이 이미 보였고 다음 승인 때 두 노드가 다시 검사한다
    "resume": _RESUME,
    # 클래스가 바뀌면 이전 클래스로 계산한 모든 것이 무효다
    "set_class": ("map_class", "extract", "normalize", "validate", "dedupe", *_RESUME),
}


def invalidate(event: str) -> dict[str, list[Issue]]:
    """사건이 비우는 단계마다 빈 목록을 돌려준다. 노드는 이 값을 issues_by_stage에 그대로 반환한다."""
    return {stage: [] for stage in INVALIDATION[event]}


def _key(issue: Issue) -> tuple[str, str | None]:
    return issue["code"], issue["prop_key"]


def active_issues(state: Mapping[str, Any]) -> list[Issue]:
    """현재 유효한 이슈. 단계 순서대로 돌려준다.

    - overrides(속성)·quote_overrides(견적 값)에 있는 키의 extract 단계 이슈는 뺀다(사람이 값을 줬으므로 LLM 값의 문제는 지난 일)
    - normalize 이하 단계 이슈는 빼지 않는다(사람 값에서 나온 unit_unconvertible 등도 보여야 한다)
    - (code, prop_key)가 같으면 뒤 단계 것 하나만 남긴다
    """
    by_stage: Mapping[str, list[Issue]] = state.get("issues_by_stage") or {}
    overridden = set(state.get("overrides") or {}) | set(state.get("quote_overrides") or {})
    kept: dict[tuple[str, str | None], Issue] = {}
    for stage in STAGE_ORDER:
        for issue in by_stage.get(stage, []):
            if stage == "extract" and issue["prop_key"] in overridden:
                continue
            kept.pop(_key(issue), None)
            kept[_key(issue)] = issue
    return list(kept.values())


def returned_issues(state: Mapping[str, Any]) -> list[Issue]:
    """직전 승인을 되돌린 오류. 재개 때 비워지는 단계(INVALIDATION["resume"])의 error 이슈다."""
    return [i for i in active_issues(state) if i["level"] == "error" and i["stage"] in INVALIDATION["resume"]]


def blocker_key(issue: Issue) -> str:
    return f"{issue['code']}:{issue['prop_key'] or '-'}"


def approve_blockers(state: Mapping[str, Any]) -> list[str]:
    """approve를 막는 이슈를 "code:prop_key" 목록으로(prop_key가 없으면 "-").

    level이 error이고 kind가 state인 active_issues다(DECISIONS D11). feedback 이슈(직전 요청이 안 된 이유)는
    payload.issues에 그대로 보이지만 막지 않는다. 원인을 고쳐 다시 승인하면 해당 노드가 다시 검사한다.
    """
    return [blocker_key(i) for i in active_issues(state)
            if i["level"] == "error" and issue_kind(i["code"]) == "state"]


def is_extracted(state: Mapping[str, Any]) -> bool:
    return bool(state.get("class_code")) and bool(state.get("property_specs"))


def allowed_actions(state: Mapping[str, Any]) -> list[str]:
    """payload의 allowed_actions: 승인 흐름의 주 조치(payload에 저장, gold가 고정). 추출 전이면 set_class·reject만.

    재개 값 검증 기준은 이 값이 아니라 resume_actions다(CR-004 D7).
    approve가 허용돼도 approve_blockers가 있으면 화면은 approve를 비활성으로 그린다.
    """
    return list(FULL_ACTIONS if is_extracted(state) else CLASS_ONLY_ACTIONS)


def resume_actions_for(allowed: Sequence[str]) -> list[str]:
    """재개로 받는 전체 조치(CR-004 D7). allowed는 allowed_actions(State에서 계산한 값이나 payload에 저장된 값)다.

    중복 다시 확인(recheck)은 추출 뒤(allowed가 FULL_ACTIONS를 모두 포함)에만 더한다.
    decision(재개 값 검증)·views(DraftView.resume_actions)·requests(A-19 사전 검사)가 이 함수 하나를 쓴다.
    """
    return [*allowed, RECHECK] if set(FULL_ACTIONS) <= set(allowed) else list(allowed)


def resume_actions(state: Mapping[str, Any]) -> list[str]:
    """재개 값 검증 기준(State). payload의 allowed_actions(승인 흐름의 주 조치)와 다르다(CR-004 D7)."""
    return resume_actions_for(allowed_actions(state))


def has_issue(state: Mapping[str, Any], stage: Stage, code: str) -> bool:
    return any(i["code"] == code for i in (state.get("issues_by_stage") or {}).get(stage, []))
