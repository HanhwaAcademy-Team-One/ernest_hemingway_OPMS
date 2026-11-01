"""온톨로지 제안 생성 서비스(CR-003 3절 #runtime '서비스', E3·E37). ProposalGenerator Protocol의 구현이다.

그래프 밖에서 돈다. 도구 없이 구조화 출력 1회(일시 오류 재시도와 응답 형식 오류의 재호출은 ontology_proposal.max_calls 안).
1. review_task와 운영 DB의 현재 payload를 읽는다. 라운드가 바뀌었거나 검토 중이 아니면 GenerateFailed(round_changed)
2. payload의 블록을 max_blocks·max_chars로 앞에서부터 넣고, 넣은 블록을 기억한다. base_version 스냅샷으로 기존 온톨로지 표를 만든다
3. invoke_structured(OntologyProposalOutput). 상한을 넘으면 budget_exceeded, 모델 오류는 llm_error,
   가짜 모델(GoldLLM·GoldLibrary)에 응답이 없으면 no_prepared_response
4. 후처리(draft.py) → 5. 검사(check.py) → GenerateResult(draft 또는 invalid)
요청 때의 prompt_version과 지금 프롬프트 version이 다르면 생성은 하되 경고 로그를 남기고 llm_output.prompt_version에 실제로 쓴
version을 적는다(U3c R6).
쓰기는 하지 않는다. 결과 전이는 실행기가 한다(4.2절). 실패 원문은 로그에만 남기고 화면에는 닫힌 오류 코드만 간다(E42).
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from langchain_core.exceptions import OutputParserException
from langsmith import traceable
from pydantic import ValidationError

from registry.config import OntologyProposalSettings, Settings
from registry.llm.client import (
    AGENT_PROMPT_NAMES, LLM, CallBudget, LLMCallLimitExceeded, Prompt, invoke_structured, load_prompt,
)
from registry.llm.gold_llm import GoldLLMExhausted, GoldNotFound
from registry.llm.render import blocks_json, class_tree_table, concepts_table, ontology_properties_table, units_table
from registry.llm.schemas import OntologyProposalOutput
from registry.ontology.compiled import CompiledOntology
from registry.ontology.source import OntologySource
from registry.proposals.check import check_proposal, source_of
from registry.proposals.draft import build_draft, cap_llm_output, new_codes
from registry.proposals.records import GenerateFailed, GenerateResult, OntologyHistory, ProposalRecord
from registry.retry import is_transient
from registry.state import Block
from registry.stores.ops_repo import OpsRepo
from registry.tracing import current_trace_id

log = logging.getLogger(__name__)

PROMPT_NAME = AGENT_PROMPT_NAMES[0]  # "ontology_proposal"
NO_PREPARED_RESPONSE: tuple[type[Exception], ...] = (GoldLLMExhausted, GoldNotFound)
MALFORMED_RESPONSE: tuple[type[Exception], ...] = (ValidationError, OutputParserException)  # 응답은 받았다(호출 수에 든다)


@dataclass(frozen=True)
class PromptBlocks:
    """프롬프트에 넣은 블록(앞에서부터)과 빠진 블록 수."""

    blocks: list[Block]
    omitted: int

    @property
    def by_id(self) -> dict[str, Block]:
        return {b["block_id"]: b for b in self.blocks}


def select_blocks(blocks: Sequence[Block], cfg: OntologyProposalSettings) -> PromptBlocks:
    """앞에서부터 블록 수 max_blocks·텍스트 합계 max_chars 안에서 넣는다. 처음 넘는 블록에서 멈춘다(뒤 블록은 넣지 않는다)."""
    kept: list[Block] = []
    total = 0
    for block in blocks:
        if len(kept) >= cfg.max_blocks or total + len(block["text"]) > cfg.max_chars:
            break
        kept.append(block)
        total += len(block["text"])
    return PromptBlocks(kept, len(blocks) - len(kept))


def limits_text(cfg: OntologyProposalSettings) -> str:
    return (f"새 클래스 {cfg.max_new_classes}개, 새 속성 {cfg.max_new_properties}개, 새 개념 {cfg.max_new_concepts}개, "
            f"클래스마다 표기 {cfg.max_terms_per_target}개까지. 라벨·표기 {cfg.max_label_length}자, "
            f"정의 {cfg.max_definition_length}자, reason {cfg.max_reason_length}자, "
            f"인용 {cfg.min_quote_chars}~{cfg.max_quote_chars}자")


def _block(raw: Mapping[str, Any]) -> Block:
    return {"block_id": raw["block_id"], "kind": raw["kind"], "text": raw["text"], "page": raw.get("page"),
            "sheet": raw.get("sheet"), "cell": raw.get("cell")}


class ProposalService:
    """ProposalGenerator. 조립(U5)은 Backend의 ctx.ops·ctx.ontology·ctx.llm, proposals.history, settings를 넘긴다.

    reference_docs(선택)는 impacts의 표기 일치 후보 비교에 쓰는 참고 문서(이름 → 블록)다. sleep은 일시 오류 재시도 간격용이다.
    """

    def __init__(self, *, ops: OpsRepo, ontology: OntologySource, history: OntologyHistory, llm: LLM,
                 settings: Settings, reference_docs: Mapping[str, Sequence[Block]] | None = None,
                 sleep: Callable[[float], None] = time.sleep) -> None:
        self.ops = ops
        self.ontology = ontology
        self.history = history
        self.llm = llm
        self.settings = settings
        self.reference_docs = dict(reference_docs or {})
        self._sleep = sleep

    def __call__(self, proposal: ProposalRecord) -> GenerateResult:
        return traceable(name=PROMPT_NAME, run_type="chain",
                         metadata={"review_id": proposal.review_id, "proposal_id": proposal.proposal_id})(
            self._generate)(proposal)

    # ------------------------------------------------------------ 단계

    def _blocks(self, proposal: ProposalRecord) -> list[Block]:
        task = self.ops.get_review_task(proposal.review_id)
        payload = self.ops.current_payload(proposal.review_id)
        if task is None or payload is None:
            raise GenerateFailed("internal", f"검토 건 {proposal.review_id}의 review_task 또는 payload가 없다")
        # 라운드는 payload의 것(A-17이 비교한 값)으로 본다. review_task.review_round는 State의 '끝난 라운드 수'라
        # 검토 중에는 payload 라운드보다 1 작다(decision.current_round). 그 값과 비교하면 늘 round_changed다(U5에서 고침)
        current = payload.get("review_round")
        if task["status"] != "in_review" or current != proposal.review_round:
            raise GenerateFailed("round_changed", f"요청 라운드 {proposal.review_round}, 현재 {current}, 상태 {task['status']}")
        return [_block(b) for b in payload.get("blocks") or []]

    def _generate(self, proposal: ProposalRecord) -> GenerateResult:
        cfg = self.settings.ontology_proposal
        prompt_blocks = select_blocks(self._blocks(proposal), cfg)
        snapshot = self.ontology.load(proposal.base_version)
        if not isinstance(snapshot, CompiledOntology):
            raise GenerateFailed("internal", f"온톨로지 {proposal.base_version}의 스냅샷이 CompiledOntology가 아니다")
        prompt = load_prompt(PROMPT_NAME)
        out = self._invoke(proposal, prompt, snapshot, prompt_blocks)
        build = build_draft(out, prompt_blocks=prompt_blocks.by_id, current=snapshot, cfg=cfg)
        check = check_proposal(build.draft, src=source_of(snapshot), current=snapshot,
                               history=self.history.codes_ever(), settings=self.settings, dropped=build.dropped,
                               omitted_blocks=prompt_blocks.omitted, reference_docs=self.reference_docs)
        return GenerateResult(status=check.status, draft=build.draft.model_dump(mode="json"),
                              check_result=check.model_dump(mode="json"),
                              llm_output=self._llm_output(proposal, prompt, out),
                              new_codes=new_codes(build.draft, snapshot), target_class=build.draft.target_class,
                              trace_id=current_trace_id())

    def _llm_output(self, proposal: ProposalRecord, prompt: Prompt, out: OntologyProposalOutput) -> dict[str, Any]:
        """llm_output(상한 적용). 요청 때의 prompt_version과 실제로 쓴 프롬프트 version이 다르면 경고 로그를 남기고 실제
        version을 메타 키 prompt_version으로 덧붙인다(U3c R6. 스키마·레코드는 그대로다)."""
        capped = cap_llm_output(out, self.settings.ontology_proposal.max_llm_output_bytes)
        if prompt.version == proposal.prompt_version:
            return capped
        log.warning("제안 %s: 요청 때 프롬프트 version %s와 실제로 쓴 version %s가 다르다(llm_output.prompt_version에 남긴다)",
                    proposal.proposal_id, proposal.prompt_version, prompt.version)
        return {**capped, "prompt_version": prompt.version}

    def _invoke(self, proposal: ProposalRecord, prompt: Prompt, snapshot: CompiledOntology,
                prompt_blocks: PromptBlocks) -> OntologyProposalOutput:
        cfg = self.settings.ontology_proposal
        messages = prompt.chat().format_messages(
            class_tree=class_tree_table(snapshot), properties=ontology_properties_table(snapshot),
            concepts=concepts_table(snapshot), units=units_table(snapshot), limits=limits_text(cfg),
            blocks_json=blocks_json(prompt_blocks.blocks))
        budget = CallBudget(cfg.max_calls)  # 제안 생성 한 번(요청 한 번)의 상한
        retry = self.settings.retry
        transient = 0
        while True:
            try:
                return invoke_structured(self.llm, budget, proposal.proposal_id, proposal.review_id, prompt,
                                         OntologyProposalOutput, messages,
                                         configurable={"thread_id": proposal.review_id})
            except LLMCallLimitExceeded as exc:
                raise GenerateFailed("budget_exceeded", str(exc)) from exc
            except NO_PREPARED_RESPONSE as exc:
                raise GenerateFailed("no_prepared_response", str(exc)) from exc
            except MALFORMED_RESPONSE as exc:
                log.warning("제안 %s: 응답 형식 오류로 다시 부른다(호출 수에 든다): %s", proposal.proposal_id, exc)
            except Exception as exc:
                if not is_transient(exc):
                    raise GenerateFailed("llm_error", f"{type(exc).__name__}: {exc}") from exc
                transient += 1
                if transient >= retry.max_attempts:
                    raise GenerateFailed("llm_error", f"일시 오류 {transient}회: {type(exc).__name__}: {exc}") from exc
                delay = retry.initial_interval * retry.backoff ** (transient - 1)
                log.warning("제안 %s: 일시 오류로 %.1f초 뒤 다시 부른다(%d회): %s", proposal.proposal_id, delay, transient,
                            exc)
                self._sleep(delay)
