"""data/gold/*.json → LangSmith 데이터셋 spec-extraction-v0(PRD 12절, Step 9).

inputs = gold.inputs + source_path, outputs = 정답 필드. checkpoints·traps와 .llm.json은 올리지 않는다.
이미 같은 source_path의 예제가 있으면 만들지 않는다(다시 돌려도 중복 예제가 생기지 않는다).

    uv run python eval/build_dataset.py [--split smoke]

[2차] 화면 테스트용 samples 정답(data/gold_samples)을 별도 분할로 올릴 때는 옵션 세 개를 같이 준다.

    uv run python eval/build_dataset.py --split samples --gold-dir data/gold_samples --source-dir data/samples

옵션을 주지 않으면 예전과 똑같이 data/gold의 정답을 data/specs 문서 기준으로 올린다(1차 smoke와 같은 동작).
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
SOURCE_DIR = "data/specs"  # [2차] 문서가 있는 폴더의 기본값. 예전에는 아래 f-string에 data/specs로 박혀 있었다
ANSWER_FIELDS = ("class_code", "props", "expected_issue_codes", "duplicate_of", "duplicate_verdict")


# [2차] source_dir 인자를 추가했다. 기본값이 예전 값(data/specs)이라 기존 호출은 그대로 동작한다.
def gold_examples(gold_dir: Path = GOLD_DIR, source_dir: str = SOURCE_DIR) -> list[dict[str, Any]]:
    examples = []
    for path in sorted(p for p in gold_dir.glob("*.json") if not p.name.endswith(".llm.json")):
        gold = json.loads(path.read_text(encoding="utf-8"))
        # [2차] 문서 경로를 source_dir로 만든다(예전: f"data/specs/{gold['source']}" 고정)
        inputs = {**gold["inputs"], "source_path": f"{source_dir}/{gold['source']}"}
        outputs = {k: gold[k] for k in ANSWER_FIELDS}
        examples.append({"inputs": inputs, "outputs": outputs, "metadata": {"spec": path.stem}})
    return examples


def main(argv: list[str] | None = None) -> int:
    from langsmith import Client, schemas

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", default="smoke")
    # [2차] 정답 JSON이 있는 폴더(프로젝트 루트 기준). samples는 data/gold_samples에 둔다
    # data/gold는 다른 gold 테스트가 읽으므로, 파서 기대값이 없는 samples 정답은 섞지 않는다.
    parser.add_argument("--gold-dir", default="data/gold")
    # [2차] 평가 대상 문서가 있는 폴더. 정답 JSON의 source(파일 이름) 앞에 붙는다
    parser.add_argument("--source-dir", default=SOURCE_DIR)
    args = parser.parse_args(argv)
    client = Client()
    dataset = (client.read_dataset(dataset_name=DATASET) if client.has_dataset(dataset_name=DATASET)
               else client.create_dataset(DATASET, description="가상 사양서 gold의 정답(PRD 12절)"))
    have = {e.inputs.get("source_path") for e in client.list_examples(dataset_id=dataset.id)}
    # [2차] 폴더 두 개를 인자로 넘긴다. 같은 source_path가 이미 있으면 건너뛴다(정답을 고쳐도 기존 예제는 갱신되지 않는다)
    new = [e for e in gold_examples(ROOT / args.gold_dir, args.source_dir)
           if e["inputs"]["source_path"] not in have]
    if new:
        client.create_examples(dataset_id=dataset.id, examples=[
            schemas.ExampleCreate(inputs=e["inputs"], reference_outputs=e["outputs"], metadata=e["metadata"],
                                  split=args.split)
            for e in new])
    print(f"데이터셋 {DATASET}: 새 예제 {len(new)}건, 이미 있던 예제 {len(have)}건")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())