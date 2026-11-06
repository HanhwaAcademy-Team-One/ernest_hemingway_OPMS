"""분할 확인 결정(CR-012 3.4절 '확인 동작', 7.1절 '분할 확인 ⑫')과 분할안 저장 형식, 이유 코드 계약."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from typing import get_args

import pytest

from registry import cli, contracts
from registry.config import Settings, SplitSettings
from registry.parsing.base import ParserRegistry, build_parsers
from registry.split import (
    REASON_MESSAGES,
    InvalidSplitDecision,
    SplitDecision,
    SplitProposal,
    SplitReason,
    SplitTooFew,
    decide,
    needs_confirmation,
    propose,
)
from registry.split.model import FORMAT_VERSION, OptionMethod, SplitMethod, SplitUse, unowned_block_ids
from registry.stores.doc_plan import PLAN_METHODS, PLAN_SECTIONS, PLAN_SINGLE, PLAN_TABLE_ROWS
from tests.ontology_util import BASE

VERSION = "test-v1"

TABLE = """협력사: 한빛정밀

| 품명 | 규격 | 재질 |
| --- | --- | --- |
| 육각볼트 | M10 | SUS304 |
| 육각플랜지볼트 | M8 | SUS304 |
| 스프링와셔 | M8 | SUS304 |
| 합계 | 3종 |  |
"""

SECTIONS = """# 견적 발췌

전 품목 재질 SUS304

## 육각볼트 M10

나사 규격: M10

## 육각플랜지볼트 M8

나사 규격: M8

## 비고

나사 규격: 전 품목 공통
"""

ONE_PART = """# 육각볼트 M10 사양서

## 볼트 치수

나사 규격: M10
길이: 50

## 볼트 재질

재질: SUS304
표면처리: 아연도금
"""


@pytest.fixture
def parsers(settings: Settings) -> ParserRegistry:
    return build_parsers(settings.upload, settings.split)


@pytest.fixture
def make(parsers: ParserRegistry, settings: Settings, tmp_path: Path):  # noqa: ANN201
    cfg: SplitSettings = settings.split

    def build(content: str, name: str = "doc.md") -> SplitProposal:
        path = tmp_path / name
        path.write_text(content, encoding="utf-8")
        return propose(parsers.layout(path), BASE, cfg, VERSION)

    return build


def texts(proposal: SplitProposal, ids: list[str]) -> list[str]:
    by_id = {b.block_id: b.text for b in proposal.blocks}
    return [by_id[i] for i in ids]


# ---------------------------------------------------------------- decide 표: 이대로 나누기


def test_split_as_proposed_keeps_candidates_and_numbers(make) -> None:  # noqa: ANN001
    proposal = make(TABLE)
    plan = decide(proposal, SplitDecision("split"))
    assert plan.method == "table_rows" and plan.version == VERSION and plan.signals == proposal.signals
    assert plan.candidates == proposal.split.candidates  # type: ignore[union-attr]


def test_excluding_rows_turns_their_blocks_into_common_blocks_and_renumbers(make) -> None:  # noqa: ANN001
    proposal = make(TABLE)
    plan = decide(proposal, SplitDecision("split", exclude=(2, 4)))
    assert [c.candidate_no for c in plan.candidates] == [1, 2]  # 남은 후보를 원래 순서로 1..N
    assert [texts(proposal, c.block_ids)[0].split(" | ")[0] for c in plan.candidates] == ["품명=육각볼트", "품명=스프링와셔"]
    # 뺀 후보(2: 플랜지볼트, 4: 합계)의 블록은 모든 후보의 공통 블록이 되고 원문 순서를 지킨다
    for c in plan.candidates:
        assert texts(proposal, c.common_block_ids) == ["협력사: 한빛정밀", "품명=육각플랜지볼트 | 규격=M8 | 재질=SUS304",
                                                       "품명=합계 | 규격=3종"]
    assert [c.label for c in plan.candidates] == [c.label for c in (proposal.split.candidates[0], proposal.split.candidates[2])]  # type: ignore[union-attr]


def test_excluding_a_section_moves_it_into_the_common_blocks(make) -> None:  # noqa: ANN001
    proposal = make(SECTIONS)
    assert [c.label for c in proposal.split.candidates] == ["육각볼트 M10", "육각플랜지볼트 M8", "비고"]  # type: ignore[union-attr]
    plan = decide(proposal, SplitDecision("split", exclude=(3,)))
    assert plan.method == "sections" and [c.candidate_no for c in plan.candidates] == [1, 2]
    for c in plan.candidates:
        assert texts(proposal, c.common_block_ids) == ["# 견적 발췌", "전 품목 재질 SUS304", "## 비고", "나사 규격: 전 품목 공통"]


def test_excluding_the_first_candidate_renumbers_from_one(make) -> None:  # noqa: ANN001
    proposal = make(TABLE)
    plan = decide(proposal, SplitDecision("split", exclude=(1,)))
    assert [(c.candidate_no, c.label.split(" | ")[0]) for c in plan.candidates] == [
        (1, "품명=육각플랜지볼트"), (2, "품명=스프링와셔"), (3, "품명=합계")]


# ---------------------------------------------------------------- decide 표: 안 고르기


def test_the_alternative_can_be_chosen_when_the_rules_backed_off(make) -> None:  # noqa: ANN001
    proposal = make(ONE_PART)
    assert proposal.recommended == "single" and proposal.alternative is not None
    plan = decide(proposal, SplitDecision("split", use="alternative"))
    assert plan.method == "sections" and plan.candidates == proposal.alternative.candidates


def test_alternative_with_exclusion_works_too(make) -> None:  # noqa: ANN001
    proposal = make(ONE_PART + "\n## 볼트 비고\n\n피치: 1.5\n")
    assert proposal.recommended == "single" and len(proposal.alternative.candidates) == 3  # type: ignore[union-attr]
    plan = decide(proposal, SplitDecision("split", use="alternative", exclude=(3,)))
    assert [c.candidate_no for c in plan.candidates] == [1, 2]


def test_proposal_use_on_a_single_recommendation_is_invalid(make) -> None:  # noqa: ANN001
    with pytest.raises(InvalidSplitDecision):
        decide(make(ONE_PART), SplitDecision("split", use="proposal"))


def test_alternative_use_without_alternative_is_invalid(make) -> None:  # noqa: ANN001
    with pytest.raises(InvalidSplitDecision):
        decide(make(TABLE), SplitDecision("split", use="alternative"))


def test_unknown_candidate_number_is_invalid(make) -> None:  # noqa: ANN001
    for number in (0, 5, 99):
        with pytest.raises(InvalidSplitDecision, match=str(number)):
            decide(make(TABLE), SplitDecision("split", exclude=(number,)))


def test_fewer_than_two_left_is_too_few(make) -> None:  # noqa: ANN001
    proposal = make(TABLE)
    with pytest.raises(SplitTooFew):
        decide(proposal, SplitDecision("split", exclude=(1, 2, 3)))  # 남은 1개
    with pytest.raises(SplitTooFew):
        decide(proposal, SplitDecision("split", exclude=(1, 2, 3, 4)))  # 남은 0개


def test_too_few_is_not_an_invalid_decision_but_both_are_split_errors() -> None:
    from registry.split import SplitError

    assert not issubclass(SplitTooFew, InvalidSplitDecision)
    assert issubclass(SplitTooFew, SplitError) and issubclass(InvalidSplitDecision, SplitError)


# ---------------------------------------------------------------- decide 표: 나누지 않기


def test_no_split_makes_the_whole_document_one_candidate(make) -> None:  # noqa: ANN001
    proposal = make(TABLE)
    plan = decide(proposal, SplitDecision("no_split"))
    assert plan.method == "single" and plan.version == VERSION
    assert len(plan.candidates) == 1 and plan.candidates[0].candidate_no == 1
    assert plan.candidates[0].block_ids == [b.block_id for b in proposal.blocks] and plan.candidates[0].common_block_ids == []


def test_no_split_is_allowed_on_every_proposal(make) -> None:  # noqa: ANN001
    for doc in (TABLE, SECTIONS, ONE_PART):
        assert decide(make(doc), SplitDecision("no_split")).method == "single"


def test_no_split_with_exclusions_is_invalid(make) -> None:  # noqa: ANN001
    with pytest.raises(InvalidSplitDecision):
        decide(make(TABLE), SplitDecision("no_split", exclude=(1,)))


# ---------------------------------------------------------------- 확인 필요 판단


def test_needs_confirmation_matrix(make) -> None:  # noqa: ANN001
    assert needs_confirmation(make(TABLE))  # 분할
    assert needs_confirmation(make(ONE_PART))  # single + ambiguous
    plain = make("# 육각볼트 사양서\n\n나사 규격: M10\n길이: 50\n")
    assert plain.recommended == "single" and plain.reasons == [] and not needs_confirmation(plain)
    assert needs_confirmation(replace(plain, reasons=["hidden_headings"]))
    assert needs_confirmation(replace(plain, recommended="sections"))


# ---------------------------------------------------------------- 저장 형식


@pytest.mark.parametrize("doc", [TABLE, SECTIONS, ONE_PART, "# 육각볼트 사양서\n\n나사 규격: M10\n"], ids=["table", "sections", "alt", "single"])
def test_proposal_round_trips_through_json(make, doc: str) -> None:  # noqa: ANN001
    proposal = make(doc)
    stored = json.loads(json.dumps(proposal.to_dict(), ensure_ascii=False))
    assert SplitProposal.from_dict(stored) == proposal
    assert json.dumps(proposal.to_dict(), sort_keys=False) == json.dumps(make(doc).to_dict(), sort_keys=False)  # 결정적


def test_a_decision_round_trip_gives_the_same_plan(make) -> None:  # noqa: ANN001
    proposal = make(TABLE)
    again = SplitProposal.from_dict(json.loads(json.dumps(proposal.to_dict())))
    decision = SplitDecision("split", exclude=(4,))
    assert decide(again, decision) == decide(proposal, decision)


def test_from_dict_ignores_unknown_keys_and_fills_missing_optionals(make) -> None:  # noqa: ANN001
    proposal = make(TABLE)
    data = proposal.to_dict() | {"decision": {"action": "split", "reviewer": "kim"}, "future": 1}
    del data["signals"], data["alternative"]
    del data["blocks"][0]["sheet"], data["blocks"][0]["cell"]
    restored = SplitProposal.from_dict(data)
    assert restored.signals == {} and restored.alternative is None and restored.split == proposal.split
    assert restored.blocks[0].sheet is None and restored.blocks[0].cell is None


def test_from_dict_rejects_a_newer_format(make) -> None:  # noqa: ANN001
    data = make(TABLE).to_dict() | {"format": FORMAT_VERSION + 1}
    with pytest.raises(ValueError, match="형식"):
        SplitProposal.from_dict(data)
    assert SplitProposal.from_dict({**data, "format": FORMAT_VERSION}).version == VERSION


def test_to_dict_has_a_format_version(make) -> None:  # noqa: ANN001
    assert make(TABLE).to_dict()["format"] == FORMAT_VERSION


# ---------------------------------------------------------------- 이유 코드 계약


def test_reason_codes_match_the_contract() -> None:
    assert get_args(SplitReason) == get_args(contracts.SplitReasonCode)


def test_split_method_strings_agree_across_model_store_and_contract() -> None:
    """분할 방법 문자열이 split.model(원본)·stores.doc_plan·contracts에 따로 있다: 어긋나면 여기서 잡는다(check_gold는 tests/gold/test_check_gold.py)."""
    assert set(PLAN_METHODS) == set(get_args(SplitMethod))
    assert (PLAN_TABLE_ROWS, PLAN_SECTIONS, PLAN_SINGLE) == ("table_rows", "sections", "single")
    assert get_args(contracts.CandidateSplitMethod) == get_args(OptionMethod)  # 계약에는 single이 나오지 않는다
    assert set(get_args(OptionMethod)) | {PLAN_SINGLE} == set(get_args(SplitMethod))


def test_unowned_block_ids_keep_the_document_order() -> None:
    """공통 블록 = 어느 후보도 갖지 않은 블록(규칙·확인 결정·화면이 같은 함수를 쓴다)."""
    assert unowned_block_ids(["b1", "b2", "b3", "b4"], [["b4"], ["b2"]]) == ["b1", "b3"]
    assert unowned_block_ids(iter(["b1", "b2"]), []) == ["b1", "b2"]
    assert unowned_block_ids([], [["b1"]]) == []


def test_cli_use_choices_are_the_split_use_values() -> None:
    assert [c.value for c in cli.SplitUseChoice] == list(get_args(SplitUse))


def test_every_reason_code_has_a_korean_message() -> None:
    assert set(REASON_MESSAGES) == set(get_args(SplitReason))
    for code, message in REASON_MESSAGES.items():
        assert message.strip() and any("가" <= ch <= "힣" for ch in message), code


def test_reason_messages_fit_the_contract_model() -> None:
    for code, message in REASON_MESSAGES.items():
        assert contracts.SplitReason(code=code, message=message).code == code
