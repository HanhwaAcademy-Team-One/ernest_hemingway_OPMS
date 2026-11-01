"""테스트용 가짜 모델. with_structured_output(schema)가 미리 정한 Pydantic 객체를 돌려준다(PRD Step 5의 '가짜 모델').

GoldLLM(준비한 만큼만, 넘치면 실패)과 달리 응답 목록을 다 쓰면 마지막 응답을 계속 준다. 그래프 경로 테스트처럼
같은 문서를 여러 라운드 돌리는 테스트가 쓴다. 넘겨받은 프롬프트(messages)를 기록해 직렬화를 검사할 수 있다.
"""

from __future__ import annotations

import json
from typing import Any

from langchain_core.runnables import Runnable, RunnableLambda
from pydantic import BaseModel

from registry.config import PROJECT_ROOT
from registry.llm.gold_llm import RESPONSE_KEYS
from registry.llm.schemas import ClassMappingOutput, ExtractionOutput
from registry.ontology.diff import CodeHistory
from registry.proposals.records import GenerateResult, OntologyHistory, ProposalDeps, ProposalGenerator, ProposalRecord
from registry.stores.ops_repo import OpsRepo, SqlOpsRepo
from registry.stores.proposal_store import SqlProposalStore


class FakeLLM:
    def __init__(self, responses: dict[type[BaseModel], list[BaseModel]]) -> None:
        self.responses = {schema: list(items) for schema, items in responses.items()}
        self.calls: dict[type[BaseModel], int] = {schema: 0 for schema in self.responses}
        self.prompts: list[Any] = []

    @classmethod
    def from_gold(cls, stem: str) -> FakeLLM:
        data = json.loads((PROJECT_ROOT / "data" / "gold" / f"{stem}.llm.json").read_text(encoding="utf-8"))
        return cls({ClassMappingOutput: [ClassMappingOutput.model_validate(data["class_mapping"])],
                    ExtractionOutput: [ExtractionOutput.model_validate(x) for x in data["extract"]]})

    @classmethod
    def clean_sample(cls) -> FakeLLM:
        """SAMPLE_SPEC(spec_03)의 gold 출력에서 재질을 STS316으로, 강도 등급을 A2-70으로 채운 가짜 출력.
        normalize·validate가 오류 없이 지나가 승인·등록 경로를 탈 수 있다(그래프 경로 테스트용. 원문과 맞지 않는 값이다)."""
        llm = cls.from_gold("spec_03_bom_sts")
        out = llm.responses[ExtractionOutput][0].model_copy(deep=True)
        for prop in out.props:
            if prop.prop_key == "material":
                prop.value, prop.ambiguous, prop.note = "STS316", False, None
            elif prop.prop_key == "strengthGrade":
                prop.presence, prop.value, prop.raw_text, prop.block_id, prop.confidence = (
                    "stated", "A2-70", "BOLT, HEX M8-30 STS Zn", "b2", 0.9)
        llm.responses[ExtractionOutput] = [out]
        return llm

    def with_structured_output(self, schema: type[BaseModel], **kwargs: Any) -> Runnable[Any, Any]:
        assert schema in RESPONSE_KEYS, schema
        assert kwargs.get("method") == "json_schema" and kwargs.get("strict") is True, kwargs

        def respond(messages: Any) -> BaseModel:
            items = self.responses[schema]
            index = min(self.calls[schema], len(items) - 1)
            self.calls[schema] += 1
            self.prompts.append(messages)
            return items[index]

        return RunnableLambda(respond)


# ---------------------------------------------------------------- 온톨로지 제안 묶음(CR-003). ProposalDeps.generate는 필수다


class StaticHistory:
    """정해 둔 코드 이력(OntologyHistory). 기본은 빈 이력."""

    def __init__(self, codes: CodeHistory | None = None) -> None:
        self.codes = codes or CodeHistory()

    def codes_ever(self) -> CodeHistory:
        return self.codes


def no_generate(proposal: ProposalRecord) -> GenerateResult:
    """제안을 만들지 않는 테스트의 생성 함수. 불리면 실패한다(실행기는 internal로 기록한다)."""
    raise AssertionError(f"이 테스트는 온톨로지 제안을 생성하지 않는다: {proposal.proposal_id}")


def proposal_deps(ops: OpsRepo | None, generate: ProposalGenerator = no_generate,
                  history: OntologyHistory | None = None) -> ProposalDeps:
    """같은 운영 DB의 제안 저장 + 가짜 생성 함수(테스트 도구가 Runner·ApiServices·Backend에 넘긴다)."""
    assert isinstance(ops, SqlOpsRepo)
    return ProposalDeps(store=SqlProposalStore(ops), history=history or StaticHistory(), generate=generate)
