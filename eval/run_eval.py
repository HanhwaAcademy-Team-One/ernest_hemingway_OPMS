"""LangSmith 실험 실행(PRD 12절, Step 9).

    uv run registry eval prepare && uv run python eval/build_dataset.py && uv run python eval/run_eval.py --split smoke

시작할 때 평가 DB(NEO4J_EVAL_URI)의 온톨로지 해시와 시드 지문이 원본과 같은지 확인하고, 다르면 'registry eval prepare 먼저'로 끝낸다.
target은 review_mode="auto", register_mode="dry_run"으로 평가 DB에 돌고, 운영 DB는 호출마다 새 임시 SQLite 파일이다.
실험 전후 운영·평가 Neo4j의 :Part 수를 비교해 달라지면 실패로 끝낸다.
"""

from __future__ import annotations

import argparse
import sys
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from eval.build_dataset import DATASET  # noqa: E402
from eval.evaluators import EVALUATORS  # noqa: E402
from eval.target import TargetDeps, run_target  # noqa: E402
from registry import eval_db  # noqa: E402
from registry.config import Settings, get_settings  # noqa: E402
from registry.llm.client import get_chat_model, prompt_hashes, prompt_versions  # noqa: E402
from registry.ontology.compile import compile_ontology  # noqa: E402
from registry.ontology.source import Neo4jOntologySource  # noqa: E402
from registry.stores.neo4j_client import Neo4jClient  # noqa: E402
from registry.stores.product_repo import Neo4jProductRepo  # noqa: E402

MAX_CALLS_PER_SPEC = 3  # 매핑 1 + 추출 2(settings.llm.max_calls_per_invocation). auto 모드는 첫 검토 뒤 LLM을 부르지 않는다


def experiment_metadata(settings: Settings, ontology_version: str, args: argparse.Namespace) -> dict[str, Any]:
    return {
        "model": settings.LLM_MODEL, "prompt_versions": prompt_versions(), "prompt_hashes": prompt_hashes(),
        "ontology_version": ontology_version,
        "temperature": settings.llm.temperature, "reasoning_effort": settings.llm.reasoning_effort,
        "request_timeout": settings.llm.request_timeout,
        "repetitions": args.repetitions, "split": args.split, "dataset": DATASET,
    }


def experiment_prefix(settings: Settings) -> str:
    v = prompt_versions()
    return f"{settings.LLM_MODEL}-cm{v['class_mapping']}-ex{v['extract']}-rt{v['extract_retry']}"


def main(argv: list[str] | None = None) -> int:
    from langsmith import Client, evaluate

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", choices=["smoke", "full"], default="smoke")
    parser.add_argument("--repetitions", type=int, default=1, help="반복 수(기본 1, 발표용 수치만 3)")
    parser.add_argument("--max-concurrency", type=int, default=2)
    args = parser.parse_args(argv)

    settings = get_settings()
    compiled = compile_ontology(ROOT / settings.ONTOLOGY_DIR, issue_levels=settings.issue_levels)
    seed_dir = ROOT / "data" / "seed"
    with Neo4jClient.from_conn(settings.neo4j_conn("eval")) as eval_client, \
            Neo4jClient.from_conn(settings.neo4j_conn("main")) as main_client:
        problems = eval_db.check(eval_client, compiled, seed_dir)
        if problems:
            print("평가 DB가 원본과 다르다. registry eval prepare 먼저:\n  " + "\n  ".join(problems), file=sys.stderr)
            return 2
        before = {"main": eval_db.part_count(main_client), "eval": eval_db.part_count(eval_client)}

        client = Client()
        examples = list(client.list_examples(dataset_name=DATASET, splits=[args.split]))
        print(f"예제 {len(examples)}건 × 반복 {args.repetitions} × 실행당 최대 {MAX_CALLS_PER_SPEC}회 "
              f"= LLM 호출 최대 {len(examples) * args.repetitions * MAX_CALLS_PER_SPEC}회")
        ontology = Neo4jOntologySource(eval_client)
        llm = get_chat_model(settings)
        with tempfile.TemporaryDirectory(prefix="registry-eval-") as work:
            fmt = settings.part_no.to_format()
            deps = TargetDeps(settings=settings, ontology=ontology, products=lambda: Neo4jProductRepo(eval_client, fmt=fmt),
                              llm=lambda _inputs: llm, work_dir=Path(work))
            results = evaluate(
                lambda inputs: run_target(inputs, deps), data=examples, evaluators=EVALUATORS,
                experiment_prefix=experiment_prefix(settings),
                metadata=experiment_metadata(settings, compiled.version, args),
                num_repetitions=args.repetitions, max_concurrency=args.max_concurrency, client=client)
        after = {"main": eval_db.part_count(main_client), "eval": eval_db.part_count(eval_client)}

    name = results.experiment_name
    try:
        url = client.read_project(project_name=name).url
    except Exception:  # noqa: BLE001  # URL은 보고용이라 못 얻어도 실험은 끝났다
        url = None
    print(f"실험: {name}" + (f"\n{url}" if url else ""))
    print(f":Part 수 전→후 운영 {before['main']}→{after['main']}, 평가 {before['eval']}→{after['eval']}")
    return 0 if before == after else 1


if __name__ == "__main__":
    raise SystemExit(main())
