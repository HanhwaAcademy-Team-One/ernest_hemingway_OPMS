"""06 dedupe. 이름이 아니라 정규화된 핵심 속성으로 기존 품번과의 중복·유사를 찾는다(PRD 7절 '유사도' 1~8, Step 7).

1 협력사 품번(입력값, 없으면 문서에서 읽은 값)이 supplier의 :SupplierPart로 연결돼 있으면 그 품번이 confirmed(점수 1.0)
  입력과 문서 값이 다르면 입력값을 쓰고 supplier_part_mismatch, supplier가 없으면 조회하지 않고 supplier_unknown
2~5 없으면 고정 버전 스냅샷의 family_root·하위 클래스·blocking_key(similarity.dedupe_scope, CR-004 D22)로 후보를 조회하고
  similarity.score_candidates로 판정
6 confirmed가 있으면 duplicate_confirmed  8 후보마다 조회 때 읽은 핵심 속성값을 part_values로 남긴다
9 문서에서 읽은 협력사(업로드에서 협력사를 지정하지 않았고 단가가 있을 때)가 마스터에 없으면 supplier_unmatched(warning, 단가를 저장하지 않는다).
  마스터는 ProductRepo.list_suppliers로 읽고, 이름 대조는 quote_rules.match_supplier(코드나 이름이 하나로 일치할 때만)
현재 Neo4j의 클래스 계층은 보지 않는다(원칙 3). 점수 계산은 similarity.py(register가 같은 함수로 다시 판정한다).
"""

from __future__ import annotations

from typing import Any

from langgraph.runtime import Runtime

from registry.context import RegistryContext, require, resolve_context
from registry.issues import make_issue
from registry.ontology.compiled import CompiledOntology
from registry.ontology.terms import normalize_part_no, supplier_part_no_or_none
from registry.quote_rules import has_price, match_supplier
from registry.similarity import candidate, dedupe_scope, score_candidates
from registry.state import DupCandidate, Issue, PipelineState, PropValue
from registry.stores.product_repo import ProductRepo

RESUBMIT = "입력값이 틀렸으면 반려 후 다시 업로드해 주세요"


def supplier_part(state: PipelineState) -> tuple[str | None, str | None, list[Issue]]:
    """(쓸 협력사 품번, 출처 input·document, 이슈)."""
    given = supplier_part_no_or_none(state.get("supplier_part_no"))
    doc = supplier_part_no_or_none((state.get("doc_supplier_part_no") or {}).get("value"))
    issues: list[Issue] = []
    if given and doc and normalize_part_no(given) != normalize_part_no(doc):
        issues.append(make_issue("dedupe", "supplier_part_mismatch", None,
                                 f"입력한 협력사 품번 {given}과(와) 문서의 협력사 품번 {doc}이(가) 다릅니다. "
                                 f"입력값으로 찾았습니다. {RESUBMIT}", data={"input": given, "document": doc}))
    if given:
        return given, "input", issues
    return (doc, "document", issues) if doc else (None, None, issues)


def inferred_props(state: PipelineState) -> set[str]:
    return {i["prop_key"] for i in (state.get("issues_by_stage") or {}).get("normalize", [])
            if i["code"] == "inferred" and i["prop_key"]}


def supplier_unmatched(state: PipelineState, products: ProductRepo) -> list[Issue]:
    """문서에서 읽은 협력사가 마스터에 없다. 협력사 코드가 입력으로 정해져 있거나 저장할 단가가 없으면 보지 않는다."""
    name = (state.get("doc_supplier") or {}).get("value")
    if state.get("supplier") or not name or not has_price(state.get("quote")):
        return []
    if match_supplier(name, products.list_suppliers()) is not None:
        return []
    return [make_issue("dedupe", "supplier_unmatched", None,
                       f"문서의 협력사 '{name}'이(가) 협력사 마스터에 없어 단가를 저장하지 않습니다. 협력사를 등록한 뒤 중복을 다시 확인하거나, "
                       "업로드에서 협력사를 지정해 주세요", data={"supplier": name})]


def by_supplier_part(snapshot: CompiledOntology, class_code: str, values: dict[str, PropValue], part: dict[str, Any],
                     source: str, decimal_places: int) -> DupCandidate:
    """협력사 품번으로 찾은 품번은 점수 1.0 confirmed(클래스가 달라도 제한하지 않는다). 비교표(matched·conflicts)는 핵심 속성으로 보인다."""
    matched, conflicts, part_values = candidate(part, values, snapshot.key_properties(class_code), decimal_places)
    return {"part_no": part["part_no"], "class_code": part["class_code"], "score": 1.0, "verdict": "confirmed",
            "capped": False, "class_capped": False, "via": "supplier_part_no", "supplier_part_source": source, "matched": matched, "conflicts": conflicts, "part_values": part_values}


def dedupe(state: PipelineState, runtime: Runtime[RegistryContext]) -> dict[str, Any]:
    ctx = resolve_context(runtime)
    settings = require(ctx.settings, "settings")
    products = require(ctx.products, "products")
    snapshot = require(ctx.ontology, "ontology").load(state["ontology_version"])
    class_code = state.get("class_code")
    values = state.get("normalized") or {}
    spn, source, issues = supplier_part(state)
    supplier = state.get("supplier")
    duplicates: list[DupCandidate] = []
    if spn and not supplier:
        issues.append(make_issue("dedupe", "supplier_unknown", None,
                                 f"협력사 품번 {spn}은(는) 있으나 협력사가 없어 협력사 품번으로 찾지 않았습니다. {RESUBMIT}",
                                 data={"supplier_part_no": spn}))
    elif spn and supplier and class_code and (found := products.find_by_supplier_part(supplier, spn)):
        part = products.get_part(found)
        if part is not None:
            duplicates = [by_supplier_part(snapshot, class_code, values, part, source or "input",
                                           settings.normalize.decimal_places)]
    if not duplicates and class_code and (scope := dedupe_scope(snapshot, class_code, values)):
        found_parts = products.find_candidates(snapshot.descendants(scope.family_root), scope.blocking_key)
        duplicates = score_candidates(snapshot, class_code, values, found_parts, cfg=settings.dedupe,
                                      decimal_places=settings.normalize.decimal_places, inferred=inferred_props(state))
    issues += supplier_unmatched(state, products)
    confirmed = [d["part_no"] for d in duplicates if d["verdict"] == "confirmed"]
    if confirmed:
        issues.append(make_issue("dedupe", "duplicate_confirmed", None,
                                 f"기존 품번 {', '.join(confirmed)}과(와) 같은 부품입니다. 승인하려면 그 품번에 연결해 주세요"
                                 "(신규 등록 불가)", data={"part_nos": confirmed}))
    return {"duplicates": duplicates, "issues_by_stage": {"dedupe": issues}}
