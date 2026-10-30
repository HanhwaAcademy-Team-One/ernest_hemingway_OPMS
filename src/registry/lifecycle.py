"""이슈의 수명(무효화 표)과 그로부터 나오는 판단(PRD 6절). 분기·payload·화면은 이 모듈의 함수만 쓴다."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, get_args

from registry.issues import issue_kind
from registry.state import Issue, Stage

STAGE_ORDER: tuple[Stage, ...] = get_args(Stage)

FULL_ACTIONS = ["approve", "edit", "set_class", "reject"]
CLASS_ONLY_ACTIONS = ["set_class", "reject"]

_RESUME: tuple[Stage, ...] = ("reserve", "register")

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

    - overrides에 있는 속성의 extract 단계 이슈는 뺀다(사람이 값을 줬으므로 LLM 값의 문제는 지난 일)
    - normalize 이하 단계 이슈는 빼지 않는다(사람 값에서 나온 unit_unconvertible 등도 보여야 한다)
    - (code, prop_key)가 같으면 뒤 단계 것 하나만 남긴다
    """
    by_stage: Mapping[str, list[Issue]] = state.get("issues_by_stage") or {}
    overridden = set(state.get("overrides") or {})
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
    """payload의 allowed_actions이자 재개 값 검증 기준. 추출 전이면 set_class·reject만.

    approve가 허용돼도 approve_blockers가 있으면 화면은 approve를 비활성으로 그린다.
    """
    return list(FULL_ACTIONS if is_extracted(state) else CLASS_ONLY_ACTIONS)


def has_issue(state: Mapping[str, Any], stage: Stage, code: str) -> bool:
    return any(i["code"] == code for i in (state.get("issues_by_stage") or {}).get(stage, []))
