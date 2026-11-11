"""챗봇 계약(KAN-110, PRD-chatbot 3절): 스키마 등록, 예시 통과, 응답 validator 4종, 입력 경계, 본문 상한 행."""

from __future__ import annotations

import copy
import json
from typing import Any

import pytest
from pydantic import ValidationError

from registry import contracts as c
from registry.api.body_limit import compile_limits, limit_for
from registry.config import PROJECT_ROOT, Settings
from registry.contract_examples import examples
from registry.contract_export import build_schema

CONTRACTS_DIR = PROJECT_ROOT / "contracts"
CHAT_EXAMPLE_NAMES = {
    "ChatAskIn.first", "ChatAskIn.follow_up", "ChatAskIn.with_context", "ChatAskOut.found", "ChatAskOut.empty", "ChatAskOut.unsupported",
    "ChatAskOut.ambiguous", "ChatAskOut.error", "ChatAskOut.navigate", "ChatAskOut.navigate_filtered",
}
ASK = "/api/v1/chat/ask"


def example(name: str) -> dict[str, Any]:
    model, data = examples()[name]
    return copy.deepcopy(data)


# ---------------------------------------------------------------- 등록·예시


def test_chat_models_are_registered_and_in_the_schema() -> None:
    assert c.ChatAskIn in c.REQUEST_MODELS and c.ChatAskOut in c.RESPONSE_MODELS
    defs = build_schema()["$defs"]
    for name in ("ChatAskIn", "ChatAskOut", "ChatSource", "ChatCell", "ChatFact", "ChatTable", "ChatReference",
                 "ChatLink", "ChatLinkTarget", "ChatWarning", "ChatTurnIn"):
        assert name in defs, name


def test_contract_version_is_7_after_head_type() -> None:
    """챗봇 모델은 "5"에서 더했고, 적합성 판정(fit_check)이 "6"(사용자 결정 11/11), 머리 모양 CR(고정 값 fixed)이 "7"(사용자 승인 11/12)로 올렸다."""
    assert c.CONTRACT_VERSION == "7"


def test_all_nine_chat_examples_exist_and_files_are_committed() -> None:
    names = {n for n in examples() if n.startswith("Chat")}
    assert names == CHAT_EXAMPLE_NAMES
    for name in names:
        assert (CONTRACTS_DIR / "examples" / f"{name}.json").exists(), name


@pytest.mark.parametrize("name", sorted(CHAT_EXAMPLE_NAMES))
def test_chat_examples_validate_against_their_model(name: str) -> None:
    model, data = examples()[name]
    assert model is (c.ChatAskIn if name.startswith("ChatAskIn.") else c.ChatAskOut)
    model.model_validate(data)
    # 예시 파일(생성물)도 같은 모델을 통과한다
    model.model_validate(json.loads((CONTRACTS_DIR / "examples" / f"{name}.json").read_text(encoding="utf-8")))


@pytest.mark.parametrize("name,outcome", [("found", "found"), ("empty", "empty"), ("unsupported", "unsupported"),
                                          ("ambiguous", "ambiguous"), ("error", "error"), ("navigate", "found"),
                                          ("navigate_filtered", "found")])
def test_chat_out_examples_cover_every_outcome(name: str, outcome: str) -> None:
    assert example(f"ChatAskOut.{name}")["outcome"] == outcome


def test_navigate_example_navigates_to_one_of_its_links_and_others_do_not() -> None:
    nav = example("ChatAskOut.navigate")
    assert nav["navigate"] in [link["target"] for link in nav["links"]]
    assert all(example(f"ChatAskOut.{n}")["navigate"] is None for n in ("found", "empty", "unsupported", "ambiguous", "error"))
    filtered = example("ChatAskOut.navigate_filtered")  # 필터가 실린 이동: query까지 같은 target이다
    assert filtered["navigate"]["query"] == {"group": "blocked"} and filtered["navigate"] in [link["target"] for link in filtered["links"]]


# ---------------------------------------------------------------- 응답 validator 4종


def test_validator_1_unknown_source_id_in_answer() -> None:
    data = example("ChatAskOut.found")
    data["answer_source_ids"] = ["registry_state:review_queue", "part_master:nowhere"]
    with pytest.raises(ValidationError, match="part_master:nowhere"):
        c.ChatAskOut.model_validate(data)


def test_validator_1_unknown_source_id_in_fact_cell() -> None:
    data = example("ChatAskOut.found")
    data["facts"][0]["value"]["source_ids"] = ["ontology:nowhere"]
    with pytest.raises(ValidationError, match="ontology:nowhere"):
        c.ChatAskOut.model_validate(data)


def test_validator_1_unknown_source_id_in_table_cell() -> None:
    data = example("ChatAskOut.found")
    data["tables"][0]["rows"][1]["상태"]["source_ids"] = ["human_guide:nowhere"]
    with pytest.raises(ValidationError, match="human_guide:nowhere"):
        c.ChatAskOut.model_validate(data)


def test_validator_1_cell_and_answer_need_at_least_one_source() -> None:
    data = example("ChatAskOut.found")
    data["facts"][0]["value"]["source_ids"] = []
    with pytest.raises(ValidationError):
        c.ChatAskOut.model_validate(data)
    data = example("ChatAskOut.found")
    data["answer_source_ids"] = []
    with pytest.raises(ValidationError):
        c.ChatAskOut.model_validate(data)
    data = example("ChatAskOut.found")
    data["sources"] = []
    with pytest.raises(ValidationError):
        c.ChatAskOut.model_validate(data)


@pytest.mark.parametrize("change", ["missing", "extra"])
def test_validator_2_table_row_keys_must_equal_columns(change: str) -> None:
    data = example("ChatAskOut.found")
    row = data["tables"][0]["rows"][0]
    if change == "missing":
        del row["상태"]
    else:
        row["여분"] = {"value": 1, "source_ids": ["registry_state:review_queue"]}
    with pytest.raises(ValidationError, match="행 키"):
        c.ChatAskOut.model_validate(data)


def test_validator_3_navigate_must_be_one_of_the_links() -> None:
    data = example("ChatAskOut.navigate")
    data["navigate"] = {"screen": "documents", "id": None}
    with pytest.raises(ValidationError, match="navigate"):
        c.ChatAskOut.model_validate(data)
    data = example("ChatAskOut.navigate")
    data["links"] = []
    with pytest.raises(ValidationError, match="navigate"):
        c.ChatAskOut.model_validate(data)


@pytest.mark.parametrize("environment", ["development", "evaluation", "production"])
def test_no_environment_needs_the_non_production_warning(environment: str) -> None:
    """11/10 사용자 요구: 옛 규칙 (4)(production이 아니면 NON_PRODUCTION_DATA 경고 필수)는 없다. 어느 환경이든 경고 없이 통과한다."""
    data = example("ChatAskOut.found")
    data["environment"] = environment
    data["warnings"] = []
    assert c.ChatAskOut.model_validate(data).warnings == []
    data["warnings"] = [{"code": "TRUNCATED_RESULT", "message": "잘림"}]  # 다른 경고는 그대로 받는다
    assert [w.code for w in c.ChatAskOut.model_validate(data).warnings] == ["TRUNCATED_RESULT"]


def test_examples_carry_no_environment_warning_but_the_code_value_is_kept_for_compatibility() -> None:
    for name in ("found", "empty", "unsupported", "ambiguous", "error", "navigate", "navigate_filtered"):
        assert example(f"ChatAskOut.{name}")["warnings"] == []
    assert "NON_PRODUCTION_DATA" in c.ChatWarning.model_json_schema()["properties"]["code"]["enum"]  # 예약(미사용). 웹 생성 타입 호환


def test_response_rejects_unknown_fields_and_values() -> None:
    data = example("ChatAskOut.found")
    c.ChatAskOut.model_validate(data)
    with pytest.raises(ValidationError):
        c.ChatAskOut.model_validate({**data, "model": "gpt"})
    with pytest.raises(ValidationError):
        c.ChatAskOut.model_validate({**data, "outcome": "maybe"})


def test_cell_value_keeps_scalar_types() -> None:
    cell = c.ChatCell.model_validate({"value": True, "source_ids": ["a"]})
    assert cell.value is True
    assert c.ChatCell.model_validate({"value": 3, "source_ids": ["a"]}).value == 3
    assert c.ChatCell.model_validate({"value": None, "source_ids": ["a"]}).value is None


# ---------------------------------------------------------------- 요청 경계


def ask(question: str, turns: int = 0) -> dict[str, Any]:
    return {"question": question, "history": [{"question": "이전"}] * turns}


def test_question_length_boundary() -> None:
    c.ChatAskIn.model_validate(ask("가" * c.CHAT_QUESTION_MAX))
    for bad in ("", "가" * (c.CHAT_QUESTION_MAX + 1)):
        with pytest.raises(ValidationError):
            c.ChatAskIn.model_validate(ask(bad))
    with pytest.raises(ValidationError):  # 이어 묻기 턴의 질문도 같은 상한
        c.ChatAskIn.model_validate({"question": "질문", "history": [{"question": "가" * (c.CHAT_QUESTION_MAX + 1)}]})


def test_history_turn_boundary() -> None:
    assert len(c.ChatAskIn.model_validate(ask("질문", c.CHAT_HISTORY_TURNS_MAX)).history) == c.CHAT_HISTORY_TURNS_MAX
    with pytest.raises(ValidationError):
        c.ChatAskIn.model_validate(ask("질문", c.CHAT_HISTORY_TURNS_MAX + 1))


def test_turn_skill_and_reference_boundaries() -> None:
    turn = {"question": "q", "skill_ids": ["a"] * c.CHAT_SKILLS_MAX,
            "references": [{"kind": "part", "value": "P-00000000001"}] * c.CHAT_REFERENCES_MAX}
    c.ChatTurnIn.model_validate(turn)
    with pytest.raises(ValidationError):
        c.ChatTurnIn.model_validate({**turn, "skill_ids": ["a"] * (c.CHAT_SKILLS_MAX + 1)})
    with pytest.raises(ValidationError):
        c.ChatTurnIn.model_validate({**turn, "references": turn["references"] + [turn["references"][0]]})
    with pytest.raises(ValidationError):
        c.ChatTurnIn.model_validate({**turn, "skill_ids": ["a" * (c.CHAT_ID_MAX + 1)]})
    with pytest.raises(ValidationError):
        c.ChatTurnIn.model_validate({**turn, "references": [{"kind": "part", "value": "P" * (c.CHAT_ID_MAX + 1)}]})


def test_request_takes_only_questions_and_server_issued_references() -> None:
    """앞 답 문장·임의 params를 받지 않는다(PRD-chatbot 3절 규칙)."""
    with pytest.raises(ValidationError):
        c.ChatAskIn.model_validate({"question": "q", "history": [{"question": "q", "answer": "앞 답"}]})
    with pytest.raises(ValidationError):
        c.ChatAskIn.model_validate({"question": "q", "params": {"a": 1}})
    with pytest.raises(ValidationError):
        c.ChatAskIn.model_validate({"question": "q", "history": [
            {"question": "q", "references": [{"kind": "review_no", "value": "rv-0001"}]}]})


# ---------------------------------------------------------------- 화면 컨텍스트(KAN-130)

ULID = "01JC8ZK3Q4M5N6P7R8S9T0V1W2"


def test_context_is_optional_and_old_requests_still_pass() -> None:
    assert c.ChatAskIn.model_validate(ask("질문")).context is None
    assert c.ChatAskIn.model_validate({**ask("질문"), "context": None}).context is None
    asked = c.ChatAskIn.model_validate(example("ChatAskIn.with_context"))
    assert asked.context is not None and asked.context.screen == "review"


@pytest.mark.parametrize("screen,ident", [
    ("review", ULID), ("review", "rv-0003"), ("document", ULID), ("document", "doc-0005"), ("document_split", "doc-12"),
    ("ontology_proposal", ULID), ("ontology_version", "0.4.0"), ("part", "P-00000000001"), ("part", "B-10234"),
])
def test_context_accepts_the_id_format_of_each_screen(screen: str, ident: str) -> None:
    assert c.ChatContextIn.model_validate({"screen": screen, "id": ident}).id == ident


@pytest.mark.parametrize("screen,ident", [
    ("review", "doc-0005"), ("review", "rv-"), ("review", ULID[:-1]), ("review", ULID.lower()), ("document", "rv-0003"),
    ("ontology_proposal", "rv-0003"), ("ontology_version", "v1"), ("ontology_version", "1.2"),
    ("part", "B 10234"), ("part", "a/b"), ("part", "한글"), ("part", "A" * (c.CHAT_ID_MAX + 1)), ("part", ""),
])
def test_context_rejects_ids_that_do_not_fit_their_screen(screen: str, ident: str) -> None:
    with pytest.raises(ValidationError):
        c.ChatContextIn.model_validate({"screen": screen, "id": ident})


def test_context_screen_is_a_closed_list_and_extra_keys_are_rejected() -> None:
    for bad in ({"screen": "review_queue", "id": ULID}, {"screen": "admin", "id": "x"}, {"id": ULID}, {"screen": "review"},
                {"screen": "review", "id": ULID, "label": "x"}):
        with pytest.raises(ValidationError):
            c.ChatContextIn.model_validate(bad)


def test_context_schema_has_the_enum_and_id_bounds() -> None:
    props = build_schema()["$defs"]["ChatContextIn"]["properties"]
    assert set(props["screen"]["enum"]) == {"review", "document", "document_split", "part", "ontology_version", "ontology_proposal"}
    assert props["id"]["maxLength"] == c.CHAT_ID_MAX and props["id"]["pattern"] == c.CHAT_CONTEXT_ID_PATTERN
    assert set(c.CHAT_CONTEXT_FORMATS) == set(props["screen"]["enum"])  # 화면 종류마다 id 형식이 있다


def test_request_schema_has_the_limits() -> None:
    defs = build_schema()["$defs"]
    assert defs["ChatAskIn"]["properties"]["question"]["maxLength"] == c.CHAT_QUESTION_MAX
    assert defs["ChatAskIn"]["properties"]["history"]["maxItems"] == c.CHAT_HISTORY_TURNS_MAX
    assert defs["ChatTurnIn"]["properties"]["references"]["maxItems"] == c.CHAT_REFERENCES_MAX
    assert defs["ChatTurnIn"]["properties"]["skill_ids"]["maxItems"] == c.CHAT_SKILLS_MAX


# ---------------------------------------------------------------- 본문 상한 행(settings.yaml api.body_limit)


def largest_chat_body() -> bytes:
    """스키마 경계를 모두 채운 본문. 질문은 기본 다국어 평면 문자를 유니코드 이스케이프(6바이트)로 보낸다(사용자 입력이라 최악).
    스킬 id·참조값은 서버가 발행한 ASCII 값이라 길이 상한(CHAT_ID_MAX)을 채운다. 클라이언트는 공백 없이 보낸다."""
    text = "가" * c.CHAT_QUESTION_MAX
    ident = "A" * c.CHAT_ID_MAX
    turn = {"question": text, "skill_ids": [ident] * c.CHAT_SKILLS_MAX,
            "references": [{"kind": "ontology_version", "value": ident}] * c.CHAT_REFERENCES_MAX}
    body = {"question": text, "history": [turn] * c.CHAT_HISTORY_TURNS_MAX, "context": {"screen": "part", "id": ident}}
    c.ChatAskIn.model_validate(body)  # 스키마에 맞는 본문이다
    return json.dumps(body, ensure_ascii=True).encode("ascii")


def test_deployed_chat_row_covers_the_schema_bounds(settings: Settings) -> None:
    """배포 설정: 챗봇 행은 스키마 경계를 채운 본문 이상이고 기본 상한보다 작다(경계를 넓히면 이 테스트가 잡는다)."""
    routes, default = compile_limits(settings.api.body_limit)
    limit = limit_for("POST", ASK, routes, default)
    assert limit == 32768
    assert len(largest_chat_body()) <= limit < default
