"""data/gold/*.json → LangSmith 데이터셋 spec-extraction-v0(PRD 12절, Step 9).

inputs = gold.inputs + source_path, outputs = 정답 필드. checkpoints·traps와 .llm.json은 올리지 않는다.
이미 같은 source_path의 예제가 있으면 만들지 않는다(다시 돌려도 중복 예제가 생기지 않는다).
한 문서에 부품이 여럿인 사양서의 gold(최상위에 candidates, CR-012 4.9절)는 건너뛴다. 평가 target은 문서 하나 = 결과 하나다.

    uv run python eval/build_dataset.py [--split smoke]
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from registry.llm.gold_llm import is_multi_candidate  # noqa: E402  # ROOT를 sys.path에 넣은 뒤에 가져온다

log = logging.getLogger(__name__)

DATASET = "spec-extraction-v0"
GOLD_DIR = ROOT / "data" / "gold"
ANSWER_FIELDS = ("class_code", "props", "expected_issue_codes", "duplicate_of", "duplicate_verdict")


def gold_examples(gold_dir: Path = GOLD_DIR) -> list[dict[str, Any]]:
    examples = []
    for path in sorted(p for p in gold_dir.glob("*.json") if not p.name.endswith(".llm.json")):
        gold = json.loads(path.read_text(encoding="utf-8"))
        if is_multi_candidate(gold):
            log.info("다중 후보 gold는 데이터셋에 넣지 않는다: %s", path.name)
            continue
        inputs = {**gold["inputs"], "source_path": f"data/specs/{gold['source']}"}
        outputs = {k: gold[k] for k in ANSWER_FIELDS}
        examples.append({"inputs": inputs, "outputs": outputs, "metadata": {"spec": path.stem}})
    return examples


def main(argv: list[str] | None = None) -> int:
    from langsmith import Client, schemas

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", default="smoke")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    client = Client()
    dataset = (client.read_dataset(dataset_name=DATASET) if client.has_dataset(dataset_name=DATASET)
               else client.create_dataset(DATASET, description="가상 사양서 gold의 정답(PRD 12절)"))
    have = {e.inputs.get("source_path") for e in client.list_examples(dataset_id=dataset.id)}
    new = [e for e in gold_examples() if e["inputs"]["source_path"] not in have]
    if new:
        client.create_examples(dataset_id=dataset.id, examples=[
            schemas.ExampleCreate(inputs=e["inputs"], reference_outputs=e["outputs"], metadata=e["metadata"],
                                  split=args.split)
            for e in new])
    print(f"데이터셋 {DATASET}: 새 예제 {len(new)}건, 이미 있던 예제 {len(have)}건")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
