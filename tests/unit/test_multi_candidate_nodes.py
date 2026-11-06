"""여러 부품 문서의 후보를 받는 노드 쪽 계약(CR-012 4.1·4.5절, M5~M9). 그래프 입력 셋, 노드 체인, 스냅샷 읽기 함수.

parse·map_class·extract 단위 동작은 각 노드 테스트(test_parse, test_map_class, test_extract)에 있다.
여기서는 State 입력 키가 NODE_WRITES를 건드리지 않는 것과, 후보 입력이 노드 체인 전체에서 협력사 품번 경로를 끊는 것을 본다.
"""

from __future__ import annotations

import dataclasses
import uuid
from typing import Any

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from registry.config import PROJECT_ROOT
from registry.context import RegistryContext, require
from registry.graph import build_graph
from registry.nodes import NODE_WRITES
from registry.ontology.compiled import MIN_TERM_LENGTH
from registry.state import PipelineState
from tests.fakes import FakeLLM
from tests.ontology_util import BASE

SPEC_05 = PROJECT_ROOT / "data" / "specs" / "spec_05_supplier_known.xlsx"
INPUT_KEYS = {"candidate_no", "candidate_block_ids", "common_block_ids"}


# ------------------------------------------------------------------ State 입력 키(4.1절)

def test_candidate_input_keys_are_state_fields_but_no_node_writes_them() -> None:
    assert INPUT_KEYS <= set(PipelineState.__annotations__)
    assert INPUT_KEYS.isdisjoint(set().union(*NODE_WRITES.values()))


def test_parse_still_writes_only_blocks_and_version() -> None:
    assert NODE_WRITES["parse"] == {"blocks", "ontology_version"}


# ------------------------------------------------------------------ 노드 체인(M9)

def _first_review(ctx: RegistryContext, **graph_input: Any) -> dict[str, Any]:
    """첫 interrupt(검토 대기)까지 돌린 State."""
    ctx = dataclasses.replace(ctx, llm=FakeLLM.from_gold(SPEC_05.stem))
    graph = build_graph().compile(checkpointer=InMemorySaver())
    review_id = f"01JTESTCANDIDATE{uuid.uuid4().hex[:11].upper()}"
    config: Any = {"configurable": {"thread_id": review_id}, "run_id": uuid.uuid4()}
    graph.invoke({"review_id": review_id, "doc_id": "01JTESTDOC0000000000000000", "source_path": str(SPEC_05),
                  "supplier_part_no": None, "status": "processing", **graph_input}, config, context=ctx)
    return dict(graph.get_state({"configurable": {"thread_id": review_id}}).values)


def _issue_codes(state: dict[str, Any]) -> list[str]:
    return [i["code"] for i in state["issues_by_stage"].get("dedupe", [])]


@pytest.mark.parametrize("supplier", ["SupplierB", None])
def test_multi_candidate_input_never_reaches_supplier_part_no_paths(ctx: RegistryContext, supplier: str | None) -> None:
    every = [b["block_id"] for b in require(ctx.parsers, "parsers").parse(SPEC_05)]
    state = _first_review(ctx, supplier=supplier, candidate_no=1, candidate_block_ids=every, common_block_ids=[])
    assert state["doc_supplier_part_no"] is None and state["supplier_part_no"] is None
    assert all(d["via"] != "supplier_part_no" for d in state["duplicates"])
    assert not {"supplier_part_mismatch", "supplier_unknown"} & set(_issue_codes(state))
    # 속성만으로는 같은 기존 품번이 의심 후보까지 올 수 있지만, 협력사 품번으로 확정하지는 않는다
    assert [d["via"] for d in state["duplicates"]] == ["key_props"] * len(state["duplicates"])


def test_single_candidate_input_keeps_todays_supplier_part_no_behaviour(ctx: RegistryContext) -> None:
    """같은 문서·같은 가짜 모델에서 후보 키만 없으면 문서 품번으로 확정 중복이 난다(gold spec_05와 같다)."""
    state = _first_review(ctx, supplier="SupplierB")
    assert state["doc_supplier_part_no"]["value"] == "HB-0830"
    top = state["duplicates"][0]
    assert (top["part_no"], top["via"], top["supplier_part_source"]) == ("P-00000000001", "supplier_part_no", "document")
    unknown = _first_review(ctx, supplier=None)
    assert "supplier_unknown" in _issue_codes(unknown)


def test_candidate_blocks_filter_what_every_later_node_sees(ctx: RegistryContext) -> None:
    ids = [b["block_id"] for b in require(ctx.parsers, "parsers").parse(SPEC_05)]
    state = _first_review(ctx, supplier="SupplierB", candidate_no=2, candidate_block_ids=ids[1:], common_block_ids=ids[:1])
    assert [b["block_id"] for b in state["blocks"]] == ids
    assert state["candidate_no"] == 2 and state["common_block_ids"] == ids[:1]


# ------------------------------------------------------------------ 스냅샷 읽기 함수(4.2절 마지막)

def test_class_terms_cover_every_class_including_ancestors() -> None:
    terms = BASE.class_terms()
    assert terms == sorted(set(terms))
    for code, cls in BASE.classes.items():
        assert set(cls.terms) <= set(terms), code
    ancestors = {c for cls in BASE.classes.values() for c in cls.path[:-1]}
    assert ancestors, "기준 온톨로지에 조상 클래스가 있어야 이 검사가 뜻이 있다"
    for code in ancestors:
        assert set(BASE.classes[code].terms) <= set(terms), code
    assert {"볼트", "육각볼트", "육각플랜지볼트"} <= set(terms)


def test_property_terms_drop_short_terms_and_dedupe() -> None:
    key = next(iter(BASE.properties))
    spec = BASE.properties[key]
    with_short = BASE.model_copy(update={"properties": {**BASE.properties,
                                                        key: spec.model_copy(update={"terms": [*spec.terms, "l", spec.terms[0]]})}})
    terms = with_short.property_terms()
    assert terms == sorted(set(terms))  # 중복 없이 정렬
    assert "l" not in terms and all(len(t) >= MIN_TERM_LENGTH for t in terms)  # 짧은 표기는 뺀다
    every = {t for p in with_short.properties.values() for t in p.terms}
    assert set(terms) == {t for t in every if len(t) >= MIN_TERM_LENGTH}
    assert {"길이", "재질"} <= set(BASE.property_terms())


def test_term_functions_do_not_change_snapshot_or_hash() -> None:
    before = (BASE.to_json(), BASE.hash)
    BASE.class_terms(), BASE.property_terms()
    assert (BASE.to_json(), BASE.hash) == before
    assert "class_terms" not in BASE.model_dump() and "property_terms" not in BASE.model_dump()
