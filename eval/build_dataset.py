"""data/gold/*.json → LangSmith 데이터셋 spec-extraction-v0(PRD 12절, Step 9).

inputs = gold.inputs + source_path, outputs = 정답 필드. checkpoints·traps와 .llm.json은 올리지 않는다.
이미 같은 source_path의 예제가 있으면 만들지 않는다(다시 돌려도 중복 예제가 생기지 않는다).
있는 예제의 정답은 갱신하지 않는다. gold 정답이 바뀌면 --dataset으로 새 데이터셋을 만든다(KAN-113: KAN-112의 피치 필수 뒤
spec-extraction-v0의 정답이 11/03 그대로라 피치가 날조로 채점됐다).
LangSmith 키(LANGSMITH_API_KEY)는 .env에서 읽는다(시작할 때 get_settings로 .env를 환경에 올린다. 환경 변수가 우선한다).
한 문서에 부품이 여럿인 사양서의 gold(최상위에 candidates, CR-012 4.9절)는 건너뛴다. 평가 target은 문서 하나 = 결과 하나다.

    uv run python eval/build_dataset.py [--split smoke] [--dataset 이름] [--gold-dir data/gold]

gold의 source가 '폴더/파일'이면 data/ 아래 경로로, 파일 이름만이면 data/specs/ 아래로 읽는다(KAN-113: data/gold_kan113은
data/samples·data/samples_kan113의 사양서를 가리킨다). 정답 필드는 gold에 있는 것만 올린다. data/gold_kan113은 이슈 코드와
중복 판정 기대값 없이 실제 정답(같은 부품 품번 same_part_as)만 적으므로 평가자는 없는 필드를 채점하지 않는다.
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

from registry.config import get_settings  # noqa: E402  # ROOT를 sys.path에 넣은 뒤에 가져온다
from registry.llm.gold_llm import is_multi_candidate  # noqa: E402

log = logging.getLogger(__name__)

DATASET = "spec-extraction-v0"
GOLD_DIR = ROOT / "data" / "gold"
ANSWER_FIELDS = ("class_code", "props", "expected_issue_codes", "duplicate_of", "duplicate_verdict", "same_part_as",
                 "case", "expected_route")  # case·expected_route: 분류·기대 결과가 있는 정답에만


def source_path(source: str) -> str:
    """gold의 source를 저장소 기준 경로로. '폴더/파일'이면 data/ 아래, 파일 이름만이면 data/specs/ 아래(기존 gold)."""
    return f"data/{source}" if "/" in source else f"data/specs/{source}"


def gold_examples(gold_dir: Path = GOLD_DIR, exclude_ext: tuple[str, ...] = ()) -> list[dict[str, Any]]:
    """exclude_ext: 뺄 원본 확장자(예: ('pdf',) — 지금 브랜치가 읽지 못하는 형식)."""
    examples = []
    for path in sorted(p for p in gold_dir.glob("*.json") if not p.name.endswith(".llm.json")):
        gold = json.loads(path.read_text(encoding="utf-8"))
        if is_multi_candidate(gold):
            log.info("다중 후보 gold는 데이터셋에 넣지 않는다: %s", path.name)
            continue
        if gold["source"].rsplit(".", 1)[-1].lower() in exclude_ext:
            log.info("평가에서 빼는 형식: %s", path.name)
            continue
        inputs = {**gold["inputs"], "source_path": source_path(gold["source"])}
        outputs = {k: gold[k] for k in ANSWER_FIELDS if k in gold}
        metadata = {"spec": path.stem, **({"note": gold["note"]} if gold.get("note") else {})}
        examples.append({"inputs": inputs, "outputs": outputs, "metadata": metadata})
    return examples


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", default="smoke")
    parser.add_argument("--dataset", default=DATASET, help=f"LangSmith 데이터셋 이름(기본 {DATASET})")
    parser.add_argument("--gold-dir", type=Path, default=GOLD_DIR, help="정답 폴더(기본 data/gold)")
    parser.add_argument("--exclude-ext", nargs="*", default=[], help="뺄 원본 확장자(예: pdf — PDF 지원 KAN-116이 main에 들어오기 전)")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    from langsmith import Client, schemas

    args = parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    get_settings()  # .env를 환경에 올린다. langsmith.Client는 LANGSMITH_API_KEY를 환경에서만 읽는다
    client = Client()
    name = args.dataset
    dataset = (client.read_dataset(dataset_name=name) if client.has_dataset(dataset_name=name)
               else client.create_dataset(name, description="가상 사양서 gold의 정답(PRD 12절)"))
    have = {e.inputs.get("source_path") for e in client.list_examples(dataset_id=dataset.id)}
    new = [e for e in gold_examples(args.gold_dir, tuple(x.lower().lstrip(".") for x in args.exclude_ext)) if e["inputs"]["source_path"] not in have]
    if new:
        client.create_examples(dataset_id=dataset.id, examples=[
            schemas.ExampleCreate(inputs=e["inputs"], reference_outputs=e["outputs"], metadata=e["metadata"],
                                  split=args.split)
            for e in new])
    print(f"데이터셋 {name}: 새 예제 {len(new)}건, 이미 있던 예제 {len(have)}건")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
