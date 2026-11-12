"""scripts/gen_ontology_samples.py가 만든 표를 규칙 검증기로 확인한다(LLM·Neo4j 없이).

각 줄의 칸을 추출값으로 보고 nodes/normalize의 정규화와 ontology/validation의 validate를 그대로 돌린다.
성공 의도 줄은 오류 등급 이슈가 없어야 하고, 실패 의도 줄은 기대한 이슈 코드가 오류 등급으로 나와야 한다.
분류 실패(품명을 클래스로 못 읽는 줄)는 품명이 어떤 클래스 이름과도 같지 않은지로 본다.

예:
  python scripts/check_generated_samples.py                   # data/samples/generated
  python scripts/check_generated_samples.py --dir tmp/gen
"""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from registry.config import get_settings  # noqa: E402
from registry.nodes.normalize import (  # noqa: E402
    fill_fixed, has_lookup, lookup_value, normalize_value, omitted_value, to_prop,
)
from registry.ontology.compile import compile_ontology  # noqa: E402
from registry.ontology.validation import validate  # noqa: E402
from registry.state import PropValue  # noqa: E402

COLUMNS = {
    "규격": "threadSize", "피치": "pitch", "길이(mm)": "length", "재질": "material", "표면처리": "surfaceTreatment",
    "강도 등급": "strengthGrade", "이면폭(mm)": "widthAcrossFlats", "플랜지 지름(mm)": "flangeDiameter",
    "육각구멍(mm)": "socketSize", "내경(mm)": "innerDiameter", "외경(mm)": "outerDiameter", "두께(mm)": "thickness",
    "톱니 종류": "toothType", "나사 방향": "threadDirection",
}


def extracted(prop: str, text: str, unit: str | None) -> PropValue:
    stated = text.strip() != ""
    return {"prop_key": prop, "value": text if stated else None, "unit": None, "raw_value": text if stated else None,
            "raw_unit": unit if stated else None, "candidates": None, "presence": "stated" if stated else "not_found",
            "evidence": {"raw_text": text or None, "block_id": "b1", "methods": ["llm"], "confidence": 1.0,
                         "trace_id": None, "note": None}}


def judge(snapshot: Any, cfg: Any, class_code: str, cells: dict[str, str]) -> list[tuple[str, str, str | None]]:
    """(등급, 코드, 속성) 목록. normalize 단계와 validate 단계의 이슈를 합친다."""
    specs = {s["prop_key"]: s for s in snapshot.property_specs(class_code)}
    # extract는 클래스의 속성 전부를 묻고, 칸이 없는 속성은 not_found로 돌려준다
    columns = {key: col for col, key in COLUMNS.items()}
    merged = {key: extracted(key, cells.get(columns.get(key, ""), ""), "mm" if "(mm)" in columns.get(key, "") else None)
              for key in specs}
    done: dict[str, PropValue] = {}
    found: list[tuple[str, str, str | None]] = []
    for key in sorted(merged, key=lambda k: has_lookup(snapshot, k)):
        pv = merged[key]
        result = normalize_value(pv, specs.get(key), snapshot, cfg)
        if has_lookup(snapshot, key):
            result = lookup_value(pv, result, key, done, snapshot)
        result = omitted_value(pv, result, key, snapshot)
        done[key] = to_prop(pv, result)
        found += [("error", code, key) for code, _msg, _data in result.issues if code in ("format", "unresolved_concept")]
    done.update(fill_fixed(snapshot, class_code, merged))
    found += [(i["level"], i["code"], i["prop_key"]) for i in validate(snapshot, class_code, done)]
    return found


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dir", type=Path, default=ROOT / "data" / "samples" / "generated")
    args = parser.parse_args()
    settings = get_settings()
    snapshot = compile_ontology(ROOT / "ontology")
    label_to_code = {c.label.get("ko"): code for code, c in snapshot.classes.items()}
    with (args.dir / "manifest.csv").open(encoding="utf-8-sig", newline="") as fh:
        manifest = {(r["file"], r["NO"]): r for r in csv.DictReader(fh)}
    wrong: list[str] = []
    stats = {"success": 0, "failure": 0}
    for (file, no), meta in sorted(manifest.items()):
        with (args.dir / file).open(encoding="utf-8-sig", newline="") as fh:
            cells = next(r for r in csv.DictReader(fh) if r["NO"] == no)
        class_code = label_to_code.get(cells["품명"])
        if class_code is None:
            issues: list[tuple[str, str, str | None]] = [("error", "class_unresolved", None)]
        else:
            issues = judge(snapshot, settings.normalize, class_code, cells)
        errors = [(code, prop) for level, code, prop in issues if level == "error"]
        ok = not errors
        stats["success" if ok else "failure"] += 1
        if meta["expected"] == "success" and not ok:
            wrong.append(f"{file} {no}: 성공 의도인데 오류 {errors}")
        elif meta["expected"] == "failure" and meta["expected_issue"] not in {code for code, _ in errors}:
            wrong.append(f"{file} {no}: 실패({meta['failure_kind']}) 의도인데 기대 이슈 {meta['expected_issue']}가 없다: {errors}")
    total = sum(stats.values())
    print(f"검증 결과: 전체 {total}줄, 성공 {stats['success']}({stats['success'] / total:.1%}), 실패 {stats['failure']}({stats['failure'] / total:.1%})")
    for line in wrong:
        print("불일치:", line)
    print("의도와 모두 일치" if not wrong else f"의도와 다른 줄 {len(wrong)}개")
    return 1 if wrong else 0


if __name__ == "__main__":
    raise SystemExit(main())
