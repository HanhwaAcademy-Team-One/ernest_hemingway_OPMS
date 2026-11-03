"""data/gold/*.json → LangSmith 데이터셋 spec-extraction-v0(PRD 12절, Step 9).

inputs = gold.inputs + source_path, outputs = 정답 필드. checkpoints·traps와 .llm.json은 올리지 않는다.
이미 같은 source_path의 예제가 있으면 만들지 않는다(다시 돌려도 중복 예제가 생기지 않는다).

    uv run python eval/build_dataset.py [--split smoke]
    # [2차] 화면 테스트용 가상 사양서(samples) 분할. gold와 사양서 폴더를 따로 지정한다
    uv run python eval/build_dataset.py --split samples --gold-dir data/gold_samples --source-dir data/samples
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DATASET = "spec-extraction-v0"
GOLD_DIR = ROOT / "data" / "gold"
SOURCE_DIR = "data/specs"  # source_path의 기본 폴더(저장소 루트 기준 상대 경로)
ANSWER_FIELDS = ("class_code", "props", "expected_issue_codes", "duplicate_of", "duplicate_verdict")


def gold_examples(gold_dir: Path = GOLD_DIR, source_dir: str = SOURCE_DIR) -> list[dict[str, Any]]:
    src = Path(source_dir).as_posix().rstrip("/")
    examples = []
    for path in sorted(p for p in gold_dir.glob("*.json") if not p.name.endswith(".llm.json")):
        gold = json.loads(path.read_text(encoding="utf-8"))
        inputs = {**gold["inputs"], "source_path": f"{src}/{gold['source']}"}
        outputs = {k: gold[k] for k in ANSWER_FIELDS}
        examples.append({"inputs": inputs, "outputs": outputs, "metadata": {"spec": path.stem}})
    return examples


def _resolve(p: str | Path) -> Path:
    p = Path(p)
    return p if p.is_absolute() else ROOT / p


def main(argv: list[str] | None = None) -> int:
    from langsmith import Client, schemas

    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--split", default="smoke")
    parser.add_argument("--gold-dir", default=str(GOLD_DIR.relative_to(ROOT)), help="gold JSON 폴더(기본 data/gold)")
    parser.add_argument("--source-dir", default=SOURCE_DIR, help="사양서 원본 폴더, 저장소 루트 기준(기본 data/specs)")
    args = parser.parse_args(argv)

    gold_dir = _resolve(args.gold_dir)
    candidates = gold_examples(gold_dir, args.source_dir)
    if not candidates:
        print(f"gold JSON이 없다: {gold_dir}", file=sys.stderr)
        return 2
    missing = [e["inputs"]["source_path"] for e in candidates if not (ROOT / e["inputs"]["source_path"]).exists()]
    if missing:  # 올리는 것은 막지 않지만, 실험에서 이 예제들이 실패한다
        print("[경고] 사양서 원본이 없다: " + ", ".join(missing), file=sys.stderr)

    client = Client()
    dataset = (client.read_dataset(dataset_name=DATASET) if client.has_dataset(dataset_name=DATASET)
               else client.create_dataset(DATASET, description="가상 사양서 gold의 정답(PRD 12절)"))
    have = {e.inputs.get("source_path") for e in client.list_examples(dataset_id=dataset.id)}
    new = [e for e in candidates if e["inputs"]["source_path"] not in have]
    if new:
        client.create_examples(dataset_id=dataset.id, examples=[
            schemas.ExampleCreate(inputs=e["inputs"], reference_outputs=e["outputs"], metadata=e["metadata"],
                                  split=args.split)
            for e in new])
    print(f"데이터셋 {DATASET}: split={args.split}, 새 예제 {len(new)}건, 이미 있던 예제 {len(have)}건")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())