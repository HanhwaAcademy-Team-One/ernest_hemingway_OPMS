"""10 register. PRD 10.7절 등록 순서. 2~6은 ProductRepo.register_part가 트랜잭션 하나로, 7(운영 DB 기록)은 여기서 한다.

- 신규 등록: :DedupeLock → 중복 재확인(후보 클래스는 dedupe와 같은 dedupe_class_codes, similarity.score_candidates,
  confirmed면 stale + duplicate_appeared) →
  :Part MERGE(project()로 명세 안 키만) → created_by_review 확인(다르면 part_no_collision, 롤백 뒤 예약 폐기)
- 협력사 품번은 decision.supplier_part_to_write가 정한 것만 저장(트랜잭션 안에서 점유 다시 확인)
- 저장된 값을 다시 읽어 CompiledOntology.validate로 재검증. dry_run이면 여기서 롤백
결과는 register_outcome(committed·dry_run·rolled_back·stale)으로 남긴다. 라우터는 이 값만 본다.
신규 등록이 커밋되면 등록 순서 7과 같은 트랜잭션에서 new_part_event(신규 품번 사건, CR-004 D4)를 남긴다. 연결은 남기지 않는다.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from langgraph.runtime import Runtime

from registry.context import RegistryContext, require, resolve_context
from registry.decision import supplier_part_to_write
from registry.history import register_events
from registry.issues import feedback_message, make_issue
from registry.nodes.dedupe import inferred_props
from registry.ontology.compiled import CompiledOntology
from registry.similarity import dedupe_scope, score_candidates
from registry.state import Issue, PipelineState
from registry.stores.ops_repo import OpsRepo
from registry.stores.product_repo import RegisterRequest, RegisterResult

STAGE = "register"


def build_request(state: PipelineState, ctx: RegistryContext, snapshot: CompiledOntology) -> RegisterRequest:
    settings = require(ctx.settings, "settings")
    class_code = state.get("class_code") or ""
    normalized = state.get("normalized") or {}
    kept, _dropped = snapshot.project(class_code, {k: pv.get("value") for k, pv in normalized.items()})
    values = {k: v for k, v in kept.items() if v is not None}
    concept_props = [s["prop_key"] for s in snapshot.property_specs(class_code) if s["datatype"] == "concept"]
    root = snapshot.family_root(class_code)
    blocking_key = snapshot.blocking_key(class_code, values)
    link_to = (state.get("decision") or {}).get("link_to")
    return RegisterRequest(
        review_id=state["review_id"], doc_id=state["doc_id"], part_no=state["part_no"] or "", class_code=class_code,
        link=bool(link_to), values=values, concept_props=concept_props,
        concepts=[{"prop": k, "code": str(values[k])} for k in concept_props if k in values],
        blocking_key=blocking_key, lock_key=blocking_key or f"family:{root}",
        class_codes=snapshot.dedupe_class_codes(class_code), supplier_part=supplier_part_to_write(state),
        pinned_version=state["ontology_version"], dry_run=ctx.register_mode == "dry_run",
        rescore=lambda candidates: score_candidates(snapshot, class_code, normalized, candidates, cfg=settings.dedupe,
                                                    decimal_places=settings.normalize.decimal_places,
                                                    inferred=inferred_props(state)),
        revalidate=snapshot.validate,
    )


def returned_issue(state: PipelineState, ontology_current: str, result: RegisterResult) -> Issue:
    """롤백·stale 결과를 register 단계 이슈로. ontology_changed만 warning이다(10.7절)."""
    code, data = result.code or "revalidation_failed", result.data
    if code == "ontology_changed":
        message = feedback_message(code, STAGE, before=state["ontology_version"], after=data.get("to") or ontology_current)
    elif code == "duplicate_appeared":
        message = feedback_message(code, part_no=", ".join(d["part_no"] for d in data["duplicates"]))
    elif code == "supplier_part_taken":
        message = feedback_message(code, supplier_part_no=data["supplier_part_no"], part_no=data["part_no"])
    elif code == "part_no_collision":
        message = feedback_message(code, part_no=data["part_no"])
    else:
        message = feedback_message("revalidation_failed", props=", ".join(data.get("props") or []) or "등록 대상")
    return make_issue(STAGE, code, None, message, data=dict(data))


def new_part_scope(state: PipelineState, snapshot: CompiledOntology) -> dict[str, Any] | None:
    """신규 등록이면 new_part_event 값({class_code, family_root, blocking_key, ontology_version}), 연결이면 None(CR-004 D4).
    범위는 dedupe와 같은 similarity.dedupe_scope로, build_request와 같은 project() 뒤 값에서 계산한다(D22).
    그래서 blocking_key는 :Part에 저장하는 RegisterRequest.blocking_key와 같다(테스트가 고정)."""
    if (state.get("decision") or {}).get("link_to"):
        return None
    class_code = state.get("class_code") or ""
    normalized = state.get("normalized") or {}
    kept, _dropped = snapshot.project(class_code, {k: pv.get("value") for k, pv in normalized.items()})
    scope = dedupe_scope(snapshot, class_code, {k: pv for k, pv in normalized.items() if k in kept})
    if scope is None:
        return None
    return {"class_code": class_code, "family_root": scope.family_root, "blocking_key": scope.blocking_key,
            "ontology_version": state["ontology_version"]}


def record_committed(ops: OpsRepo, state: PipelineState, part_no: str, final_values: dict[str, Any],
                     new_part: Mapping[str, Any] | None) -> None:
    """등록 순서 7(+ 신규 등록이면 new_part_event). 재실행해도 같은 결과다(멱등 키). reconcile --apply도 이 함수를 쓴다."""
    ops.record_registration(state["review_id"], part_no, final_values, register_events(state, final_values),
                            new_part=new_part)


def register(state: PipelineState, runtime: Runtime[RegistryContext]) -> dict[str, Any]:
    ctx = resolve_context(runtime)
    products = require(ctx.products, "products")
    ontology = require(ctx.ontology, "ontology")
    snapshot = ontology.load(state["ontology_version"])
    request = build_request(state, ctx, snapshot)
    result = products.register_part(request)
    if result.outcome == "committed":
        record_committed(require(ctx.ops, "ops"), state, request.part_no, result.final_values,
                         new_part_scope(state, snapshot))
        return {"register_outcome": "committed", "status": "registered", "issues_by_stage": {STAGE: []}}
    if result.outcome == "dry_run":
        return {"register_outcome": "dry_run", "issues_by_stage": {STAGE: []}}
    if result.code == "part_no_collision":
        # 다음 승인 때 새 번호를 받게 한다. 이슈 코드가 곧 폐기 사유다(part_no.VOID_PART_NO_COLLISION과 같은 문자열, 테스트가 고정)
        products.void_active_reservation(state["review_id"], result.code)
    issue = returned_issue(state, ontology.current_version(), result)
    return {"register_outcome": result.outcome, "issues_by_stage": {STAGE: [issue]}}
