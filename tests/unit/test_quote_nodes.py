"""협력사·단가(KAN-supplier-price 5절)의 노드 단위: extract·normalize·validate·dedupe. 가짜 모델 + 기준 스냅샷, Neo4j·LLM 없이."""

from __future__ import annotations

import dataclasses
import uuid
from pathlib import Path
from typing import Any

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.runtime import Runtime
from langgraph.types import Command

from registry.context import RegistryContext, require
from registry.graph import build_graph
from registry.llm.gold_llm import GoldLLM
from registry.llm.schemas import DocFieldOut, ExtractionOutput
from registry.nodes import NODE_STAGES, NODE_WRITES
from registry.nodes.normalize import normalize
from registry.nodes.validate import validate
from registry.state import PropValue
from tests.gold.conftest import GOLD_DIR, SPEC_DIR
from tests.ontology_util import BASE, FakeOntologySource, compile_dir, copy_fixture, replace_text
from tests.unit.test_dedupe import run as run_dedupe
from tests.unit.test_dedupe import values
from tests.unit.test_extract import blocks_of, codes, run
from tests.unit.test_quote_rules import doc

QUOTE_SPEC = "quote_01_wing_bolt_krw.md"  # b3 공급자 줄, b4 표 행(수량·단가·금액), b7 통화 줄


def field(value: str, raw: str, block: str) -> DocFieldOut:
    return DocFieldOut(value=value, raw_text=raw, block_id=block)


def quote_output(**fields: DocFieldOut | None) -> ExtractionOutput:
    return ExtractionOutput(props=[], supplier_part_no=None, **fields)


def extracted(ctx: RegistryContext, out: ExtractionOutput, **state: Any) -> dict[str, Any]:
    result, _ = run(ctx, {"class_code": "WingBolt", "blocks": blocks_of(ctx, QUOTE_SPEC), **state}, out)
    return result


FULL = dict(supplier=field("가상 협력사 A", "가상 협력사 A", "b3"), unit_price=field("120", "120", "b4"),
            currency=field("KRW", "통화: KRW", "b7"), quantity=field("1,000", "1,000", "b4"),
            amount=field("120,000", "120,000", "b4"))


# ---------------------------------------------------------------- extract

def test_old_responses_without_quote_keys_read_as_none() -> None:
    """옛 gold 응답(견적 키 없음)은 기본값 None으로 읽힌다. 새 필드는 모두 기본값이 있다."""
    out = ExtractionOutput.model_validate({"props": [], "supplier_part_no": None})
    assert (out.supplier, out.unit_price, out.currency, out.quantity, out.amount) == (None,) * 5


def test_extract_copies_supplier_and_quote_values_as_written(ctx: RegistryContext) -> None:
    result = extracted(ctx, quote_output(**FULL))
    assert result["doc_supplier"] == {"value": "가상 협력사 A", "raw_text": "가상 협력사 A", "block_id": "b3", "confidence": 1.0}
    quote = result["doc_quote"]
    assert list(quote) == ["unit_price", "currency", "quantity", "amount"]
    assert (quote["unit_price"]["value"], quote["unit_price"]["raw_value"], quote["currency"]["value"]) == ("120", "120", "KRW")
    assert quote["currency"]["evidence"] | {"trace_id": None} == {
        "raw_text": "통화: KRW", "block_id": "b7", "methods": ["llm"], "confidence": 1.0, "trace_id": None, "note": None}
    assert codes(result) == []
    assert "overrides" not in result and "quote_overrides" not in result  # 원칙 5: LLM 노드는 사람 값을 읽지도 쓰지도 않는다


def test_currency_missing_in_the_document_stays_missing(ctx: RegistryContext) -> None:
    result = extracted(ctx, quote_output(**{**FULL, "currency": None}))
    assert "currency" not in result["doc_quote"] and "unit_price" in result["doc_quote"]  # 추측해서 채우지 않는다


def test_quote_value_whose_evidence_is_not_in_the_block_is_capped_and_flagged(ctx: RegistryContext) -> None:
    cap = require(ctx.settings, "settings").extract.evidence_mismatch_confidence_cap
    result = extracted(ctx, quote_output(unit_price=field("999", "999", "b4")))
    assert result["doc_quote"]["unit_price"]["value"] == "999"  # 값은 남기고 사람이 본다
    assert result["doc_quote"]["unit_price"]["evidence"]["confidence"] == cap
    assert codes(result) == ["evidence_mismatch:unit_price"]


@pytest.mark.parametrize("supplier", [field("가상 협력사 A", "존재하지 않는 구절", "b3"), field("가상 협력사 A", "가상 협력사 A", "b99"),
                                      field("가" * 500, "가상 협력사 A", "b3")])
def test_supplier_without_evidence_or_too_long_is_dropped(ctx: RegistryContext, supplier: DocFieldOut) -> None:
    result = extracted(ctx, quote_output(supplier=supplier))
    assert result["doc_supplier"] is None and codes(result) == ["evidence_mismatch:supplier"]


def test_retry_keeps_the_quote_read_before(ctx: RegistryContext) -> None:
    first = extracted(ctx, quote_output(**FULL))
    state = {"retry_targets": ["length"], "doc_supplier": first["doc_supplier"], "doc_quote": first["doc_quote"],
             "extracted": first["extracted"], "extraction_attempts": first["extraction_attempts"],
             "retry_count": 0, "issues_by_stage": {"extract": first["issues_by_stage"]["extract"]}}
    other = quote_output(unit_price=field("5", "120", "b4"), supplier=field("다른 회사", "가상 협력사 A", "b3"))
    second = extracted(ctx, other, **state)
    assert second["doc_supplier"] == first["doc_supplier"] and second["doc_quote"] == first["doc_quote"]  # 재추출은 속성만 바꾼다


def test_retry_reads_the_quote_if_nothing_was_read_before(ctx: RegistryContext) -> None:
    first = extracted(ctx, quote_output())
    assert first["doc_quote"] == {} and first["doc_supplier"] is None
    second = extracted(ctx, quote_output(**FULL), retry_targets=["length"], retry_count=0, extracted=first["extracted"],
                       extraction_attempts=first["extraction_attempts"])
    assert second["doc_supplier"]["value"] == "가상 협력사 A" and "amount" in second["doc_quote"]


# ---------------------------------------------------------------- normalize·validate

def normalize_state(ctx: RegistryContext, doc_quote: dict[str, PropValue], overrides: dict[str, PropValue] | None = None,
                    ) -> dict[str, Any]:
    state: dict[str, Any] = {"ontology_version": BASE.version, "class_code": "WingBolt", "property_specs": BASE.property_specs("WingBolt"),
                             "extracted": {}, "overrides": {}, "doc_quote": doc_quote, "quote_overrides": overrides or {},
                             "issues_by_stage": {}}
    out = normalize(state, Runtime(context=ctx))
    return {**state, **out, "issues_by_stage": out["issues_by_stage"]}


def test_normalize_writes_quote_and_never_mixes_it_into_normalized(ctx: RegistryContext) -> None:
    state = normalize_state(ctx, {"unit_price": doc("unit_price", "12,500"), "currency": doc("currency", "원")})
    assert (state["quote"]["unit_price"]["value"], state["quote"]["currency"]["value"]) == ("12500", "KRW")
    assert state["normalized"] == {}  # 가격은 속성이 아니다
    assert state["issues_by_stage"]["normalize"] == []


def test_normalize_uses_the_human_value_over_the_document_value(ctx: RegistryContext) -> None:
    human = doc("currency", "USD", methods=["human"])
    state = normalize_state(ctx, {"unit_price": doc("unit_price", "10"), "currency": doc("currency", "원")}, {"currency": human})
    assert state["quote"]["currency"]["value"] == "USD"


def test_ambiguous_currency_text_is_a_normalize_issue_with_candidates(ctx: RegistryContext, tmp_path: Path) -> None:
    src = copy_fixture(tmp_path / "onto")
    replace_text(src / "vocab" / "terms.csv", "concept,USD,달러,ko", "concept,USD,달러,ko\nconcept,CNY,달러,ko")
    ambiguous = compile_dir(src)
    assert ambiguous.resolve_term("currency", "달러")["ambiguous"] is True
    ctx2 = dataclasses.replace(ctx, ontology=FakeOntologySource(versions={BASE.version: ambiguous}))
    state = normalize_state(ctx2, {"unit_price": doc("unit_price", "10"), "currency": doc("currency", "달러")})
    assert state["quote"]["currency"]["value"] is None and state["quote"]["currency"]["candidates"] == ["CNY", "USD"]
    assert state["quote"]["currency"]["raw_value"] == "달러"
    [issue] = state["issues_by_stage"]["normalize"]
    assert (issue["code"], issue["prop_key"], issue["stage"]) == ("ambiguous", "currency", "normalize")
    problems = validate(state, Runtime(context=ctx2))["issues_by_stage"]["validate"]
    assert "currency_unknown" in [i["code"] for i in problems]  # 모호한 통화는 정할 수 없다


def test_validate_adds_quote_issues_and_leaves_retry_targets_alone(ctx: RegistryContext) -> None:
    state = normalize_state(ctx, {"unit_price": doc("unit_price", "120")})
    out = validate(state, Runtime(context=ctx))
    found = [i for i in out["issues_by_stage"]["validate"] if i["code"] == "currency_unknown"]
    assert [(i["level"], i["prop_key"]) for i in found] == [("error", "currency")]
    assert "currency" not in out["retry_targets"] and "unit_price" not in out["retry_targets"]  # 견적은 재추출 대상이 아니다


# ---------------------------------------------------------------- dedupe

def test_supplier_unmatched_when_the_document_supplier_is_not_in_the_master(ctx: RegistryContext) -> None:
    state = {"doc_supplier": {"value": "미등록상사", "raw_text": "미등록상사", "block_id": "b3", "confidence": 1.0},
             "quote": {"unit_price": doc("unit_price", "120")}}
    out = run_dedupe(ctx, values(), **state)
    [issue] = [i for i in out["issues_by_stage"]["dedupe"] if i["code"] == "supplier_unmatched"]
    assert (issue["level"], issue["prop_key"], issue["data"]) == ("warning", None, {"supplier": "미등록상사"})


@pytest.mark.parametrize(("supplier", "doc_supplier", "price"), [
    (None, "가상 협력사 A", True),  # 마스터에 있다
    (None, "SupplierB", True),  # 코드로 적어도 된다
    ("SupplierA", "미등록상사", True),  # 업로드에서 협력사를 정했다
    (None, "미등록상사", False),  # 저장할 단가가 없다
    (None, None, True),  # 문서에 협력사가 없다
])
def test_no_supplier_unmatched(ctx: RegistryContext, supplier: str | None, doc_supplier: str | None, price: bool) -> None:
    state: dict[str, Any] = {"supplier": supplier, "quote": {"unit_price": doc("unit_price", "120")} if price else {}}
    if doc_supplier:
        state["doc_supplier"] = {"value": doc_supplier, "raw_text": doc_supplier, "block_id": "b3", "confidence": 1.0}
    out = run_dedupe(ctx, values(), **state)
    assert "supplier_unmatched" not in [i["code"] for i in out["issues_by_stage"]["dedupe"]]


def test_dedupe_reads_the_master_only_when_it_needs_to(ctx: RegistryContext) -> None:
    """Protocol 메서드(list_suppliers)만 쓴다. 문서에서 읽은 협력사가 없으면 마스터를 읽지 않는다."""
    class Counting:
        def __init__(self, inner: Any) -> None:
            self.inner, self.reads = inner, 0

        def list_suppliers(self) -> list[dict[str, str]]:
            self.reads += 1
            return self.inner.list_suppliers()  # type: ignore[no-any-return]

        def __getattr__(self, name: str) -> Any:
            return getattr(self.inner, name)

    counting = Counting(ctx.products)
    run_dedupe(dataclasses.replace(ctx, products=counting), values())  # type: ignore[arg-type]
    assert counting.reads == 0


# ---------------------------------------------------------------- 그래프 한 바퀴: 쓰는 키와 단계

def test_quote_updates_stay_within_node_writes(ctx: RegistryContext) -> None:
    gold_ctx = dataclasses.replace(ctx, llm=GoldLLM.from_file(GOLD_DIR / "quote_02_no_currency.llm.json"))
    graph = build_graph().compile(checkpointer=InMemorySaver())
    config: Any = {"configurable": {"thread_id": "t"}}
    inputs: list[Any] = [{"review_id": "t", "doc_id": "d", "source_path": str(SPEC_DIR / "quote_02_no_currency.md")},
                         Command(resume={"action": "edit", "reviewer": "kim", "quote_edits": {"currency": "KRW"}}),
                         Command(resume={"action": "approve", "reviewer": "kim", "confirm_doc_supplier": True})]
    updates: list[tuple[str, dict[str, Any]]] = []
    for graph_input in inputs:
        for chunk in graph.stream(graph_input, {**config, "run_id": uuid.uuid4()}, context=gold_ctx, stream_mode="updates"):
            updates += [(name, update or {}) for name, update in chunk.items() if name != "__interrupt__"]
    for name, update in updates:
        assert set(update) <= NODE_WRITES[name], (name, sorted(set(update) - NODE_WRITES[name]))
        assert set(update.get("issues_by_stage", {})) <= NODE_STAGES.get(name, frozenset()), name
    written = {key for _, update in updates for key in update}
    assert {"doc_supplier", "doc_quote", "quote", "quote_overrides"} <= written
    assert {name for name, update in updates if "quote_overrides" in update} == {"review"}  # 사람 값은 review만 쓴다
    assert not {name for name, update in updates if {"quote_overrides", "overrides"} & set(update)} & {"map_class", "extract"}
