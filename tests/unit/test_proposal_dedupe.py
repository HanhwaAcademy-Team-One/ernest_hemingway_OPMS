"""proposals/dedupe.py(CR-012, 11/09 중복 요청 방지). 순수 함수라 레코드와 텍스트만으로 본다."""

from __future__ import annotations

from typing import Any

import pytest

from registry.proposals import dedupe
from registry.proposals.records import STATUSES, ProposalRecord, ProposalStatus

DOC, BASE = "D1", "0.3.0"
ME = "R-ME"
OTHER = "R-OTHER"
SOCKET = "소켓볼트 M8 x 30 SUS304"  # 이 후보의 자기 블록


def body(*, label_ko: str = "소켓볼트", label_en: str | None = "SocketBolt",
         terms: tuple[str, ...] = ("육각구멍볼트",)) -> dict[str, Any]:
    return {"target_class": "SocketBolt", "classes": [{"code": "SocketBolt", "label_ko": label_ko, "label_en": label_en,
                                                       "terms": list(terms)}]}


def record(status: ProposalStatus = "draft", *, review_id: str = OTHER, doc_id: str = DOC, base: str = BASE,
           draft: dict[str, Any] | None | str = "default", edited: dict[str, Any] | None = None,
           pid: str = "P1") -> ProposalRecord:
    """draft를 안 주면 소켓볼트 제안, None이면 본문이 없는 제안(진행 중)."""
    now = "2026-11-09T00:00:00+00:00"
    return ProposalRecord(
        proposal_id=pid, proposal_key=f"{review_id}|r1|{base}|1", review_id=review_id, doc_id=doc_id, review_round=1,
        base_version=base, prompt_version="1", status=status, requested_by="자동", requested_at=now, request_count=1,
        last_requested_by="자동", last_requested_at=now, draft=body() if draft == "default" else draft, edited=edited,
        check_result=None, llm_output=None, new_codes=("Class:SocketBolt",), target_class="SocketBolt", error_code=None,
        error=None, decided_by=None, decided_at=None, decision_reason=None, target_version=None, applied_version=None,
        superseded_by=None, trace_id=None, updated_at=now)


def judge(*proposals: ProposalRecord, texts: tuple[str, ...] = (SOCKET,)) -> dedupe.Verdict:
    return dedupe.judge(proposals, review_id=ME, doc_id=DOC, base_version=BASE, texts=texts)


# ---------------------------------------------------------------- 표기 일치(R2)


@pytest.mark.parametrize(("draft", "texts", "covered"), [
    (body(), (SOCKET,), True),                                              # 라벨(한글)이 맞는다
    (body(label_ko="없는이름", label_en="SocketBolt"), ("SOCKETBOLT M8",), True),   # 영문 라벨, 대소문자 무시
    (body(label_ko="없는이름", label_en=None, terms=("육각구멍볼트",)), ("육각구멍볼트, M8",), True),  # 표기(terms)
    (body(), ("육각볼트 M8 x 30",), False),                                # 다른 종류(부분 문자열이어도 토큰 경계가 아니다)
    (body(), ("육각 소켓볼트류 M8",), False),                              # '소켓볼트류'는 토큰 경계가 아니다
    (body(label_ko="볼", label_en=None, terms=()), ("볼 M8",), False),     # 정규화 후 2자 미만 표기는 쓰지 않는다
    (body(), (), False),                                                    # 자기 블록이 없다
    ({"target_class": None, "classes": []}, (SOCKET,), False),              # 새 클래스가 없는 제안
    ({"target_class": None}, (SOCKET,), False),                             # classes 키가 없는 제안
])
def test_cover_is_decided_by_the_new_class_surface_forms(draft: dict[str, Any], texts: tuple[str, ...],
                                                         covered: bool) -> None:
    verdict = judge(record(draft=draft), texts=texts)
    assert verdict.action == ("covered" if covered else "request")
    assert (verdict.by.proposal_id if verdict.by else None) == ("P1" if covered else None)


def test_edited_body_is_read_instead_of_the_draft() -> None:
    """관리자 수정본이 있으면 수정본의 표기를 본다(요약·지문과 같은 규칙)."""
    edited = body(label_ko="나사못", label_en=None, terms=())
    assert judge(record(draft=body(), edited=edited)).action == "request"
    assert judge(record(draft=body(), edited=edited), texts=("나사못 M8",)).action == "covered"


# ---------------------------------------------------------------- 상태


@pytest.mark.parametrize("status", sorted(dedupe.COVERING_STATUSES))
def test_generated_and_not_rejected_proposals_cover(status: ProposalStatus) -> None:
    assert judge(record(status)).action == "covered"


@pytest.mark.parametrize("status", [s for s in STATUSES if s not in dedupe.COVERING_STATUSES and s not in
                                    ("queued", "running")])
def test_failed_invalid_declined_rejected_or_superseded_proposals_do_not_cover(status: ProposalStatus) -> None:
    assert dedupe.COVERING_STATUSES == {"draft", "accepted", "approved", "applied"}
    assert judge(record(status)).action == "request"


@pytest.mark.parametrize("status", ["queued", "running"])
def test_in_flight_proposal_of_another_review_defers(status: ProposalStatus) -> None:
    other = record(status, draft=None)
    verdict = judge(other)
    assert (verdict.action, verdict.by) == ("defer", other)


def test_cover_wins_over_defer_and_the_busy_proposal_is_not_needed() -> None:
    """덮는 제안이 있으면 다른 후보의 제안이 진행 중이어도 기다리지 않고 건너뛴다."""
    covering = record("draft", pid="P-DONE")
    busy = record("running", review_id="R-THIRD", pid="P-BUSY", draft=None)
    verdict = judge(busy, covering)
    assert (verdict.action, verdict.by) == ("covered", covering)


def test_defer_does_not_need_a_body() -> None:
    """진행 중인 제안은 본문이 없다. 무엇을 다룰지 모르므로 미룬다."""
    busy = record("queued", draft=None)
    assert busy.draft is None and judge(busy).action == "defer"


# ---------------------------------------------------------------- 같은 문서·같은 base_version·다른 검토 건만


@pytest.mark.parametrize("other", [
    record("draft", doc_id="D2"),                 # 다른 문서
    record("draft", base="0.4.0"),                # 다른 base_version
    record("running", doc_id="D2", draft=None),   # 다른 문서의 진행 중
    record("running", base="0.4.0", draft=None),  # 다른 base_version의 진행 중
    record("draft", review_id=ME),                # 자기 제안(자기 건의 처음 한 번은 auto_request_allowed가 본다)
])
def test_only_other_reviews_of_the_same_doc_and_base_version_count(other: ProposalRecord) -> None:
    assert judge(other).action == "request"


def test_no_proposals_means_request() -> None:
    assert judge() == dedupe.Verdict("request")


# ---------------------------------------------------------------- 자기 블록


def test_own_texts_leave_out_common_blocks() -> None:
    payload = {"blocks": [{"block_id": "b1", "text": "공통 머리글"}, {"block_id": "b2", "text": SOCKET}]}
    assert dedupe.own_texts(payload, ["b1"]) == [SOCKET]
    assert dedupe.own_texts(payload, None) == ["공통 머리글", SOCKET]
    assert dedupe.own_texts({}, ["b1"]) == []
