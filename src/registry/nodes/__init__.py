"""노드 10개. 노드는 변경한 State 키만 dict로 반환하고, 쓸 수 있는 키는 NODE_WRITES가 정한다(PRD 7절 '쓰는 State')."""

from __future__ import annotations

NODE_WRITES: dict[str, frozenset[str]] = {
    "parse": frozenset({"blocks", "ontology_version"}),
    "map_class": frozenset({"class_candidates", "class_code", "class_confidence", "class_signals", "class_reason",
                            "issues_by_stage"}),
    "extract": frozenset({"property_specs", "extracted", "extraction_attempts", "doc_supplier_part_no", "doc_supplier",
                          "doc_quote", "retry_count", "retry_targets", "issues_by_stage"}),
    "normalize": frozenset({"normalized", "quote", "issues_by_stage"}),
    "validate": frozenset({"retry_targets", "issues_by_stage"}),
    "dedupe": frozenset({"duplicates", "issues_by_stage"}),
    "stage_review": frozenset({"status"}),
    "review": frozenset({"decision", "overrides", "quote_overrides", "review_round", "ontology_version", "repinned", "property_specs",
                         "status", "class_code", "extracted", "extraction_attempts", "retry_count", "retry_targets",
                         "issues_by_stage"}),
    "reserve_part_no": frozenset({"part_no", "issues_by_stage"}),
    "register": frozenset({"register_outcome", "status", "issues_by_stage"}),
}

# 노드가 issues_by_stage에 쓸 수 있는 단계(자기 단계만). review는 자기 단계와 무효화 표의 단계를 쓴다
NODE_STAGES: dict[str, frozenset[str]] = {
    "map_class": frozenset({"map_class"}),
    "extract": frozenset({"extract"}),
    "normalize": frozenset({"normalize"}),
    "validate": frozenset({"validate"}),
    "dedupe": frozenset({"dedupe"}),
    "review": frozenset({"review", "map_class", "extract", "normalize", "validate", "dedupe", "reserve", "register"}),
    "reserve_part_no": frozenset({"reserve"}),
    "register": frozenset({"register"}),
}
