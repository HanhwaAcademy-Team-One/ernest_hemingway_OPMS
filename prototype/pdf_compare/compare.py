"""파서 하나로 비교 세트 전체를 돌려 지표를 JSON으로 남긴다. 파서마다 따로 실행해 메모리를 따로 잰다.

실행(worktree 루트에서):
  PY=prototype/pdf_compare/.venv-docling/bin/python
  $PY -I prototype/pdf_compare/compare.py pdfplumber
  $PY -I prototype/pdf_compare/compare.py docling
  $PY -I prototype/pdf_compare/compare.py docling-ko     # RapidOCR 한국어
  $PY -I prototype/pdf_compare/compare.py docling-ko-h   # + Docling 제목을 분할 규칙에 넘김
결과: prototype/pdf_compare/out/results-<파서>.json
"""

from __future__ import annotations

import json
import re
import resource
import sys
import time
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "src"))

from registry.config import get_settings  # noqa: E402
from registry.ontology.compile import compile_ontology  # noqa: E402
from registry.parsing.base import ParseError, ParserRegistry, build_parsers  # noqa: E402
from registry.split.plan import plan_candidates  # noqa: E402

PDFS = HERE / "out" / "pdfs"
GOLD = ROOT / "data" / "gold"
VARIANTS = ("clean", "noborder", "twocol", "multipage", "scan")


def norm(text: str) -> str:
    """비교용 정규화: 줄 앞 마크다운 제목 기호를 떼고 공백을 하나로 접는다(PDF에는 '##'이 없다)."""
    lines = [re.sub(r"^#+\s*", "", line.strip()) for line in text.splitlines()]
    return " ".join(" ".join(lines).split())


def _quotes(node: Any) -> list[str]:
    if isinstance(node, dict):
        found = [node["quote"]] if isinstance(node.get("quote"), str) else []
        return found + [q for v in node.values() for q in _quotes(v)]
    if isinstance(node, list):
        return [q for v in node for q in _quotes(v)]
    return []


def expectations(stem: str) -> dict[str, Any]:
    gold = json.loads((GOLD / f"{stem}.json").read_text(encoding="utf-8"))
    entries = gold.get("candidates", [gold])
    must = [m["text_has"] for e in entries for b in e["checkpoints"].values() for m in b.get("parse", {}).get("must_contain", [])]
    llm = json.loads((GOLD / f"{stem}.llm.json").read_text(encoding="utf-8"))
    return {"must": list(dict.fromkeys(must)), "quotes": list(dict.fromkeys(_quotes(llm))),
            "candidates": (gold.get("plan") or {}).get("candidate_count", 1)}


def _hits(fragments: list[str], texts: list[str]) -> list[str]:
    joined = [norm(t) for t in texts]
    return [f for f in fragments if not any(norm(f) in t for t in joined)]


def build(name: str) -> Any:
    settings = get_settings()
    if name == "pdfplumber":
        return build_parsers(settings.upload, settings.split).parsers[".pdf"]
    from docling_parser import DoclingParser, build_converter
    lang = ["korean"] if "-ko" in name else None
    return DoclingParser(build_converter(lang), settings.split.item_name_headers, headings="-h" in name)


def main(name: str) -> None:
    settings = get_settings()
    snapshot = compile_ontology(ROOT / "ontology")
    t0 = time.perf_counter()
    parser = build(name)
    registry = ParserRegistry(settings.upload, {".pdf": parser})
    init_s = time.perf_counter() - t0
    rows: list[dict[str, Any]] = []
    for variant in VARIANTS:
        for pdf in sorted((PDFS / variant).glob("*.pdf")):
            exp = expectations(pdf.stem)
            row: dict[str, Any] = {"variant": variant, "spec": pdf.stem, "must_total": len(exp["must"]),
                                   "quote_total": len(exp["quotes"]), "candidates_expected": exp["candidates"]}
            try:
                t = time.perf_counter()
                layout = registry.layout(pdf)
                row["seconds"] = round(time.perf_counter() - t, 3)
                again = registry.layout(pdf)
                texts = [b["text"] for b in layout.blocks]
                missing_must = _hits(exp["must"], texts)
                missing_quotes = _hits(exp["quotes"], texts)
                plan = plan_candidates(layout, snapshot, settings.split, "compare")
                row.update({
                    "ok": True, "blocks": len(layout.blocks), "tables": len(layout.tables),
                    "pages": layout.extra_signals.get("pages"),
                    "must_hit": len(exp["must"]) - len(missing_must), "missing_must": missing_must,
                    "quote_hit": len(exp["quotes"]) - len(missing_quotes), "missing_quotes": missing_quotes,
                    "candidates": len(plan.candidates), "method": plan.method,
                    "same_twice": [(b["block_id"], b["kind"], b["text"]) for b in layout.blocks]
                                  == [(b["block_id"], b["kind"], b["text"]) for b in again.blocks],
                    "sample": [f'{b["block_id"]} {b["kind"]}: {b["text"][:80]}' for b in layout.blocks[:40]],
                })
            except ParseError as exc:
                row.update({"ok": False, "error": str(exc), "must_hit": 0, "quote_hit": 0, "candidates": 0})
            rows.append(row)
            print(f'{variant:9} {pdf.stem:26} must {row["must_hit"]}/{row["must_total"]} '
                  f'quote {row["quote_hit"]}/{row["quote_total"]} cand {row["candidates"]}/{row["candidates_expected"]} '
                  f'{row.get("seconds", "-")}s {"" if row["ok"] else row["error"]}', flush=True)
    peak_mb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (1 << 20)
    out = {"parser": name, "init_seconds": round(init_s, 2), "peak_rss_mb": round(peak_mb), "rows": rows}
    (HERE / "out" / f"results-{name}.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"init {init_s:.1f}s peak {peak_mb:.0f}MB")


if __name__ == "__main__":
    main(sys.argv[1])
