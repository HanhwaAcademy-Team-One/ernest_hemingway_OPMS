"""KAN-113 실험 결과 파일과 결과표(docs/changes/KAN-113-ontology-ablation.md 8절·6.2절 첫 완료 조건).

run_eval.py가 실험마다 eval/results/<실험 이름>.json을 남기고, eval/report.py가 그 파일들로 구성 × 지표 표를 만든다.
결과표는 LangSmith에 다시 접속하지 않고 이 파일만 읽는다(웹 대시보드 D1도 같은 파일을 읽게 할 수 있다).

반복: langsmith.evaluate(num_repetitions=N)는 예제마다 N번 돈다. 행에 반복 번호가 없으므로 예제별로 나온 순서를 반복 번호로 삼는다.
반복별 지표는 그 번호의 행만 모아 계산하고, 표에는 반복 평균과 범위(최소~최대)를 적는다.
"""

from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from eval.evaluators import answer_wrong, kan113_metrics, same_value

RESULTS_DIR = Path(__file__).resolve().parent / "results"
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


def summarize(rows: list[dict[str, Any]], required: Mapping[str, list[str]]) -> dict[str, float | None]:
    metrics = kan113_metrics([r["outputs"] for r in rows], [r["reference"] for r in rows], required)
    return {**{m["key"]: m["score"] for m in metrics["results"]}, **accuracy(rows)}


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


def load_results(paths: Iterable[Path]) -> list[dict[str, Any]]:
    return [json.loads(p.read_text(encoding="utf-8")) for p in sorted(paths)]


def cell(values: list[float | None], key: str) -> str:
    got = [v for v in values if v is not None]
    if not got:
        return "-"
    mean = sum(got) / len(got)
    if key == "wrong_merge_confirmed":
        text = f"{mean:.1f}"
        return text if len(got) == 1 or min(got) == max(got) else f"{text} ({min(got):.0f}~{max(got):.0f})"
    text = f"{mean:.2f}"
    return text if len(got) == 1 or min(got) == max(got) else f"{text} ({min(got):.2f}~{max(got):.2f})"


def table(experiments: list[dict[str, Any]]) -> str:
    """구성 × 지표 표(마크다운). 같은 구성의 실험이 여럿이면 모든 반복을 합쳐 평균과 범위를 낸다."""
    by_config: dict[str, list[dict[str, Any]]] = defaultdict(list)
    order: dict[str, tuple[int, str]] = {}
    for e in experiments:
        label = config_label(e["metadata"])
        by_config[label].append(e)
        order[label] = config_order(e["metadata"])
    labels = sorted(by_config, key=lambda x: order[x])
    head = "| 지표 | " + " | ".join(labels) + " | 좋은 방향 |"
    lines = [head, "|" + "---|" * (head.count("|") - 1)]
    for key, label, better in METRICS:
        cells = [cell([rep.get(key) for e in by_config[c] for rep in e["repetitions"]], key) for c in labels]
        lines.append(f"| {label} | " + " | ".join(cells) + f" | {better} |")
    return "\n".join(lines)


def conditions(experiments: list[dict[str, Any]]) -> str:
    lines = ["| 구성 | 실험 | 모델 | 온톨로지 | 데이터셋·split | 반복 | 예제 | 커밋 |", "|---|---|---|---|---|---|---|---|"]
    for e in experiments:
        m = e["metadata"]
        examples = len({r["spec"] for r in e["rows"]})
        lines.append(f"| {config_label(m)} | `{e['experiment']}` | {m.get('model')} | "
                     f"{m.get('ontology_version')} | {m.get('dataset')} · {m.get('split')} | {len(e['repetitions'])} | "
                     f"{examples} | {m.get('git_commit')} |")
    return "\n".join(lines)


def wrong_cases(experiments: list[dict[str, Any]]) -> str:
    """오병합과 잘못 자동 통과가 난 사양서(구성별, 반복 합계). 결과표 아래 근거로 붙인다."""
    lines = ["| 구성 | 사양서 | 오병합(출력 → 정답) | 잘못 자동 통과 |", "|---|---|---|---|"]
    for e in experiments:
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
    return "\n\n".join(["### 실험 조건", conditions(experiments), "### 구성 × 지표", table(experiments),
                        "값은 반복 평균, 괄호는 반복 범위(최소~최대). '-'는 분모가 0.",
                        "### 오병합·잘못 자동 통과 사양서", wrong_cases(experiments)])
