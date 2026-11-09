"""제안 생성 서비스(CR-003 ProposalService): GoldLLM 응답 → draft, 빈 제안 → invalid(empty), 라운드 변경 → round_changed,
응답 없음 → no_prepared_response, 호출 상한·모델 오류·일시 오류 재시도, 프롬프트에 넣은 블록만 근거가 된다.
U3c: 프롬프트 version 불일치 기록(R6), 적대적 문자열이 check_result에 그대로 남지 않음."""

from __future__ import annotations

import json
import logging
from collections.abc import Iterator
from typing import Any

import httpx
import openai
import pytest
from langchain_core.runnables import Runnable, RunnableLambda
from pydantic import BaseModel

from registry.config import PROJECT_ROOT, Settings
from registry.llm.client import load_prompt
from registry.llm.gold_llm import GoldLibrary, GoldLLM
from registry.llm.schemas import OntologyProposalOutput
from registry.ontology.source import FileOntologyHistory, FileOntologySource
from registry.parsing.base import build_parsers
from registry.proposals.records import GenerateFailed, ProposalGenerator, ProposalRecord, proposal_key
from registry.proposals.service import ProposalService, select_blocks
from registry.state import Block
from registry.stores.ops_repo import SqlOpsRepo
from registry.stores.proposal_store import SqlProposalStore
from tests.ontology_util import FakeOntologySource
from tests.proposal_util import BASE, BASE_DIR as FIXTURE_DIR  # 제안 테스트의 기준(너트 없는 사본, tests/proposal_util)

FIXTURES = PROJECT_ROOT / "tests" / "fixtures" / "proposals"
NUT_GOLD = FIXTURES / "nut_spec.llm.json"
REVIEW_ID, DOC_ID = "R" + "0" * 25, "D" + "0" * 25
REQUEST = httpx.Request("POST", "https://api.openai.com/v1/responses")


@pytest.fixture
def ops() -> Iterator[SqlOpsRepo]:
    repo = SqlOpsRepo("sqlite://")
    yield repo
    repo.close()


@pytest.fixture
def blocks(settings: Settings) -> list[Block]:
    return build_parsers(settings.upload, settings.split).parse(FIXTURES / "nut_spec.md")


def stage(ops: SqlOpsRepo, blocks: list[Block], *, round_: int = 1, status: str = "in_review") -> None:
    """저신뢰로 검토에 멈춘 너트 검토 건(운영 DB의 review_task와 현재 payload)."""
    if ops.get_review_task(REVIEW_ID) is None:
        ops.add_source_doc(doc_id=DOC_ID, doc_no=ops.next_display_no("doc"), filename="nut_spec.md", path="p",
                           sha256="0" * 64, size_bytes=1, supplier=None)
        ops.create_review_task(review_id=REVIEW_ID, review_no=ops.next_display_no("rv"), doc_id=DOC_ID,
                               status="in_review")
    ops.update_review_task(REVIEW_ID, review_round=round_, status=status)
    ops.record_payload(REVIEW_ID, round_, {"review_id": REVIEW_ID, "review_round": round_, "blocks": blocks,
                                           "allowed_actions": ["set_class", "reject"]})


def request(ops: SqlOpsRepo, round_: int = 1, prompt_version: str | None = None) -> ProposalRecord:
    """제안 요청 행. prompt_version을 주지 않으면 지금 프롬프트 version으로 요청한다(서비스가 실제로 쓰는 version과 같다)."""
    prompt_version = prompt_version or load_prompt("ontology_proposal").version
    record, created = SqlProposalStore(ops).request(
        proposal_id="P" + "0" * 25, proposal_key=proposal_key(REVIEW_ID, round_, BASE.version, prompt_version),
        review_id=REVIEW_ID, doc_id=DOC_ID, review_round=round_, base_version=BASE.version,
        prompt_version=prompt_version, requested_by="김검토")
    assert created
    return record


def service(ops: SqlOpsRepo, llm: Any, settings: Settings, **kwargs: Any) -> ProposalService:
    history = FileOntologyHistory(FileOntologySource(FIXTURE_DIR))
    current = FakeOntologySource(versions={BASE.version: BASE})  # 제안 테스트의 기준(너트 없는 사본)
    return ProposalService(ops=ops, ontology=current, history=history, llm=llm,
                           settings=settings.model_copy(update={"issue_levels": {}}), **kwargs)


def empty_output() -> dict[str, Any]:
    return {"evidence": [], "reason": "부품 사양서가 아니다.", "target_class": None, "classes": [], "properties": [],
            "constraints": [], "concepts": []}


class ScriptedLLM:
    """호출마다 정해진 결과(예외면 던진다)를 차례로 준다. 받은 config를 기록한다."""

    def __init__(self, results: list[Any]) -> None:
        self.results = list(results)
        self.configs: list[dict[str, Any]] = []
        self.prompts: list[Any] = []

    def with_structured_output(self, schema: type[BaseModel], **kwargs: Any) -> Runnable[Any, Any]:
        assert kwargs == {"method": "json_schema", "strict": True}

        def respond(messages: Any, config: Any) -> Any:
            self.configs.append(dict(config.get("configurable") or {}))
            self.prompts.append(messages)
            result = self.results.pop(0)
            if isinstance(result, Exception):
                raise result
            return schema.model_validate(result)

        return RunnableLambda(respond)


# ---- 성공


def test_gold_response_becomes_a_draft(ops: SqlOpsRepo, blocks: list[Block], settings: Settings) -> None:
    stage(ops, blocks)
    llm = GoldLLM.from_file(NUT_GOLD)
    generate: ProposalGenerator = service(ops, llm, settings)
    result = generate(request(ops))
    assert result.status == "draft", result.check_result
    assert result.target_class == "HexNut"
    assert result.new_codes == ("Class:HexNut", "Class:Nut", "Property:nutHeight")
    assert result.check_result["errors"] == []
    assert [w["code"] for w in result.check_result["warnings"]] == ["tolerance_missing"]
    assert [c["code"] for c in result.draft["classes"]] == ["Nut", "HexNut"]
    raw = json.loads(NUT_GOLD.read_text(encoding="utf-8"))["ontology_proposal"][0]
    assert result.llm_output == OntologyProposalOutput.model_validate(raw).model_dump(mode="json")
    assert result.trace_id is None  # 테스트는 추적을 끈다
    assert llm.calls["ontology_proposal"] == 1 and llm.kwargs == [{"method": "json_schema", "strict": True}]


def test_empty_proposal_is_invalid(ops: SqlOpsRepo, blocks: list[Block], settings: Settings) -> None:
    stage(ops, blocks)
    result = service(ops, GoldLLM({"ontology_proposal": [empty_output()]}), settings)(request(ops))
    assert result.status == "invalid" and result.target_class is None and result.new_codes == ()
    assert [(e["code"], e["target"]) for e in result.check_result["errors"]] == [("empty", None)]
    assert result.draft is not None and result.draft["reason"] == "부품 사양서가 아니다."


def test_prompt_carries_the_ontology_tables_and_the_review_id(ops: SqlOpsRepo, blocks: list[Block],
                                                             settings: Settings) -> None:
    stage(ops, blocks)
    llm = ScriptedLLM([empty_output()])
    service(ops, llm, settings)(request(ops))
    system, user = (m.content for m in llm.prompts[0])
    assert "더하기만 한다" in system
    assert "HexFlangeBolt | Bolt | 육각플랜지볼트 | 리프 | Bolt" in user and "threadSize(blocking)" in user
    assert "material | SUS304 | SUS304 | Stainless | 예" in user
    assert llm.configs == [{"thread_id": REVIEW_ID}]  # 데모 GoldLibrary가 검토 건을 찾는 키


def test_prompt_version_mismatch_is_recorded_in_llm_output(ops: SqlOpsRepo, blocks: list[Block], settings: Settings,
                                                           caplog: pytest.LogCaptureFixture) -> None:
    """요청 뒤 프롬프트 version이 바뀌어도 생성은 하고, 실제로 쓴 version을 llm_output.prompt_version에 남긴다(U3c R6)."""
    stage(ops, blocks)
    used = load_prompt("ontology_proposal").version
    with caplog.at_level(logging.WARNING, logger="registry.proposals.service"):
        result = service(ops, GoldLLM.from_file(NUT_GOLD), settings)(request(ops, prompt_version="0.0.1"))
    assert result.status == "draft"
    assert result.llm_output is not None and result.llm_output["prompt_version"] == used != "0.0.1"
    raw = json.loads(NUT_GOLD.read_text(encoding="utf-8"))["ontology_proposal"][0]
    assert {k: v for k, v in result.llm_output.items() if k != "prompt_version"} == (
        OntologyProposalOutput.model_validate(raw).model_dump(mode="json"))
    assert any("0.0.1" in r.getMessage() and used in r.getMessage() for r in caplog.records)


def test_same_prompt_version_adds_no_meta(ops: SqlOpsRepo, blocks: list[Block], settings: Settings) -> None:
    stage(ops, blocks)
    used = load_prompt("ontology_proposal").version
    result = service(ops, GoldLLM.from_file(NUT_GOLD), settings)(request(ops, prompt_version=used))
    assert result.llm_output is not None and "prompt_version" not in result.llm_output


def test_hostile_strings_never_reach_the_check_result_unescaped(ops: SqlOpsRepo, blocks: list[Block],
                                                                settings: Settings) -> None:
    """LLM이 코드·라벨·block_id에 제어·서식·보이지 않는 문자를 넣어도 check_result 문자열에는 그대로 남지 않는다(U3c)."""
    stage(ops, blocks)
    raw = json.loads(NUT_GOLD.read_text(encoding="utf-8"))["ontology_proposal"][0]
    raw["classes"][0]["code"] = "Nut\u202e\x1b[2J"
    raw["classes"][1]["label_ko"] = "육각\u3164너트 | x"
    raw["properties"][0]["quote"]["block_id"] = "b6\u2028" * 100
    raw["reason"] = "설명https://evil.example"
    result = service(ops, ScriptedLLM([raw]), settings)(request(ops))
    assert result.status == "invalid"
    errors = {(e["code"], e["target"]) for e in result.check_result["errors"]}
    assert {("text_rejected", "Class:Nut\\u202e\\x1b[2J"), ("text_rejected", "Class:HexNut"),
            ("text_rejected", None)} <= errors
    strings = [s for item in [*result.check_result["errors"], *result.check_result["warnings"]]
               for s in (item["target"] or "", item["message"])] + result.check_result["impacts"]
    assert all(ch.isprintable() and ch != "\u3164" for s in strings for ch in s)


# ---- 프롬프트에 넣은 블록


def test_select_blocks_takes_a_prefix(blocks: list[Block], settings: Settings) -> None:
    cfg = settings.ontology_proposal
    assert select_blocks(blocks, cfg).omitted == 0
    two = select_blocks(blocks, cfg.model_copy(update={"max_blocks": 2}))
    assert ([b["block_id"] for b in two.blocks], two.omitted) == (["b1", "b2"], len(blocks) - 2)
    first_len = len(blocks[0]["text"])
    one = select_blocks(blocks, cfg.model_copy(update={"max_chars": first_len + 1}))
    assert [b["block_id"] for b in one.blocks] == ["b1"]


def test_quotes_of_blocks_left_out_of_the_prompt_are_dropped(ops: SqlOpsRepo, blocks: list[Block],
                                                            settings: Settings) -> None:
    stage(ops, blocks)
    small = settings.model_copy(update={"ontology_proposal": settings.ontology_proposal.model_copy(
        update={"max_blocks": 5})})  # b6(너트 높이)가 빠진다
    llm = GoldLLM.from_file(NUT_GOLD)
    result = service(ops, llm, small)(request(ops))
    assert result.status == "invalid"
    assert [e["code"] for e in result.check_result["errors"]] == ["empty"]
    warnings = {(w["code"], w["target"]) for w in result.check_result["warnings"]}
    assert {("limit", "Document"), ("no_evidence", "Property:nutHeight"), ("no_evidence", "Class:Nut")} <= warnings


# ---- 실패


@pytest.mark.parametrize(("payload_round", "status"), [(2, "in_review"), (1, "processing")])
def test_round_change_fails(payload_round: int, status: str, ops: SqlOpsRepo, blocks: list[Block],
                            settings: Settings) -> None:
    stage(ops, blocks)
    proposal = request(ops)
    stage(ops, blocks, round_=payload_round, status=status)
    llm = ScriptedLLM([])
    with pytest.raises(GenerateFailed) as exc:
        service(ops, llm, settings)(proposal)
    assert exc.value.code == "round_changed" and llm.prompts == []  # 모델을 부르지 않는다


def test_round_is_compared_with_the_payload_not_review_task(ops: SqlOpsRepo, blocks: list[Block],
                                                            settings: Settings) -> None:
    """파이프라인은 review_task.review_round에 State의 '끝난 라운드 수'(검토 중 payload 라운드 - 1)를 쓴다. 비교는 payload
    라운드로만 한다(U5 종단 연결에서 찾은 결함: 실제 검토 건은 늘 round_changed였다)."""
    stage(ops, blocks)
    ops.update_review_task(REVIEW_ID, review_round=0)  # service._drive가 첫 검토 대기에서 쓰는 값
    out = OntologyProposalOutput.model_validate(json.loads(NUT_GOLD.read_text(encoding="utf-8"))["ontology_proposal"][0])
    result = service(ops, ScriptedLLM([out]), settings)(request(ops))
    assert result.status == "draft"


def test_gold_without_a_prepared_response_fails(ops: SqlOpsRepo, blocks: list[Block], settings: Settings) -> None:
    stage(ops, blocks)
    llm = GoldLLM.from_file(PROJECT_ROOT / "data" / "gold" / "spec_01_hexbolt_clean.llm.json")
    with pytest.raises(GenerateFailed) as exc:
        service(ops, llm, settings)(request(ops))
    assert exc.value.code == "no_prepared_response"


def test_demo_library_without_a_matching_spec_fails(ops: SqlOpsRepo, blocks: list[Block], settings: Settings) -> None:
    """데모 백엔드의 GoldLibrary는 config의 thread_id(review_id)로 업로드 문서를 찾는다. 맞는 사양서가 없으면 응답이 없다."""
    stage(ops, blocks)
    asked: list[str] = []
    library = GoldLibrary(PROJECT_ROOT / "data" / "specs", PROJECT_ROOT / "data" / "gold",
                          source_of_review=lambda review_id: (asked.append(review_id), (None, None))[1])
    with pytest.raises(GenerateFailed) as exc:
        service(ops, library, settings)(request(ops))
    assert exc.value.code == "no_prepared_response" and asked == [REVIEW_ID]


def test_malformed_responses_hit_the_call_limit(ops: SqlOpsRepo, blocks: list[Block], settings: Settings) -> None:
    stage(ops, blocks)
    bad = {"reason": "필드가 모자란 응답"}
    llm = ScriptedLLM([bad] * 5)
    with pytest.raises(GenerateFailed) as exc:
        service(ops, llm, settings)(request(ops))
    assert exc.value.code == "budget_exceeded"
    assert len(llm.prompts) == settings.ontology_proposal.max_calls


def test_malformed_then_valid_response_succeeds(ops: SqlOpsRepo, blocks: list[Block], settings: Settings) -> None:
    stage(ops, blocks)
    llm = ScriptedLLM([{"reason": "모자람"}, empty_output()])
    assert service(ops, llm, settings)(request(ops)).status == "invalid"


def test_model_error_fails_without_retry(ops: SqlOpsRepo, blocks: list[Block], settings: Settings) -> None:
    stage(ops, blocks)
    bad = openai.BadRequestError("bad request", response=httpx.Response(400, request=REQUEST), body=None)
    llm = ScriptedLLM([bad, empty_output()])
    with pytest.raises(GenerateFailed) as exc:
        service(ops, llm, settings)(request(ops))
    assert exc.value.code == "llm_error" and len(llm.prompts) == 1


def test_transient_errors_are_retried_then_fail(ops: SqlOpsRepo, blocks: list[Block], settings: Settings) -> None:
    stage(ops, blocks)
    attempts = settings.retry.max_attempts
    llm = ScriptedLLM([openai.APITimeoutError(request=REQUEST)] * attempts)
    slept: list[float] = []
    with pytest.raises(GenerateFailed) as exc:
        service(ops, llm, settings, sleep=slept.append)(request(ops))
    assert exc.value.code == "llm_error" and len(llm.prompts) == attempts
    assert slept == [settings.retry.initial_interval * settings.retry.backoff ** i for i in range(attempts - 1)]


def test_transient_error_then_success_does_not_count(ops: SqlOpsRepo, blocks: list[Block], settings: Settings) -> None:
    """일시 오류는 호출 수에 들지 않는다(CallBudget과 같은 방식). 상한 2에서 일시 오류 1회 + 형식 오류 1회 + 성공."""
    stage(ops, blocks)
    llm = ScriptedLLM([openai.APITimeoutError(request=REQUEST), {"reason": "모자람"}, empty_output()])
    result = service(ops, llm, settings, sleep=lambda _s: None)(request(ops))
    assert result.status == "invalid" and len(llm.prompts) == 3


def test_missing_payload_is_internal(ops: SqlOpsRepo, settings: Settings) -> None:
    ops.add_source_doc(doc_id=DOC_ID, doc_no=ops.next_display_no("doc"), filename="f", path="p", sha256="0" * 64,
                       size_bytes=1, supplier=None)
    ops.create_review_task(review_id=REVIEW_ID, review_no=ops.next_display_no("rv"), doc_id=DOC_ID, status="in_review")
    with pytest.raises(GenerateFailed) as exc:
        service(ops, ScriptedLLM([]), settings)(request(ops))
    assert exc.value.code == "internal"
