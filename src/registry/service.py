"""run·resume·retry 본체와 review_payload 기록(PRD 10.7절). CLI가 쓰고, Step 10에서 웹 API의 실행기도 같이 쓴다.

그래프가 interrupt에서 멈추면 payload를 운영 DB에 남긴다. review 노드는 interrupt 앞에 쓰지 않으므로 이 일은 여기서 한다.
"""

from __future__ import annotations

import hashlib
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from langchain_core.runnables import RunnableConfig
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command

from registry.contracts import ReviewDecisionIn
from registry.context import RegistryContext, require
from registry.ids import new_ulid
from registry.llm.client import prompt_hashes, prompt_versions
from registry.stores.ops_repo import OpsRepo, ReviewTaskRecord

Graph = CompiledStateGraph[Any, Any, Any, Any]


class RunAlreadyStarted(RuntimeError):
    """시작 가드: 체크포인터에 같은 thread가 이미 있다."""


class ReviewNotFound(LookupError):
    pass


@dataclass(frozen=True)
class RunResult:
    review_id: str
    review_no: str
    status: str
    payload: dict[str, Any] | None  # interrupt에서 멈췄으면 그 payload
    state: dict[str, Any]


def _thread(review_id: str) -> RunnableConfig:
    return {"configurable": {"thread_id": review_id}}


def run_config(ctx: RegistryContext, task: ReviewTaskRecord, supplier: str | None,
               ontology_version: str | None) -> RunnableConfig:
    """PRD 12절. resume은 별도 trace가 되므로 metadata.thread_id로 LangSmith Threads에서 한 검토 건을 모아 본다.

    run_id는 실행(최초 실행·재개·이어 실행) 한 번마다 새로 만든다. 노드가 LLM 호출 상한을 이 단위로 센다."""
    settings = require(ctx.settings, "settings")
    return {
        **_thread(task["review_id"]),
        "run_id": uuid.uuid4(),
        "run_name": f"registry:{task['doc_no']}",
        "tags": [settings.APP_ENV],
        "metadata": {
            "thread_id": task["review_id"], "review_no": task["review_no"], "doc_id": task["doc_id"],
            "supplier": supplier, "model": settings.LLM_MODEL, "prompt_versions": prompt_versions(),
            "prompt_hashes": prompt_hashes(),
            "ontology_version": ontology_version,
        },
    }


def langsmith_thread(ctx: RegistryContext, review_id: str) -> str:
    """LangSmith에서 이 검토 건을 찾는 위치: 프로젝트의 Threads 화면에서 metadata thread_id = review_id.
    조직·프로젝트 id를 몰라 URL은 만들지 않는다(네트워크 없이 기록한다)."""
    return f"{require(ctx.settings, 'settings').LANGSMITH_PROJECT}/threads/{review_id}"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _task(ops: OpsRepo, review_id: str) -> ReviewTaskRecord:
    task = ops.get_review_task(review_id)
    if task is None:
        raise ReviewNotFound(review_id)
    return task


def _drive(graph: Graph, ctx: RegistryContext, review_id: str, graph_input: Any) -> RunResult:
    ops = require(ctx.ops, "ops")
    task = _task(ops, review_id)
    known = {**(graph_input if isinstance(graph_input, dict) else {}), **graph.get_state(_thread(review_id)).values}
    version = known.get("ontology_version") or require(ctx.ontology, "ontology").current_version()
    config = run_config(ctx, task, known.get("supplier"), version)
    try:
        out = graph.invoke(graph_input, config, context=ctx)
    except Exception as exc:
        ops.update_review_task(review_id, status="failed", failed_reason=f"{type(exc).__name__}: {exc}")
        raise
    values = dict(graph.get_state(_thread(review_id)).values)
    interrupts = out.get("__interrupt__") or ()
    payload = dict(interrupts[0].value) if interrupts else None
    if payload is not None:
        ops.record_payload(review_id, payload["review_round"], payload)
    status = values.get("status", task["status"])
    ops.update_review_task(review_id, status=status, review_round=values.get("review_round", 0),
                           class_code=values.get("class_code"), ontology_version=values.get("ontology_version"),
                           part_no=values.get("part_no") if status == "registered" else None, failed_reason=None)
    return RunResult(review_id=review_id, review_no=task["review_no"], status=status, payload=payload, state=values)


def start_run(graph: Graph, ctx: RegistryContext, source_path: str | Path, *, supplier: str | None = None,
              supplier_part_no: str | None = None, review_id: str | None = None) -> RunResult:
    """review_id·doc_id(ULID)와 표시 번호를 발급하고 source_doc·review_task(processing)를 기록한 뒤 그래프를 시작한다."""
    review_id, graph_input = prepare_run(graph, ctx, source_path, supplier=supplier, supplier_part_no=supplier_part_no,
                                         review_id=review_id)
    return _drive(graph, ctx, review_id, graph_input)


def prepare_run(graph: Graph, ctx: RegistryContext, source_path: str | Path, *, supplier: str | None = None,
                supplier_part_no: str | None = None, review_id: str | None = None) -> tuple[str, dict[str, Any]]:
    """start_run의 앞부분(시작 가드, id 발급, source_doc·review_task 기록). 그래프 입력을 돌려준다(평가 target도 쓴다)."""
    if graph.checkpointer is None:
        raise RuntimeError("체크포인터 없이 compile한 그래프로는 실행하지 않는다")
    review_id = review_id or new_ulid()
    if graph.checkpointer.get_tuple(_thread(review_id)) is not None:
        raise RunAlreadyStarted(f"체크포인터에 thread {review_id}가 이미 있다")
    ops = require(ctx.ops, "ops")
    path = Path(source_path)
    doc_id = new_ulid()
    doc_no = ops.next_display_no("doc")
    review_no = ops.next_display_no("rv")
    ops.add_source_doc(doc_id=doc_id, doc_no=doc_no, filename=path.name, path=str(path), sha256=_sha256(path),
                       size_bytes=path.stat().st_size, supplier=supplier)
    ops.create_review_task(review_id=review_id, review_no=review_no, doc_id=doc_id, status="processing")
    ops.update_review_task(review_id, langsmith_thread=langsmith_thread(ctx, review_id))
    graph_input = {"review_id": review_id, "doc_id": doc_id, "source_path": str(path), "supplier": supplier,
                   "supplier_part_no": supplier_part_no, "status": "processing", "review_round": 0, "retry_count": 0}
    return review_id, graph_input


def resolve(ctx: RegistryContext, review_id_or_no: str) -> str:
    review_id = require(ctx.ops, "ops").resolve_review_id(review_id_or_no)
    if review_id is None:
        raise ReviewNotFound(review_id_or_no)
    return review_id


def resume_run(graph: Graph, ctx: RegistryContext, review_id_or_no: str, decision: Mapping[str, Any]) -> RunResult:
    """재개 값은 계약(ReviewDecisionIn) 형식으로 먼저 거른다. 라운드·허용 조치 검사는 그래프(apply_decision)가 한다."""
    ReviewDecisionIn.model_validate(decision)
    return _drive(graph, ctx, resolve(ctx, review_id_or_no), Command(resume=dict(decision)))


def retry_run(graph: Graph, ctx: RegistryContext, review_id_or_no: str) -> RunResult:
    """같은 thread를 입력 없이 다시 실행해 실패한 노드부터 잇는다."""
    return _drive(graph, ctx, resolve(ctx, review_id_or_no), None)


@dataclass(frozen=True)
class ReconcileReport:
    mismatched: list[dict[str, Any]]  # Neo4j에는 등록됐는데 운영 DB 검토 건이 registered가 아님(등록 순서 7 누락)
    unknown: list[dict[str, Any]]  # 이 운영 DB에 검토 건이 없음(운영 DB를 새로 만들었거나 다른 DB의 건)
    applied: list[str]  # --apply로 7을 다시 기록한 review_id


def reconcile(graph: Graph, ctx: RegistryContext, *, apply: bool = False) -> ReconcileReport:
    """created_by_review가 있는 :Part와 운영 DB를 맞춰 본다(PRD 11절). --apply면 등록 순서 7을 다시 기록한다(멱등)."""
    from registry.nodes.register import record_committed

    ops, products = require(ctx.ops, "ops"), require(ctx.products, "products")
    mismatched, unknown, applied = [], [], []
    for row in products.parts_created_by_review():
        task = ops.get_review_task(row["review_id"])
        if task is None:
            unknown.append(dict(row))
            continue
        if task["status"] == "registered" and task["part_no"] == row["part_no"]:
            continue
        mismatched.append({**row, "status": task["status"], "review_no": task["review_no"]})
        state = graph.get_state(_thread(row["review_id"])).values if apply else None
        part = products.get_part(row["part_no"]) if apply else None
        if state and part:
            record_committed(ops, state, row["part_no"], dict(part["values"]))
            applied.append(row["review_id"])
    return ReconcileReport(mismatched=mismatched, unknown=unknown, applied=applied)
