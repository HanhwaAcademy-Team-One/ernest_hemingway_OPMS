"""제안 내용 지문(CR-010 G13, proposals/digest.py): 정규 JSON, 입력 넷, 수정본 우선, 판 표지와 계약 형식."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import replace
from typing import Any

import pytest

from registry.contracts import ProposalDecisionIn
from registry.proposals.digest import DIGEST_PATTERN, DIGEST_PREFIX, canonical_json, content_digest, same_version
from registry.proposals.records import ProposalRecord

BODY = {"classes": [{"code": "HexNut", "parent": "Nut", "label_ko": "육각너트", "terms": ["육각 너트"]}],
        "properties": [{"key": "nutHeight", "datatype": "decimal"}], "reason": "줄\n바꿈과 é"}
CHECK = {"errors": [], "warnings": [{"code": "tolerance_missing", "target": "Class:Nut", "message": "없음"}],
         "impacts": []}


def record(**changes: Any) -> ProposalRecord:
    base = ProposalRecord(
        proposal_id="P1", proposal_key="R1|r1|0.3.0|1.0.0", review_id="R1", doc_id="D1", review_round=1,
        base_version="0.3.0", prompt_version="1.0.0", status="draft", requested_by="kim",
        requested_at="2026-11-01T00:00:00+00:00", request_count=1, last_requested_by="kim",
        last_requested_at="2026-11-01T00:00:00+00:00", draft=BODY, edited=None, check_result=CHECK,
        llm_output={"raw": 1}, new_codes=("Class:HexNut", "Property:nutHeight"), target_class="HexNut", error_code=None,
        error=None, decided_by=None, decided_at=None, decision_reason=None, target_version=None, applied_version=None,
        superseded_by=None, trace_id=None, updated_at="2026-11-01T00:00:00+00:00")
    return replace(base, **changes)


def test_digest_is_v1_sha256_of_the_canonical_material() -> None:
    expected = {"body": BODY, "check_result": CHECK, "new_codes": ["Class:HexNut", "Property:nutHeight"],
                "target_class": "HexNut"}
    raw = json.dumps(expected, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    digest = content_digest(record())
    assert digest == "v1:" + hashlib.sha256(raw).hexdigest()
    assert digest.startswith(DIGEST_PREFIX) and len(digest) == 3 + 64
    assert re.fullmatch(DIGEST_PATTERN, digest)
    assert ProposalDecisionIn(reviewer="kim", decision="accept", expected_status="draft",
                              expected_digest=digest).expected_digest == digest  # 계약 ContentDigest 형식과 같다
    assert canonical_json({"b": 1, "a": "é"}) == '{"a":"é","b":1}'.encode()


def test_same_content_gives_the_same_digest_regardless_of_key_order() -> None:
    shuffled = json.loads(json.dumps(BODY))
    shuffled = {k: shuffled[k] for k in reversed(list(shuffled))}
    check = {k: CHECK[k] for k in reversed(list(CHECK))}
    assert content_digest(record(draft=shuffled, check_result=check)) == content_digest(record())


@pytest.mark.parametrize("changes", [
    {"draft": {**BODY, "reason": "다른 이유"}},
    {"check_result": {**CHECK, "errors": [{"code": "compile", "target": None, "message": "x"}]}},
    {"new_codes": ("Class:HexNut",)},
    {"target_class": "Nut"},
    {"edited": {**BODY, "reason": "관리자 수정"}},
])
def test_any_input_change_changes_the_digest(changes: dict[str, Any]) -> None:
    assert content_digest(record(**changes)) != content_digest(record())


@pytest.mark.parametrize("changes", [
    {"status": "accepted"}, {"updated_at": "2026-11-02T00:00:00+00:00"}, {"llm_output": None},
    {"decided_by": "admin"}, {"request_count": 3}, {"last_requested_by": "lee"}, {"trace_id": "t"},
])
def test_state_and_bookkeeping_do_not_change_the_digest(changes: dict[str, Any]) -> None:
    """판단(decide)은 상태·updated_at만 바꾼다. 지문은 그대로라 그래프 캐시가 맞는다(25 R3)."""
    assert content_digest(record(**changes)) == content_digest(record())


def test_edited_body_and_target_take_precedence() -> None:
    """수정본이 있으면 본문은 수정본이고, 목표 클래스는 followup.target_of 규칙(수정본의 target_class 먼저)이다."""
    edited = {**BODY, "target_class": "Nut"}
    with_edit = record(edited=edited)
    assert content_digest(with_edit) == content_digest(record(draft=edited, target_class="Nut"))
    assert content_digest(record(edited=edited, draft=None)) == content_digest(with_edit)


def test_same_version() -> None:
    assert same_version(content_digest(record()))
    assert not same_version("v2:" + "0" * 64)
    assert not same_version("sha256:" + "0" * 64)
