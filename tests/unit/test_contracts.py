from __future__ import annotations

import json
import re
import typing
from pathlib import Path

import pytest

from registry import contracts as c
from registry import state, text_safety
from registry.config import PROJECT_ROOT
from registry.contract_export import CONTRACTS_DIR, render
from registry.ontology import catalog, diff
from registry.ontology.compiled import TermTarget
from registry.origin import ORIGINS
from registry.parsing.text import ENCODINGS
from registry.payload_migration import plan_payloads
from registry.proposals import draft, records
from registry.proposals.draft import escape_text
from registry.sources.media import SOURCE_KINDS
from registry.uploads import batch
from tests.unit.test_source_chars import source_files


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
    assert len(lines) == 8  # CR-004 U5: recheck 예시 한 줄을 더했다
    actions = [c.ReviewDecisionIn.model_validate_json(line).action for line in lines]
    assert "recheck" in actions  # 재개 값 ResumeAction의 recheck도 PRD 예시가 계약을 통과한다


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


OLD_PAYLOADS = {"2": PROJECT_ROOT / "tests" / "fixtures" / "contracts_v2",  # CR-003 전 사본
                "3": PROJECT_ROOT / "tests" / "fixtures" / "contracts_v3",  # 2차 묶음(CR-004~CR-007) 전 사본
                "4": PROJECT_ROOT / "tests" / "fixtures" / "contracts_v4"}  # CR-010 전 사본


def test_contract_version_is_5() -> None:
    """CR-010(웹 등록 판단·제안 그래프)이 "4" → "5"를 올린다. 저장되는 ReviewPayload는 버전 값만 바뀐다(4.10절)."""
    assert c.CONTRACT_VERSION == "5"
    assert typing.get_args(c.ReviewPayload.model_fields["contract_version"].annotation) == ("5",)
    assert typing.get_args(c.Health.model_fields["contract_version"].annotation) == ("5",)


def test_proposal_literals_match_records() -> None:
    """상태 값·오류 코드의 원본은 proposals/records.py 한 곳이다(E20). 계약은 같은 값이어야 한다."""
    assert typing.get_args(c.ProposalStatus) == typing.get_args(records.ProposalStatus) == records.STATUSES
    assert typing.get_args(c.ProposalErrorCode) == typing.get_args(records.ProposalErrorCode) == records.ERROR_CODES
    assert typing.get_args(c.OntologyProposalView.model_fields["status"].annotation) == records.STATUSES
    # CR-010: 웹 판단 값과 판단 기록의 상태도 같은 정의다
    assert typing.get_args(c.ProposalDecision) == records.DECISIONS == tuple(records.WEB_DECISIONS)
    for name in ("from_status", "to_status"):
        assert typing.get_args(c.ProposalDecisionView.model_fields[name].annotation) == records.STATUSES
    sources = set().union(*(src for src, _ in records.WEB_DECISIONS.values()))
    assert set(typing.get_args(c.DecidableStatus)) == sources
    # 목록 요약: 표에 없는 상태는 이름 그대로 나간다(followup.proposal_state)
    assert {"accepted", "declined"} <= set(typing.get_args(c.ProposalState))


# 기본값을 두고 저장 payload에 더한 하위 호환 필드(contract_version은 "5" 그대로). 옛 payload에는 없어도 통과하고 값은 기본값이 맞다:
# 협력사·단가(KAN-supplier-price 8절). 검토 화면이 체크포인터 없이 협력사·견적을 그리고 agent 모드가 협력사 미확인 건을 보류하려면
# 이 정보가 운영 DB의 review_payload에 있어야 한다. 이 목록 밖의 필드를 저장 payload에 더하면 아래 테스트가 깨진다(계약 버전을 올려야 하는 변경)
COMPAT_PAYLOAD_FIELDS = {"supplier_unconfirmed": False, "quote": None}


@pytest.mark.parametrize("version", sorted(OLD_PAYLOADS))
def test_stored_payload_shape_is_unchanged(version: str) -> None:
    """E24·CR-004~CR-007: 새 정보는 DraftView·DocumentView와 새 응답에만 있다. 저장되는 ReviewPayload의 필드는 v2·v3와 같고,
    더한 것은 기본값이 있는 하위 호환 필드(COMPAT_PAYLOAD_FIELDS)뿐이다."""
    old = json.loads((OLD_PAYLOADS[version] / "ReviewPayload.spec03_round1.json").read_text(encoding="utf-8"))
    fields = {f.alias or name: f for name, f in c.ReviewPayload.model_fields.items()}
    assert set(fields) - set(COMPAT_PAYLOAD_FIELDS) == set(old)
    for name, default in COMPAT_PAYLOAD_FIELDS.items():
        assert not fields[name].is_required() and fields[name].get_default(call_default_factory=True) == default, name


def test_draft_and_document_view_fields() -> None:
    added = set(c.DraftView.model_fields) - set(c.ReviewPayload.model_fields)
    assert added == {"document", "pending_edits", "pending_edits_stale", "ontology_proposal", "class_suggestion",
                     "can_request_proposal", "class_assignment", "resume_actions", "agent_assessment"}
    assert {"proposal_state", "review_reasons", "recheck", "source_kind", "batch", "relative_path"} <= set(
        c.DocumentView.model_fields)


def _old_payloads() -> list[tuple[str, str, dict[str, typing.Any]]]:
    out = []
    for version, folder in sorted(OLD_PAYLOADS.items()):
        paths = sorted(folder.glob("ReviewPayload.*.json"))
        assert paths, f"v{version} payload 사본이 없다"
        out += [(version, p.name, json.loads(p.read_text(encoding="utf-8"))) for p in paths]
    return out


@pytest.mark.parametrize(("version", "name", "payload"), _old_payloads())
def test_old_payload_validates_with_version_only(version: str, name: str, payload: dict[str, typing.Any]) -> None:
    """버전 값만 올리면 현재 ReviewPayload로 통과한다(그래서 migrate review-payloads에 변환 규칙이 필요 없다)."""
    assert payload["contract_version"] == version, name
    with pytest.raises(ValueError):
        c.ReviewPayload.model_validate(payload)  # 옛 버전 그대로는 통과하지 않는다(409 PAYLOAD_OUTDATED)
    c.ReviewPayload.model_validate({**payload, "contract_version": c.CONTRACT_VERSION})


def test_plan_payloads_upgrades_every_old_copy() -> None:
    """v2·v3·v4 사본 모두 버전 값만 바꿔 v5로 올린다(v4 → v5 규칙도 버전 값뿐이다, CR-010 4.10절)."""
    rows = [{"review_id": f"v{version}/{name}", "review_round": payload["review_round"], "payload": payload}
            for version, name, payload in _old_payloads()]
    plan = plan_payloads(rows)
    assert (plan.current, plan.invalid, plan.skipped) == (0, [], [])
    assert [r["review_id"] for r in plan.upgrade] == [r["review_id"] for r in rows]
    assert all(r["after"] == {**r["before"], "contract_version": "5"} for r in plan.upgrade)
    assert {r["from_version"] for r in plan.upgrade} == {"2", "3", "4"}


def test_v4_copies_are_the_previous_examples_with_only_the_version_changed() -> None:
    """v4 사본은 지금 예시와 contract_version만 다르다(CR-010은 저장 payload의 필드를 바꾸지 않는다).
    그 뒤 기본값을 두고 더한 하위 호환 필드(duplicates[].class_capped, KAN-115와 COMPAT_PAYLOAD_FIELDS)는 빼고 비교한다."""
    for path in sorted(OLD_PAYLOADS["4"].glob("ReviewPayload.*.json")):
        old = json.loads(path.read_text(encoding="utf-8"))
        now = json.loads((CONTRACTS_DIR / "examples" / path.name).read_text(encoding="utf-8"))
        now["duplicates"] = [{k: v for k, v in d.items() if k != "class_capped"} for d in now["duplicates"]]
        for name, default in COMPAT_PAYLOAD_FIELDS.items():  # 옛 예시에 없던 하위 호환 필드는 기본값 그대로여야 한다
            assert now.pop(name) == default, path.name
        assert {**old, "contract_version": c.CONTRACT_VERSION} == now, path.name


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


def test_web_no_body_statuses_match_server() -> None:
    """B3-FIX-A S3: 화면이 '관계 그래프로 보기' 링크를 숨기는 상태(client.ts PROPOSAL_NO_BODY)는 서버에서 본문이 없는 상태
    (A-34 409 PROPOSAL_NOT_READY)와 같다. 서버 정의는 전이 표에서 유도한다: 본문은 running → draft·invalid에서 생기고,
    지워지는 것은 같은 키 재요청(REQUEUE_STATUSES → queued, 저장소가 결과를 비운다. KAN-88부터 invalid도)뿐이다. 그래서
    재요청 전이를 빼고 draft·invalid에서 닿을 수 있는 상태 밖이 본문 없는 상태다. 상태가 늘면 이 테스트가 어긋남을 잡는다."""
    requeue = {(src, "queued") for src in records.REQUEUE_STATUSES}
    with_body: set[str] = set()
    todo: list[str] = ["draft", "invalid"]
    while todo:
        status = todo.pop()
        if status not in with_body:
            with_body.add(status)
            todo.extend(dst for dst in records.TRANSITIONS[status]  # type: ignore[index]
                        if (status, dst) not in requeue)
    server = set(records.STATUSES) - with_body
    assert server == {"queued", "running", "failed"}
    text = (PROJECT_ROOT / "web" / "src" / "api" / "client.ts").read_text(encoding="utf-8")
    found = re.search(r"export const PROPOSAL_NO_BODY\b[^=]*=\s*\[([^\]]*)\]", text)
    assert found is not None
    assert set(re.findall(r"'([a-z_]+)'", found.group(1))) == server


def test_proposal_request_reviewer_limits_are_in_the_schema() -> None:
    """R3: reviewer는 1~200자, 공백만이면 거부. 화면도 계약 스키마로 같은 규칙을 본다."""
    schema = json.loads((CONTRACTS_DIR / "registry_api.schema.json").read_text(encoding="utf-8"))
    reviewer = schema["$defs"]["ProposalRequestIn"]["properties"]["reviewer"]
    assert (reviewer["minLength"], reviewer["maxLength"]) == (1, 200) and re.search(reviewer["pattern"], "  김 ")
    assert not re.search(reviewer["pattern"], " \t ")
    for bad in ("", "   ", "a" * 201):
        with pytest.raises(ValueError):
            c.ProposalRequestIn(reviewer=bad, review_round=1)


# ---------------------------------------------------------------- 2차 묶음 계약 v4(CR-004~CR-007)


def _schema() -> dict[str, typing.Any]:
    data: dict[str, typing.Any] = json.loads((CONTRACTS_DIR / "registry_api.schema.json").read_text(encoding="utf-8"))
    return data


def _patterns(node: typing.Any) -> list[str]:
    if isinstance(node, dict):
        own = [node["pattern"]] if isinstance(node.get("pattern"), str) else []
        return own + [p for v in node.values() for p in _patterns(v)]
    if isinstance(node, list):
        return [p for v in node for p in _patterns(v)]
    return []


REVIEWER_MODELS = ("DraftEditsIn", "ApplyIn", "ApproveIn", "RejectIn", "SetClassIn", "RecheckIn", "ProposalRequestIn",
                   "ProposalDecisionIn")
COMMENT_MODELS = ("ApproveIn", "RejectIn", "SetClassIn", "RecheckIn", "ProposalDecisionIn")
COMMENT_ALLOW = frozenset("\t\n\r\u3000\u00A0")


def test_input_limits_are_in_the_schema() -> None:
    """CR-004 D19·D20: 상한 상수가 스키마의 maxLength와 같다. ReviewDecisionIn(그래프 계약)에는 상한이 없다."""
    defs = _schema()["$defs"]
    for name in REVIEWER_MODELS:
        reviewer = defs[name]["properties"]["reviewer"]
        assert (reviewer["minLength"], reviewer["maxLength"]) == (1, c.REVIEWER_MAX_LEN), name
    for name in COMMENT_MODELS:
        assert defs[name]["properties"]["comment"]["maxLength"] == c.COMMENT_MAX_LEN, name
    decision = defs["ReviewDecisionIn"]["properties"]
    assert "maxLength" not in decision["reviewer"] and "maxLength" not in decision["comment"]


def test_schema_patterns_avoid_engine_specific_syntax() -> None:
    """JSON Schema 패턴은 Rust regex(pydantic)와 ECMAScript(ajv)가 같게 읽는 문법만 쓴다(D19)."""
    patterns = _patterns(_schema())
    assert patterns
    for pattern in patterns:
        assert not any(bad in pattern for bad in ("\\s", "(?=", "(?!", "(?<", "\\p{", "\\P{")), pattern


# 금지·허용 표본(CR-004 7.1). 테스트 소스에도 보이지 않는 문자 리터럴을 쓰지 않는다(백슬래시 표기)
BAD_NAMES = ["\uFEFF", "\u200B", "\u200Bkim", "\u200E", "\u2028", "\u00A0", "\u3000", "\u3164", "\uFE0F",
             "\U000e0041", "kim\u202E", "\x00", "\x7f", "a\tb", "a\nb", "   ", ""]
GOOD_NAMES = ["kim", "김대영", "Kim O'Neil", "\U0001f600", " kim "]


@pytest.mark.parametrize("name", BAD_NAMES, ids=[f"bad{i}" for i in range(len(BAD_NAMES))])
def test_reviewer_rejects_invisible_and_blank(name: str) -> None:
    with pytest.raises(ValueError) as caught:
        c.ApplyIn(reviewer=name, review_round=1)
    message = "\n".join(str(e["msg"]) for e in caught.value.errors())  # type: ignore[attr-defined]
    assert not {ch for ch in name if text_safety.is_unsafe(ch)} & set(message)  # 원문 문자를 싣지 않는다(표기만)


@pytest.mark.parametrize("name", GOOD_NAMES)
def test_reviewer_accepts_visible_names(name: str) -> None:
    assert c.ApplyIn(reviewer=name, review_round=1).reviewer == name


def test_reviewer_max_length() -> None:
    c.ApplyIn(reviewer="a" * c.REVIEWER_MAX_LEN, review_round=1)
    with pytest.raises(ValueError):
        c.ApplyIn(reviewer="a" * (c.REVIEWER_MAX_LEN + 1), review_round=1)


@pytest.mark.parametrize("comment", ["", "줄 하나\n줄 둘\r\n\t들여쓰기", "전각\u3000공백", "붙여넣은\u00A0공백", "\U0001f600"])
def test_comment_accepts_text(comment: str) -> None:
    """메모는 탭·줄바꿈과 U+3000·U+00A0을 허용한다(한국어 IME·붙여넣기, 슈퍼바이저 결정)."""
    assert c.RecheckIn(reviewer="kim", review_round=1, comment=comment).comment == comment


@pytest.mark.parametrize("comment", ["\uFEFF", "a\u200Bb", "\u202E", "\u2028", "\u3164", "\x0b", "\x00",
                                     "x" * (c.COMMENT_MAX_LEN + 1)])
def test_comment_rejects_invisible_and_too_long(comment: str) -> None:
    with pytest.raises(ValueError):
        c.ApproveIn(reviewer="kim", review_round=1, comment=comment)


def test_review_decision_in_has_no_input_limits() -> None:
    """D19: 그래프 계약에는 상한을 두지 않는다(체크포인트에 든 옛 재개 값)."""
    c.ReviewDecisionIn.model_validate({"action": "approve", "reviewer": "\u3000", "comment": "x" * 2000})


def test_unsafe_chars_is_the_exact_opposite_of_escape_text() -> None:
    """text_safety.unsafe_chars가 고르는 문자 = escape_text(keep_printable=True)가 바꾸는 문자(D19, 정의 하나)."""
    samples = [*BAD_NAMES, *GOOD_NAMES, "\\", "\u0378", "\uE000", "\uD7A4"]
    for text in samples:
        changed = [f"U+{ord(ch):04X}" for ch in dict.fromkeys(text) if escape_text(ch, None, keep_printable=True) != ch]
        assert text_safety.unsafe_chars(text) == changed, ascii(text)
    assert text_safety.unsafe_chars("a\u202Eb\u202Ec\u200B") == ["U+202E", "U+200B"]  # 처음 나온 순, 중복 없음
    assert text_safety.unsafe_chars("a\tb", allow=frozenset("\t")) == []


def test_category_c_helpers_drop_exactly_the_c_categories() -> None:
    """이름 정리(업로드·보관·묶음·분할 후보)가 같이 쓰는 범주 C 기준: Cc·Cf·Cs·Co·Cn만 지우고 공백·구두점·한글은 둔다."""
    assert text_safety.strip_category_c("a\u202eb\u200bc\x00d\ue000e\ud800f\u0378g h-i가") == "abcdefg h-i가"
    assert text_safety.strip_category_c("") == ""
    assert [text_safety.is_category_c(ch) for ch in ("\n", "\u202e", " ", "\u3000", "a")] == [True, True, False, False, False]


def test_draft_reexports_the_single_hidden_list() -> None:
    """CR-003 정의를 text_safety로 옮기고 draft.py는 다시 내보낸다(제안 검사 동작 불변)."""
    assert draft.HIDDEN_CHARS is text_safety.HIDDEN_CHARS
    assert draft.is_hidden is text_safety.is_hidden


def test_pattern_is_a_subset_of_the_validator() -> None:
    """화면이 미리 거르는 패턴(ajv)이 막는 문자는 서버 검증기도 막는다(패턴 ⊆ 검증기)."""
    defs = _schema()["$defs"]
    name_pattern = re.compile(defs["ApplyIn"]["properties"]["reviewer"]["pattern"])
    text_pattern = re.compile(defs["ApproveIn"]["properties"]["comment"]["pattern"])
    for cp in [*range(0x0000, 0x00A1), *range(0x2000, 0x2070), 0x3000, 0xFEFF]:
        ch = chr(cp)
        if not name_pattern.fullmatch(f"a{ch}"):
            assert text_safety.unsafe_chars(ch), f"U+{cp:04X}"
        if not text_pattern.fullmatch(f"a{ch}"):
            assert text_safety.unsafe_chars(ch, allow=COMMENT_ALLOW), f"U+{cp:04X}"


def test_source_char_check_covers_contract_modules() -> None:
    """contracts.py·text_safety.py도 보이지 않는 문자 리터럴 정적 검사 대상이다."""
    names = {p.name for p in source_files()}
    assert {"contracts.py", "text_safety.py", "contract_examples.py"} <= names


def test_resume_action_adds_only_recheck() -> None:
    """D7: 재개 값(ResumeAction) = allowed_actions(ReviewAction) + recheck. 이력 action은 여기에 auto_hold가 더 있다."""
    assert set(typing.get_args(c.ResumeAction)) - set(typing.get_args(c.ReviewAction)) == {"recheck"}
    assert set(typing.get_args(c.HistoryAction)) == set(typing.get_args(c.ResumeAction)) | {"auto_hold"}
    assert c.ReviewDecisionIn.model_validate({"action": "recheck", "reviewer": "kim", "review_round": 1}).action == "recheck"
    assert "recheck" in typing.get_args(c.ActionKind)


def test_new_response_fields_default_for_existing_views() -> None:
    """D24: C0만 머지돼도 기존 뷰 함수가 돈다. 새 필드는 기본값이 있고 스키마에서는 필수다(serialization)."""
    defaults = ("review_reasons", "recheck", "source_kind", "batch", "relative_path")
    for name in defaults:
        assert c.DocumentView.model_fields[name].default is None, name
    assert c.DraftView.model_fields["resume_actions"].default_factory is list
    assert c.PartDocumentRef.model_fields["source_kind"].default is None
    defs = _schema()["$defs"]
    assert set(defaults) <= set(defs["DocumentView"]["required"])
    assert "resume_actions" in defs["DraftView"]["required"]
    assert "source_kind" in defs["PartDocumentRef"]["required"]


def test_review_queue_query_groups_and_alias() -> None:
    assert c.QUEUE_TAB_GROUPS["all"] == frozenset(typing.get_args(c.QueueGroup))
    assert c.QUEUE_TAB_GROUPS["approvable"] | c.QUEUE_TAB_GROUPS["needs_action"] == c.QUEUE_TAB_GROUPS["all"]
    assert not c.QUEUE_TAB_GROUPS["approvable"] & c.QUEUE_TAB_GROUPS["needs_action"]
    assert set(c.QUEUE_TAB_GROUPS) == set(typing.get_args(c.QueueTab))
    query = c.ReviewQueueQuery.model_validate({"class": "Bolt", "tab": "needs_action", "group": "blocked"})
    assert (query.class_code, query.order, query.page, query.size) == ("Bolt", "oldest", 1, 50)
    for bad in ({"tab": "approvable", "group": "blocked"}, {"size": 201}, {"page": 0}, {"unknown": "x"},
                {"class": "x" * 65}):
        with pytest.raises(ValueError):
            c.ReviewQueueQuery.model_validate(bad)
    assert "class" in _schema()["$defs"]["ReviewQueueQuery"]["properties"]


def test_part_search_criteria_are_a_discriminated_union() -> None:
    """CR-005 PS22·PS23: kind로 나뉘는 유니온. range는 min·max 중 하나 이상. 스키마 경계 상수가 스키마에 있다."""
    body = {"class_code": "Bolt", "criteria": [{"kind": "equals", "prop_key": "threadSize", "value": "M8"},
                                               {"kind": "range", "prop_key": "length", "min": "25"}]}
    parsed = c.PartSearchIn.model_validate(body)
    assert [type(x).__name__ for x in parsed.criteria] == ["EqualsCriterionIn", "RangeCriterionIn"]
    for bad in ([{"prop_key": "threadSize", "value": "M8"}], [{"kind": "range", "prop_key": "length"}], [],
                [{"kind": "equals", "prop_key": "x", "value": "v" * (c.SEARCH_SCHEMA_MAX_TEXT + 1)}]):
        with pytest.raises(ValueError):
            c.PartSearchIn.model_validate({"class_code": "Bolt", "criteria": bad})
    with pytest.raises(ValueError):
        c.PartSearchIn.model_validate({**body, "size": c.SEARCH_SCHEMA_MAX_PAGE_SIZE + 1})
    defs = _schema()["$defs"]
    assert defs["PartSearchIn"]["properties"]["criteria"]["maxItems"] == c.SEARCH_SCHEMA_MAX_CRITERIA
    assert defs["PartSearchIn"]["properties"]["size"]["maximum"] == c.SEARCH_SCHEMA_MAX_PAGE_SIZE
    assert defs["RangeCriterionIn"]["minProperties"] == 3


def test_criterion_error_reasons_match_part_search() -> None:
    """CR-005 U2: 계약의 사유 코드와 검색 코어의 사유 코드·문장 틀이 같다(순서까지)."""
    from registry import part_search

    assert typing.get_args(c.CriterionErrorReason) == part_search.CRITERION_ERRORS
    assert tuple(part_search.CRITERION_MESSAGES) == part_search.CRITERION_ERRORS


def test_v4_literals_match_existing_domain_code() -> None:
    """도메인 코드가 이미 있는 Literal만 여기서 비교한다. 나머지는 각 CR 구현 단위가 더한다(아래 목록)."""
    assert typing.get_args(c.TextEncoding) == ENCODINGS  # CR-006
    assert typing.get_args(c.SourceKind) == SOURCE_KINDS  # CR-006 U1
    assert typing.get_args(c.OntologyBump) == typing.get_args(diff.BumpLevel)  # CR-007
    assert typing.get_type_hints(diff.bump_of)["return"] == diff.BumpActual  # CR-007 U1이 반환형에 이름을 붙였다
    assert typing.get_args(c.OntologyBumpActual) == typing.get_args(diff.BumpActual)
    assert typing.get_args(c.TermTargetType) == typing.get_args(TermTarget.model_fields["type"].annotation)
    assert typing.get_args(c.OntologyDiffSection) == (*typing.get_args(diff.DiffSection), diff.TERM_SECTION)  # CR-007 U2
    assert typing.get_args(c.SnapshotProblem) == typing.get_args(catalog.UnreadableReason)
    # 미뤘던 비교: CriterionErrorReason = part_search.CRITERION_ERRORS(CR-005 U2, 위 테스트)
    assert typing.get_args(c.UploadBatchKind) == batch.BATCH_KINDS  # CR-006 U3
    assert typing.get_args(c.UploadBatchStatus) == batch.BATCH_STATUSES
    assert typing.get_args(c.BatchSkipReason) == batch.SKIP_REASONS


def test_history_example_outcomes_follow_d17() -> None:
    """이력 예시: 되돌아옴(reserve feedback)·반영 안 됨(invalid_decision)·연결 등록이 다 들어 있다."""
    data = json.loads((CONTRACTS_DIR / "examples" / "ReviewHistoryView.registered.json").read_text(encoding="utf-8"))
    outcomes = [e["outcome"] for e in data["entries"]]
    assert outcomes == ["applied", "returned", "not_applied", "applied"]
    assert data["entries"][1]["comment"] and data["entries"][-1]["link_to"] == data["part_no"]
    assert {i["code"] for e in data["entries"] for i in e["returned_issues"]} == {"duplicate_unresolved", "invalid_decision"}


# ---------------------------------------------------------------- CR-010 계약 v5(웹 판단·제안 그래프)

DIGEST = "v1:" + "0" * 64


def _decision_in(**changes: typing.Any) -> dict[str, typing.Any]:
    return {"reviewer": "kim", "decision": "accept", "expected_status": "draft", "expected_digest": DIGEST, **changes}


def test_content_digest_pattern_is_the_digest_module_format() -> None:
    """A-35 expected_digest의 형식은 proposals/digest.py가 만드는 꼴과 같다(판 표지 v1: + sha256 64자)."""
    from registry.proposals import digest

    assert digest.DIGEST_PATTERN == "^v1:[0-9a-f]{64}$"
    schema = _schema()["$defs"]["ProposalDecisionIn"]["properties"]["expected_digest"]
    assert schema["pattern"] == digest.DIGEST_PATTERN


@pytest.mark.parametrize("bad", ["", "0" * 64, "v2:" + "0" * 64, "v1:" + "0" * 63, "v1:" + "0" * 65, "v1:" + "A" * 64,
                                 "sha256:" + "0" * 64])
def test_decision_in_rejects_bad_digest(bad: str) -> None:
    with pytest.raises(ValueError):
        c.ProposalDecisionIn.model_validate(_decision_in(expected_digest=bad))


def test_decision_in_decline_needs_a_comment() -> None:
    """J6: decline은 공백 아닌 메모가 필요하다(422). accept는 메모가 없어도 된다."""
    assert c.ProposalDecisionIn.model_validate(_decision_in()).comment == ""
    for blank in ("", "   ", "\n\t"):
        with pytest.raises(ValueError, match="메모"):
            c.ProposalDecisionIn.model_validate(_decision_in(decision="decline", comment=blank))
    assert c.ProposalDecisionIn.model_validate(_decision_in(decision="decline", comment="근거 부족")).decision == "decline"


@pytest.mark.parametrize("changes", [{"expected_status": "invalid"}, {"expected_status": "approved"},
                                     {"decision": "approve"}, {"reviewer": "   "}, {"unknown": 1}])
def test_decision_in_rejects_other_values(changes: dict[str, typing.Any]) -> None:
    with pytest.raises(ValueError):
        c.ProposalDecisionIn.model_validate(_decision_in(**changes))


def test_last_decision_defaults_for_existing_views() -> None:
    """C10-0만 머지돼도 기존 proposal_view가 돈다(기본값 None). 응답 스키마에서는 필수다."""
    assert c.OntologyProposalView.model_fields["last_decision"].default is None
    assert "last_decision" in _schema()["$defs"]["OntologyProposalView"]["required"]


def _graph_examples() -> list[tuple[str, dict[str, typing.Any]]]:
    paths = sorted((CONTRACTS_DIR / "examples").glob("ProposalGraphView.*.json"))
    assert len(paths) == 4
    return [(p.name, json.loads(p.read_text(encoding="utf-8"))) for p in paths]


LANES = typing.get_args(c.GraphLane)


@pytest.mark.parametrize(("name", "graph"), _graph_examples())
def test_graph_examples_follow_the_view_rules(name: str, graph: dict[str, typing.Any]) -> None:
    """예시도 4.1절 규칙을 지킨다: 노드는 차선 순서·차선 안 order, 간선은 id순이고 끝이 모두 노드, id 꼴, 플래그 Literal 순서,
    class 차선만 layer·slot, 같은 layer의 slot은 늘어난다. 웹 테스트 대역이 이 예시를 응답으로 쓴다."""
    nodes, edges = graph["nodes"], graph["edges"]
    keys = [(LANES.index(n["lane"]), n["order"]) for n in nodes]
    assert keys == sorted(keys) and len(set(keys)) == len(keys), name
    ids = {n["id"] for n in nodes}
    assert len(ids) == len(nodes)
    assert [e["id"] for e in edges] == sorted(e["id"] for e in edges)
    flag_order = typing.get_args(c.GraphNodeFlag)
    for node in nodes:
        assert node["id"].split(":", 1)[1] == node["code"] or node["kind"] == "more", node["id"]
        assert node["flags"] == sorted(node["flags"], key=flag_order.index), node["id"]
        assert (node["layer"] is None) == (node["slot"] is None) == (node["lane"] != "class"), node["id"]
        assert (node["hidden_count"] is not None) == (node["kind"] == "more"), node["id"]
    for edge in edges:
        assert edge["id"] == f"{edge['kind']}:{edge['source']}->{edge['target']}"
        assert {edge["source"], edge["target"]} <= ids, edge["id"]
    by_layer: dict[int, list[float]] = {}
    for node in sorted((n for n in nodes if n["lane"] == "class"), key=lambda n: n["order"]):
        by_layer.setdefault(node["layer"], []).append(node["slot"])
    assert all(slots == sorted(slots) and len(set(slots)) == len(slots) for slots in by_layer.values())
    from registry.proposals.digest import DIGEST_PATTERN

    assert re.fullmatch(DIGEST_PATTERN, graph["content_digest"])


def test_decision_examples_follow_j7_and_j15() -> None:
    """판단 이력은 seq 내림차순이고, current는 to_status·지문이 지금과 같을 때만 참이다. 판단 단추는 서버 값뿐이다."""
    graphs = dict(_graph_examples())
    accepted = graphs["ProposalGraphView.nut_accepted_history.json"]
    history = accepted["decision"]["history"]
    assert [h["seq"] for h in history] == sorted((h["seq"] for h in history), reverse=True)
    for h in history:
        expected = h["to_status"] == accepted["proposal"]["status"] and h["content_digest"] == accepted["content_digest"]
        assert h["current"] is expected
    assert any(not h["current"] for h in history)  # '이전 판단' 한 줄
    assert accepted["proposal"]["last_decision"] == history[0]
    for graph in graphs.values():
        decision = graph["decision"]
        assert list(decision["allowed"]) == [d for d in typing.get_args(c.ProposalDecision) if d in decision["allowed"]]
        assert decision["blockers"] == sorted(decision["blockers"],
                                              key=typing.get_args(c.ProposalDecisionBlocker).index)
