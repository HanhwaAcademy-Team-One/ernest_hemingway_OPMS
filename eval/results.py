"""KAN-113 실험 결과 파일과 결과표(docs/changes/KAN-113-ontology-ablation.md 8절·6.2절 첫 완료 조건).

run_eval.py가 실험마다 eval/results/<실험 이름>.json을 남기고, eval/report.py가 그 파일들로 구성 × 지표 표를 만든다.
결과표는 LangSmith에 다시 접속하지 않고 이 파일만 읽는다(웹 대시보드 D1도 같은 파일을 읽게 할 수 있다).

표의 지표는 결과 파일의 행(출력·정답)에서 다시 계산한다(저장된 반복 요약은 참고용). 그래서 지표를 더해도 다시 돌리지 않고
지난 결과로 표를 만들 수 있다. LangSmith 화면의 평가자 5개(class_match·prop_accuracy·issue_f1·duplicate_verdict_accuracy·
no_fabrication)와 속성별 점수(prop:*)도 같은 함수(eval/evaluators.EVALUATORS)로 계산한다. 처리 시간·토큰·비용은
run_measured로 돈 실험(행에 latency_s가 있는 결과)에만 나온다.

반복: langsmith.evaluate(num_repetitions=N)는 예제마다 N번 돈다. 행에 반복 번호가 없으므로 예제별로 나온 순서를 반복 번호로 삼는다.
반복별 지표는 그 번호의 행만 모아 계산하고, 표에는 반복 평균과 범위(최소~최대)를 적는다.
"""

from __future__ import annotations

import json
import math
from collections import defaultdict
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from eval.evaluators import EVALUATORS, answer_wrong, kan113_metrics, same_value

RESULTS_DIR = Path(__file__).resolve().parent / "results"
DATA_DIR = Path(__file__).resolve().parents[1] / "data"
GOLD_DIRS = ("gold", "gold_kan113", "gold_kan113_formats")  # 사양서 이름 → 원본 경로(경로를 남기지 않은 옛 결과 파일용)
FORMAT_METRICS = (  # 파일 형식별 표의 열
    ("prop_accuracy", "속성 정확도"), ("required_missing_rate", "필수 속성 누락률"), ("class_accuracy", "클래스 정확도"),
    ("dup_recall", "중복 recall"), ("human_review_rate", "사람 검토 비율"), ("wrong_auto_pass_rate", "잘못 자동 통과"),
)
DROP = ("ops_db", "review_id")  # 실행마다 다른 값(임시 파일 경로, ULID)은 남기지 않는다
METRICS = (  # (키, 표 머리, 좋은 방향)
    ("dup_precision", "중복 precision", "↑"),
    ("dup_recall", "중복 recall", "↑"),
    ("wrong_merge_rate", "오병합률", "↓"),
    ("wrong_merge_confirmed", "오병합(확정) 건수", "↓"),
    ("required_missing_rate", "필수 속성 누락률", "↓"),
    ("human_review_rate", "사람 검토 비율", "-"),
    ("wrong_auto_pass_rate", "잘못 자동 통과", "↓"),
    ("class_accuracy", "클래스 정확도", "↑"),
    ("prop_accuracy", "속성 정확도", "↑"),
    ("route_match_rate", "기대 결과 일치(시연 데이터셋)", "↑"),
)
CASE_LABELS = {"ok": "잘 되는 case", "needs_fix": "수정해야 하는 case", "wrong": "잘못된 case"}
LEGACY = (  # LangSmith 화면의 평가자(예제별 점수의 평균, 점수 없는 예제는 뺀다)
    ("class_match", "class_match", "↑"),
    ("prop_accuracy", "prop_accuracy(예제별 평균)", "↑"),
    ("issue_f1", "issue_f1(기존 gold 8건만)", "↑"),
    ("duplicate_verdict_accuracy", "duplicate_verdict_accuracy(기존 gold 8건만)", "↑"),
    ("no_fabrication", "no_fabrication", "↓"),
)
USAGE = (  # run_measured로 돈 실험에만 있다
    ("latency_p50", "처리 시간 P50(초)", "↓"),
    ("latency_p99", "처리 시간 P99(초)", "↓"),
    ("llm_calls_avg", "LLM 호출(건당 평균)", "-"),
    ("input_tokens_avg", "입력 토큰(건당 평균)", "-"),
    ("output_tokens_avg", "출력 토큰(건당 평균)", "-"),
    ("total_tokens_sum", "토큰 합계(반복 1회)", "-"),
    ("cost_usd_sum", "비용 USD(반복 1회)", "↓"),
    ("errors", "실행 오류 건수", "↓"),
)
MODE_LABELS = {"none": "ⓐ LLM만", "vocab": "ⓑ LLM + 온톨로지 어휘", "full": "ⓒ 온톨로지 전체",
               "full_class": "ⓒ + 같은 종류만 비교"}
ORDER = ("none", "vocab", "full", "full_class")


def config_label(metadata: Mapping[str, Any]) -> str:
    """결과표 열 이름: 구성 + 실험 온톨로지 사본(있으면)."""
    label = MODE_LABELS.get(metadata.get("ontology_mode", "full"), str(metadata.get("ontology_mode")))
    folder = str(metadata.get("ontology_dir") or "ontology")
    return label if folder == "ontology" else f"{label} + 사본 {Path(folder).name}"


def config_order(metadata: Mapping[str, Any]) -> tuple[int, str]:
    mode = metadata.get("ontology_mode", "full")
    return (ORDER.index(mode) if mode in ORDER else len(ORDER), str(metadata.get("ontology_dir") or "ontology"))


def _get(obj: Any, key: str) -> Any:
    return obj.get(key) if isinstance(obj, Mapping) else getattr(obj, key, None)


def to_rows(results: Iterable[Any]) -> list[dict[str, Any]]:
    """langsmith ExperimentResults의 행 → {spec, repetition, outputs, reference}. 예제별 등장 순서가 반복 번호(1부터)."""
    seen: dict[str, int] = defaultdict(int)
    rows = []
    for row in results:
        run, example = _get(row, "run"), _get(row, "example")
        key = str(_get(example, "id"))
        seen[key] += 1
        outputs = dict(_get(run, "outputs") or {})
        rows.append({"spec": (_get(example, "metadata") or {}).get("spec", key), "repetition": seen[key],
                     "source_path": (_get(example, "inputs") or {}).get("source_path"),
                     "outputs": {k: v for k, v in outputs.items() if k not in DROP},
                     "reference": dict(_get(example, "outputs") or {}), "error": _get(run, "error")})
    return rows


def accuracy(rows: list[dict[str, Any]]) -> dict[str, float | None]:
    """클래스 정확도와 속성 정확도(정답 속성 전체 중 같은 값의 비율). 결과표에 함께 적는다."""
    n = len(rows)
    cls = sum(r["outputs"].get("class_code") == r["reference"].get("class_code") for r in rows)
    slots = [(r["outputs"].get("props") or {}, k, v) for r in rows for k, v in (r["reference"].get("props") or {}).items()]
    props = sum(same_value(got.get(k), v) for got, k, v in slots)
    return {"class_accuracy": cls / n if n else None, "prop_accuracy": props / len(slots) if slots else None}


def legacy_scores(outputs: Mapping[str, Any], reference: Mapping[str, Any]) -> dict[str, float | None]:
    """LangSmith 평가자 5개를 한 행에 그대로 적용한 점수(prop:* 포함). 점수 없음은 None."""
    scores: dict[str, float | None] = {}
    for evaluator in EVALUATORS:
        got = evaluator(outputs, reference)
        for item in got.get("results", [got]):
            scores[item["key"]] = item.get("score")
    return scores


def mean_of(values: Iterable[float | None]) -> float | None:
    got = [v for v in values if v is not None]
    return sum(got) / len(got) if got else None


def percentile(values: list[float], q: float) -> float | None:
    """가장 가까운 순위 방식(nearest-rank)."""
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(math.ceil(q * len(ordered)) - 1, 0)]


def usage_stats(rows: list[dict[str, Any]]) -> dict[str, float | None]:
    measured = [r["outputs"] for r in rows if r["outputs"].get("latency_s") is not None]
    if not measured:
        return {key: None for key, _, _ in USAGE if key != "errors"}
    latency = [float(o["latency_s"]) for o in measured]
    costs = [o.get("cost_usd") for o in measured]
    return {
        "latency_p50": percentile(latency, 0.5), "latency_p99": percentile(latency, 0.99),
        "llm_calls_avg": mean_of(o.get("llm_calls") for o in measured),
        "input_tokens_avg": mean_of(o.get("input_tokens") for o in measured),
        "output_tokens_avg": mean_of(o.get("output_tokens") for o in measured),
        "total_tokens_sum": float(sum(int(o.get("total_tokens") or 0) for o in measured)),
        "cost_usd_sum": None if any(c is None for c in costs) else float(sum(costs)),
    }


def summarize(rows: list[dict[str, Any]], required: Mapping[str, list[str]]) -> dict[str, float | None]:
    metrics = kan113_metrics([r["outputs"] for r in rows], [r["reference"] for r in rows], required)
    legacy = [legacy_scores(r["outputs"], r["reference"]) for r in rows]
    keys = sorted({k for s in legacy for k in s})
    return {**{m["key"]: m["score"] for m in metrics["results"]}, **accuracy(rows),
            **{f"ls:{k}": mean_of(s.get(k) for s in legacy) for k in keys},
            **usage_stats(rows), "errors": float(sum(1 for r in rows if r.get("error")))}


def by_repetition(rows: list[dict[str, Any]], required: Mapping[str, list[str]]) -> list[dict[str, float | None]]:
    reps = sorted({r["repetition"] for r in rows})
    return [summarize([r for r in rows if r["repetition"] == rep], required) for rep in reps]


def save_results(results_dir: Path, name: str, metadata: Mapping[str, Any], results: Iterable[Any],
                 required: Mapping[str, list[str]]) -> Path:
    rows = to_rows(results)
    data = {"experiment": name, "metadata": dict(metadata), "required_props": dict(required),
            "repetitions": by_repetition(rows, required), "rows": rows}
    results_dir.mkdir(parents=True, exist_ok=True)
    path = results_dir / f"{name.replace(':', '_').replace('/', '_')}.json"
    path.write_bytes((json.dumps(data, ensure_ascii=False, indent=2, default=str) + "\n").encode("utf-8"))
    return path


# ---------------------------------------------------------------- 결과표


def gold_sources() -> dict[str, str]:
    """사양서 이름(gold 파일 이름) → 원본 파일 이름. 행에 source_path가 없는 옛 결과 파일의 형식을 찾을 때 쓴다."""
    found: dict[str, str] = {}
    for folder in GOLD_DIRS:
        for path in (DATA_DIR / folder).glob("*.json"):
            if path.name.endswith(".llm.json"):
                continue
            found[path.stem] = str(json.loads(path.read_text(encoding="utf-8")).get("source") or "")
    return found


def file_format(row: Mapping[str, Any], sources: Mapping[str, str]) -> str:
    """사양서 파일 형식(확장자). 행의 source_path, 없으면 gold의 source. 모르면 '?'."""
    source = row.get("source_path") or sources.get(row["spec"]) or ""
    return source.rsplit(".", 1)[-1].lower() if "." in source else "?"


def format_table(experiments: list[dict[str, Any]]) -> str:
    """구성 × 파일 형식 표. 형식마다 담긴 문서가 다르면 형식 차이가 아니라 내용 차이일 수 있다(같은 부품을 형식만 바꾼
    data/gold_kan113_formats로 비교한다)."""
    sources = gold_sources()
    labels, _ = grouped(experiments)
    head = "| 구성 | 형식 | 문서 수 | " + " | ".join(label for _, label in FORMAT_METRICS) + " |"
    lines = [head, "|" + "---|" * (head.count("|") - 1)]
    for label in labels:
        rows = [(e, r) for e in experiments if config_label(e["metadata"]) == label for r in e["rows"]]
        by_format: dict[str, list[tuple[dict[str, Any], dict[str, Any]]]] = defaultdict(list)
        for e, r in rows:
            by_format[file_format(r, sources)].append((e, r))
        for fmt in sorted(by_format):
            pairs = by_format[fmt]
            reps: list[dict[str, float | None]] = []
            for e in {id(e): e for e, _ in pairs}.values():
                mine = [r for x, r in pairs if x is e]
                reps += by_repetition(mine, e.get("required_props") or {})
            cells = [cell([r.get(key) for r in reps], key) for key, _ in FORMAT_METRICS]
            docs = len({r["spec"] for _, r in pairs})
            lines.append(f"| {label} | {fmt} | {docs} | " + " | ".join(cells) + " |")
    return "\n".join(lines)


def case_table(experiments: list[dict[str, Any]]) -> str:
    """시연 데이터셋의 분류(잘 되는·수정해야 하는·잘못된 case)별 표. 분류가 없는 결과면 빈 문자열."""
    if not any(r["reference"].get("case") for e in experiments for r in e["rows"]):
        return ""
    labels, _ = grouped(experiments)
    head = "| 구성 | 분류 | 문서 수 | 기대 결과 일치 | 속성 정확도 | 필수 속성 누락률 | 사람 검토 비율 | 잘못 자동 통과 |"
    keys = ("route_match_rate", "prop_accuracy", "required_missing_rate", "human_review_rate", "wrong_auto_pass_rate")
    lines = [head, "|" + "---|" * (head.count("|") - 1)]
    for label in labels:
        for case, case_label in CASE_LABELS.items():
            reps: list[dict[str, float | None]] = []
            docs: set[str] = set()
            for e in experiments:
                if config_label(e["metadata"]) != label:
                    continue
                mine = [r for r in e["rows"] if r["reference"].get("case") == case]
                docs |= {r["spec"] for r in mine}
                reps += by_repetition(mine, e.get("required_props") or {}) if mine else []
            if docs:
                cells = [cell([r.get(k) for r in reps], k) for k in keys]
                lines.append(f"| {label} | {case_label} | {len(docs)} | " + " | ".join(cells) + " |")
    return "\n".join(lines)


def load_results(paths: Iterable[Path]) -> list[dict[str, Any]]:
    return [json.loads(p.read_text(encoding="utf-8")) for p in sorted(paths)]


FORMATS = {"wrong_merge_confirmed": ("{:.1f}", "{:.0f}"), "errors": ("{:.1f}", "{:.0f}"),
           "llm_calls_avg": ("{:.2f}", "{:.2f}"), "input_tokens_avg": ("{:,.0f}", "{:,.0f}"),
           "output_tokens_avg": ("{:,.0f}", "{:,.0f}"), "total_tokens_sum": ("{:,.0f}", "{:,.0f}"),
           "cost_usd_sum": ("{:.4f}", "{:.4f}"), "latency_p50": ("{:.1f}", "{:.1f}"), "latency_p99": ("{:.1f}", "{:.1f}")}


def cell(values: list[float | None], key: str) -> str:
    got = [v for v in values if v is not None]
    if not got:
        return "-"
    mean = sum(got) / len(got)
    main, bound = FORMATS.get(key, ("{:.2f}", "{:.2f}"))
    text = main.format(mean)
    if len(got) == 1 or min(got) == max(got):
        return text
    return f"{text} ({bound.format(min(got))}~{bound.format(max(got))})"


def repetitions_of(e: Mapping[str, Any]) -> list[dict[str, float | None]]:
    """표에 쓰는 반복별 지표. 저장된 요약 대신 행에서 다시 계산한다(지표를 더해도 지난 결과로 표를 만들 수 있게)."""
    return by_repetition(e["rows"], e.get("required_props") or {})


def grouped(experiments: list[dict[str, Any]]) -> tuple[list[str], dict[str, list[dict[str, float | None]]]]:
    """(열 이름 순서, 열마다 모든 반복의 지표). 같은 구성의 실험이 여럿이면 반복을 합친다."""
    reps: dict[str, list[dict[str, float | None]]] = defaultdict(list)
    order: dict[str, tuple[int, str]] = {}
    for e in experiments:
        label = config_label(e["metadata"])
        reps[label] += repetitions_of(e)
        order[label] = config_order(e["metadata"])
    return sorted(reps, key=lambda x: order[x]), reps


def table(experiments: list[dict[str, Any]], metrics: tuple[tuple[str, str, str], ...] = METRICS) -> str:
    """구성 × 지표 표(마크다운). 같은 구성의 실험이 여럿이면 모든 반복을 합쳐 평균과 범위를 낸다."""
    labels, reps = grouped(experiments)
    head = "| 지표 | " + " | ".join(labels) + " | 좋은 방향 |"
    lines = [head, "|" + "---|" * (head.count("|") - 1)]
    for key, label, better in metrics:
        cells = [cell([r.get(key) for r in reps[c]], key) for c in labels]
        lines.append(f"| {label} | " + " | ".join(cells) + f" | {better} |")
    return "\n".join(lines)


def legacy_table(experiments: list[dict[str, Any]]) -> str:
    """LangSmith 화면의 평가자 5개와 속성별 점수(prop:*)."""
    labels, reps = grouped(experiments)
    props = sorted({k[3:] for c in labels for r in reps[c] for k in r if k.startswith("ls:prop:")})
    rows = [(f"ls:{k}", label, better) for k, label, better in LEGACY]
    rows += [(f"ls:{k}", k, "↑") for k in props]
    return table(experiments, tuple(rows))


def conditions(experiments: list[dict[str, Any]]) -> str:
    lines = ["| 구성 | 실험 | 모델 | 온톨로지 | 데이터셋·split | 반복 | 예제 | 커밋 |", "|---|---|---|---|---|---|---|---|"]
    for e in sorted(experiments, key=lambda x: config_order(x["metadata"])):
        m = e["metadata"]
        examples = len({r["spec"] for r in e["rows"]})
        reps = len({r["repetition"] for r in e["rows"]})
        lines.append(f"| {config_label(m)} | `{e['experiment']}` | {m.get('model')} | "
                     f"{m.get('ontology_version')} | {m.get('dataset')} · {m.get('split')} | {reps} | "
                     f"{examples} | {m.get('git_commit')} |")
    return "\n".join(lines)


def wrong_cases(experiments: list[dict[str, Any]]) -> str:
    """오병합과 잘못 자동 통과가 난 사양서(구성별, 반복 합계). 결과표 아래 근거로 붙인다."""
    lines = ["| 구성 | 사양서 | 오병합(출력 → 정답) | 잘못 자동 통과 |", "|---|---|---|---|"]
    for e in sorted(experiments, key=lambda x: config_order(x["metadata"])):
        mode = config_label(e["metadata"])
        found: dict[str, list[str]] = defaultdict(list)
        for r in e["rows"]:
            out, ref = r["outputs"], r["reference"]
            truth = ref["same_part_as"] if "same_part_as" in ref else ref.get("duplicate_of")
            if out.get("duplicate_of") and out["duplicate_of"] != truth:
                found[r["spec"]].append(f"merge:{out['duplicate_of']}({out.get('duplicate_verdict')}) → {truth}")
            if out.get("auto_action") == "approve" and answer_wrong(out, ref):
                found[r["spec"]].append("auto")
        for spec, marks in sorted(found.items()):
            merges = sorted({m[6:] for m in marks if m.startswith("merge:")})
            autos = sum(m == "auto" for m in marks)
            lines.append(f"| {mode} | {spec} | {'; '.join(merges) or '-'} | {autos or '-'} |")
    return "\n".join(lines)


def report(experiments: list[dict[str, Any]]) -> str:
    return "\n\n".join(["### 실험 조건", conditions(experiments),
                        "### 구성 × 지표(제안서 지표)", table(experiments),
                        "값은 반복 평균, 괄호는 반복 범위(최소~최대). '-'는 분모가 0이거나 기록이 없음.",
                        "### LangSmith 평가자(예제별 점수 평균)", legacy_table(experiments),
                        *(["### 분류별(시연 데이터셋)", case_table(experiments)] if case_table(experiments) else []),
                        "### 파일 형식별", format_table(experiments),
                        "형식마다 담긴 문서가 다르면 차이가 형식이 아니라 내용 때문일 수 있다. 형식만의 차이는 같은 부품을 "
                        "md·txt·xlsx·csv로 만든 data/gold_kan113_formats(split formats)로 본다.",
                        "### 처리 시간·토큰·비용", table(experiments, USAGE),
                        "처리 시간·토큰·비용은 사용량을 기록하는 코드로 돈 실험에만 있다('-'는 기록 없음). 비용은 eval/usage.py 단가표로 계산.",
                        "### 오병합·잘못 자동 통과 사양서", wrong_cases(experiments)])
