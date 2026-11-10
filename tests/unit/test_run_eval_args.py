"""평가 운영 DB 선택과 평가 PostgreSQL 거부 규칙(CR-009 G32, C9-U5). Docker·Neo4j·네트워크 없이 가짜 URL로 본다.

PostgreSQL에 실제로 붙는 경우(표지 표·비우기)는 tests/postgres/test_eval_ops_db.py가 본다.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from eval import run_eval
from eval.target import TargetDeps, run_target
from registry import cli, eval_db, schema
from registry.config import Settings, load_settings
from registry.stores.eval_ops_db import EvalOpsRefused, Inspection, guard_problem, preflight, url_problems
from registry.stores.ops_repo import SqlOpsRepo
from tests.conftest import TEST_ENV
from tests.unit.test_target_isolation import EXAMPLES, deps

PG = "postgresql+psycopg://registry:pw-secret@127.0.0.1:5432/registry"
PG_EVAL = "postgresql+psycopg://registry:pw-eval@127.0.0.1:5433/registry_eval"


def settings_with(**env: str) -> Settings:
    return load_settings(environ={**TEST_ENV, **env}, dotenv_path=None)


# ---------------------------------------------------------------- ① URL 검사(접속 전)


@pytest.mark.parametrize(("eval_url", "ops_url", "word"), [
    ("", PG, "비어"),
    ("sqlite:///data/eval.sqlite", PG, "PostgreSQL"),
    (PG, PG, "같은 DB"),
    ("postgresql+psycopg://other:pw2@127.0.0.1/registry", PG, "같은 DB"),  # 사용자·비밀번호가 달라도, 기본 포트 5432
    ("postgresql+psycopg://registry:pw@LOCALHOST:5432/registry",
     "postgresql+psycopg://registry:pw@localhost:5432/registry", "같은 DB"),  # 호스트 대소문자
])
def test_url_check_refuses(eval_url: str, ops_url: str, word: str) -> None:
    problems = url_problems(eval_url, ops_url)
    assert len(problems) == 1 and word in problems[0]
    assert "pw-secret" not in problems[0] and "pw2" not in problems[0]


@pytest.mark.parametrize("ops_url", [PG, "sqlite:///data/ops.sqlite", ""])
def test_url_check_passes_a_different_postgres_db(ops_url: str) -> None:
    assert url_problems(PG_EVAL, ops_url) == []
    assert url_problems("postgresql+psycopg://registry:pw@127.0.0.1:5432/registry_eval", PG) == []  # 같은 서버의 다른 DB


def test_url_check_is_only_auxiliary_for_other_spellings_of_the_same_server() -> None:
    """같은 서버의 다른 표기(localhost ↔ 127.0.0.1)는 문자열로는 다르다. 실제 보호는 운영 표지 표(②, G43)다."""
    assert url_problems("postgresql+psycopg://registry:pw@localhost:5432/registry", PG) == []


def test_preflight_refuses_before_connecting() -> None:
    """URL 검사에서 거부하면 접속하지 않는다(가짜 URL이라 접속하면 연결 오류가 난다)."""
    pg = settings_with().postgres
    with pytest.raises(EvalOpsRefused, match="같은 DB"):
        preflight(PG, PG, pg)


# ---------------------------------------------------------------- ②·③ 표지 검사(읽은 사실에서)


def inspection(markers: tuple[tuple[str, str], ...] = (), tables: tuple[tuple[str, str], ...] = ()) -> Inspection:
    return Inspection(markers=markers, tables=tables)


OPS_TABLES = (("public", "alembic_version"), ("public", "review_task"), ("langgraph", "checkpoints"))


@pytest.mark.parametrize("found", [
    inspection(markers=(("public", schema.OPS_MARKER),), tables=OPS_TABLES),
    inspection(markers=(("public", schema.EVAL_MARKER), ("public", schema.OPS_MARKER))),  # 평가 표지가 함께 있어도
    inspection(markers=(("other", schema.OPS_MARKER),)),  # public 밖에 있어도
])
def test_ops_marker_refuses_unconditionally(found: Inspection) -> None:
    problem = guard_problem(found, "postgresql+psycopg://registry:***@h/db")
    assert problem is not None and schema.OPS_MARKER in problem


def test_tables_without_eval_marker_refuse() -> None:
    tables = tuple(("public", f"t{i}") for i in range(7))
    problem = guard_problem(inspection(tables=tables), "u")
    assert problem is not None and "표가 7개" in problem and "외 2개" in problem


@pytest.mark.parametrize("found", [
    inspection(),  # 빈 DB(처음 prepare)
    inspection(markers=(("public", schema.EVAL_MARKER),), tables=OPS_TABLES),  # 평가 표지가 있으면 표가 있어도
])
def test_empty_or_eval_marked_db_may_be_reset(found: Inspection) -> None:
    assert guard_problem(found, "u") is None


def test_eval_marker_outside_public_does_not_count() -> None:
    found = inspection(markers=(("other", schema.EVAL_MARKER),), tables=OPS_TABLES)
    assert guard_problem(found, "u") is not None


# ---------------------------------------------------------------- registry eval prepare(CLI)


class NoNeo4j:
    """Neo4j에 붙으면 실패한다(평가 PostgreSQL 거부가 Neo4j를 비우기 전에 나는지 본다)."""

    @staticmethod
    def from_conn(_conn: Any) -> Any:
        raise AssertionError("Neo4j에 붙지 않아야 한다")


def test_cli_eval_prepare_refuses_postgres_before_touching_neo4j(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "get_settings", lambda: settings_with(DATABASE_URL=PG, EVAL_DATABASE_URL=PG))
    monkeypatch.setattr(cli, "Neo4jClient", NoNeo4j)
    result = CliRunner().invoke(cli.app, ["eval", "prepare"])
    assert result.exit_code == 1 and "같은 DB" in result.output
    assert "pw-secret" not in result.output


def test_cli_eval_prepare_refuses_a_sqlite_eval_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "get_settings", lambda: settings_with(EVAL_DATABASE_URL="sqlite:///data/eval.sqlite"))
    monkeypatch.setattr(cli, "Neo4jClient", NoNeo4j)
    result = CliRunner().invoke(cli.app, ["eval", "prepare"])
    assert result.exit_code == 1 and "PostgreSQL" in result.output


class FakeNeo4j:
    def __enter__(self) -> FakeNeo4j:
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    @staticmethod
    def from_conn(_conn: Any) -> FakeNeo4j:
        return FakeNeo4j()


def test_cli_eval_prepare_without_eval_database_url_does_neo4j_only(monkeypatch: pytest.MonkeyPatch) -> None:
    """EVAL_DATABASE_URL이 비면 PostgreSQL 단계를 건너뛴다(Neo4j 평가 DB 준비만, 지금 그대로)."""
    called: list[str] = []
    monkeypatch.setattr(cli, "get_settings", lambda: settings_with())
    monkeypatch.setattr(cli, "Neo4jClient", FakeNeo4j)
    monkeypatch.setattr(eval_db, "prepare", lambda *_a, **_k: called.append("neo4j") or eval_db.PrepareReport(
        deleted=0, marker_created=False, ontology_version="v1", ontology_hash="h", seed_parts=3))

    def no_postgres(_settings: Settings) -> None:
        raise AssertionError("평가 PostgreSQL 단계를 돌지 않아야 한다")

    monkeypatch.setattr(eval_db, "prepare_ops_db", no_postgres)
    result = CliRunner().invoke(cli.app, ["eval", "prepare"])
    assert result.exit_code == 0, result.output
    assert called == ["neo4j"] and "EVAL_DATABASE_URL이 비어 있어 건너뜀" in result.output


def test_cli_eval_prepare_says_the_eval_dbs_are_out_of_step_when_postgres_refuses_after_neo4j(
        monkeypatch: pytest.MonkeyPatch) -> None:
    """db R4: 미리 보기는 통과했는데 Neo4j 평가 DB를 비운 뒤 평가 PostgreSQL이 거부되면(잠금 안 재확인·잠금 대기 시한) 두 평가 DB가
    서로 맞지 않는다고 분명히 말하고 종료 코드 1."""
    monkeypatch.setattr(cli, "get_settings", lambda: settings_with(DATABASE_URL=PG, EVAL_DATABASE_URL=PG_EVAL))
    monkeypatch.setattr(cli, "Neo4jClient", FakeNeo4j)
    monkeypatch.setattr(eval_db, "preflight_ops_db", lambda _s: True)
    monkeypatch.setattr(eval_db, "prepare", lambda *_a, **_k: eval_db.PrepareReport(
        deleted=0, marker_created=False, ontology_version="v1", ontology_hash="h", seed_parts=3))

    def refused(_settings: Settings) -> None:
        raise eval_db.EvalRefused("잠금을 얻지 못했다")

    monkeypatch.setattr(eval_db, "prepare_ops_db", refused)
    result = CliRunner().invoke(cli.app, ["eval", "prepare"])
    assert result.exit_code == 1 and cli.EVAL_DBS_OUT_OF_STEP in result.output


def test_eval_check_compares_urls_before_connecting() -> None:
    """db R5: run_eval --ops-db eval의 확인도 prepare와 같은 URL 비교를 먼저 한다(접속 전)."""
    from registry.stores import eval_ops_db

    pg = settings_with().postgres
    assert any("같은 DB" in p for p in eval_ops_db.check(PG, PG, pg))
    assert any("PostgreSQL" in p for p in eval_ops_db.check("sqlite:///data/eval.sqlite", PG, pg))


def test_eval_db_wrappers_skip_without_eval_database_url() -> None:
    settings = settings_with()
    assert eval_db.preflight_ops_db(settings) is False and eval_db.prepare_ops_db(settings) is None


def test_eval_db_wrapper_translates_refusal() -> None:
    with pytest.raises(eval_db.EvalRefused, match="같은 DB"):
        eval_db.preflight_ops_db(settings_with(DATABASE_URL=PG, EVAL_DATABASE_URL=PG))


# ---------------------------------------------------------------- run_eval.py --ops-db


def test_ops_db_defaults_to_temp_sqlite() -> None:
    assert run_eval.parse_args([]).ops_db == "temp"
    assert run_eval.ops_db_problem(settings_with(), "temp") is None
    assert TargetDeps.__dataclass_fields__["shared_ops"].default is None  # 기본은 호출마다 임시 SQLite(지금 그대로)


@pytest.mark.parametrize(("env", "word"), [({}, "EVAL_DATABASE_URL이 필요"),
                                          ({"EVAL_DATABASE_URL": "sqlite:///data/eval.sqlite"}, "PostgreSQL이 아니다")])
def test_ops_db_eval_needs_a_postgres_eval_database_url(env: dict[str, str], word: str) -> None:
    problem = run_eval.ops_db_problem(settings_with(**env), "eval")
    assert problem is not None and word in problem
    assert run_eval.ops_db_problem(settings_with(EVAL_DATABASE_URL=PG_EVAL), "eval") is None


def test_run_eval_main_refuses_ops_db_eval_before_connecting(monkeypatch: pytest.MonkeyPatch,
                                                            capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setattr(run_eval, "get_settings", lambda: settings_with())
    monkeypatch.setattr(run_eval, "Neo4jClient", NoNeo4j)
    assert run_eval.main(["--ops-db", "eval"]) == 2
    assert "EVAL_DATABASE_URL이 필요" in capsys.readouterr().err


def test_run_eval_rejects_unknown_ops_db() -> None:
    with pytest.raises(SystemExit):
        run_eval.parse_args(["--ops-db", "main"])


def test_target_with_shared_ops_keeps_rows_in_one_db_and_does_not_close_it(tmp_path: Path) -> None:
    """--ops-db eval의 모양(같이 쓰는 저장소 하나). 방언 공통 경로라 SQLite 파일로 보고, PostgreSQL은 tests/postgres가 본다."""
    shared = SqlOpsRepo(f"sqlite:///{(tmp_path / 'shared.sqlite').as_posix()}")
    try:
        base = deps(tmp_path)
        shared_deps = TargetDeps(settings=base.settings, ontology=base.ontology, products=base.products, llm=base.llm,
                                 work_dir=tmp_path / "unused", shared_ops=shared)
        inputs = EXAMPLES["spec_03_bom_sts"]["inputs"]
        a, b = run_target(inputs, shared_deps), run_target(inputs, shared_deps)
        assert a["ops_db"] == b["ops_db"] and a["ops_db"].startswith("sqlite:///") and "shared.sqlite" in a["ops_db"]
        assert shared.get_review_task(a["review_id"]) is not None and shared.get_review_task(b["review_id"]) is not None
        assert not (tmp_path / "unused").exists()  # 임시 파일을 만들지 않았다
    finally:
        shared.close()


def test_run_eval_dataset_defaults_to_v0_and_goes_into_metadata() -> None:
    """KAN-113: 정답이 바뀐 gold는 새 데이터셋으로 올리고 run_eval --dataset으로 고른다. 메타데이터에도 그 이름이 남는다."""
    from eval.build_dataset import DATASET

    assert run_eval.parse_args([]).dataset == DATASET
    args = run_eval.parse_args(["--dataset", "spec-extraction-kan113"])
    assert args.dataset == "spec-extraction-kan113"
    assert run_eval.experiment_metadata(settings_with(), "0.9.0", args)["dataset"] == "spec-extraction-kan113"


def test_run_eval_takes_several_splits_and_a_seed_dir() -> None:
    """KAN-113: 기존 smoke와 새 kan113 split을 함께 돌리고, 평가 DB 시드를 data/seed_kan113으로 맞춘다."""
    args = run_eval.parse_args(["--split", "smoke", "kan113", "--seed-dir", "data/seed_kan113"])
    assert args.split == ["smoke", "kan113"]
    meta = run_eval.experiment_metadata(settings_with(), "0.9.0", args)
    assert meta["split"] == "smoke,kan113" and meta["seed_dir"] == "data/seed_kan113"
    assert run_eval.parse_args([]).split == ["smoke"]


def test_kan113_seed_passes_the_seed_check() -> None:
    """data/seed_kan113(data/seed + data/demo_seed + 보통 나사 피치)이 지금 온톨로지의 시드 검사를 통과한다."""
    from registry.config import PROJECT_ROOT
    from registry.ontology.compile import compile_ontology
    from registry.stores.seed import plan_seed

    settings = settings_with()
    compiled = compile_ontology(PROJECT_ROOT / settings.ONTOLOGY_DIR, issue_levels=settings.issue_levels)
    plan = plan_seed(compiled, PROJECT_ROOT / "data" / "seed_kan113")
    assert len(plan.parts) == 15


def test_flush_traces_sends_both_experiment_and_node_traces(monkeypatch: pytest.MonkeyPatch) -> None:
    """KAN-113: 끝나기 전에 실험 클라이언트와 LangChain 추적 클라이언트를 모두 비워 LangSmith 화면에 실행 기록이 다 올라간다."""
    import langchain_core.tracers.langchain as lc_tracers

    calls: list[str] = []
    monkeypatch.setattr(lc_tracers, "wait_for_all_tracers", lambda: calls.append("tracers"))
    run_eval.flush_traces(type("Client", (), {"flush": lambda self: calls.append("client")})())
    assert calls == ["client", "tracers"]
