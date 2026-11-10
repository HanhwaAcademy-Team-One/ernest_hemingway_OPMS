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
from eval.evaluators import EVALUATORS, kan113_summary, required_by_class  # noqa: E402
from eval.modes import MODES, eval_prompt_hashes, eval_prompt_versions, load_catalog, node_overrides  # noqa: E402
from eval.results import RESULTS_DIR, save_results  # noqa: E402
from eval.target import TargetDeps, run_measured  # noqa: E402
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
        "repetitions": args.repetitions, "split": ",".join(args.split), "dataset": args.dataset,
        "seed_dir": Path(args.seed_dir).as_posix(),
        "ops_db": args.ops_db,
        "ontology_dir": Path(args.ontology_dir).as_posix(),
        "ontology_mode": args.mode,  # KAN-113 구성: none(ⓐ LLM만)·vocab(ⓑ LLM + 온톨로지 어휘)·full(ⓒ 온톨로지 전체)
        "eval_prompt_versions": eval_prompt_versions() if args.mode != "full" else {},
        "eval_prompt_hashes": eval_prompt_hashes() if args.mode != "full" else {},
        "git_commit": git_commit(),
    }


def git_commit() -> str:
    """실험 코드의 커밋. 추적 중인 파일에 커밋하지 않은 변경이 있으면 -dirty(결과 파일 같은 새 파일은 보지 않는다).
    git이 없으면 unknown."""
    import subprocess

    def git(*args: str) -> str:
        return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()

    try:
        head = git("rev-parse", "--short", "HEAD")
        dirty = git("status", "--porcelain", "--untracked-files=no")
    except (OSError, subprocess.CalledProcessError):
        return "unknown"
    return f"{head}-dirty" if dirty else head


def experiment_prefix(settings: Settings, mode: str = "full") -> str:
    v = prompt_versions()
    base = f"{settings.LLM_MODEL}-cm{v['class_mapping']}-ex{v['extract']}-rt{v['extract_retry']}"
    return base if mode == "full" else f"{base}-{mode}"


def experiment_prefix_for(settings: Settings, args: argparse.Namespace) -> str:
    """실험 이름: 구성(-none·-vocab·-full_class)과 실험 온톨로지 사본(-ont-<폴더>)을 붙인다."""
    prefix = experiment_prefix(settings, args.mode)
    folder = Path(args.ontology_dir)
    return prefix if folder.as_posix() == "ontology" else f"{prefix}-ont-{folder.name}"


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", nargs="+", choices=["smoke", "full", "kan113", "formats", "demo"], default=["smoke"],
                        help="데이터셋 split(여럿 가능, 예: --split smoke kan113 formats)")
    parser.add_argument("--repetitions", type=int, default=1, help="반복 수(기본 1, 발표용 수치만 3)")
    parser.add_argument("--max-concurrency", type=int, default=2)
    parser.add_argument("--dataset", default=DATASET, help=f"LangSmith 데이터셋 이름(기본 {DATASET})")
    parser.add_argument("--seed-dir", type=Path, default=ROOT / "data" / "seed",
                        help="평가 DB 시드 폴더(registry eval prepare --seed-dir와 같아야 한다. KAN-113은 data/seed_kan113)")
    parser.add_argument("--mode", choices=MODES, default="full",
                        help="KAN-113 구성: none(ⓐ LLM만), vocab(ⓑ LLM + 온톨로지 어휘), full(ⓒ 온톨로지 전체, 기본)")
    parser.add_argument("--ontology-dir", type=Path, default=Path("ontology"),
                        help="평가 DB에 올린 온톨로지 원본(registry eval prepare --src와 같아야 한다. 실험 사본은 eval/ontology_variants/...)")
    parser.add_argument("--results-dir", type=Path, default=RESULTS_DIR, help="실험 결과 JSON을 남길 폴더(결과표의 입력)")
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


def flush_traces(client: Any) -> None:
    """LangSmith는 실행 기록을 백그라운드에서 모아 보낸다. 끝나기 전에 남은 기록을 다 보낸다(KAN-113: 프로세스가 먼저 끝나
    실험 화면의 Progress가 111 중 0~39 runs로만 보였다). 실험 클라이언트와 LangChain 노드 추적 클라이언트를 모두 비운다."""
    from langchain_core.tracers.langchain import wait_for_all_tracers

    client.flush()
    wait_for_all_tracers()


def main(argv: list[str] | None = None) -> int:
    from langsmith import Client, evaluate

    args = parse_args(argv)
    settings = get_settings()
    problem = ops_db_problem(settings, args.ops_db)
    if problem:
        print(problem, file=sys.stderr)
        return 2
    ontology_dir = args.ontology_dir if args.ontology_dir.is_absolute() else ROOT / args.ontology_dir
    compiled = compile_ontology(ontology_dir, issue_levels=settings.issue_levels)
    seed_dir = args.seed_dir if args.seed_dir.is_absolute() else ROOT / args.seed_dir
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
        examples = list(client.list_examples(dataset_name=args.dataset, splits=args.split))
        print(f"예제 {len(examples)}건 × 반복 {args.repetitions} × 실행당 최대 {MAX_CALLS_PER_SPEC}회 "
              f"= LLM 호출 최대 {len(examples) * args.repetitions * MAX_CALLS_PER_SPEC}회")
        ontology = Neo4jOntologySource(eval_client)
        llm = get_chat_model(settings)
        try:
            with tempfile.TemporaryDirectory(prefix="registry-eval-") as work:
                fmt = settings.part_no.to_format()
                deps = TargetDeps(settings=settings, ontology=ontology,
                                  products=lambda: Neo4jProductRepo(eval_client, fmt=fmt),
                                  llm=lambda _inputs: llm, work_dir=Path(work), shared_ops=shared_ops,
                                  node_overrides=node_overrides(args.mode, load_catalog(seed_dir)))
                metadata = experiment_metadata(settings, compiled.version, args)
                required = required_by_class(compiled)
                results = evaluate(
                    lambda inputs: run_measured(inputs, deps), data=examples, evaluators=EVALUATORS,
                    summary_evaluators=[kan113_summary(required)],
                    experiment_prefix=experiment_prefix_for(settings, args), metadata=metadata,
                    num_repetitions=args.repetitions, max_concurrency=args.max_concurrency, client=client)
                rows = list(results)
        finally:
            if shared_ops is not None:
                shared_ops.close()
        after = {"main": eval_db.part_count(main_client), "eval": eval_db.part_count(eval_client)}

    name = results.experiment_name
    print("LangSmith로 실행 기록을 마저 보내는 중…")
    flush_traces(client)
    try:
        url = client.read_project(project_name=name).url
    except Exception:  # noqa: BLE001  # URL은 보고용이라 못 얻어도 실험은 끝났다
        url = None
    print(f"실험: {name}" + (f"\n{url}" if url else ""))
    saved = save_results(args.results_dir, name, metadata, rows, required)
    print(f"결과 파일: {saved}")
    print(f":Part 수 전→후 운영 {before['main']}→{after['main']}, 평가 {before['eval']}→{after['eval']}")
    return 0 if before == after else 1


if __name__ == "__main__":
    raise SystemExit(main())
