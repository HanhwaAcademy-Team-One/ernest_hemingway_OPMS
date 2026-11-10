"""KAN-113 세 구성의 비교 결과표(eval/results/*.json → 마크다운).

    uv run python eval/report.py                                   # eval/results의 결과(바로 아래 파일만)
    uv run python eval/report.py --results-dir eval/results/step1  # 한 폴더의 결과만(정식 실험)
    uv run python eval/report.py eval/results/a.json ...           # 고른 결과만
    uv run python eval/report.py --results-dir eval/results/step1 --out eval/results/step1/report.md

LangSmith에 접속하지 않는다. 결과 파일은 run_eval.py가 실험마다 남긴다.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from eval.results import RESULTS_DIR, load_results, report  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("files", nargs="*", type=Path, help="결과 JSON(없으면 --results-dir의 *.json 전부)")
    parser.add_argument("--results-dir", type=Path, default=RESULTS_DIR, help="결과 폴더(기본 eval/results)")
    parser.add_argument("--out", type=Path, help="표를 저장할 마크다운 파일(없으면 화면에만)")
    args = parser.parse_args(argv)
    files = args.files or sorted(args.results_dir.glob("*.json"))
    if not files:
        print(f"결과 파일이 없다: {args.results_dir}", file=sys.stderr)
        return 2
    text = report(load_results(files))
    if args.out:
        args.out.write_bytes((text + "\n").encode("utf-8"))
    sys.stdout.buffer.write((text + "\n").encode("utf-8"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
