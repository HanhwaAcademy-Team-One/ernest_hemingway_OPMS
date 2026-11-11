"""gold test 실행 환경(PRD 13.1절). 실제 원본·시드·GoldLLM으로 그래프를 첫 검토 interrupt까지 돌린다.

체크포인트 묶음은 parse(Step 4), llm(Step 5: map_class·extract와 그 단계 이슈), normalize(Step 6: normalize와
normalize·validate 단계 이슈, 재추출 루프), dedupe(Step 7: dedupe와 그 단계 이슈, path·allowed_actions와 최종 정답)다. GOLD_STAGES에 있는 묶음만 검사하고 나머지는 xfail(strict=True).
각 Step은 자기 묶음을 GOLD_STAGES에 추가하는 것으로 끝난다. gold 파일을 고쳐서 통과시키지 않는다.

여러 부품 사양서(CR-012 4.9절)는 문서 단위 plan 묶음(분할안)을 더한다. run_gold_multi가 서비스의 길 그대로 돈다:
start_run(후보 1)이 분할 확인 대기로 끝나면 분할안을 읽어 두고, 이대로 나누기(confirm_split)로 확인한 뒤, 같은 문서의 검토 건을
후보 번호 순으로 start_document해 후보마다 GoldRun을 만든다(후보마다 그 후보의 GoldLLM).
"""

from __future__ import annotations

import dataclasses
import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from registry.config import PROJECT_ROOT, load_settings
from registry.context import RegistryContext, require
from registry.graph import build_graph
from registry.ids import new_ulid
from registry.llm.client import CallBudget
from registry.llm.gold_llm import GoldLLM, is_multi_candidate, is_multi_candidate_file
from registry.ontology.source import FileOntologySource
from registry.parsing.base import build_parsers
from registry.service import Graph, RunResult, confirm_split, start_document, start_run
from registry.split import DocPlan, SplitDecision, SplitProposal
from registry.stores.memory_product_repo import InMemoryProductRepo
from registry.stores.ops_repo import SqlOpsRepo
from tests.conftest import TEST_ENV, part_no_format, with_auto_confirm

GOLD_STAGES: list[str] = ["parse", "llm", "normalize", "dedupe", "plan"]
BUNDLES = ("parse", "llm", "normalize", "dedupe")  # 후보(또는 사양서)의 checkpoints 묶음
PLAN_BUNDLE = "plan"  # 문서 단위 묶음: gold 최상위 plan(분할안)과 실제 분할안(CR-012 4.9절)

GOLD_DIR = PROJECT_ROOT / "data" / "gold"
SPEC_DIR = PROJECT_ROOT / "data" / "specs"
ONTOLOGY_DIR = PROJECT_ROOT / "ontology"
SEED_DIR = PROJECT_ROOT / "data" / "seed"
GOLD_FILES = sorted(p.name.removesuffix(".json") for p in GOLD_DIR.glob("*.json") if not p.name.endswith(".llm.json"))


def is_multi(stem: str) -> bool:
    """한 문서에 부품이 여럿인 사양서의 gold인가(최상위에 candidates, CR-012 4.9절)."""
    return is_multi_candidate_file(GOLD_DIR / f"{stem}.json")


SPECS = [stem for stem in GOLD_FILES if not is_multi(stem)]  # 단일 형식: 사양서 하나 = 정답 하나
MULTI_SPECS = [stem for stem in GOLD_FILES if is_multi(stem)]  # 다중 후보 형식: 후보마다 정답


def _fails(stem: str) -> bool:
    return "failure" in json.loads((GOLD_DIR / f"{stem}.json").read_text(encoding="utf-8"))["checkpoints"]["llm"]


FAILING_SPECS = [stem for stem in SPECS if _fails(stem)]  # 사양서가 아니라 map_class에서 실패로 끝나는 사양서(KAN-119)
REVIEW_SPECS = [stem for stem in SPECS if stem not in FAILING_SPECS]  # 첫 검토까지 가는 단일 형식 사양서(부하·시연 흐름이 쓴다)


@dataclass
class GoldRun:
    gold: dict[str, Any]  # 단일 형식 사양서는 gold 자신, 여러 부품 사양서는 그 후보의 항목
    llm: GoldLLM
    state: dict[str, Any]
    payload: dict[str, Any] | None
    path: list[str]  # 첫 review까지 실행된 노드 순서
    candidate_no: int | None = None  # 여러 부품 사양서의 후보 번호
    plan_pending: bool = False  # 이 시작이 분할 확인 대기로 끝났다(그래프를 돌린 GoldRun은 늘 False여야 한다)
    failure: Exception | None = None  # 실패로 끝나는 사양서(gold에 failure 체크포인트, KAN-119)의 실행이 올린 예외. payload는 None이다
    task_status: str | None = None  # 실패한 실행의 검토 건 상태(운영 DB)
    failed_reason: str | None = None  # 같은 검토 건의 실패 이유(운영 DB)


@dataclass
class MultiGoldRun:
    """여러 부품 사양서 하나의 실행. 분할안(확인 전)·확정 계획·후보별 GoldRun과, 서비스 계층 시나리오가 이어 쓰는 ctx·graph."""

    gold: dict[str, Any]
    ctx: RegistryContext  # llm은 마지막으로 시작한 후보의 것이다. 승인·연결은 LLM을 부르지 않는다
    graph: Graph
    doc_id: str
    first: RunResult  # start_run(후보 1)의 결과. 분할 확인 대기여야 한다
    tasks_before_confirm: int  # 확인 전 문서의 검토 건 수(형제가 없어야 한다)
    thread_before_confirm: bool  # 확인 전 후보 1의 체크포인트 이력이 있나(그래프를 돌리지 않았어야 한다)
    proposal: SplitProposal  # 운영 DB에 기록된 분할안(확인 전)
    plan: DocPlan  # 이대로 나누기로 확정한 계획
    runs: list[GoldRun]  # 후보 번호 순

    def run_of(self, candidate_no: int) -> GoldRun:
        return self.runs[candidate_no - 1]

    def review_id_of(self, candidate_no: int) -> str:
        return str(self.run_of(candidate_no).state["review_id"])


def load_gold(stem: str) -> dict[str, Any]:
    return json.loads((GOLD_DIR / f"{stem}.json").read_text(encoding="utf-8"))


def gold_candidates(stem: str) -> list[dict[str, Any]]:
    """후보별 기대값(정답 필드와 checkpoints를 가진 항목, 후보 번호 순). 단일 형식 사양서는 gold 자신 하나다."""
    gold = load_gold(stem)
    return gold["candidates"] if is_multi_candidate(gold) else [gold]


def node_path(graph: Graph, review_id: str) -> list[str]:
    """체크포인트 이력의 next를 시간순으로 읽는다. interrupt에서 멈춘 review도 마지막 next로 나온다."""
    history = list(graph.get_state_history({"configurable": {"thread_id": review_id}}))
    return [snap.next[0] for snap in reversed(history) if snap.next and snap.next[0] != "__start__"]


def has_thread(graph: Graph, review_id: str) -> bool:
    return graph.get_state({"configurable": {"thread_id": review_id}}).created_at is not None


def gold_context(work_dir: Path, llm: GoldLLM) -> RegistryContext:
    """실제 온톨로지 원본·시드·파일 SQLite 운영 DB(work_dir)·GoldLLM의 context. gold 실행과 등록 시나리오가 함께 쓴다."""
    ontology = FileOntologySource(ONTOLOGY_DIR)
    # 자동 확정은 끈다: run_gold_multi는 분할 확인 대기 → 분할안 읽기 → 확인(수동 경로)을 그대로 검증한다(11/09)
    settings = with_auto_confirm(load_settings(environ=TEST_ENV, dotenv_path=None), enabled=False)
    return RegistryContext(
        settings=settings,
        ontology=ontology,
        products=InMemoryProductRepo.from_seed(ontology.compiled, SEED_DIR, fmt=part_no_format()),
        ops=SqlOpsRepo(f"sqlite:///{(work_dir / 'ops.sqlite').as_posix()}"),
        llm=llm,
        llm_budget=CallBudget(settings.llm.max_calls_per_invocation),
        parsers=build_parsers(settings.upload, settings.split),
        review_mode="interrupt",
    )


def gold_graph() -> Graph:
    return build_graph().compile(checkpointer=InMemorySaver())


def run_gold(stem: str, work_dir: Path) -> GoldRun:
    gold = load_gold(stem)
    llm = GoldLLM.from_file(GOLD_DIR / f"{stem}.llm.json")
    ctx = gold_context(work_dir, llm)
    graph = gold_graph()
    inputs = gold["inputs"]
    review_id = new_ulid()
    try:
        result = start_run(graph, ctx, SPEC_DIR / gold["source"], supplier=inputs["supplier"],
                           supplier_part_no=inputs["supplier_part_no"], review_id=review_id)
    except Exception as exc:
        if "failure" not in gold["checkpoints"]["llm"]:  # 실패를 기대하지 않는 사양서의 예외는 그대로 올린다
            raise
        task = require(ctx.ops, "ops").get_review_task(review_id)
        state = graph.get_state({"configurable": {"thread_id": review_id}}).values  # 실패 전까지 합쳐진 State
        return GoldRun(gold=gold, llm=llm, state=dict(state), payload=None, path=node_path(graph, review_id), failure=exc,
                       task_status=task["status"] if task else None, failed_reason=task["failed_reason"] if task else None)
    return GoldRun(gold=gold, llm=llm, state=result.state, payload=result.payload,
                   path=node_path(graph, result.review_id), plan_pending=result.plan_pending)


def run_gold_multi(stem: str, work_dir: Path, **ctx_changes: Any) -> MultiGoldRun:
    """여러 부품 사양서를 서비스의 길 그대로 첫 검토까지 돌린다(CR-012 4.9절). 후보 1의 start_run은 분할 확인 대기로 끝나야 한다
    (아니면 AssertionError). 분할안은 확인 전에 운영 DB에서 읽고, 확인은 '이대로 나누기'다.
    ctx_changes는 context의 저장소를 바꿔 끼운다(Neo4j 시나리오가 ontology·products를 준다)."""
    gold = load_gold(stem)
    llm_path, inputs = GOLD_DIR / f"{stem}.llm.json", gold["inputs"]
    ctx = dataclasses.replace(gold_context(work_dir, GoldLLM.from_file(llm_path, 1)), **ctx_changes)
    graph, ops = gold_graph(), ctx.ops
    assert ops is not None
    first = start_run(graph, ctx, SPEC_DIR / gold["source"], supplier=inputs["supplier"],
                      supplier_part_no=inputs["supplier_part_no"])
    assert first.plan_pending and first.status == "uploaded", f"{stem}: 분할 확인 대기로 끝나야 한다({first.status})"
    task = ops.get_review_task(first.review_id)
    assert task is not None
    stored = ops.doc_plan(task["doc_id"])
    assert stored is not None and stored["plan_proposal"], f"{stem}: 분할안이 기록되지 않았다"
    proposal = SplitProposal.from_dict(stored["plan_proposal"])
    tasks_before, thread_before = len(ops.tasks_of_doc(task["doc_id"])), has_thread(graph, first.review_id)
    plan = confirm_split(ctx, task["doc_id"], SplitDecision(action="split"), decided_by="gold")
    runs: list[GoldRun] = []
    for sibling in ops.tasks_of_doc(task["doc_id"]):  # 후보 번호 순(후보 1 포함)
        number = sibling["candidate_no"]
        llm = GoldLLM.from_file(llm_path, number)
        ctx = dataclasses.replace(ctx, llm=llm)  # CallBudget은 run_id 단위라 공유해도 된다
        result = start_document(graph, ctx, sibling["review_id"])
        runs.append(GoldRun(gold=gold_candidates(stem)[number - 1], llm=llm, state=result.state, payload=result.payload,
                            path=node_path(graph, result.review_id), candidate_no=number, plan_pending=result.plan_pending))
    return MultiGoldRun(gold=gold, ctx=ctx, graph=graph, doc_id=task["doc_id"], first=first, tasks_before_confirm=tasks_before,
                        thread_before_confirm=thread_before, proposal=proposal, plan=plan, runs=runs)


@pytest.fixture(scope="session")
def gold_multi_run(tmp_path_factory: pytest.TempPathFactory) -> Callable[[str], MultiGoldRun]:
    """여러 부품 사양서마다 한 번만 실행해 묶음 테스트가 같은 결과를 본다. 실행 중 예외도 기억해 묶음마다 다시 던진다."""
    cache: dict[str, MultiGoldRun | Exception] = {}

    def get(stem: str) -> MultiGoldRun:
        if stem not in cache:
            try:
                cache[stem] = run_gold_multi(stem, tmp_path_factory.mktemp(stem))
            except Exception as exc:  # noqa: BLE001 - 묶음 테스트마다 같은 실패로 보이게 한다
                cache[stem] = exc
        found = cache[stem]
        if isinstance(found, Exception):
            raise found
        return found

    return get


@pytest.fixture(scope="session")
def gold_run(tmp_path_factory: pytest.TempPathFactory,
             gold_multi_run: Callable[[str], MultiGoldRun]) -> Callable[..., GoldRun]:
    """사양서마다 한 번만 실행해 묶음 테스트가 같은 결과를 본다. 실행 중 예외도 기억해 묶음마다 다시 던진다.
    여러 부품 사양서는 candidate_no로 후보의 GoldRun을 고른다(실행은 사양서 하나에 한 번)."""
    cache: dict[str, GoldRun | Exception] = {}

    def get(stem: str, candidate_no: int | None = None) -> GoldRun:
        if candidate_no is not None:
            return gold_multi_run(stem).run_of(candidate_no)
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
