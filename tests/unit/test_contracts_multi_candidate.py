"""CR-012 C0: 다중 후보 계약(후보 정보·분할 확인 A-36·A-37)."""

from __future__ import annotations

import json
import typing

import pytest
from pydantic import ValidationError

from registry import contract_examples as ex
from registry import contracts as c
from registry.contract_export import CONTRACTS_DIR, build_schema

SPLIT_VIEWS = {
    "spec09_table_rows": ex.split_view_table_rows,
    "spec10_sections_confirmed": ex.split_view_sections_confirmed,
    "ambiguous_single": ex.split_view_ambiguous_single,
}


def _defs() -> dict[str, typing.Any]:
    return build_schema()["$defs"]


def test_contract_version_stays_5() -> None:
    """기본값 있는 필드 추가라 호환 검사를 통과하면 버전을 올리지 않는다(4.7절)."""
    assert c.CONTRACT_VERSION == "5"


def test_document_view_candidate_fields_default_for_existing_views() -> None:
    """C0만 머지돼도 기존 뷰 함수가 돈다. 기본값이 있고 스키마(serialization)에서는 필수다."""
    assert c.DocumentView.model_fields["candidate"].default is None
    assert c.DocumentView.model_fields["plan_state"].default is None
    assert c.DocumentView.model_fields["candidates"].default_factory is list
    assert {"candidate", "candidates", "plan_state"} <= set(_defs()["DocumentView"]["required"])


def test_split_method_has_no_single() -> None:
    assert set(typing.get_args(c.CandidateSplitMethod)) == {"table_rows", "sections"}
    assert set(c.CandidateInfo.model_fields["split_method"].annotation.__args__) == {"table_rows", "sections"}  # type: ignore[union-attr]


def test_single_document_has_no_candidate() -> None:
    doc = c.DocumentView.model_validate(ex.spec03_document())
    assert (doc.candidate, doc.candidates, doc.plan_state) == (None, [], None)


def test_multi_candidate_document_example_is_consistent() -> None:
    doc = c.DocumentView.model_validate(ex.multi_candidate_document())
    assert doc.candidate is not None
    assert doc.candidate.candidate_count >= 2
    assert doc.candidate.candidate_count == len(doc.candidates)
    assert [s.candidate_no for s in doc.candidates] == sorted(s.candidate_no for s in doc.candidates)
    assert doc.review_id in {s.review_id for s in doc.candidates}
    assert doc.candidate.supplier_part_no_withheld is True  # M9


@pytest.mark.parametrize("name", sorted(SPLIT_VIEWS))
def test_split_view_examples_follow_the_view_rules(name: str) -> None:
    view = c.SplitProposalView.model_validate(SPLIT_VIEWS[name]())
    block_ids = [b.block_id for b in view.blocks]
    assert len(block_ids) == len(set(block_ids))
    for option in (view.proposal, view.alternative):
        if option is None:
            continue
        own = [b for cand in option.candidates for b in cand.block_ids]
        assert [cand.candidate_no for cand in option.candidates] == list(range(1, len(option.candidates) + 1))
        assert len(option.candidates) >= 2
        assert set(own) | set(option.common_block_ids) <= set(block_ids)
        assert not set(own) & set(option.common_block_ids)
        assert len(own) == len(set(own))
    # 허용 동작은 서버가 정한다: 안이 없으면 그 안을 고르는 동작도 없다
    assert ("split_proposal" in view.allowed) <= (view.proposal is not None)
    assert ("split_alternative" in view.allowed) <= (view.alternative is not None)
    # 확인됐으면 결정 기록이 있고 더는 허용 동작이 없다
    assert (view.decision is not None) == (view.plan_state == "confirmed")
    assert (view.allowed == []) == (view.plan_state == "confirmed")
    # 추천이 single이면 나눌 안은 alternative뿐이다
    if view.recommended == "single":
        assert view.proposal is None
    else:
        assert view.proposal is not None
        assert view.proposal.method == view.recommended


def test_split_view_examples_cover_the_three_shapes() -> None:
    views = {name: c.SplitProposalView.model_validate(make()) for name, make in SPLIT_VIEWS.items()}
    assert views["spec09_table_rows"].recommended == "table_rows"
    assert views["spec10_sections_confirmed"].recommended == "sections"
    ambiguous = views["ambiguous_single"]
    assert (ambiguous.recommended, ambiguous.proposal is None, ambiguous.alternative is not None) == ("single", True, True)


def test_split_reason_codes_match_the_design() -> None:
    assert set(typing.get_args(c.SplitReasonCode)) == {
        "multiple_candidates", "multiple_part_tables", "table_and_sections", "hidden_headings",
        "no_shared_property", "class_rows_without_item_column",
    }


def test_split_decision_in_defaults_and_limits() -> None:
    d = c.SplitDecisionIn.model_validate({"action": "split", "reviewer": "kim"})
    assert (d.use, d.exclude) == ("proposal", [])
    assert c.SplitDecisionIn.model_validate({"action": "split", "reviewer": "kim", "exclude": list(range(1, 51))})
    for bad in ({"exclude": list(range(1, 52))}, {"action": "merge"}, {"use": "other"}, {"reviewer": " "},
                {"reviewer": "x" * (c.REVIEWER_MAX_LEN + 1)}, {"unknown": 1}):
        with pytest.raises(ValidationError):
            c.SplitDecisionIn.model_validate({"action": "split", "reviewer": "kim", **bad})


def test_split_decision_in_limits_are_in_the_schema() -> None:
    props = _defs()["SplitDecisionIn"]["properties"]
    assert props["exclude"]["maxItems"] == c.SPLIT_EXCLUDE_MAX
    assert (props["reviewer"]["minLength"], props["reviewer"]["maxLength"]) == (1, c.REVIEWER_MAX_LEN)
    assert "reviewer" in _defs()["SplitDecisionIn"]["required"]
    assert "exclude" not in _defs()["SplitDecisionIn"]["required"]  # 요청은 생략 가능


def test_new_models_are_exported() -> None:
    assert c.SplitDecisionIn in c.REQUEST_MODELS
    assert c.SplitProposalView in c.RESPONSE_MODELS
    assert {"CandidateInfo", "CandidateSummary", "SplitReason", "SplitOptionView", "SplitDecisionRecord"} <= set(_defs())


def test_split_decision_examples_send_only_given_fields() -> None:
    """요청 예시는 보낸 필드만 쓴다(생략 가능한 필드의 기본값이 스키마의 '생략'과 어긋나지 않게)."""
    data = json.loads((CONTRACTS_DIR / "examples" / "SplitDecisionIn.no_split.json").read_text(encoding="utf-8"))
    assert data == {"action": "no_split", "reviewer": "kim"}
    for name, raw in ex.SPLIT_DECISIONS.items():
        assert c.SplitDecisionIn.model_validate(raw), name
