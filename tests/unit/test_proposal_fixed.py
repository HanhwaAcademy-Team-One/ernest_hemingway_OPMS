"""온톨로지 제안의 고정 값(CR-NEXT H16~H18, U6): 출력 스키마·후처리·가상 적용 compile 오류·apply 왕복·제안 그래프·프롬프트 표.

기준 온톨로지는 tests/fixtures/ontology_head(headType을 클래스가 고정하는 별도 온톨로지)다. 새 리프(CarriageBolt)와 새 개념(Torx)은
'볼트 계열에 머리 모양만 다른 새 종류'를 나타낸다.
같은 부모 리프의 구분 판정(lint L5)과 통과(draft) 판정은 U2(쌍 단위 lint) 뒤에 더한 시험이 본다(U9). 기준은 실제 ontology/가 아니라
ontology_head라서 실제 온톨로지 내용이 바뀌어도 이 시험은 깨지지 않는다.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from registry.config import OntologyProposalSettings, Settings
from registry.llm.client import load_prompt
from registry.llm.render import class_tree_table
from registry.llm.schemas import ConstraintProposal, OntologyProposalOutput
from registry.ontology.compile import compile_source
from registry.ontology.diff import codes_of
from registry.ontology.spec import Label
from registry.proposals.apply import build_plan, constraint_entries, needed_files, read_files
from registry.proposals.check import ProposalCheck, apply_draft, check_with_virtual, source_of
from registry.proposals.draft import (
    DraftBuild, ProposalDraft, ProposedConstraint, build_draft,
)
from registry.proposals.graph import _overlay
from registry.state import Block
from tests.ontology_util import compile_dir, copy_head, head_snapshot
from tests.proposal_util import PROPOSAL_ID

HEAD = head_snapshot()
HEAD_SRC = source_of(HEAD)
BLOCK = "b1"
TEXT = "품명=캐리지볼트 M8x30, 둥근 머리 네모 목. 토크스 머리(TORX) 볼트도 있다"
BLOCKS: dict[str, Block] = {BLOCK: {"block_id": BLOCK, "kind": "text", "text": TEXT, "page": None, "sheet": None, "cell": None}}
QUOTE = {"block_id": BLOCK, "quote": "캐리지볼트 M8x30"}
TORX_QUOTE = {"block_id": BLOCK, "quote": "토크스 머리(TORX) 볼트"}


def new_leaf(code: str = "CarriageBolt", parent: str = "Bolt", quote: dict[str, str] = QUOTE) -> dict[str, Any]:
    return {"quote": quote, "code": code, "parent": parent, "label_ko": f"{code} 볼트", "label_en": None,
            "definition": "둥근 머리 아래에 네모 목이 있는 볼트", "terms": [], "key_properties": [], "distinguishing": []}


def under_family(leaf: str, family: str, quote: dict[str, str] = QUOTE) -> list[dict[str, Any]]:
    """새 계열 묶음(부모 Bolt, 리프 아님) 아래의 새 리프. 같은 부모 리프가 하나뿐이라 구분 판정(L5)과 무관하다."""
    return [new_leaf(family, quote=quote), new_leaf(leaf, parent=family, quote=quote)]


def head_constraint(class_code: str = "CarriageBolt", fixed: str | None = "Carriage") -> dict[str, Any]:
    return {"class_code": class_code, "prop": "headType", "is_required": False, "fixed_concept": fixed}


def torx_concept(code: str = "Torx", quote: dict[str, str] = TORX_QUOTE) -> dict[str, Any]:
    return {"quote": quote, "scheme": "head_type", "code": code, "pref_label": "토크스 머리", "broader": None}


def output(*, classes: list[dict[str, Any]] | None = None, constraints: list[dict[str, Any]] | None = None,
           concepts: list[dict[str, Any]] | None = None, target: str = "CarriageBolt") -> OntologyProposalOutput:
    return OntologyProposalOutput.model_validate({
        "evidence": [QUOTE], "reason": "새 머리 모양 볼트다.", "target_class": target,
        "classes": [new_leaf()] if classes is None else classes, "properties": [],
        "constraints": [head_constraint()] if constraints is None else constraints,
        "concepts": concepts or []})


def build(out: OntologyProposalOutput, settings: Settings) -> DraftBuild:
    return build_draft(out, prompt_blocks=BLOCKS, current=HEAD, cfg=settings.ontology_proposal)


def check(draft: ProposalDraft, settings: Settings) -> tuple[ProposalCheck, Any]:
    return check_with_virtual(draft, src=HEAD_SRC, current=HEAD, history=codes_of(HEAD),
                              settings=settings.model_copy(update={"issue_levels": {}}))


def error_codes(result: ProposalCheck) -> set[str]:
    return {i.code for i in result.errors}


@pytest.fixture
def cfg(settings: Settings) -> OntologyProposalSettings:
    return settings.ontology_proposal


# ---------------------------------------------------------------- 스키마와 옛 제안 행


def test_fixed_concept_is_a_required_nullable_llm_field() -> None:
    """strict 모드는 모든 필드를 필수로 보므로 기본값이 없다. 값은 개념 코드 또는 null이고 숫자 칸이 아니다."""
    field = ConstraintProposal.model_fields["fixed_concept"]
    assert field.is_required()
    schema = json.dumps(ConstraintProposal.model_json_schema())
    assert '"fixed_concept"' in schema and '"number"' not in schema and '"integer"' not in schema
    with pytest.raises(ValueError):
        ConstraintProposal.model_validate({"class_code": "A", "prop": "headType", "is_required": False})


def test_old_constraint_row_without_fixed_still_reads() -> None:
    """DB에 저장된 옛 제안 본문(fixed 없음)을 그대로 읽는다. 선언 모양은 옛 {"required": …} 그대로다."""
    old = {"class_code": "HexNut", "prop": "widthAcrossFlats", "required": True, "suggested_required": False,
           "reused": True}
    row = ProposedConstraint.model_validate(old)
    assert row.fixed is None and row.declared() == {"required": True}
    draft = ProposalDraft.model_validate({"target_class": None, "reason": "", "classes": [], "properties": [],
                                          "constraints": [old], "concepts": []})
    assert draft.constraints[0].fixed is None
    assert ProposedConstraint(**{**old, "fixed": "Hex"}).declared() == {"required": True, "fixed": "Hex"}


# ---------------------------------------------------------------- 후처리(draft.py)


def test_fixed_concept_is_normalised_and_kept(settings: Settings) -> None:
    result = build(output(constraints=[head_constraint(fixed="  Carriage ")]), settings)
    assert result.dropped == ()
    assert [(c.class_code, c.prop, c.fixed) for c in result.draft.constraints] == [("CarriageBolt", "headType", "Carriage")]
    assert result.draft.constraints[0].required is False  # 고정 속성은 required를 강제하지 않는다


@pytest.mark.parametrize("raw", [None, "", "   "])
def test_empty_fixed_concept_means_no_fix(raw: str | None, settings: Settings) -> None:
    result = build(output(constraints=[head_constraint(fixed=raw)]), settings)
    assert result.dropped == () and result.draft.constraints[0].fixed is None


@pytest.mark.parametrize("raw", ["Carriage	Bolt", "캐리지", "x" * 65])
def test_fixed_concept_code_format_violation_drops_the_constraint(raw: str, settings: Settings) -> None:
    result = build(output(constraints=[head_constraint(fixed=raw)]), settings)
    assert result.draft.constraints == []
    assert [(d.code, d.target) for d in result.dropped] == [("text_rejected", "Constraint:CarriageBolt.headType")]
    message = result.dropped[0].message
    assert "fixed_concept" in message and raw not in message  # LLM 문자열은 escape_text를 거친다


def test_constraint_on_a_dropped_new_concept_is_dropped_too(settings: Settings) -> None:
    """제안이 더한 개념이 근거 없음으로 빠지면 그 개념에 기댄 제약도 빠진다(H18). 그 개념에 기대지 않는 요소는 남는다."""
    bad_quote = {"block_id": BLOCK, "quote": "본문에 없는 문장입니다"}
    out = output(constraints=[head_constraint(fixed="Torx")], concepts=[torx_concept(quote=bad_quote)])
    result = build(out, settings)
    assert result.draft.concepts == [] and result.draft.constraints == []
    assert [c.code for c in result.draft.classes] == ["CarriageBolt"]
    messages = {(d.code, d.target): d.message for d in result.dropped}
    assert ("no_evidence", "Concept:Torx") in messages
    assert "근거 없이 빠진 Concept:Torx" in messages[("no_evidence", "Constraint:CarriageBolt.headType")]


def test_constraint_on_a_supported_new_concept_is_kept(settings: Settings) -> None:
    result = build(output(constraints=[head_constraint(fixed="Torx")], concepts=[torx_concept()]), settings)
    assert result.dropped == ()
    assert [c.code for c in result.draft.concepts] == ["Torx"]
    assert [c.fixed for c in result.draft.constraints] == ["Torx"]


def test_constraint_on_an_existing_concept_needs_no_proposal_of_it(settings: Settings) -> None:
    result = build(output(), settings)
    assert result.draft.concepts == [] and [c.fixed for c in result.draft.constraints] == ["Carriage"]


# ---------------------------------------------------------------- 검사(가상 적용 compile)


def test_new_leaf_with_existing_concept_compiles_with_the_fixed_value(settings: Settings) -> None:
    """같은 부모의 다른 리프와 구분하는 판정(L5)은 U2의 몫이라 여기서는 새 계열 묶음 아래의 단독 리프로 본다."""
    draft = build(output(classes=under_family("CarriageBolt", "CarriageFamily")), settings).draft
    result, virtual = check(draft, settings)
    assert virtual is not None and "compile" not in error_codes(result)
    assert virtual.fixed_values("CarriageBolt") == {"headType": "Carriage"}
    assert virtual.classes["CarriageBolt"].declared["headType"] == {"required": False, "fixed": "Carriage"}
    assert HEAD.fixed_values("HexBolt") == virtual.fixed_values("HexBolt") == {"headType": "Hex"}  # 기존 클래스는 그대로


def test_new_leaf_with_new_concept_compiles(settings: Settings) -> None:
    out = output(classes=under_family("TorxBolt", "TorxFamily", TORX_QUOTE),
                 constraints=[head_constraint("TorxBolt", "Torx")], concepts=[torx_concept()], target="TorxBolt")
    draft = build(out, settings).draft
    result, virtual = check(draft, settings)
    assert virtual is not None and "compile" not in error_codes(result)
    assert virtual.fixed_values("TorxBolt") == {"headType": "Torx"}
    assert virtual.concepts["Torx"].scheme == "head_type"
    assert "Concept:Torx" in codes_of(virtual).targets()


def test_new_leaf_does_not_touch_existing_constraints(settings: Settings) -> None:
    """고정 값을 쓰는 제안도 '추가만'이다: 기존 Bolt·HexBolt 제약을 바꾸지 않아 not_additive가 없다."""
    result, _ = check(build(output(classes=under_family("CarriageBolt", "CarriageFamily")), settings).draft, settings)
    assert "not_additive" not in error_codes(result)


# ---------------------------------------------------------------- 같은 부모 리프의 구분(lint L5, U2 쌍 단위 비교)


def test_new_sibling_leaf_with_existing_concept_passes_as_draft(settings: Settings) -> None:
    """부모 Bolt의 기존 리프들과 속성 집합이 같아도 고정 값(Carriage)이 달라 구분된 것으로 보고 통과한다."""
    result, virtual = check(build(output(), settings).draft, settings)
    assert virtual is not None and virtual.classes["CarriageBolt"].parent == "Bolt"
    assert (result.status, result.errors) == ("draft", [])
    assert not [i for i in result.warnings if i.code == "lint:W4"]


def test_new_sibling_leaf_with_new_concept_passes_as_draft(settings: Settings) -> None:
    out = output(classes=[new_leaf("TorxBolt", quote=TORX_QUOTE)], constraints=[head_constraint("TorxBolt", "Torx")],
                 concepts=[torx_concept()], target="TorxBolt")
    result, virtual = check(build(out, settings).draft, settings)
    assert virtual is not None and virtual.fixed_values("TorxBolt") == {"headType": "Torx"}
    assert (result.status, result.errors) == ("draft", [])


def test_new_sibling_leaf_fixing_a_value_already_used_is_l5(settings: Settings) -> None:
    """이미 형제(HexBolt)가 쓰는 값(Hex)을 고정하면 구분되지 않는다."""
    result, _ = check(build(output(constraints=[head_constraint(fixed="Hex")]), settings).draft, settings)
    assert result.status == "invalid" and "lint:L5" in error_codes(result)


def test_new_sibling_leaf_without_a_fixed_value_is_l5(settings: Settings) -> None:
    """고정 값도 구분 속성도 없는 새 리프는 같은 부모의 기존 리프와 구분되지 않는다."""
    result, _ = check(build(output(constraints=[]), settings).draft, settings)
    assert result.status == "invalid" and "lint:L5" in error_codes(result)


@pytest.mark.parametrize(("fixed", "why"), [
    ("Nope", "개념 코드가 아니다"),           # 없는 개념
    ("SUS304", "체계"),                       # 다른 체계(material)의 개념
])
def test_unknown_or_wrong_scheme_concept_is_a_compile_error(fixed: str, why: str, settings: Settings) -> None:
    result, virtual = check(build(output(constraints=[head_constraint(fixed=fixed)]), settings).draft, settings)
    assert virtual is None and "compile" in error_codes(result)
    assert any(why in i.message for i in result.errors if i.code == "compile")


def test_fixed_on_a_non_concept_property_is_a_compile_error(settings: Settings) -> None:
    out = output(constraints=[{"class_code": "CarriageBolt", "prop": "threadSize", "is_required": False,
                               "fixed_concept": "Carriage"}])
    result, virtual = check(build(out, settings).draft, settings)
    assert virtual is None and "compile" in error_codes(result)


def test_value_that_contradicts_the_ancestor_is_a_compile_error(settings: Settings) -> None:
    """새 부모가 Carriage로 고정했는데 새 자식이 Eye로 고정하면 조상과 모순이다."""
    out = output(classes=[new_leaf("CarriageFamily"), new_leaf("EyeBolt", parent="CarriageFamily")],
                 constraints=[head_constraint("CarriageFamily", "Carriage"), head_constraint("EyeBolt", "Eye")],
                 target="EyeBolt")
    result, virtual = check(build(out, settings).draft, settings)
    assert virtual is None and "compile" in error_codes(result)
    assert any("CarriageFamily" in i.message or "모순" in i.message for i in result.errors if i.code == "compile")


def test_same_value_as_the_ancestor_is_not_a_contradiction(settings: Settings) -> None:
    out = output(classes=under_family("CarriageBolt", "CarriageFamily"),
                 constraints=[head_constraint("CarriageFamily", "Carriage"), head_constraint("CarriageBolt", "Carriage")])
    result, virtual = check(build(out, settings).draft, settings)
    assert virtual is not None and "compile" not in error_codes(result)


def test_edited_draft_fixed_code_format_is_checked(settings: Settings) -> None:
    """후처리를 거치지 않은 정규형(관리자 --edited)의 fixed도 코드 형식을 본다."""
    draft = build(output(), settings).draft  # check는 후처리를 거치지 않은 정규형도 같은 규칙으로 본다
    edited = draft.model_copy(update={"constraints": [draft.constraints[0].model_copy(update={"fixed": "캐리지"})]})
    result, _ = check(edited, settings)
    assert any(i.code == "text_rejected" and i.target == "Constraint:CarriageBolt.headType" for i in result.errors)


# ---------------------------------------------------------------- source_of·apply 왕복


def test_source_of_round_trips_fixed_values() -> None:
    """고정 값이 있는 스냅샷을 원본으로 되살려 다시 컴파일하면 같은 고정 값·같은 내용이다."""
    again = compile_source(HEAD_SRC, issue_levels=frozenset())
    assert again.fixed_values("HexBolt") == {"headType": "Hex"} and again.hash == HEAD.hash


def test_constraint_entries_write_fixed_only_when_present(settings: Settings) -> None:
    draft = build(output(), settings).draft
    assert constraint_entries(draft) == {"CarriageBolt": {"headType": {"required": False, "fixed": "Carriage"}}}
    plain = draft.model_copy(update={"constraints": [draft.constraints[0].model_copy(update={"fixed": None})]})
    assert constraint_entries(plain) == {"CarriageBolt": {"headType": {"required": False}}}  # 옛 제안과 같은 모양


def test_apply_plan_round_trips_through_the_real_compile(settings: Settings, tmp_path: Path) -> None:
    """apply 계획이 쓴 파일을 컴파일한 결과가 가상 적용(apply_draft)의 결과와 같다(결정적 이동, 새 개념 포함)."""
    out = output(classes=under_family("TorxBolt", "TorxFamily", TORX_QUOTE),
                 constraints=[head_constraint("TorxBolt", "Torx")], concepts=[torx_concept()], target="TorxBolt")
    draft = build(out, settings).draft
    src_dir = copy_head(tmp_path / "ontology")
    plans = build_plan(read_files(src_dir, needed_files(draft)), draft, PROPOSAL_ID, HEAD.version, "0.4.0")
    text = next(p.after for p in plans if p.rel.endswith("constraints.yaml")).decode("utf-8")
    assert "fixed: Torx" in text and "TorxBolt:" in text
    for plan in plans:
        (src_dir / plan.rel).write_bytes(plan.after)
    written = compile_dir(src_dir)
    virtual = compile_source(apply_draft(HEAD_SRC, draft), issue_levels=frozenset())
    assert written.fixed_values("TorxBolt") == virtual.fixed_values("TorxBolt") == {"headType": "Torx"}
    assert written.classes["TorxBolt"].declared == virtual.classes["TorxBolt"].declared
    assert written.concepts["Torx"] == virtual.concepts["Torx"]
    assert written.fixed_values("HexBolt") == HEAD.fixed_values("HexBolt")  # 기존 클래스의 고정 값은 그대로


# ---------------------------------------------------------------- 제안 그래프(읽기용 덮어 그리기)


def test_overlay_carries_fixed_into_effective_properties(settings: Settings) -> None:
    out = output(classes=[new_leaf("CarriageFamily"), new_leaf("CarriageBolt", parent="CarriageFamily")],
                 constraints=[head_constraint("CarriageFamily", "Carriage")])
    view = _overlay(HEAD, build(out, settings).draft)
    assert view.classes["CarriageFamily"].properties["headType"].fixed == "Carriage"
    assert view.classes["CarriageBolt"].properties["headType"].fixed == "Carriage"  # 부모에서 상속
    assert view.classes["HexBolt"].properties["headType"].fixed == "Hex"            # 기존 클래스는 그대로


def test_overlay_without_fixed_has_none(settings: Settings) -> None:
    view = _overlay(HEAD, build(output(constraints=[head_constraint(fixed=None)]), settings).draft)
    assert view.classes["CarriageBolt"].properties["headType"].fixed is None


# ---------------------------------------------------------------- 프롬프트 표


def test_class_tree_table_has_a_fixed_value_column() -> None:
    rows = {line.split(" | ")[0]: line.split(" | ") for line in class_tree_table(HEAD).splitlines()}
    assert {len(cells) for cells in rows.values()} == {10}
    assert rows["HexBolt"][7] == "headType=Hex" and rows["SocketHeadBolt"][7] == "headType=Socket"
    assert rows["Bolt"][7] == "-" and rows["WingBolt"][7] == "-" and rows["Nut"][7] == "-"  # 고정 없는 클래스는 -


def test_class_tree_table_inherits_fixed_values() -> None:
    """HexBolt 아래 하위 클래스는 고정 값을 물려받고 표에도 그대로 적힌다."""
    child = HEAD_SRC.classes["HexBolt"].model_copy(update={"parent": "HexBolt", "label": Label(ko="X볼트", en="X bolt")})
    src = HEAD_SRC.model_copy(update={"classes": {**HEAD_SRC.classes, "XBolt": child}})
    table = class_tree_table(compile_source(src, issue_levels=frozenset()))
    assert next(line for line in table.splitlines() if line.startswith("XBolt | ")).split(" | ")[7] == "headType=Hex"


def test_proposal_prompt_describes_fixed_values() -> None:
    body = load_prompt("ontology_proposal").body
    assert "fixed_concept" in body and "고정 값" in body and "head_type" in body
