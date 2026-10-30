from __future__ import annotations

import json
import re
import typing
from pathlib import Path

import pytest

from registry import contracts as c
from registry import state
from registry.config import PROJECT_ROOT
from registry.contract_export import CONTRACTS_DIR, render


def _prd_contract_jsons() -> list[str]:
    text = (PROJECT_ROOT / "docs" / "PRD.md").read_text(encoding="utf-8")
    section = text.split("### 9. 검토 interrupt 계약", 1)[1].split("#### 9.1", 1)[0]
    return re.findall(r"```json\n(.*?)```", section, flags=re.S)


def _strip_comments(block: str) -> list[str]:
    return [line for line in block.splitlines() if line.strip() and not line.strip().startswith("//")]


def test_prd_payload_example_validates() -> None:
    payload = json.loads("\n".join(_strip_comments(_prd_contract_jsons()[0])))
    model = c.ReviewPayload.model_validate(payload)
    assert model.class_info.code == "HexBolt"
    assert model.model_dump()["class"]["code"] == "HexBolt"  # 직렬화는 별칭 "class"


def test_prd_resume_examples_validate() -> None:
    lines = _strip_comments(_prd_contract_jsons()[1])
    assert len(lines) == 7
    for line in lines:
        c.ReviewDecisionIn.model_validate_json(line)


def test_review_decision_in_has_no_auto_hold() -> None:
    actions = set(typing.get_args(c.ReviewDecisionIn.model_fields["action"].annotation))
    assert "auto_hold" not in actions
    with pytest.raises(ValueError):
        c.ReviewDecisionIn.model_validate({"action": "auto_hold", "reviewer": "kim"})


@pytest.mark.parametrize(
    ("data", "ok"),
    [
        ({"action": "reject", "reviewer": "kim"}, False),
        ({"action": "set_class", "reviewer": "kim"}, False),
        ({"action": "edit", "reviewer": "kim"}, False),
        ({"action": "approve", "reviewer": "kim"}, True),
        ({"action": "approve", "reviewer": "kim", "unknown": 1}, False),
    ],
)
def test_review_decision_in_required_by_action(data: dict[str, object], ok: bool) -> None:
    if ok:
        c.ReviewDecisionIn.model_validate(data)
    else:
        with pytest.raises(ValueError):
            c.ReviewDecisionIn.model_validate(data)


def test_review_decision_fields_match_state_typeddict() -> None:
    """9.1절: contracts.ReviewDecisionIn과 state.ReviewDecision은 필드가 같다(auto_hold만 내부용)."""
    assert set(c.ReviewDecisionIn.model_fields) == set(state.ReviewDecision.__annotations__)
    state_actions = set(typing.get_args(typing.get_type_hints(state.ReviewDecision)["action"]))
    contract_actions = set(typing.get_args(c.ReviewDecisionIn.model_fields["action"].annotation))
    assert state_actions - contract_actions == {"auto_hold"}
    assert contract_actions <= state_actions


@pytest.mark.parametrize(
    ("typed", "model"),
    [(state.Issue, c.IssueView), (state.Block, c.BlockView)],
)
def test_views_have_state_fields(typed: type, model: type[c.ContractModel]) -> None:
    assert set(typed.__annotations__) == set(model.model_fields)


def test_duplicate_view_extends_state_candidate() -> None:
    assert set(state.DupCandidate.__annotations__) <= set(c.DuplicateView.model_fields)


def test_prop_value_fields_are_in_property_view() -> None:
    flat = set(state.PropValue.__annotations__) - {"evidence", "raw_unit"}
    evidence = set(state.Evidence.__annotations__) - {"trace_id", "note"}
    assert flat | evidence <= set(c.PropertyView.model_fields)


def test_committed_contracts_are_up_to_date() -> None:
    """contracts/는 생성물이다. contracts.py를 고쳤으면 `uv run registry contracts export`를 다시 돌린다."""
    files = render()
    committed = {p.relative_to(CONTRACTS_DIR).as_posix() for p in CONTRACTS_DIR.rglob("*.json")}
    assert committed == set(files), "examples 목록이 다르다. registry contracts export를 실행하라"
    for rel, text in files.items():
        assert (CONTRACTS_DIR / rel).read_text(encoding="utf-8") == text, f"{rel}이 낡았다. registry contracts export를 실행하라"


def test_example_names_match_models() -> None:
    names = {m.__name__ for m in (*c.REQUEST_MODELS, *c.RESPONSE_MODELS)}
    for path in (CONTRACTS_DIR / "examples").glob("*.json"):
        assert path.name.split(".", 1)[0] in names, path.name


def test_review_kind_defaults_to_register() -> None:
    data = json.loads(Path(CONTRACTS_DIR / "examples" / "ReviewPayload.spec03_round1.json").read_text(encoding="utf-8"))
    assert data["review_kind"] == "register"
    assert data["contract_version"] == c.CONTRACT_VERSION
