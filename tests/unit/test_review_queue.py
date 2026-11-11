"""review_queue 순수 함수(CR-004 D1·D2·D10·D11·D14·D15). 운영 DB·그래프 없이."""

from __future__ import annotations

from typing import Any, get_args

import pytest

from registry.agent_review import assess
from registry.contracts import QUEUE_TAB_GROUPS, QueueGroup, RecheckHint, ReviewReasons
from registry.issues import ISSUE_CODES
from registry.lifecycle import CLASS_ONLY_ACTIONS, FULL_ACTIONS
from registry.review_queue import (DRAFT_OVERRIDDEN_GROUPS, QUEUE_GROUPS, effective_group, group_of, matches,
                                   recheck_hint, review_reasons)


def issue(code: str, stage: str, level: str = "error", prop_key: str | None = None) -> dict[str, Any]:
    return {"stage": stage, "level": level, "prop_key": prop_key, "code": code, "message": "m", "data": None}


def dup(part_no: str, verdict: str = "suspected", score: float = 0.8) -> dict[str, Any]:
    return {"part_no": part_no, "label": f"육각볼트 {part_no}", "class_code": "HexBolt", "score": score,
            "verdict": verdict, "capped": False, "via": "key_props", "supplier_part_source": None, "key_values": {},
            "matched": {}, "conflicts": {}}


def payload(*, allowed: list[str] | None = None, blockers: list[str] | None = None,
            duplicates: list[dict[str, Any]] | None = None, issues: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    return {"allowed_actions": list(FULL_ACTIONS if allowed is None else allowed), "approve_blockers": blockers or [],
            "duplicates": duplicates or [], "issues": issues or []}


# ---------------------------------------------------------------------------- group_of(D11 ①②④⑤)


@pytest.mark.parametrize(("given", "group"), [
    (payload(allowed=CLASS_ONLY_ACTIONS), "class_pending"),  # ① 추출 전
    (payload(allowed=CLASS_ONLY_ACTIONS, blockers=["class_removed:-"]), "class_pending"),  # ①이 ②보다 앞
    (payload(blockers=["missing_required:length"]), "blocked"),  # ②
    (payload(blockers=["missing_required:length"], duplicates=[dup("P-1", "confirmed", 1.0)]), "blocked"),  # 차단+확정
    (payload(duplicates=[dup("P-1", "confirmed", 1.0)]), "link_required"),  # ④
    (payload(duplicates=[dup("P-1", "suspected")]), "approvable"),  # suspected는 신규를 막지 않는다
    (payload(), "approvable"),  # ⑤
])
def test_group_of(given: dict[str, Any], group: str) -> None:
    assert group_of(given) == group


def clean(**changes: Any) -> dict[str, Any]:
    """에이전트 판정에 필요한 필드까지 갖춘 첫 라운드 payload(CR-013). 이슈·후보가 없으면 에이전트 승인이다."""
    props = [{"prop_key": k, "label": k, "value": "x", "presence": "stated", "raw_text": "원문", "methods": ["llm"],
              "source": "extracted"} for k in ("threadSize", "length")]
    return {**payload(), "review_round": 1, "class": {"code": "HexBolt"}, "properties": props, **changes}


def linkable(part_no: str, class_code: str = "HexBolt") -> dict[str, Any]:
    return {**dup(part_no, "confirmed", 1.0), "class_code": class_code, "matched": {"threadSize": True, "length": True}}


@pytest.mark.parametrize(("given", "group"), [
    (clean(), "agent_approved"),  # 신규
    (clean(duplicates=[linkable("P-1")], issues=[issue("duplicate_confirmed", "dedupe", "warning")]),
     "agent_approved"),  # 연결(확정 중복 경고만 허용)
    (clean(duplicates=[{**dup("P-1"), "conflicts": {"length": {"doc": 20.0, "part": 30.0}}}]),
     "agent_approved"),  # 의심 후보가 모두 핵심 속성이 다르면 신규(CR-013-2, D36)
    (clean(duplicates=[dup("P-1")]), "approvable"),  # 다르다는 증거(충돌)가 없는 의심 후보는 사람
    (clean(duplicates=[linkable("P-1", "HexFlangeBolt")]), "link_required"),  # 연결 조건 미충족은 기존 묶음
    (clean(issues=[issue("unit_assumed", "normalize", "warning", "length")]), "approvable"),  # 경고도 사람 검토
    (clean(review_round=2), "approvable"),  # 처음 검토가 아님
    (clean(allowed_actions=CLASS_ONLY_ACTIONS), "class_pending"),  # ①이 앞
    (clean(approve_blockers=["missing_required:length"]), "blocked"),  # ②가 앞
])
def test_group_of_agent_approved(given: dict[str, Any], group: str) -> None:
    """CR-013: 에이전트 승인은 ①②가 아닐 때 agent_review.assess의 판정을 따른다. 아니면 기존 ④⑤ 그대로."""
    assert group_of(given) == group
    assert (group == "agent_approved") == (assess(given).verdict == "agent_approved")


def test_group_of_never_gives_pending_edits() -> None:
    """③은 저장분에 따라 바뀌어 저장하지 않는다(읽을 때 effective_group이 덮는다)."""
    assert "pending_edits" not in {group_of(payload(allowed=a, blockers=b, duplicates=d))
                                   for a in (FULL_ACTIONS, CLASS_ONLY_ACTIONS) for b in ([], ["x:-"])
                                   for d in ([], [dup("P-1", "confirmed", 1.0)])}


def test_queue_groups_follow_contract_order() -> None:
    assert QUEUE_GROUPS == get_args(QueueGroup)
    assert DRAFT_OVERRIDDEN_GROUPS == QUEUE_TAB_GROUPS["approvable"] == {"agent_approved", "link_required", "approvable"}


# ---------------------------------------------------------------------------- effective_group(D12)


@pytest.mark.parametrize("group", get_args(QueueGroup))
@pytest.mark.parametrize("pending", [False, True])
def test_effective_group(group: QueueGroup, pending: bool) -> None:
    expected = "pending_edits" if pending and group in ("agent_approved", "link_required", "approvable") else group
    assert effective_group(group, pending) == expected


def test_effective_group_of_unsummarized_is_none() -> None:
    assert effective_group(None, True) is None and effective_group(None, False) is None


# ---------------------------------------------------------------------------- review_reasons(D10·D14·D15)


def test_review_reasons_orders_blocking_feedback_other_error_warning() -> None:
    issues = [
        issue("unit_assumed", "normalize", "warning", "length"),
        issue("missing_required", "validate", "error", "length"),
        issue("missing_required", "validate", "error", "pitch"),
        issue("low_confidence", "map_class", "warning"),
        issue("duplicate_appeared", "register", "error"),
        issue("invalid_decision", "review", "error"),
        issue("old_code", "validate", "error"),  # 등록부에 없는 옛 코드(차단 목록에도 없음) → 그 밖의 error
    ]
    reasons = review_reasons(payload(blockers=["missing_required:length", "missing_required:pitch"], issues=issues), 0)
    assert [(r.code, r.count, r.level, r.kind) for r in reasons.reasons] == [
        ("missing_required", 2, "error", "state"),  # 승인 차단
        ("invalid_decision", 1, "error", "feedback"),  # feedback은 단계 순(review → register)
        ("duplicate_appeared", 1, "error", "feedback"),
        ("old_code", 1, "error", "state"),  # 그 밖의 error. 등록부에 없으면 kind=state
        ("low_confidence", 1, "warning", "state"),  # warning은 단계 순(map_class → normalize)
        ("unit_assumed", 1, "warning", "state"),
    ]
    labels = {r.code: r.label for r in reasons.reasons}
    assert labels["missing_required"] == ISSUE_CODES["missing_required"].label == "필수값 누락"
    assert labels["old_code"] == "old_code"  # 이름은 코드 그대로
    assert reasons.group == "blocked" and not reasons.approvable and reasons.blocker_count == 2
    assert reasons.returned  # feedback 이슈가 있다


def test_review_reasons_code_level_is_error_if_any_issue_is_error() -> None:
    reasons = review_reasons(payload(issues=[issue("out_of_range", "validate", "warning", "a"),
                                             issue("out_of_range", "validate", "error", "b")],
                                     blockers=["out_of_range:b"]), 0)
    assert [(r.code, r.level, r.count) for r in reasons.reasons] == [("out_of_range", "error", 2)]


def test_review_reasons_feedback_only_is_returned_and_still_approvable() -> None:
    reasons = review_reasons(payload(issues=[issue("link_not_found", "reserve")]), 0)
    assert reasons.returned and reasons.group == "approvable" and reasons.approvable
    assert [(r.code, r.kind) for r in reasons.reasons] == [("link_not_found", "feedback")]


def test_review_reasons_without_issues() -> None:
    reasons = review_reasons(payload(), 0)
    assert reasons == ReviewReasons(group="approvable", approvable=True, blocker_count=0, pending_edit_count=0,
                                    reasons=[], returned=False, duplicate_count=0, top_duplicate=None,
                                    agent_assessment=assess(payload()))


@pytest.mark.parametrize(("duplicates", "group", "approvable"), [
    ([dup("P-2", "confirmed", 1.0), dup("P-1")], "link_required", True),
    ([dup("P-1")], "approvable", True),
])
def test_review_reasons_pending_edits_override_approvable_groups(duplicates: list[dict[str, Any]], group: str,
                                                                 approvable: bool) -> None:
    clean = review_reasons(payload(duplicates=duplicates), 0)
    assert (clean.group, clean.approvable) == (group, approvable)
    pending = review_reasons(payload(duplicates=duplicates), 2)
    assert (pending.group, pending.approvable, pending.pending_edit_count) == ("pending_edits", False, 2)


def test_review_reasons_pending_edits_override_agent_approved() -> None:
    """CR-013: 사람이 고친 값을 저장한 건은 에이전트 승인 묶음에서 빠진다. 판정은 저장된 payload 그대로 함께 싣는다."""
    assert review_reasons(clean(), 0).group == "agent_approved"
    pending = review_reasons(clean(), 1)
    assert (pending.group, pending.approvable) == ("pending_edits", False)
    assert pending.agent_assessment == assess(clean())


def test_review_reasons_carry_the_agent_assessment_of_the_payload() -> None:
    given = clean(issues=[issue("supplier_unknown", "dedupe", "warning")])
    reasons = review_reasons(given, 0)
    assert reasons.group == "approvable"
    assert reasons.agent_assessment is not None and reasons.agent_assessment.verdict == "needs_human"
    assert [r.code for r in reasons.agent_assessment.reasons] == ["supplier_unknown"]


def test_review_reasons_pending_edits_do_not_override_class_pending_or_blocked() -> None:
    assert review_reasons(payload(allowed=CLASS_ONLY_ACTIONS), 1).group == "class_pending"
    assert review_reasons(payload(blockers=["format:pitch"]), 1).group == "blocked"


@pytest.mark.parametrize(("stored", "pending", "group"), [
    ("blocked", 0, "blocked"),  # payload로는 approvable이지만 저장값(필터·개수의 원천)을 따른다
    ("link_required", 1, "pending_edits"),  # 저장값에도 저장분 덮기를 똑같이 한다
    ("class_pending", 1, "class_pending"),
    (None, 0, "approvable"),  # 저장값이 없으면(이전 전) payload로 계산
    ("unknown_group", 0, "approvable"),  # 묶음 이름이 아니면 payload로 계산(계약 Literal을 깨지 않는다)
])
def test_review_reasons_group_uses_stored_group(stored: str | None, pending: int, group: str) -> None:
    """B2-FIX-B(25 S3): 카드 group = 저장된 queue_group + 저장분(탭·묶음 필터와 같은 원천). 사유 칩은 payload 그대로."""
    reasons = review_reasons(payload(), pending, stored_group=stored)
    assert reasons.group == group and reasons.approvable == (group in QUEUE_TAB_GROUPS["approvable"])
    assert reasons.reasons == review_reasons(payload(), pending).reasons


def test_review_reasons_top_duplicate_is_the_first_candidate() -> None:
    reasons = review_reasons(payload(duplicates=[dup("P-2", "confirmed", 1.0), dup("P-1", "suspected", 0.75)]), 0)
    assert reasons.duplicate_count == 2
    assert reasons.top_duplicate is not None
    assert reasons.top_duplicate.model_dump() == {"part_no": "P-2", "label": "육각볼트 P-2", "score": 1.0,
                                                  "verdict": "confirmed", "via": "key_props"}


# ---------------------------------------------------------------------------- recheck_hint(D9)


def test_recheck_hint() -> None:
    assert recheck_hint(None) is None
    assert recheck_hint(([], 0)) is None
    assert recheck_hint((["P-1", "P-2"], 7)) == RecheckHint(part_nos=["P-1", "P-2"], total=7)


# ---------------------------------------------------------------------------- matches(D1·D2): SQL 재확인 조건의 정의

B = "R-B"
FAMILY, KEY = "Bolt", "Bolt|threadSize=M8"
SCOPE = {"review_id": B, "dedupe_family": FAMILY, "dedupe_blocking_key": KEY, "dedupe_watermark": 3}


def event(id_: int = 4, *, review_id: str = "R-A", family_root: str = FAMILY,
          blocking_key: str | None = KEY) -> dict[str, Any]:
    return {"id": id_, "review_id": review_id, "family_root": family_root, "blocking_key": blocking_key}


@pytest.mark.parametrize(("scope", "ev", "hit"), [
    (SCOPE, event(), True),  # 같은 계열·같은 키, 워터마크 뒤
    ({**SCOPE, "dedupe_blocking_key": None}, event(blocking_key="Bolt|threadSize=M10"), True),  # B 키 없음 = 계열 전체
    ({**SCOPE, "dedupe_blocking_key": None}, event(blocking_key=None), True),
    (SCOPE, event(blocking_key="Bolt|threadSize=M10"), False),  # 다른 키
    (SCOPE, event(family_root="Nut", blocking_key="Nut|threadSize=M8"), False),  # 다른 계열
    (SCOPE, event(blocking_key=None), False),  # 사건 키 없음, B 키 있음
    (SCOPE, event(3), False),  # 워터마크 = id → 이미 봤다
    (SCOPE, event(4), True),  # 워터마크 + 1
    (SCOPE, event(review_id=B), False),  # 자기 자신
    ({**SCOPE, "dedupe_family": None, "dedupe_blocking_key": None}, event(), False),  # 범위 없음
    ({**SCOPE, "dedupe_watermark": None}, event(), False),  # 워터마크 없음(dedupe가 돈 적 없음)
])
def test_matches(scope: dict[str, Any], ev: dict[str, Any], hit: bool) -> None:
    assert matches(scope, ev) is hit
