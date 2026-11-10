"""out/results-*.json을 모아 모양별 요약 표(마크다운)를 출력한다.

실행: prototype/pdf_compare/.venv-docling/bin/python -I prototype/pdf_compare/report.py [파서 ...]
"""

from __future__ import annotations

import json
import statistics
import sys
from pathlib import Path

OUT = Path(__file__).resolve().parent / "out"
VARIANTS = ("clean", "noborder", "twocol", "multipage", "scan")
DEFAULT = ("pdfplumber", "docling", "docling-ko", "docling-ko-h")


def load(names: list[str]) -> dict[str, dict]:
    return {n: json.loads((OUT / f"results-{n}.json").read_text(encoding="utf-8"))
            for n in names if (OUT / f"results-{n}.json").is_file()}


def summary(rows: list[dict]) -> str:
    must = sum(r["must_hit"] for r in rows), sum(r["must_total"] for r in rows)
    quote = sum(r["quote_hit"] for r in rows), sum(r["quote_total"] for r in rows)
    cand = sum(r["candidates"] == r["candidates_expected"] for r in rows)
    errors = sum(not r["ok"] for r in rows)
    return f"{must[0]}/{must[1]} | {quote[0]}/{quote[1]} | {cand}/{len(rows)} | {errors}"


def main(names: list[str]) -> None:
    data = load(names or list(DEFAULT))
    print("| 파서 | 모양 | 필수 문구 | LLM 근거 문장 | 후보 수 맞음 | 읽기 실패 |")
    print("|---|---|---|---|---|---|")
    for name, d in data.items():
        for variant in (*VARIANTS, "전체"):
            rows = [r for r in d["rows"] if variant == "전체" or r["variant"] == variant]
            print(f"| {name} | {variant} | {summary(rows)} |")
    print()
    print("| 파서 | 준비 시간(초) | 문서당 중앙값(초) | 문서당 최대(초) | 최대 메모리(MB) | 두 번 돌려 같음 |")
    print("|---|---|---|---|---|---|")
    for name, d in data.items():
        secs = [r["seconds"] for r in d["rows"] if r.get("seconds") is not None]
        same = sum(bool(r.get("same_twice")) for r in d["rows"] if r["ok"])
        ok = sum(r["ok"] for r in d["rows"])
        print(f"| {name} | {d['init_seconds']} | {statistics.median(secs):.2f} | {max(secs):.2f} | "
              f"{d['peak_rss_mb']} | {same}/{ok} |")


if __name__ == "__main__":
    main(sys.argv[1:])
