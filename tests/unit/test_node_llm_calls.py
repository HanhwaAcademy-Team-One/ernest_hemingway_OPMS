"""노드 실행 한 번의 LLM 호출 수(CR-009 G24 ④, 25 S1). 임대 계산 node_budget = llm.request_timeout × retry.max_attempts +
재시도 대기는 '노드 실행 한 번 = LLM 호출 최대 한 번'을 전제한다. gold 사양서 전부를 GoldLLM으로 첫 검토 interrupt까지 돌리며
노드 실행(재시도·재추출 방문 포함)마다 호출 수를 세어 1 이하임을 고정한다. 노드는 node_overrides로 감싼다(운영 코드 분기 없음)."""

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from langchain_core.runnables import Runnable, RunnableLambda
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.runtime import Runtime
from pydantic import BaseModel

from registry.config import load_settings
from registry.context import RegistryContext
from registry.graph import NODES, build_graph
from registry.llm.client import CallBudget
from registry.llm.gold_llm import GoldLLM
from registry.nodes.map_class import MappingFailed
from registry.ontology.source import FileOntologySource
from registry.parsing.base import build_parsers
from registry.service import start_run
from registry.state import PipelineState
from registry.stores.memory_product_repo import InMemoryProductRepo
from registry.stores.ops_repo import SqlOpsRepo
from tests.conftest import TEST_ENV, part_no_format
from tests.gold.conftest import GOLD_DIR, ONTOLOGY_DIR, SEED_DIR, SPEC_DIR, SPECS, load_gold


class Counter:
    """지금 도는 노드 실행의 LLM 호출 수. 노드 실행마다 (노드 이름, 호출 수)를 남긴다."""

    def __init__(self) -> None:
        self.current = 0
        self.visits: list[tuple[str, int]] = []


class CountingLLM:
    """LLM Protocol 구현: with_structured_output(...).invoke 호출을 센 뒤 안쪽(GoldLLM)에 넘긴다."""

    def __init__(self, inner: GoldLLM, counter: Counter) -> None:
        self.inner, self.counter = inner, counter

    def with_structured_output(self, schema: type[BaseModel], **kwargs: Any) -> Runnable[Any, Any]:
        runnable = self.inner.with_structured_output(schema, **kwargs)

        def call(messages: Any, config: Any = None) -> Any:
            self.counter.current += 1
            return runnable.invoke(messages, config)

        return RunnableLambda(call)


def counted(name: str, fn: Callable[..., dict[str, Any]], counter: Counter) -> Callable[..., dict[str, Any]]:
    def node(state: PipelineState, runtime: Runtime[RegistryContext]) -> dict[str, Any]:
        counter.current = 0
        try:
            return fn(state, runtime)
        finally:
            counter.visits.append((name, counter.current))

    return node


@pytest.mark.parametrize("stem", SPECS)
def test_each_node_run_calls_the_llm_at_most_once(stem: str, tmp_path: Path) -> None:
    gold = load_gold(stem)
    counter = Counter()
    gold_llm = GoldLLM.from_file(GOLD_DIR / f"{stem}.llm.json")
    settings = load_settings(environ=TEST_ENV, dotenv_path=None)
    ontology = FileOntologySource(ONTOLOGY_DIR)
    ops = SqlOpsRepo(f"sqlite:///{(tmp_path / 'ops.sqlite').as_posix()}")
    ctx = RegistryContext(settings=settings, ontology=ontology, ops=ops,
                          products=InMemoryProductRepo.from_seed(ontology.compiled, SEED_DIR, fmt=part_no_format()),
                          llm=CountingLLM(gold_llm, counter),
                          llm_budget=CallBudget(settings.llm.max_calls_per_invocation),
                          parsers=build_parsers(settings.upload, settings.split), review_mode="interrupt")
    graph = build_graph({name: counted(name, fn, counter) for name, fn in NODES.items()}).compile(
        checkpointer=InMemorySaver())
    try:
        start_run(graph, ctx, SPEC_DIR / gold["source"], supplier=gold["inputs"]["supplier"],
                  supplier_part_no=gold["inputs"]["supplier_part_no"])
    except MappingFailed:  # 실패로 끝나는 사양서(KAN-119)만 허용한다. 그 노드 실행의 호출 수도 아래에서 센다
        if "failure" not in gold["checkpoints"]["llm"]:
            raise
    finally:
        ops.close()
    assert counter.visits, "노드가 돌지 않았다"
    assert [v for v in counter.visits if v[1] > 1] == []
    assert sum(n for _, n in counter.visits) == len(gold_llm.kwargs)  # 모든 호출이 어느 노드 실행 안에서 세어졌다
