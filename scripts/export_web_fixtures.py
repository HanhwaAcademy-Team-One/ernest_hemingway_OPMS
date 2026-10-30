"""가짜 API 예시 데이터 중 온톨로지가 있어야 만들 수 있는 부분을 JSON으로 내보낸다(web/scripts/build-fixtures.ts가 부른다).

- suppliers: data/seed/suppliers.yaml → SupplierView
- parts: data/seed/parts.yaml을 seed load와 같은 검사(plan_seed)로 읽어 PartView(라벨·표시값은 스냅샷)
- class_tree: 스냅샷의 클래스 트리 + 시드 품목 수 → ClassNode
모두 계약 모델로 검증한 뒤 내보낸다. 가짜 API·build-fixtures.ts와 함께 Step 10에서 지운다.
"""

from __future__ import annotations

import json
import sys
from typing import Any

from registry.config import PROJECT_ROOT
from registry.contracts import ClassNode, PartView, SupplierView
from registry.ontology.compile import compile_ontology
from registry.ontology.compiled import CompiledOntology
from registry.stores.seed import SEED_REVIEW_ID, SEED_SOURCE, PartRow, plan_seed

SEED_AT = "2026-10-01T09:00:00+09:00"  # 시드 품목의 등록 시각(가짜 API 표시용)


def display(snapshot: CompiledOntology, prop_key: str, value: Any) -> str:
    spec = snapshot.properties[prop_key]
    if spec.datatype == "concept":
        concept = snapshot.concepts.get(str(value))
        return concept.pref_label if concept else str(value)
    if spec.datatype == "decimal":
        return f"{value:g} {spec.canonical_unit}" if spec.canonical_unit else f"{value:g}"
    return str(value)


def part_view(snapshot: CompiledOntology, row: PartRow, suppliers: dict[str, str]) -> dict[str, Any]:
    info = snapshot.class_info(row.class_code) or {}
    values = [{"prop_key": s["prop_key"], "label": s["label"], "datatype": s["datatype"], "value": row.values[s["prop_key"]],
               "unit": s["canonical_unit"], "display": display(snapshot, s["prop_key"], row.values[s["prop_key"]])}
              for s in snapshot.property_specs(row.class_code) if row.values.get(s["prop_key"]) is not None]
    return PartView.model_validate({
        "part_no": row.part_no, "label": snapshot.part_label(row.class_code, row.values), "class_code": row.class_code,
        "class_label": info["label"], "path": info["path"], "path_labels": info["path_labels"], "values": values,
        "supplier_parts": [{"supplier": sp["supplier"], "supplier_name": suppliers[sp["supplier"]],
                            "supplier_part_no": sp["supplier_part_no"], "source": SEED_SOURCE} for sp in row.supplier_parts],
        "documents": [], "created_at": SEED_AT, "created_by_review": SEED_REVIEW_ID,
    }).model_dump(mode="json")


def class_tree(snapshot: CompiledOntology, rows: list[PartRow]) -> dict[str, Any]:
    def node(code: str) -> dict[str, Any]:
        children = sorted(c for c, cls in snapshot.classes.items() if cls.parent == code)
        count = sum(1 for r in rows if code in snapshot.classes[r.class_code].path)
        info = snapshot.class_info(code) or {}
        return {"code": code, "label": info.get("label", code), "leaf": snapshot.is_leaf(code), "part_count": count,
                "children": [node(c) for c in children]}

    roots = [c for c, cls in snapshot.classes.items() if cls.parent is None]
    if len(roots) != 1:
        raise ValueError(f"클래스 트리의 뿌리가 하나가 아니다: {roots}")
    return ClassNode.model_validate(node(roots[0])).model_dump(mode="json")


def main() -> int:
    snapshot = compile_ontology(PROJECT_ROOT / "ontology")
    plan = plan_seed(snapshot, PROJECT_ROOT / "data" / "seed")
    out = {
        "suppliers": [SupplierView(code=c, name=n).model_dump(mode="json") for c, n in sorted(plan.suppliers.items())],
        "parts": [part_view(snapshot, row, plan.suppliers) for row in sorted(plan.parts, key=lambda r: r.part_no)],
        "class_tree": class_tree(snapshot, plan.parts),
    }
    sys.stdout.buffer.write(json.dumps(out, ensure_ascii=False).encode("utf-8"))  # 콘솔 인코딩(cp949)과 상관없이 UTF-8
    return 0


if __name__ == "__main__":
    sys.exit(main())
