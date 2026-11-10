"""평가 target(PRD 12절 '실험 실행', Step 9).

호출마다 새 임시 SQLite 운영 DB(기본) 또는 같이 쓰는 평가 PostgreSQL 운영 DB(run_eval.py --ops-db eval, CR-009 G32)와
새 review_id(ULID)로 그래프를 review_mode="auto", register_mode="dry_run"으로 끝까지 돌린다.
stream_mode=["updates", "values"]로 받아, review 노드의 update가 처음 나타나기 직전의 values(전체 State)를 '첫 검토 시점' 값으로 쓴다.
updates는 그 단계의 변화분만 주므로 첫 검토 시점의 전체 값(blocks, normalized …)은 values에서만 얻는다.
체크포인터는 어느 쪽이든 InMemorySaver다(평가 thread는 버린다). 평가 PostgreSQL에서는 target끼리 행이 한 DB에 쌓이지만
review_id가 ULID라 서로 섞이지 않고, 다음 registry eval prepare가 비운다.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from langgraph.checkpoint.memory import InMemorySaver

from registry import dburl, service
from registry.config import PROJECT_ROOT, Settings
from registry.context import RegistryContext, require
from registry.graph import build_graph
from registry.ids import new_ulid
from registry.lifecycle import active_issues
from registry.llm.client import LLM, CallBudget
from registry.ontology.source import OntologySource
from registry.parsing.base import build_parsers
from registry.stores.ops_repo import OpsRepo, SqlOpsRepo
from registry.stores.product_repo import ProductRepo

from eval.usage import UsageRecorder, cost_usd


@dataclass(frozen=True)
class TargetDeps:
    settings: Settings
    ontology: OntologySource
    products: Callable[[], ProductRepo]  # 호출마다 부른다(평가는 같은 Neo4j 저장소, 테스트는 호출마다 새 메모리 저장소)
    llm: Callable[[Mapping[str, Any]], LLM]  # inputs를 받아 모델을 돌려준다(평가는 같은 모델, 테스트는 사양서별 고정 출력)
    work_dir: Path  # 임시 운영 DB 파일을 만드는 곳
    shared_ops: SqlOpsRepo | None = None  # 평가 PostgreSQL(--ops-db eval). None이면 호출마다 임시 SQLite(기본, 지금 그대로)
    node_overrides: Mapping[str, Callable[..., dict[str, Any]]] = field(default_factory=dict)  # KAN-113 구성(eval/modes.py)


def issue_codes(state: Mapping[str, Any]) -> list[str]:
    return sorted(f"{i['code']}:{i['prop_key'] or '-'}" for i in active_issues(state))  # type: ignore[arg-type]


def scan_stream(stream: Iterable[tuple[str, Any]]) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any] | None]:
    """(첫 검토 직전의 전체 State, 마지막 전체 State, 첫 검토의 결정). review가 한 번도 돌지 않았으면 앞의 둘은 마지막 값, 결정은 None.

    첫 검토의 결정(auto_decide의 approve·auto_hold)은 KAN-113의 사람 검토 비율·잘못 자동 통과에 쓴다.
    """
    first: dict[str, Any] | None = None
    decision: dict[str, Any] | None = None
    last: dict[str, Any] = {}
    for mode, chunk in stream:
        if mode == "values":
            last = dict(chunk)
        elif mode == "updates" and first is None and "review" in chunk:
            first = dict(last)
            update = chunk["review"] if isinstance(chunk["review"], Mapping) else {}
            decision = update.get("decision")
    return (first if first is not None else last), last, decision


def first_review_values(stream: Iterable[tuple[str, Any]]) -> tuple[dict[str, Any], dict[str, Any]]:
    """(첫 검토 직전의 전체 State, 마지막 전체 State). review가 한 번도 돌지 않았으면(파싱 실패 등) 둘 다 마지막 값."""
    first, last, _ = scan_stream(stream)
    return first, last


def outputs_of(first: Mapping[str, Any], final: Mapping[str, Any],
               decision: Mapping[str, Any] | None = None) -> dict[str, Any]:
    duplicates = first.get("duplicates") or []
    return {
        "class_code": first.get("class_code"),
        "props": {k: v["value"] for k, v in (first.get("normalized") or {}).items()},
        "issue_codes": issue_codes(first),
        "duplicate_of": duplicates[0]["part_no"] if duplicates else None,
        "duplicate_verdict": duplicates[0]["verdict"] if duplicates else None,
        "status": final.get("status"),
        "auto_action": (decision or {}).get("action"),  # 첫 검토의 auto_decide 결과(approve·auto_hold), 검토 전 실패면 None
    }


def _ops_for_call(deps: TargetDeps) -> tuple[OpsRepo, str, SqlOpsRepo | None]:
    """(이번 호출의 운영 DB, 결과에 남길 위치, 호출 끝에 닫을 저장소). 같이 쓰는 저장소는 닫지 않는다(run_eval이 닫는다)."""
    if deps.shared_ops is not None:
        return deps.shared_ops, dburl.shown(deps.shared_ops.url), None
    ops_db = deps.work_dir / f"ops-{new_ulid()}.sqlite"
    ops = SqlOpsRepo(f"sqlite:///{ops_db.as_posix()}")
    return ops, str(ops_db), ops


def run_measured(inputs: Mapping[str, Any], deps: TargetDeps) -> dict[str, Any]:
    """run_target에 KAN-113 사용량(처리 시간 latency_s, LLM 응답 수, 토큰, 비용)을 더한다. run_eval이 쓴다.

    처리 시간은 사양서 1건을 처리한 전체 시간(운영 DB 준비·파싱 포함)이다. LangSmith 화면의 Latency는 target 실행 시간이라 비슷하다.
    """
    started = time.perf_counter()
    usage = UsageRecorder()
    out = run_target(inputs, deps, callbacks=[usage])
    spent = usage.summary()
    return {**out, "latency_s": round(time.perf_counter() - started, 3), **spent,
            "cost_usd": cost_usd(deps.settings.LLM_MODEL, spent)}


def run_target(inputs: Mapping[str, Any], deps: TargetDeps, callbacks: list[Any] | None = None) -> dict[str, Any]:
    settings = deps.settings
    ops, ops_db, owned = _ops_for_call(deps)
    ctx = RegistryContext(
        ontology=deps.ontology, products=deps.products(), ops=ops,
        parsers=build_parsers(settings.upload, settings.split), llm=deps.llm(inputs),
        llm_budget=CallBudget(settings.llm.max_calls_per_invocation), settings=settings,
        review_mode="auto", register_mode="dry_run",
    )
    graph = build_graph(node_overrides=deps.node_overrides).compile(checkpointer=InMemorySaver())
    source = PROJECT_ROOT / str(inputs["source_path"])
    # prepare_run은 문서 계획(분할 확인)을 지나지 않는다: 평가 데이터셋에는 다중 후보 문서가 없다(CR-012 4.9절)
    review_id, graph_input = service.prepare_run(graph, ctx, source, supplier=inputs.get("supplier"),
                                                 supplier_part_no=inputs.get("supplier_part_no"))
    task = require(ctx.ops, "ops").get_review_task(review_id)
    assert task is not None
    config = service.run_config(ctx, task, inputs.get("supplier"), require(ctx.ontology, "ontology").current_version())
    if callbacks:
        config["callbacks"] = list(callbacks)  # 노드 안의 LLM 호출까지 전해진다(run_measured의 토큰 집계)
    try:
        stream = graph.stream(graph_input, config, context=ctx, stream_mode=["updates", "values"])
        first, final, decision = scan_stream(stream)
    finally:
        if owned is not None:
            owned.engine.dispose()  # 임시 SQLite 파일을 닫는다(Windows는 열린 파일을 지우지 못한다)
    return {**outputs_of(first, final, decision), "review_id": review_id, "ops_db": ops_db}
