"""gold test 실행 환경(PRD 13.1절). 실제 원본·시드·GoldLLM으로 그래프를 첫 검토 interrupt까지 돌린다.

체크포인트 묶음은 parse(Step 4), llm(Step 5: map_class·extract와 그 단계 이슈), normalize(Step 6: normalize와
normalize·validate 단계 이슈, 재추출 루프), dedupe(Step 7: dedupe와 그 단계 이슈, path·allowed_actions와 최종 정답)다. GOLD_STAGES에 있는 묶음만 검사하고 나머지는 xfail(strict=True).
각 Step은 자기 묶음을 GOLD_STAGES에 추가하는 것으로 끝난다. gold 파일을 고쳐서 통과시키지 않는다.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from registry.config import PROJECT_ROOT, load_settings
from registry.context import RegistryContext
from registry.graph import build_graph
from registry.llm.client import CallBudget
from registry.llm.gold_llm import GoldLLM
from registry.ontology.source import FileOntologySource
from registry.parsing.base import build_parsers
from registry.service import Graph, start_run
from registry.stores.memory_product_repo import InMemoryProductRepo
from registry.stores.ops_repo import SqlOpsRepo
from tests.conftest import TEST_ENV, part_no_format

GOLD_STAGES: list[str] = ["parse", "llm", "normalize", "dedupe"]
BUNDLES = ("parse", "llm", "normalize", "dedupe")

GOLD_DIR = PROJECT_ROOT / "data" / "gold"
SPEC_DIR = PROJECT_ROOT / "data" / "specs"
ONTOLOGY_DIR = PROJECT_ROOT / "ontology"
SEED_DIR = PROJECT_ROOT / "data" / "seed"
GOLD_FILES = sorted(p.name.removesuffix(".json") for p in GOLD_DIR.glob("*.json") if not p.name.endswith(".llm.json"))


def is_multi(stem: str) -> bool:
    """한 문서에 부품이 여럿인 사양서의 gold인가(최상위에 candidates, CR-012 4.9절)."""
    return "candidates" in json.loads((GOLD_DIR / f"{stem}.json").read_text(encoding="utf-8"))


SPECS = [stem for stem in GOLD_FILES if not is_multi(stem)]  # 단일 형식: 사양서 하나 = 정답 하나
MULTI_SPECS = [stem for stem in GOLD_FILES if is_multi(stem)]  # 다중 후보 형식: 후보마다 정답


@dataclass
class GoldRun:
    gold: dict[str, Any]
    llm: GoldLLM
    state: dict[str, Any]
    payload: dict[str, Any] | None
    path: list[str]  # 첫 review까지 실행된 노드 순서


def load_gold(stem: str) -> dict[str, Any]:
    return json.loads((GOLD_DIR / f"{stem}.json").read_text(encoding="utf-8"))


def gold_candidates(stem: str) -> list[dict[str, Any]]:
    """후보별 기대값(정답 필드와 checkpoints를 가진 항목, 후보 번호 순). 단일 형식 사양서는 gold 자신 하나다."""
    gold = load_gold(stem)
    return gold["candidates"] if "candidates" in gold else [gold]


def node_path(graph: Graph, review_id: str) -> list[str]:
    """체크포인트 이력의 next를 시간순으로 읽는다. interrupt에서 멈춘 review도 마지막 next로 나온다."""
    history = list(graph.get_state_history({"configurable": {"thread_id": review_id}}))
    return [snap.next[0] for snap in reversed(history) if snap.next and snap.next[0] != "__start__"]


def run_gold(stem: str, work_dir: Path) -> GoldRun:
    gold = load_gold(stem)
    ontology = FileOntologySource(ONTOLOGY_DIR)
    llm = GoldLLM.from_file(GOLD_DIR / f"{stem}.llm.json")
    settings = load_settings(environ=TEST_ENV, dotenv_path=None)
    ctx = RegistryContext(
        settings=settings,
        ontology=ontology,
        products=InMemoryProductRepo.from_seed(ontology.compiled, SEED_DIR, fmt=part_no_format()),
        ops=SqlOpsRepo(f"sqlite:///{(work_dir / 'ops.sqlite').as_posix()}"),
        llm=llm,
        llm_budget=CallBudget(settings.llm.max_calls_per_invocation),
        parsers=build_parsers(settings.upload),
        review_mode="interrupt",
    )
    graph = build_graph().compile(checkpointer=InMemorySaver())
    inputs = gold["inputs"]
    result = start_run(graph, ctx, SPEC_DIR / gold["source"], supplier=inputs["supplier"],
                       supplier_part_no=inputs["supplier_part_no"])
    return GoldRun(gold=gold, llm=llm, state=result.state, payload=result.payload,
                   path=node_path(graph, result.review_id))


@pytest.fixture(scope="session")
def gold_run(tmp_path_factory: pytest.TempPathFactory) -> Callable[[str], GoldRun]:
    """사양서마다 한 번만 실행해 묶음 테스트가 같은 결과를 본다. 실행 중 예외도 기억해 묶음마다 다시 던진다."""
    cache: dict[str, GoldRun | Exception] = {}

    def get(stem: str) -> GoldRun:
        if stem not in cache:
            try:
                cache[stem] = run_gold(stem, tmp_path_factory.mktemp(stem))
            except Exception as exc:  # noqa: BLE001 - 묶음 테스트마다 같은 실패로 보이게 한다
                cache[stem] = exc
        found = cache[stem]
        if isinstance(found, Exception):
            raise found
        return found

    return get
