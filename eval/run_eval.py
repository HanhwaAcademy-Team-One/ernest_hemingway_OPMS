"""LangSmith 실험 실행(PRD 12절, Step 9).

    uv run registry eval prepare && uv run python eval/build_dataset.py && uv run python eval/run_eval.py --split smoke

시작할 때 평가 DB(NEO4J_EVAL_URI)의 온톨로지 해시와 시드 지문이 원본과 같은지 확인하고, 다르면 'registry eval prepare 먼저'로 끝낸다.
target은 review_mode="auto", register_mode="dry_run"으로 평가 DB에 돌고, 운영 DB는 호출마다 새 임시 SQLite 파일이다(기본 --ops-db temp).
--ops-db eval이면 운영 DB로 평가 PostgreSQL(EVAL_DATABASE_URL, registry eval prepare가 준비한 곳)을 같이 쓴다(CR-009 G32).
EVAL_DATABASE_URL이 없거나 PostgreSQL이 아니거나, 평가 표지·HEAD가 아니면 시작하지 않는다(종료 코드 2). 체크포인터는 늘 InMemorySaver다.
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
from registry import dburl, eval_db  # noqa: E402
from registry.config import Settings, get_settings  # noqa: E402
from registry.llm.client import get_chat_model, prompt_hashes, prompt_versions  # noqa: E402
from registry.ontology.compile import compile_ontology  # noqa: E402
from registry.ontology.source import Neo4jOntologySource  # noqa: E402
from registry.stores.neo4j_client import Neo4jClient  # noqa: E402
from registry.stores.ops_repo import SqlOpsRepo  # noqa: E402
from registry.stores.product_repo import Neo4jProductRepo  # noqa: E402

OPS_DB_CHOICES = ("temp", "eval")  # 평가 target의 운영 DB: 호출마다 임시 SQLite(기본) / 평가 PostgreSQL
MAX_CALLS_PER_SPEC = 3  # 매핑 1 + 추출 2(settings.llm.max_calls_per_invocation). auto 모드는 첫 검토 뒤 LLM을 부르지 않는다


def experiment_metadata(settings: Settings, ontology_version: str, args: argparse.Namespace) -> dict[str, Any]:
    return {
        "model": settings.LLM_MODEL, "prompt_versions": prompt_versions(), "prompt_hashes": prompt_hashes(),
        "ontology_version": ontology_version,
        "temperature": settings.llm.temperature, "reasoning_effort": settings.llm.reasoning_effort,
        "request_timeout": settings.llm.request_timeout,
        "repetitions": args.repetitions, "split": args.split, "dataset": DATASET,
        "ops_db": args.ops_db, "tag": args.tag,
    }


def experiment_prefix(settings: Settings, tag: str | None = None) -> str:
    v = prompt_versions()
    base = f"{settings.LLM_MODEL}-cm{v['class_mapping']}-ex{v['extract']}-rt{v['extract_retry']}"
    return f"{base}-{tag}" if tag else base


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    # [2차] samples: 화면 테스트용 가상 사양서 15건(중복 case 제외). data/gold_samples 정답을
    # build_dataset.py --split samples --gold-dir data/gold_samples --source-dir data/samples 로 올린 분할
    # [3차] thread: 나사 규격(threadSize) 표기 변형 10건, diverse: 오류·누락·동의어 등 다양한 case 13건
    # (data/gold_samples_thread|diverse + data/samples_thread|diverse), holdout: 개선 확인용 새 case 6건(data/*_holdout). 다중 품목(multi)은 State가 품목 1개 기준이라 아직 없다
    parser.add_argument("--split", choices=["smoke", "full", "samples", "thread", "diverse", "holdout"], default="smoke")
    parser.add_argument("--tag", default=None,
                        help="실험 이름 끝에 붙일 꼬리표(예: before / after). 개선 전후 실험을 이름으로 구분한다")
    parser.add_argument("--repetitions", type=int, default=1, help="반복 수(기본 1, 발표용 수치만 3)")
    parser.add_argument("--max-concurrency", type=int, default=2)
    parser.add_argument("--ops-db", choices=OPS_DB_CHOICES, default="temp",
                        help="target의 운영 DB: temp(호출마다 임시 SQLite, 기본) 또는 eval(평가 PostgreSQL EVAL_DATABASE_URL)")
    return parser.parse_args(argv)


def ops_db_problem(settings: Settings, choice: str) -> str | None:
    """--ops-db 값이 이 설정에서 쓸 수 있는지(접속 전). None이면 된다."""
    if choice != "eval":
        return None
    if not settings.EVAL_DATABASE_URL:
        return "--ops-db eval에는 EVAL_DATABASE_URL이 필요하다(.env). 없으면 기본(--ops-db temp)으로 돌린다"
    if not dburl.is_postgres(settings.EVAL_DATABASE_URL):
        return f"--ops-db eval의 EVAL_DATABASE_URL이 PostgreSQL이 아니다: {dburl.shown(settings.EVAL_DATABASE_URL)}"
    return None


def open_eval_ops(settings: Settings) -> tuple[SqlOpsRepo | None, list[str]]:
    """평가 PostgreSQL 운영 DB 저장소(서버 풀: target이 max_concurrency 스레드에서 돈다)와 시작 전 확인 결과."""
    from registry.stores import eval_ops_db

    try:
        problems = eval_ops_db.check(settings.EVAL_DATABASE_URL, settings.DATABASE_URL, settings.postgres)
    except eval_ops_db.EvalOpsRefused as exc:
        return None, [str(exc)]
    if problems:
        return None, problems
    return SqlOpsRepo(settings.EVAL_DATABASE_URL, pg=settings.postgres, application_name=eval_ops_db.EVAL_APP,
                      pool="server"), []


def main(argv: list[str] | None = None) -> int:
    from langsmith import Client, evaluate

    args = parse_args(argv)
    settings = get_settings()
    problem = ops_db_problem(settings, args.ops_db)
    if problem:
        print(problem, file=sys.stderr)
        return 2
    compiled = compile_ontology(ROOT / settings.ONTOLOGY_DIR, issue_levels=settings.issue_levels)
    seed_dir = ROOT / "data" / "seed"
    with Neo4jClient.from_conn(settings.neo4j_conn("eval")) as eval_client, \
            Neo4jClient.from_conn(settings.neo4j_conn("main")) as main_client:
        problems = eval_db.check(eval_client, compiled, seed_dir)
        if problems:
            print("평가 DB가 원본과 다르다. registry eval prepare 먼저:\n  " + "\n  ".join(problems), file=sys.stderr)
            return 2
        shared_ops = None
        if args.ops_db == "eval":
            shared_ops, problems = open_eval_ops(settings)
            if problems:
                print("평가 PostgreSQL이 준비되지 않았다. registry eval prepare 먼저:\n  " + "\n  ".join(problems),
                      file=sys.stderr)
                return 2
        before = {"main": eval_db.part_count(main_client), "eval": eval_db.part_count(eval_client)}

        client = Client()
        examples = list(client.list_examples(dataset_name=DATASET, splits=[args.split]))
        print(f"예제 {len(examples)}건 × 반복 {args.repetitions} × 실행당 최대 {MAX_CALLS_PER_SPEC}회 "
              f"= LLM 호출 최대 {len(examples) * args.repetitions * MAX_CALLS_PER_SPEC}회")
        ontology = Neo4jOntologySource(eval_client)
        llm = get_chat_model(settings)
        try:
            with tempfile.TemporaryDirectory(prefix="registry-eval-") as work:
                fmt = settings.part_no.to_format()
                deps = TargetDeps(settings=settings, ontology=ontology,
                                  products=lambda: Neo4jProductRepo(eval_client, fmt=fmt),
                                  llm=lambda _inputs: llm, work_dir=Path(work), shared_ops=shared_ops)
                results = evaluate(
                    lambda inputs: run_target(inputs, deps), data=examples, evaluators=EVALUATORS,
                    experiment_prefix=experiment_prefix(settings, args.tag),
                    metadata=experiment_metadata(settings, compiled.version, args),
                    num_repetitions=args.repetitions, max_concurrency=args.max_concurrency, client=client)
        finally:
            if shared_ops is not None:
                shared_ops.close()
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