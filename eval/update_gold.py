"""LangSmith 데이터셋의 예제 하나의 정답(reference outputs)을 gold 파일 내용으로 바꾼다.

build_dataset.py는 이미 있는 예제(source_path 기준)를 건너뛰므로, 정답을 고친 뒤에는 이 스크립트로 반영한다.

    uv run python eval/update_gold.py data/gold_samples_diverse/diverse_07_flange_missing_diameter.json            # 미리 보기(바꾸지 않음)
    uv run python eval/update_gold.py data/gold_samples_diverse/diverse_07_flange_missing_diameter.json --apply    # 실제 반영
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from eval.build_dataset import DATASET  # noqa: E402


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if len(args) != 1:
        print(__doc__)
        return 2
    gold = json.loads(Path(args[0]).read_text(encoding="utf-8"))
    new_outputs = {key: gold.get(key) for key in
                   ("class_code", "duplicate_of", "duplicate_verdict", "expected_issue_codes", "props")}
    try:
        from dotenv import load_dotenv

        load_dotenv()
    except ImportError:
        pass
    from langsmith import Client

    client = Client()
    hits = [e for e in client.list_examples(dataset_name=DATASET)
            if (e.inputs or {}).get("source_path", "").endswith(gold["source"])]
    if len(hits) != 1:
        print(f"{gold['source']}에 맞는 예제가 {len(hits)}건이다. 1건이어야 하므로 중단한다")
        return 1
    example = hits[0]
    print(f"예제 {example.id} ({(example.inputs or {}).get('source_path')})")
    print("현재 정답:", json.dumps(example.outputs, ensure_ascii=False))
    print("바꿀 정답:", json.dumps(new_outputs, ensure_ascii=False))
    if "--apply" not in sys.argv:
        print("미리 보기만 했다. 반영하려면 --apply를 붙인다")
        return 0
    client.update_example(example_id=example.id, outputs=new_outputs)
    print("반영했다")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
