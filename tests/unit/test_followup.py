"""proposals/followup.py(CR-003 4.6절, E2·E23·E33). 순수 함수라 저장소 없이 레코드와 스냅샷만으로 본다."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest

from registry.contract_examples import spec06_after_set_class, spec06_low_confidence
from registry.proposals import followup
from registry.proposals.records import STATUSES, ProposalRecord, ProposalStatus, proposal_key
from tests.proposal_util import BASE  # 제안 테스트의 기준(너트 없는 사본, tests/proposal_util)

RID = "01JBX6P8R0T2W4Y6A8C0E2G4JD"
KEY = proposal_key(RID, 1, BASE.version, "1")
TASK: dict[str, Any] = {"review_id": RID, "status": "in_review"}
LOW = spec06_low_confidence()  # 추출 전, map_class low_confidence
EXTRACTED = spec06_after_set_class()


def record(status: ProposalStatus = "draft", *, key: str = KEY, pid: str = "P1", target: str | None = "HexFlangeBolt",
           new_codes: tuple[str, ...] = ("Class:HexFlangeBolt",), edited: dict[str, Any] | None = None,
           decided_by: str | None = None) -> ProposalRecord:
    now = "2026-11-01T00:00:00+00:00"
    return ProposalRecord(
        proposal_id=pid, proposal_key=key, review_id=RID, doc_id="D1", review_round=1, base_version=BASE.version,
        prompt_version="1", status=status, requested_by="kim", requested_at=now, request_count=1,
        last_requested_by="kim", last_requested_at=now,
        draft={"target_class": target, "classes": [{"code": target, "label_ko": "LLM이 지은 라벨"}]}, edited=edited,
        check_result=None, llm_output=None, new_codes=new_codes, target_class=target, error_code=None, error=None,
        decided_by=decided_by, decided_at=None, decision_reason=None, target_version=None, applied_version=None,
        superseded_by=None, trace_id=None, updated_at=now)


# ---------------------------------------------------------------- request_state


def test_request_state_new_when_no_row() -> None:
    assert followup.request_state(TASK, LOW, [], KEY) == followup.RequestState("new")


@pytest.mark.parametrize(("task", "payload", "reason"), [
    ({**TASK, "status": "processing"}, LOW, "not_in_review"),
    ({**TASK, "status": "registered"}, LOW, "not_in_review"),
    (TASK, EXTRACTED, "extracted"),
    (TASK, {**LOW, "issues": []}, "no_low_confidence"),
    # 단계가 다른 low_confidence는 표지가 아니다(map_class 단계만)
    (TASK, {**LOW, "issues": [{**LOW["issues"][0], "stage": "extract"}]}, "no_low_confidence"),
])
def test_request_state_refuses(task: dict[str, Any], payload: dict[str, Any], reason: str) -> None:
    state = followup.request_state(task, payload, [], KEY)
    assert (state.outcome, state.reason, state.existing) == ("refused", reason, None)


@pytest.mark.parametrize("status", [s for s in STATUSES if s not in ("failed", "invalid")])
def test_request_state_existing_row_for_same_key(status: ProposalStatus) -> None:
    row = record(status)
    assert followup.request_state(TASK, LOW, [row], KEY) == followup.RequestState("existing", existing=row)


@pytest.mark.parametrize("status", ["failed", "invalid"])
def test_request_state_failed_invalid_or_other_key_is_new(status: ProposalStatus) -> None:
    # 실패·검사 탈락 뒤에만 다시 누를 수 있다(E2, invalid는 KAN-88)
    assert followup.request_state(TASK, LOW, [record(status)], KEY).outcome == "new"
    other = record("draft", key=proposal_key(RID, 1, "0.2.0", "1"))  # 버전이 바뀌면 키가 바뀐다(E22)
    assert followup.request_state(TASK, LOW, [other], KEY).outcome == "new"


# ---------------------------------------------------------------- auto_request_allowed(KAN-88)


def test_auto_request_only_for_first_proposal_of_review() -> None:
    """버튼(request_state)이 '새 작업'이어도 이 검토 건에 제안이 하나라도 있으면(실패·다른 키 포함) 자동으로 하지 않는다."""
    assert followup.auto_request_allowed(TASK, LOW, [], KEY) is True
    assert followup.auto_request_allowed(TASK, LOW, [record("failed")], KEY) is False
    other_round = record("draft", key=proposal_key(RID, 2, BASE.version, "1"))
    assert followup.request_state(TASK, LOW, [other_round], KEY).outcome == "new"
    assert followup.auto_request_allowed(TASK, LOW, [other_round], KEY) is False


@pytest.mark.parametrize(("task", "payload"), [({**TASK, "status": "registered"}, LOW), (TASK, EXTRACTED)])
def test_auto_request_follows_request_state_refusals(task: dict[str, Any], payload: dict[str, Any]) -> None:
    assert followup.auto_request_allowed(task, payload, [], KEY) is False


# ---------------------------------------------------------------- visible: 자동 시도 실패 숨김(KAN-88)


def by_auto(status: ProposalStatus, *, last: str = followup.AUTO_REQUESTER, pid: str = "P1") -> ProposalRecord:
    return replace(record(status, pid=pid), requested_by=followup.AUTO_REQUESTER, last_requested_by=last)


@pytest.mark.parametrize("status", ["failed", "invalid"])
def test_auto_failure_is_hidden_and_leaves_the_button(status: ProposalStatus) -> None:
    row = by_auto(status)
    assert followup.auto_failure(row) and followup.visible([row]) == []
    assert followup.proposal_state([row], None) is None  # 목록 배지도 없다
    assert followup.request_state(TASK, LOW, [row], KEY).outcome == "new"  # 버튼이 켜진다
    assert followup.auto_request_allowed(TASK, LOW, [row], KEY) is False  # 숨겨도 자동은 처음 한 번뿐이다


@pytest.mark.parametrize("status", [s for s in STATUSES if s not in ("failed", "invalid")])
def test_other_auto_proposals_are_shown(status: ProposalStatus) -> None:
    row = by_auto(status)
    assert not followup.auto_failure(row) and followup.visible([row]) == [row]


@pytest.mark.parametrize("status", ["failed", "invalid"])
def test_failure_after_the_button_is_shown(status: ProposalStatus) -> None:
    """버튼으로 다시 요청하면 마지막 요청자가 사람이 되므로 그 뒤의 실패는 지금처럼 보인다. 처음부터 사람이 요청한 것도 같다."""
    for row in (by_auto(status, last="kim"), record(status)):
        assert followup.visible([row]) == [row]
        assert followup.proposal_state([row], None) == status


def test_hidden_auto_failure_does_not_hide_other_proposals() -> None:
    """다른 키(다음 라운드·새 버전)의 제안은 그대로 보인다. 순서는 최신 먼저 그대로다."""
    older = record("draft", pid="P0", key=proposal_key(RID, 1, "0.2.0", "1"))
    rows = [by_auto("invalid", pid="P2"), older]
    assert followup.visible(rows) == [older]
    assert followup.proposal_state(rows, None) == "ready"


# ---------------------------------------------------------------- class_suggestion


@pytest.mark.parametrize(("status", "decided_by"), [("approved", "admin"), ("applied", "admin"), ("approved", None),
                                                    ("applied", None), ("superseded", "admin")])
def test_class_suggestion_for_human_approved(status: ProposalStatus, decided_by: str | None) -> None:
    """approved·applied는 그대로, superseded는 승인에서 온 것(decided_by가 공백 아님)만 대상이다(U5, db U4 F1)."""
    found = followup.class_suggestion(TASK, LOW, [record(status, decided_by=decided_by)], BASE)
    assert found is not None
    assert (found.class_code, found.ontology_version, found.proposal_id) == ("HexFlangeBolt", BASE.version, "P1")
    assert found.label == BASE.class_info("HexFlangeBolt")["label"] != "LLM이 지은 라벨"  # 라벨은 현재 스냅샷


@pytest.mark.parametrize("status", [s for s in STATUSES if s not in ("approved", "applied", "superseded")])
def test_class_suggestion_not_before_human_approval(status: ProposalStatus) -> None:
    """draft를 포함해 사람이 승인하지 않은 제안은 화면의 기본 선택을 바꾸지 못한다(E23)."""
    assert followup.class_suggestion(TASK, LOW, [record(status)], BASE) is None


@pytest.mark.parametrize(("origin", "decided_by"), [("invalid", None), ("draft", None), ("draft", "   "), ("draft", "")])
def test_superseded_without_approval_is_not_suggested(origin: str, decided_by: str | None) -> None:
    """invalid → superseded, draft → superseded(승인 전, 또는 revert로 decided_by를 비운 뒤)는 None이다. 공백 이름도 승인이 아니다."""
    superseded = record("superseded", decided_by=decided_by)
    assert not followup.human_approved(superseded)
    assert followup.class_suggestion(TASK, LOW, [superseded], BASE) is None


def test_human_approved_follows_status_and_decider() -> None:
    assert followup.human_approved(record("approved", decided_by="admin"))
    assert followup.human_approved(record("superseded", decided_by="admin"))  # approved → superseded
    assert not followup.human_approved(record("superseded"))
    assert not followup.human_approved(record("rejected", decided_by="admin"))  # 반려는 승인이 아니다
    assert not followup.human_approved(record("draft", decided_by="admin"))


def test_class_suggestion_conditions() -> None:
    assert followup.class_suggestion(TASK, LOW, [record("applied", new_codes=("Class:HexBolt",))], BASE) is None  # new_codes 밖
    assert followup.class_suggestion(TASK, LOW, [record("applied", target="HexNut", new_codes=("Class:HexNut",))],
                                     BASE) is None  # 현재 스냅샷에 없음
    assert followup.class_suggestion(TASK, LOW, [record("applied", target="Bolt", new_codes=("Class:Bolt",))],
                                     BASE) is None  # 리프가 아님
    assert followup.class_suggestion(TASK, EXTRACTED, [record("applied")], BASE) is None  # 추출 뒤
    assert followup.class_suggestion({**TASK, "status": "rejected"}, LOW, [record("applied")], BASE) is None
    assert followup.class_suggestion(TASK, LOW, [record("applied", target=None, new_codes=())], BASE) is None


def test_class_suggestion_uses_edited_target_and_latest_first() -> None:
    edited = record("approved", target="HexNut", new_codes=("Class:HexNut", "Class:HexFlangeBolt"),
                    edited={"target_class": "HexFlangeBolt"})
    found = followup.class_suggestion(TASK, LOW, [edited], BASE)
    assert found is not None and found.class_code == "HexFlangeBolt"  # 관리자 수정본의 목표
    newer, older = record("applied", pid="P2"), record("applied", pid="P1")
    found = followup.class_suggestion(TASK, LOW, [record("draft", pid="P3"), newer, older], BASE)
    assert found is not None and found.proposal_id == "P2"


# ---------------------------------------------------------------- proposal_state


@pytest.mark.parametrize(("status", "state"), [
    ("queued", "requested"), ("running", "requested"), ("draft", "ready"), ("failed", "failed"), ("invalid", "invalid"),
    ("approved", "approved"), ("applied", "applied"), ("rejected", "rejected"), ("superseded", "applied"),
])
def test_proposal_state_of_latest(status: ProposalStatus, state: str) -> None:
    assert followup.proposal_state([record(status), record("rejected", pid="old")], None) == state


def test_proposal_state_none_and_suggestion() -> None:
    assert followup.proposal_state([], None) is None
    suggestion = followup.class_suggestion(TASK, LOW, [record("approved")], BASE)
    assert followup.proposal_state([record("failed", pid="new"), record("approved")], suggestion) == "applied"


# ---------------------------------------------------------------- class_assignment


def action(round_no: int, kind: str, class_code: str | None = None, reviewer: str = "kim") -> dict[str, Any]:
    payload = {"action": kind, "reviewer": reviewer, **({"class_code": class_code} if class_code else {})}
    return {"action_id": f"{RID}-r{round_no}", "review_round": round_no, "reviewer": reviewer, "action": kind,
            "payload": payload}


def test_class_assignment_from_last_set_class() -> None:
    actions = [action(1, "set_class", "HexFlangeBolt", "lee"), action(2, "set_class", "HexBolt"), action(3, "edit")]
    found = followup.class_assignment(actions, EXTRACTED)  # payload의 지금 클래스는 HexBolt
    assert found is not None and (found.class_code, found.reviewer, found.review_round) == ("HexBolt", "kim", 2)


def test_class_assignment_none() -> None:
    assert followup.class_assignment([], EXTRACTED) is None
    assert followup.class_assignment([action(1, "approve")], EXTRACTED) is None
    # 지정이 반영되지 않았으면(지금 클래스와 다름) 사람이 지정한 분류가 아니다
    assert followup.class_assignment([action(1, "set_class", "HexFlangeBolt")], EXTRACTED) is None
    no_class = {**EXTRACTED, "class": {**EXTRACTED["class"], "code": None}}
    assert followup.class_assignment([action(1, "set_class", "HexBolt")], no_class) is None


def test_target_of_prefers_edited() -> None:
    assert followup.target_of(record()) == "HexFlangeBolt"
    assert followup.target_of(replace(record(), edited={"target_class": "HexBolt"})) == "HexBolt"
    assert followup.target_of(replace(record(), edited={"classes": []})) == "HexFlangeBolt"
