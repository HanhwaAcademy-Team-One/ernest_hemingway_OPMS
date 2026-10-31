"""09 reserve_part_no. 순서대로 검사하고, 오류가 하나라도 있으면 예약하지 않고 part_no=None을 돌려준다(PRD 7절 1~4).

1 link_to: 품번이 있는가(link_not_found), 계열 안인가·핵심 속성이 같은가(link_conflict, accept_conflicts면 경고).
  사람이 입력한 값은 PartNoFormat.normalize_input(공백 제거·NFKC·대문자)으로 고친 뒤 정확히 일치하는 품번을 찾는다.
  형식 검사로 조회를 막지 않고(다른 형식의 기존 품번도 연결할 수 있게), 없을 때만 형식을 보고 메시지를 나눈다
  (data.format_valid). 0을 채우지 않는다(CR-001 Q14). 형식은 주입된 settings.part_no에서 온다
2 link_to 없이 confirmed 후보가 있으면 duplicate_unresolved(신규 등록 금지, D5)
3 저장할 협력사 품번(decision.supplier_part_to_write)이 다른 품번에 연결돼 있으면 supplier_part_taken
4 신규면 ProductRepo.reserve_part_no(review_id)로 예약하고 운영 DB review_task.reserved_part_no에 사본을 남긴다
이 단계의 이슈는 모두 feedback이다. 재개 때 비워지고 승인을 막지 않는다(D11).
"""

from __future__ import annotations

from typing import Any

from langgraph.runtime import Runtime

from registry.context import RegistryContext, require, resolve_context
from registry.decision import supplier_part_to_write
from registry.issues import feedback_message, make_issue
from registry.ontology.compiled import CompiledOntology
from registry.part_no import PartNoFormat
from registry.similarity import compare
from registry.state import Issue, PipelineState
from registry.stores.product_repo import ProductRepo


def requested_link(decision: dict[str, Any]) -> str | None:
    """재개 값의 link_to를 조회할 품번으로. 입력이 없으면 None(신규 등록)."""
    raw = decision.get("link_to")
    return PartNoFormat.normalize_input(raw) if raw else None


def link_not_found(link_to: str, fmt: PartNoFormat) -> Issue:
    """정확히 일치하는 품번이 없다. 형식이 맞지 않으면 형식 예시를 보인다(format_valid=False)."""
    valid = fmt.matches(link_to)
    message = (feedback_message("link_not_found", part_no=link_to) if valid
               else feedback_message("link_not_found", "bad_format", part_no=link_to, example=fmt.format(1)))
    return make_issue("reserve", "link_not_found", None, message, data={"part_no": link_to, "format_valid": valid})


def check_link(state: PipelineState, snapshot: CompiledOntology, products: ProductRepo, link_to: str,
               accept_conflicts: bool, decimal_places: int, fmt: PartNoFormat) -> list[Issue]:
    part = products.get_part(link_to)
    if part is None:
        return [link_not_found(link_to, fmt)]
    class_code = state.get("class_code") or ""
    root = snapshot.family_root(class_code)
    outside = root is None or part["class_code"] not in snapshot.descendants(root)
    _, conflicts = compare(state.get("normalized") or {}, part["values"], snapshot.key_properties(class_code),
                           decimal_places)
    if not outside and not conflicts:
        return []
    props = sorted(conflicts) + (["클래스 계열"] if outside else [])
    return [make_issue("reserve", "link_conflict", None, feedback_message("link_conflict", part_no=link_to,
                                                                          props=", ".join(props)),
                       level="warning" if accept_conflicts else None,
                       data={"part_no": link_to, "conflicts": conflicts, "outside_family": outside,
                             "accepted": accept_conflicts})]


def reserve_part_no(state: PipelineState, runtime: Runtime[RegistryContext]) -> dict[str, Any]:
    ctx = resolve_context(runtime)
    settings = require(ctx.settings, "settings")
    products = require(ctx.products, "products")
    snapshot = require(ctx.ontology, "ontology").load(state["ontology_version"])
    decision = state.get("decision") or {}
    link_to = requested_link(decision)
    issues: list[Issue] = []
    if link_to is not None:
        issues += check_link(state, snapshot, products, link_to, bool(decision.get("accept_conflicts")),
                             settings.normalize.decimal_places, settings.part_no.to_format())
    else:
        confirmed = [d["part_no"] for d in state.get("duplicates") or [] if d["verdict"] == "confirmed"]
        if confirmed:
            issues.append(make_issue("reserve", "duplicate_unresolved", None,
                                     feedback_message("duplicate_unresolved", part_no=confirmed[0]),
                                     data={"part_nos": confirmed}))
    spw = supplier_part_to_write(state)
    if spw is not None and not any(i["code"] == "link_not_found" for i in issues):
        owner = products.find_by_supplier_part(spw["supplier"], spw["supplier_part_no"])
        if owner is not None and owner != link_to:
            issues.append(make_issue("reserve", "supplier_part_taken", None,
                                     feedback_message("supplier_part_taken", supplier_part_no=spw["supplier_part_no"],
                                                      part_no=owner),
                                     data={"supplier_part_no": spw["supplier_part_no"], "part_no": owner}))
    if any(i["level"] == "error" for i in issues):
        return {"part_no": None, "issues_by_stage": {"reserve": issues}}
    if link_to is not None:
        return {"part_no": link_to, "issues_by_stage": {"reserve": issues}}
    part_no = products.reserve_part_no(state["review_id"])
    require(ctx.ops, "ops").set_reserved_part_no(state["review_id"], part_no)
    return {"part_no": part_no, "issues_by_stage": {"reserve": issues}}
