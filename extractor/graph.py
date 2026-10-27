"""01~03 LangGraph 서브그래프.

parse ──(대체 전략 있음)──▶ parse
  │  └─(복구 불가)──────────▶ finalize (07 검토 대상)
  ▼
class_mapping ──(판단 불가/불확실)──▶ finalize (07 검토 대상)
  ▼
property_extraction ──(재시도 가능 오류, 횟수 이내)──▶ property_extraction
  ▼
finalize ──▶ END   (다음 단계: 04 정규화 또는 07 담당자 검토)

04~08은 범위 밖이므로 finalize는 다음 노드 이름만 next_node로 남긴다.

[처음 보는 사람을 위한 설명]
LangGraph는 처리 단계를 "노드(함수)"와 "엣지(다음에 어디로 갈지)"로 이루어진 그래프로 만들고 실행하는
라이브러리다. 핵심 개념은 셋이다.
- State: 모든 노드가 함께 보는 데이터 묶음(dict). 아래 PipelineState가 그 모양이다.
- 노드: state를 받아 "바꿀 부분만" dict로 돌려주는 함수. LangGraph가 그 dict를 state에 합친다.
  보통은 덮어쓰지만, Annotated[list, operator.add]로 표시한 키는 기존 목록 뒤에 이어 붙인다.
  (예: parse_attempts는 파싱할 때마다 시도 기록이 쌓인다)
- 조건부 엣지: 노드가 끝난 뒤 state를 보고 다음 노드 이름을 고르는 함수(after_parse 등).
  같은 노드로 돌아가게 하면 재시도 루프가 된다(parse → parse, property_extraction → property_extraction).

실행은 build_graph().invoke(initial_state(path))처럼 한다. LLM은 02·03 노드 안에서만 부르고,
"어느 노드로 갈지"는 전부 코드 규칙으로 정한다. LLM이 실행 순서를 정하지 않으므로 흐름이 예측 가능하다.
"""

from __future__ import annotations

import operator
from dataclasses import asdict
from typing import Annotated, TypedDict

from langgraph.graph import END, START, StateGraph

from .llm import LLMConfig, call_structured
from .ontology import JsonOntology, OntologySource
from .parsing import initial_strategy, next_strategy, parse_with_strategy, score
from .prompts import CLASS_MAPPING_SYSTEM, PROPERTY_EXTRACTION_SYSTEM
from .schemas import (
    ClassMappingResult,
    ParsedDocument,
    PropertyExtractionResult,
    RetryContext,
)
from .validators import validate_class_mapping, validate_extraction

# 02에서 이 문제가 나오면 03으로 가지 않고 바로 검토 대상으로 보낸다.
REVIEW_CLASS_CODES = {"CLASS_UNDECIDED", "CLASS_NOT_IN_CANDIDATES", "LLM_ERROR"}


# 그래프 전체가 공유하는 State. TypedDict는 "이런 키와 타입을 가진 dict"라는 타입 표시이고,
# total=False는 모든 키가 처음부터 있을 필요는 없다는 뜻이다(노드가 실행되며 채워짐).
# Pydantic 객체 대신 dict로 저장하는 이유: State는 JSON으로 저장·전달하기 쉬워야 해서다.
class PipelineState(TypedDict, total=False):
    source_path: str
    config: dict
    # 01
    parse_strategy: str | None
    parse_attempts: Annotated[list[dict], operator.add]
    parsed: dict
    # 02
    class_candidates: list[dict]
    class_result: dict | None
    class_issues: list[dict]
    # 03
    properties: list[dict]
    extraction: dict | None
    extraction_issues: list[dict]
    extraction_attempts: int
    retry_context: dict | None
    # 공통
    model_runs: Annotated[list[dict], operator.add]
    review_reasons: Annotated[list[str], operator.add]
    status: str
    next_node: str


# 그래프를 만들어 실행 가능한 형태(compile)로 돌려준다. 노드 함수들을 안쪽에 정의해서
# ontology 객체를 인자로 넘기지 않고도 쓸 수 있게 했다(클로저).
def build_graph(ontology: OntologySource | None = None):
    ontology = ontology or JsonOntology()

    # ---------------------------------------------------------------- 01
    # 파싱 한 번. 지금까지의 시도 중 최선(best)을 parsed로 두고, 다음에 해 볼 전략을 parse_strategy에 남긴다.
    def parse(state: PipelineState) -> dict:
        path = state["source_path"]
        strategy = state.get("parse_strategy") or initial_strategy(path)
        doc = parse_with_strategy(path, strategy)
        attempts = [*state.get("parse_attempts", []), doc.model_dump()]
        docs = [ParsedDocument.model_validate(a) for a in attempts]
        best = max(docs, key=score)
        return {
            "parse_attempts": [doc.model_dump()],
            "parsed": best.model_dump(),
            "parse_strategy": next_strategy(doc, [d.parser for d in docs]),
        }

    # 다음 전략이 남았으면 다시 parse, 최선의 결과도 failed면 finalize(검토), 아니면 02로 간다.
    def after_parse(state: PipelineState) -> str:
        if state.get("parse_strategy"):
            return "parse"
        return "finalize" if state["parsed"]["status"] == "failed" else "class_mapping"

    # ---------------------------------------------------------------- 02
    # 온톨로지 후보를 전부 LLM에 주고 하나를 고르게 한 뒤, 코드로 검증한다.
    def class_mapping(state: PipelineState) -> dict:
        cfg = LLMConfig(**state.get("config", {}))
        doc = ParsedDocument.model_validate(state["parsed"])
        candidates = ontology.class_candidates()
        result, info = call_structured(
            node="02_class_mapping",
            schema=ClassMappingResult,
            system=CLASS_MAPPING_SYSTEM,
            payload={"task": "class_mapping", "document": doc.llm_view(), "class_candidates": candidates},
            model=cfg.model, effort=cfg.class_effort, timeout=cfg.timeout,
        )
        # "d |= {...}"는 dict에 키를 추가·덮어쓰는 문법이다.
        update: dict = {"class_candidates": candidates, "model_runs": [info.model_dump()]}
        if result is None:
            update |= {"class_result": None,
                       "class_issues": [{"code": "LLM_ERROR", "message": info.error or "응답 없음"}]}
            return update
        issues = validate_class_mapping(result, candidates, doc)
        update |= {"class_result": result.model_dump(), "class_issues": [i.model_dump() for i in issues]}
        return update

    # 클래스를 못 정했거나, LLM이 스스로 불확실하다고 했거나, 검증에 걸리면 03을 건너뛴다.
    # (codes & REVIEW_CLASS_CODES는 두 집합의 교집합. 하나라도 겹치면 참)
    def after_class(state: PipelineState) -> str:
        res = state.get("class_result")
        codes = {i["code"] for i in state.get("class_issues", [])}
        if res is None or res["needs_review"] or codes & REVIEW_CLASS_CODES:
            return "finalize"
        return "property_extraction"

    # ---------------------------------------------------------------- 03
    # 선택된 클래스의 속성 정의를 LLM에 주고 값을 뽑는다.
    # 재시도일 때는 실패한 속성만 다시 묻고, 그 결과를 이전 결과에 덮어써 합친다.
    def property_extraction(state: PipelineState) -> dict:
        cfg = LLMConfig(**state.get("config", {}))
        doc = ParsedDocument.model_validate(state["parsed"])
        class_id = state["class_result"]["class_id"]
        all_props = ontology.properties_of(class_id)
        retry = state.get("retry_context")
        prev = state.get("extraction")

        props = all_props
        payload: dict = {"task": "property_extraction", "class_id": class_id}
        if retry and prev:
            props = [p for p in all_props if p["id"] in retry["failed_property_ids"]]
            payload["retry_context"] = retry
        payload |= {"properties": props, "document": doc.llm_view()}

        result, info = call_structured(
            node="03_property_extraction" + ("_retry" if retry else ""),
            schema=PropertyExtractionResult,
            system=PROPERTY_EXTRACTION_SYSTEM,
            payload=payload,
            model=cfg.model, effort=cfg.extract_effort, timeout=cfg.timeout,
        )
        attempts = state.get("extraction_attempts", 0) + 1
        update: dict = {"properties": all_props, "extraction_attempts": attempts,
                        "model_runs": [info.model_dump()]}
        # 호출이 실패했을 때: 첫 시도면 LLM_ERROR로 기록하고(→ failed), 재시도 중이면 이전 결과를 그대로 두고
        # 재시도 실패만 검토 사유로 덧붙인다(→ needs_review). 어느 쪽이든 retry_context를 지워 재시도를 끝낸다.
        # (지우지 않으면 after_extraction이 횟수 확인 없이 계속 재시도로 보내 recursion_limit 오류가 난다)
        if result is None:
            update["retry_context"] = None
            if prev is None:
                update |= {"extraction": None,
                           "extraction_issues": [{"code": "LLM_ERROR", "message": info.error or "응답 없음"}]}
            else:
                update["extraction_issues"] = [
                    *state.get("extraction_issues", []),
                    {"code": "RETRY_LLM_ERROR", "property_id": None,
                     "message": f"재시도 호출 실패, 이전 결과 유지: {info.error or '응답 없음'}"},
                ]
            return update

        if retry and prev:  # 실패 속성만 새 결과로 교체 (중복 반환분도 하나로 정리)
            # 이전 결과를 property_id별 dict로 만들고(reversed라서 중복이면 앞쪽 것이 남음),
            # 실패했던 속성만 새 결과로 덮어쓴 뒤, 온톨로지에 정의된 속성 순서로 다시 정렬한다.
            merged = PropertyExtractionResult.model_validate(prev)
            failed = set(retry["failed_property_ids"])
            by_id = {a.property_id: a for a in reversed(merged.attributes)}
            by_id |= {a.property_id: a for a in result.attributes if a.property_id in failed}
            order = {p["id"]: i for i, p in enumerate(all_props)}
            merged.attributes = sorted(by_id.values(), key=lambda a: order.get(a.property_id, len(order)))
            merged.needs_review = merged.needs_review or result.needs_review
            merged.warnings = [*merged.warnings, *result.warnings]
            result = merged

        # 검증 후 재시도할 속성이 있고 아직 횟수가 남았으면 retry_context를 채운다.
        # retry_context가 있으면 after_extraction이 이 노드로 다시 보낸다.
        issues = validate_extraction(result, all_props, doc, class_id)
        retry_ids = sorted({i.property_id for i in issues if i.retryable and i.property_id})
        update |= {
            "extraction": result.model_dump(),
            "extraction_issues": [i.model_dump() for i in issues],
            "retry_context": RetryContext(
                failed_property_ids=retry_ids,
                errors=[{"code": i.code, "property_id": i.property_id, "message": i.message}
                        for i in issues if i.retryable],
            ).model_dump() if retry_ids and attempts <= cfg.max_extraction_retries else None,
        }
        return update

    def after_extraction(state: PipelineState) -> str:
        return "property_extraction" if state.get("retry_context") else "finalize"

    # ---------------------------------------------------------------- 종료
    # 지금까지의 경고·검증 문제를 사람이 읽을 검토 사유(review_reasons)로 모으고 최종 상태를 정한다.
    # - failed: 파싱 복구 실패 또는 LLM 호출 오류 (처리 자체가 안 됨)
    # - needs_review: 결과는 있지만 검토 사유가 있음 → 07 담당자 검토
    # - extracted: 문제 없음 → 04 정규화로 진행
    def finalize(state: PipelineState) -> dict:
        reasons: list[str] = []
        parsed = state.get("parsed") or {}
        if parsed.get("status") == "failed":
            reasons.append("01 파싱 복구 실패")
        elif parsed.get("status") == "degraded":
            reasons.append("01 파싱 품질 경고 있음")
        cr = state.get("class_result")
        if "class_result" in state and (cr is None or cr.get("class_id") is None):
            reasons.append("02 클래스 판단 불가")
        elif cr and cr.get("needs_review"):
            reasons.append("02 LLM이 검토 필요로 표시")
        for i in state.get("class_issues", []):
            reasons.append(f"02 {i['code']}: {i['message']}")
        ex = state.get("extraction")
        if ex and ex.get("needs_review"):
            reasons.append("03 LLM이 검토 필요로 표시 (값 충돌 등)")
        for i in state.get("extraction_issues", []):
            reasons.append(f"03 {i['code']} [{i.get('property_id')}]: {i['message']}")

        # 클래스 후보가 없어 03을 건너뛴 것은 정상 판단이므로 실패가 아니라 검토 대상이다.
        llm_error = any(i["code"] == "LLM_ERROR"
                        for i in state.get("class_issues", []) + state.get("extraction_issues", []))
        blocking = parsed.get("status") == "failed" or llm_error
        return {
            "review_reasons": reasons,
            "status": "failed" if blocking else ("needs_review" if reasons else "extracted"),
            "next_node": "07_review" if reasons else "04_normalize",
        }

    # ---------------------------------------------------------------- 그래프 조립
    # add_node로 노드를 등록하고, add_conditional_edges(출발 노드, 분기 함수, 갈 수 있는 노드 목록)로
    # 분기를 연결한다. START·END는 LangGraph가 제공하는 시작·끝 표시다.
    g = StateGraph(PipelineState)
    g.add_node("parse", parse)
    g.add_node("class_mapping", class_mapping)
    g.add_node("property_extraction", property_extraction)
    g.add_node("finalize", finalize)
    # parsed를 넘기면(뷰어에서 이미 파싱한 경우) 01을 건너뛴다.
    g.add_conditional_edges(START, lambda s: after_parse(s) if s.get("parsed") else "parse",
                            ["parse", "class_mapping", "finalize"])
    g.add_conditional_edges("parse", after_parse, ["parse", "class_mapping", "finalize"])
    g.add_conditional_edges("class_mapping", after_class, ["property_extraction", "finalize"])
    g.add_conditional_edges("property_extraction", after_extraction, ["property_extraction", "finalize"])
    g.add_edge("finalize", END)
    return g.compile()


# 그래프 실행에 넣을 첫 State. 사용 예: build_graph().invoke(initial_state("samples/motor_spec.pdf"))
def initial_state(
    path: str, config: LLMConfig | None = None, parsed: ParsedDocument | None = None
) -> PipelineState:
    state: PipelineState = {"source_path": str(path), "config": asdict(config or LLMConfig())}
    if parsed is not None:
        state["parsed"] = parsed.model_dump()
    return state
