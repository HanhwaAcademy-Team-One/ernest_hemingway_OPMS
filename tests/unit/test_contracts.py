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
from registry.origin import ORIGINS
from registry.payload_migration import plan_payloads
from registry.proposals import records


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


# State 필드 → payload 필드 대응표. 여기 있는 State 필드는 이름 그대로 나가지 않고 오른쪽 필드로 계산돼 나간다
# (decision.build_payload). 여기 없는 State 필드는 계약에 같은 이름으로 있어야 한다. 새 예외는 이 표에 한 줄 더한다
DERIVED: dict[str, list[str]] = {
    "DupCandidate.part_values": ["DuplicateView.label", "DuplicateView.key_values"],
}


def _contract_field(qualified: str) -> bool:
    model_name, field = qualified.split(".")
    return field in getattr(c, model_name).model_fields


@pytest.mark.parametrize(("typed", "model"), [(state.DupCandidate, c.DuplicateView)])
def test_state_fields_reach_payload(typed: type, model: type[c.ContractModel]) -> None:
    for field in typed.__annotations__:
        source = f"{typed.__name__}.{field}"
        targets = DERIVED.get(source, [f"{model.__name__}.{field}"])
        missing = [t for t in targets if not _contract_field(t)]
        assert not missing, f"{source}가 payload에 없다: {missing}"


def test_derived_table_refers_to_real_fields() -> None:
    for source, targets in DERIVED.items():
        typed_name, field = source.split(".")
        assert field in getattr(state, typed_name).__annotations__, source
        assert targets and all(_contract_field(t) for t in targets), (source, targets)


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


def test_part_origin_matches_origin_module() -> None:
    """계약의 출처 목록은 origin.ORIGINS와 같다(CR-002 D10). 한쪽만 바뀌면 화면 문구 표와 저장소 값이 어긋난다."""
    assert typing.get_args(c.PartOrigin) == ORIGINS
    assert c.PartView.model_fields["origin"].is_required()
    with pytest.raises(ValueError):
        c.PartView.model_validate({**_part_view_example(), "origin": None})  # non-null(이전 전은 A-09가 409)


def test_part_view_created_by_review_is_nullable() -> None:
    """시드·들여온 품목은 created_by_review가 없다. 빈 문자열로 숨기지 않고 null로 보낸다(D3·D10)."""
    assert c.PartView.model_validate({**_part_view_example(), "created_by_review": None}).created_by_review is None


def _part_view_example() -> dict[str, typing.Any]:
    data: dict[str, typing.Any] = json.loads(
        (CONTRACTS_DIR / "examples" / "PartView.p00000000001.json").read_text(encoding="utf-8"))
    return data


# ---------------------------------------------------------------- CR-003 계약 v3


V2_PAYLOADS = PROJECT_ROOT / "tests" / "fixtures" / "contracts_v2"


def test_contract_version_is_3() -> None:
    assert c.CONTRACT_VERSION == "3"
    assert typing.get_args(c.ReviewPayload.model_fields["contract_version"].annotation) == ("3",)
    assert typing.get_args(c.Health.model_fields["contract_version"].annotation) == ("3",)


def test_proposal_literals_match_records() -> None:
    """상태 값·오류 코드의 원본은 proposals/records.py 한 곳이다(E20). 계약은 같은 값이어야 한다."""
    assert typing.get_args(c.ProposalStatus) == typing.get_args(records.ProposalStatus) == records.STATUSES
    assert typing.get_args(c.ProposalErrorCode) == typing.get_args(records.ProposalErrorCode) == records.ERROR_CODES
    assert typing.get_args(c.OntologyProposalView.model_fields["status"].annotation) == records.STATUSES


def test_stored_payload_shape_is_unchanged() -> None:
    """E24: 새 정보는 DraftView·DocumentView에만 있다. 저장되는 ReviewPayload의 필드는 v2와 같다."""
    v2 = json.loads((V2_PAYLOADS / "ReviewPayload.spec03_round1.json").read_text(encoding="utf-8"))
    assert {f.alias or name for name, f in c.ReviewPayload.model_fields.items()} == set(v2)
    added = set(c.DraftView.model_fields) - set(c.ReviewPayload.model_fields)
    assert added == {"document", "pending_edits", "pending_edits_stale", "ontology_proposal", "class_suggestion",
                     "can_request_proposal", "class_assignment"}
    assert "proposal_state" in c.DocumentView.model_fields


def _v2_payloads() -> list[tuple[str, dict[str, typing.Any]]]:
    paths = sorted(V2_PAYLOADS.glob("ReviewPayload.*.json"))
    assert paths, "v2 payload 사본이 없다"
    return [(p.name, json.loads(p.read_text(encoding="utf-8"))) for p in paths]


@pytest.mark.parametrize(("name", "payload"), _v2_payloads())
def test_v2_payload_validates_as_v3_with_version_only(name: str, payload: dict[str, typing.Any]) -> None:
    """5.2절: 버전 값만 올리면 v3 ReviewPayload로 통과한다(그래서 migrate review-payloads에 변환 규칙이 필요 없다)."""
    assert payload["contract_version"] == "2", name
    with pytest.raises(ValueError):
        c.ReviewPayload.model_validate(payload)  # 옛 버전 그대로는 통과하지 않는다(409 PAYLOAD_OUTDATED)
    c.ReviewPayload.model_validate({**payload, "contract_version": "3"})


def test_plan_payloads_upgrades_every_v2_copy() -> None:
    rows = [{"review_id": name, "review_round": payload["review_round"], "payload": payload}
            for name, payload in _v2_payloads()]
    plan = plan_payloads(rows)
    assert (plan.current, plan.invalid, plan.skipped) == (0, [], [])
    assert [r["review_id"] for r in plan.upgrade] == [name for name, _ in _v2_payloads()]
    assert all(r["after"] == {**r["before"], "contract_version": "3"} for r in plan.upgrade)


def test_proposal_error_examples_use_fixed_messages() -> None:
    """화면에 보이는 오류는 코드별 고정 문장이다(E42)."""
    data = json.loads((CONTRACTS_DIR / "examples" / "OntologyProposalView.spec08_failed.json").read_text(encoding="utf-8"))
    assert data["error"] == records.ERROR_MESSAGES[data["error_code"]]


def test_web_in_flight_statuses_match_server() -> None:
    """R7: 화면이 A-18을 다시 묻는 상태(web/src/api/client.ts PROPOSAL_IN_FLIGHT)는 서버의 IN_FLIGHT_STATUSES와 같다.
    그 값이 계약 ProposalStatus 안에 있음은 vitest(src/test/contract.test.ts)가 본다."""
    text = (PROJECT_ROOT / "web" / "src" / "api" / "client.ts").read_text(encoding="utf-8")
    found = re.search(r"export const PROPOSAL_IN_FLIGHT\b[^=]*=\s*\[([^\]]*)\]", text)
    assert found is not None
    assert set(re.findall(r"'([a-z_]+)'", found.group(1))) == set(records.IN_FLIGHT_STATUSES)


def test_proposal_request_reviewer_limits_are_in_the_schema() -> None:
    """R3: reviewer는 1~200자, 공백만이면 거부. 화면도 계약 스키마로 같은 규칙을 본다."""
    schema = json.loads((CONTRACTS_DIR / "registry_api.schema.json").read_text(encoding="utf-8"))
    reviewer = schema["$defs"]["ProposalRequestIn"]["properties"]["reviewer"]
    assert (reviewer["minLength"], reviewer["maxLength"]) == (1, 200) and re.search(reviewer["pattern"], "  김 ")
    assert not re.search(reviewer["pattern"], " \t ")
    for bad in ("", "   ", "a" * 201):
        with pytest.raises(ValueError):
            c.ProposalRequestIn(reviewer=bad, review_round=1)
