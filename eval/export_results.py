#!/usr/bin/env python3
"""LangSmith 실험 결과 → CSV (모델 비교용).

run_eval.py가 끝나면 마지막에 '실험: <이름>'이 출력된다. 모델마다 그 이름을 넘긴다.

    uv run python eval/export_results.py \\
        --experiment sol=<실험이름> --experiment terra=<실험이름> --experiment luna=<실험이름> \\
        --baseline sol --out-dir results/2nd-samples

산출물(out-dir)
  summary.csv      모델별 비교표: 점수 5종 평균(반복 간 표준편차), 건당 비용, 지연 평균/p95/p99/최대, 재추출, 안정성
  by_example.csv   모델 x 사양서: 반복 평균 점수, 출력이 반복마다 같은지, 기준 모델 대비 차이
  by_field.csv     모델 x 속성(prop:threadSize …): 정확도 평균 → 어느 필드에서 약한지
  runs.csv         실행 1회당 1행(원자료): 토큰, 비용, 지연, LLM 호출 수, 점수, 출력 요약

주의
  - 건당 비용은 LLM 호출의 토큰 x CR-011 단가로 계산한다(캐시 입력 할인은 반영하지 않아 약간 높게 나올 수 있다).
    LangSmith가 계산한 비용은 cost_langsmith_usd 열에 따로 둔다. 단가는 --price 로 바꾼다.
  - 재추출 횟수는 LLM 호출 수에서 추정한다(매핑 1 + 추출 1 = 2회가 정상, 3회면 재추출 1회). 호출이 1회면 매핑에서 멈춘 것.
  - latency_s 는 그래프 전체(파싱·DB 포함), llm_time_s 는 LLM 호출 시간의 합이다.
  - 저장소 루트의 .env 에서 LANGSMITH_API_KEY 를 읽는다(셸 환경 변수가 있으면 그쪽이 우선).
  - 모델이 하나뿐이어도 돌아간다(--experiment 1개). 비교 열(delta)은 --baseline 이 있어야 채워진다.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import statistics
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]  # eval/export_results.py 기준 저장소 루트

SCORES = ("class_match", "prop_accuracy", "issue_f1", "duplicate_verdict_accuracy", "no_fabrication")
LOWER_IS_BETTER = {"no_fabrication"}  # 나머지는 높을수록 좋다
STABLE_KEYS = ("class_code", "props", "issue_codes", "duplicate_of", "duplicate_verdict")  # 반복 안정성 비교 대상
# CR-011 단가표(100만 토큰당 USD: 입력, 출력)
DEFAULT_PRICES = {"sol": (2.00, 10.00), "terra": (1.00, 5.00), "luna": (0.10, 0.50)}


# ───────────── 작은 도구 ─────────────
def mean(xs: list[float]) -> float:
    return sum(xs) / len(xs) if xs else 0.0


def std(xs: list[float]) -> float:
    return statistics.stdev(xs) if len(xs) > 1 else 0.0


def percentile(xs: list[float], p: float) -> float:
    if not xs:
        return 0.0
    s = sorted(xs)
    return s[min(len(s) - 1, math.ceil(p * len(s)) - 1)]


def seconds(run: Any) -> float:
    if getattr(run, "start_time", None) and getattr(run, "end_time", None):
        return (run.end_time - run.start_time).total_seconds()
    return 0.0


def write_csv(path: Path, rows: list[dict[str, Any]], columns: list[str]) -> None:
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=columns)
        w.writeheader()
        for r in rows:
            w.writerow({c: r.get(c, "") for c in columns})


def r4(x: float) -> float:
    return round(x, 4)


# ───────────── LangSmith 읽기 ─────────────
def fetch_experiment(client: Any, name: str) -> tuple[list[Any], dict[str, list[Any]], dict[str, dict[str, float]]]:
    """(루트 실행들, trace별 LLM 호출들, run별 평가 점수)."""
    roots = list(client.list_runs(project_name=name, is_root=True))
    if not roots:
        raise SystemExit(f"실험에 실행이 없다: {name}")
    llm_by_trace: dict[str, list[Any]] = defaultdict(list)
    for r in client.list_runs(project_name=name, run_type="llm"):
        llm_by_trace[str(r.trace_id)].append(r)
    feedback: dict[str, dict[str, float]] = defaultdict(dict)
    ids = [r.id for r in roots]
    for i in range(0, len(ids), 50):
        for fb in client.list_feedback(run_ids=ids[i:i + 50]):
            if fb.score is not None:
                feedback[str(fb.run_id)][fb.key] = float(fb.score)
    return roots, llm_by_trace, feedback


def spec_name(client: Any, cache: dict[Any, str], example_id: Any) -> str:
    if example_id not in cache:
        label = str(example_id)
        try:
            ex = client.read_example(example_id)
            label = (ex.metadata or {}).get("spec") or Path(str((ex.inputs or {}).get("source_path", ""))).stem or label
        except Exception:  # noqa: BLE001  # 이름을 못 얻어도 id로 이어간다
            pass
        cache[example_id] = label
    return cache[example_id]


def build_rows(client: Any, label: str, roots: list[Any], llm_by_trace: dict[str, list[Any]],
               feedback: dict[str, dict[str, float]], prices: tuple[float, float]) -> list[dict[str, Any]]:
    cache: dict[Any, str] = {}
    rows = []
    for root in roots:
        llms = llm_by_trace.get(str(root.trace_id or root.id), [])
        prompt = sum((r.prompt_tokens or 0) for r in llms) or (root.prompt_tokens or 0)
        completion = sum((r.completion_tokens or 0) for r in llms) or (root.completion_tokens or 0)
        calls = len(llms)
        outputs = root.outputs or {}
        fb = feedback.get(str(root.id), {})
        ls_cost = getattr(root, "total_cost", None)
        row: dict[str, Any] = {
            "model": label, "spec": spec_name(client, cache, root.reference_example_id),
            "start": root.start_time.isoformat() if getattr(root, "start_time", None) else "",
            "error": int(bool(getattr(root, "error", None))),
            "latency_s": r4(seconds(root)), "llm_time_s": r4(sum(seconds(r) for r in llms)),
            "prompt_tokens": prompt, "completion_tokens": completion,
            "cost_usd": round(prompt / 1e6 * prices[0] + completion / 1e6 * prices[1], 6),
            "cost_langsmith_usd": round(float(ls_cost), 6) if ls_cost is not None else "",
            "llm_calls": calls, "retry_count_est": max(0, calls - 2),
            "class_code_out": outputs.get("class_code"),
            "issue_codes_out": ";".join(outputs.get("issue_codes") or []),
            "_signature": json.dumps({k: outputs.get(k) for k in STABLE_KEYS}, sort_keys=True,
                                     ensure_ascii=False, default=str),
            "_fb": fb,
        }
        for s in SCORES:
            row[s] = fb[s] if s in fb else ""
        rows.append(row)
    by_spec: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        by_spec[r["spec"]].append(r)
    for rs in by_spec.values():  # 같은 사양서의 몇 번째 반복인지
        for i, r in enumerate(sorted(rs, key=lambda x: x["start"]), start=1):
            r["repeat_no"] = i
    return rows


# ───────────── 집계 ─────────────
def score_values(rows: list[dict[str, Any]], key: str) -> list[float]:
    return [r[key] for r in rows if r.get(key, "") != ""]


def summarize(models: dict[str, list[dict[str, Any]]], baseline: str | None) -> list[dict[str, Any]]:
    out = []
    for label, rows in models.items():
        ok = [r for r in rows if not r["error"]]
        reps = sorted({r["repeat_no"] for r in rows})
        row: dict[str, Any] = {
            "model": label, "n_examples": len({r["spec"] for r in rows}), "n_repeats": len(reps),
            "n_runs": len(rows), "errors": sum(r["error"] for r in rows),
        }
        for s in SCORES:
            vals = score_values(ok, s)
            per_rep = [mean(score_values([r for r in ok if r["repeat_no"] == rp], s)) for rp in reps]
            row[f"{s}_mean"] = r4(mean(vals))
            row[f"{s}_std_across_repeats"] = r4(std(per_rep))
        lat = [r["latency_s"] for r in rows]
        row.update({
            "cost_per_run_usd": round(mean([r["cost_usd"] for r in rows]), 6),
            "cost_total_usd": round(sum(r["cost_usd"] for r in rows), 6),
            "latency_mean_s": r4(mean(lat)), "latency_median_s": r4(statistics.median(lat) if lat else 0.0),
            "latency_p95_s": r4(percentile(lat, 0.95)), "latency_p99_s": r4(percentile(lat, 0.99)),
            "latency_max_s": r4(max(lat) if lat else 0.0),
            "llm_time_mean_s": r4(mean([r["llm_time_s"] for r in rows])),
            "llm_calls_mean": r4(mean([r["llm_calls"] for r in rows])),
            "retry_mean": r4(mean([r["retry_count_est"] for r in rows])),
            "runs_with_retry": sum(1 for r in rows if r["retry_count_est"] > 0),
        })
        by_spec: dict[str, set[str]] = defaultdict(set)
        for r in rows:
            by_spec[r["spec"]].add(r["_signature"])
        multi = [s for s in by_spec if sum(1 for r in rows if r["spec"] == s) > 1]
        row["stable_examples"] = sum(1 for s in multi if len(by_spec[s]) == 1)
        row["stability_rate"] = r4(row["stable_examples"] / len(multi)) if multi else ""
        out.append(row)
    base = next((r for r in out if r["model"] == baseline), None)
    for row in out:
        for s in SCORES:
            row[f"delta_{s}_vs_baseline"] = r4(row[f"{s}_mean"] - base[f"{s}_mean"]) if base else ""
    return out


def per_example(models: dict[str, list[dict[str, Any]]], baseline: str | None) -> list[dict[str, Any]]:
    table: dict[tuple[str, str], dict[str, Any]] = {}
    for label, rows in models.items():
        by_spec: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for r in rows:
            by_spec[r["spec"]].append(r)
        for spec, rs in by_spec.items():
            ok = [r for r in rs if not r["error"]]
            row: dict[str, Any] = {
                "model": label, "spec": spec, "n_repeats": len(rs), "errors": sum(r["error"] for r in rs),
                "stable": int(len({r["_signature"] for r in rs}) == 1),
                "distinct_outputs": len({r["_signature"] for r in rs}),
                "class_code_out": rs[0]["class_code_out"], "issue_codes_out": rs[0]["issue_codes_out"],
                "cost_mean_usd": round(mean([r["cost_usd"] for r in rs]), 6),
                "latency_mean_s": r4(mean([r["latency_s"] for r in rs])),
                "llm_calls_mean": r4(mean([r["llm_calls"] for r in rs])),
            }
            for s in SCORES:
                vals = score_values(ok, s)
                row[s] = r4(mean(vals)) if vals else ""
            table[(label, spec)] = row
    for (label, spec), row in table.items():
        base = table.get((baseline, spec)) if baseline else None
        for s in SCORES:
            row[f"delta_{s}"] = (r4(row[s] - base[s]) if base and row[s] != "" and base[s] != "" else "")
    return sorted(table.values(), key=lambda r: (r["spec"], r["model"]))


def per_field(models: dict[str, list[dict[str, Any]]]) -> list[dict[str, Any]]:
    out = []
    for label, rows in models.items():
        acc: dict[str, list[float]] = defaultdict(list)
        for r in rows:
            for k, v in r["_fb"].items():
                if k.startswith("prop:"):
                    acc[k[5:]].append(v)
        for field, vals in sorted(acc.items()):
            out.append({"model": label, "field": field, "n": len(vals), "accuracy_mean": r4(mean(vals))})
    return out


# ───────────── 실행 ─────────────
def parse_price(items: list[str]) -> dict[str, tuple[float, float]]:
    prices = dict(DEFAULT_PRICES)
    for item in items:
        label, _, val = item.partition("=")
        a, _, b = val.partition(",")
        prices[label.strip().lower()] = (float(a), float(b))
    return prices


def price_for(label: str, prices: dict[str, tuple[float, float]]) -> tuple[float, float]:
    for key, val in prices.items():
        if key in label.lower():
            return val
    print(f"[경고] {label}: 단가를 모른다 → 비용 0 (--price {label}=입력,출력 으로 지정)", file=sys.stderr)
    return (0.0, 0.0)


def load_env() -> None:
    """저장소 루트 .env 를 환경 변수로 읽는다(이미 있는 셸 변수는 덮어쓰지 않는다). 못 읽어도 조용히 넘어간다."""
    try:
        from dotenv import load_dotenv

        load_dotenv(ROOT / ".env", override=False)
    except Exception:  # noqa: BLE001  # python-dotenv 가 없거나 .env 가 없으면 셸 환경 변수만 쓴다
        pass


def main(argv: list[str] | None = None, client: Any = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--experiment", action="append", required=True, metavar="모델=실험이름")
    ap.add_argument("--baseline", help="차이(delta)를 계산할 기준 모델 이름(예: sol)")
    ap.add_argument("--out-dir", default="results/export")
    ap.add_argument("--price", action="append", default=[], metavar="모델=입력,출력",
                    help="100만 토큰당 USD (기본: CR-011 표의 sol/terra/luna)")
    args = ap.parse_args(argv)

    if client is None:
        load_env()
        from langsmith import Client
        client = Client()
    prices = parse_price(args.price)
    models: dict[str, list[dict[str, Any]]] = {}
    for item in args.experiment:
        label, _, name = item.partition("=")
        if not name:
            raise SystemExit(f"--experiment 는 '모델=실험이름' 형식이다: {item}")
        roots, llm_by_trace, feedback = fetch_experiment(client, name)
        models[label.strip()] = build_rows(client, label.strip(), roots, llm_by_trace, feedback,
                                           price_for(label.strip(), prices))
    if args.baseline and args.baseline not in models:
        raise SystemExit(f"--baseline {args.baseline} 가 --experiment 에 없다")

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    summary = summarize(models, args.baseline)
    write_csv(out_dir / "summary.csv", summary, list(summary[0].keys()))
    ex_rows = per_example(models, args.baseline)
    write_csv(out_dir / "by_example.csv", ex_rows, list(ex_rows[0].keys()))
    write_csv(out_dir / "by_field.csv", per_field(models), ["model", "field", "n", "accuracy_mean"])
    run_cols = ["model", "spec", "repeat_no", "error", "latency_s", "llm_time_s", "prompt_tokens", "completion_tokens",
                "cost_usd", "cost_langsmith_usd", "llm_calls", "retry_count_est", *SCORES,
                "class_code_out", "issue_codes_out"]
    write_csv(out_dir / "runs.csv", [r for rows in models.values() for r in rows], run_cols)

    print(f"CSV 저장 → {out_dir}")
    for r in summary:
        print(f"  {r['model']:6s} class {r['class_match_mean']:.3f} prop {r['prop_accuracy_mean']:.3f} "
              f"issue {r['issue_f1_mean']:.3f} fab {r['no_fabrication_mean']:.3f} | "
              f"${r['cost_per_run_usd']:.4f}/건 지연 {r['latency_mean_s']:.1f}s(p99 {r['latency_p99_s']:.1f}s) "
              f"재추출 {r['retry_mean']:.2f} 안정성 {r['stability_rate']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())