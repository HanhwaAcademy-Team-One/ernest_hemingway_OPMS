"""KAN-113 비교 실험 구성(eval/modes.py)·지표(eval/evaluators.kan113_metrics)·결과표(eval/results.py).

가짜 모델(스키마별 고정 출력) + InMemoryProductRepo(data/seed_kan113), Neo4j·네트워크 없이 그래프를 끝까지 돈다.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest
from langchain_core.runnables import Runnable, RunnableLambda
from pydantic import BaseModel

from eval.evaluators import kan113_metrics, required_by_class
from eval.modes import (
    DRY_RUN_PART_NO, EVAL_PROMPTS, BaselineClassOutput, BaselineDedupeOutput, BaselineExtractOutput, BaselineProp,
    eval_prompt, load_catalog, node_overrides, plain_value,
)
from eval.results import by_repetition, report, to_rows
from eval.target import TargetDeps, run_target
from registry.config import PROJECT_ROOT, load_settings
from registry.llm.client import LLM
from registry.llm.schemas import ClassMappingOutput, ExtractionOutput
from registry.nodes import NODE_WRITES
from registry.ontology.source import FileOntologySource
from registry.stores.memory_product_repo import InMemoryProductRepo
from tests.conftest import TEST_ENV, part_no_format
from tests.fakes import FakeLLM

ONTOLOGY = FileOntologySource(PROJECT_ROOT / "ontology")
SEED = PROJECT_ROOT / "data" / "seed_kan113"
REQUIRED = required_by_class(ONTOLOGY.compiled)


class SchemaLLM:
    """스키마마다 정한 출력을 돌려주는 가짜 모델. 부른 스키마를 순서대로 남긴다."""

    def __init__(self, responses: Mapping[type[BaseModel], BaseModel]) -> None:
        self.responses = dict(responses)
        self.called: list[type[BaseModel]] = []

    def with_structured_output(self, schema: type[BaseModel], **kwargs: Any) -> Runnable[Any, Any]:
        assert kwargs.get("method") == "json_schema" and kwargs.get("strict") is True, kwargs

        def respond(messages: Any) -> BaseModel:
            self.called.append(schema)
            return self.responses[schema]

        return RunnableLambda(respond)


def deps(work_dir: Path, mode: str, llm: LLM) -> TargetDeps:
    return TargetDeps(settings=load_settings(environ=TEST_ENV, dotenv_path=None), ontology=ONTOLOGY,
                      products=lambda: InMemoryProductRepo.from_seed(ONTOLOGY.compiled, SEED, fmt=part_no_format()),
                      llm=lambda _inputs: llm, work_dir=work_dir,
                      node_overrides=node_overrides(mode, load_catalog(SEED)))  # type: ignore[arg-type]


SAMPLE_06 = {"source_path": "data/samples/sample_06_dup_p00000000004_synonyms.md", "supplier": "SupplierA",
             "supplier_part_no": None}


def baseline_props() -> BaselineExtractOutput:
    raw = {"threadSize": ("M6", None), "length": ("20", "mm"), "material": ("STS304", None),
           "surfaceTreatment": ("Zn", None), "strengthGrade": ("A2-70", None)}
    return BaselineExtractOutput(props=[BaselineProp(prop_key=k, value=v, unit=u, raw_text=v, block_id="b1")
                                        for k, (v, u) in raw.items()], supplier_part_no=None)


# ---------------------------------------------------------------- 구성 스위치


def test_full_mode_changes_nothing_and_the_others_swap_the_rule_nodes() -> None:
    assert node_overrides("full", []) == {}
    vocab = set(node_overrides("vocab", []))
    assert vocab == {"normalize", "validate", "dedupe", "reserve_part_no", "register"}
    assert set(node_overrides("none", [])) == vocab | {"map_class", "extract"}
    with pytest.raises(ValueError):
        node_overrides("other", [])  # type: ignore[arg-type]


def test_eval_prompts_parse_with_versions() -> None:
    for name in EVAL_PROMPTS:
        prompt = eval_prompt(name)
        assert prompt.version and prompt.chat()


def test_plain_value_turns_only_number_strings_into_numbers() -> None:
    assert plain_value("20") == 20.0 and plain_value(" 19.99 ") == 19.99
    assert plain_value("0.787 inch") == "0.787 inch" and plain_value("STS304") == "STS304" and plain_value(None) is None


def test_catalog_lists_every_seed_part_with_supplier_part_numbers() -> None:
    catalog = load_catalog(SEED)
    assert len(catalog) == 15
    p7 = next(p for p in catalog if p["part_no"] == "P-00000000007")
    assert p7["supplier_part_nos"] == ["SupplierC:SR-1260"] and p7["props"]["pitch"] == 1.75


def test_none_mode_runs_without_ontology_rules(tmp_path: Path) -> None:
    """ⓐ: 값은 옮겨 적은 그대로(개념 해소·피치 채우기 없음), 중복은 LLM 판정, 예약·등록은 건너뛴다. LLM은 3회."""
    llm = SchemaLLM({BaselineClassOutput: BaselineClassOutput(reason="육각볼트", class_code="HexBolt"),
                     BaselineExtractOutput: baseline_props(),
                     BaselineDedupeOutput: BaselineDedupeOutput(reason="같음", duplicate_of="P-00000000004",
                                                                verdict="confirmed")})
    out = run_target(SAMPLE_06, deps(tmp_path, "none", llm))
    assert llm.called == [BaselineClassOutput, BaselineExtractOutput, BaselineDedupeOutput]
    assert out["class_code"] == "HexBolt"
    assert out["props"]["length"] == 20.0 and out["props"]["material"] == "STS304" and out["props"]["pitch"] is None
    assert (out["duplicate_of"], out["duplicate_verdict"]) == ("P-00000000004", "confirmed")
    assert out["auto_action"] == "approve"


def test_none_mode_without_a_class_stops_at_review(tmp_path: Path) -> None:
    llm = SchemaLLM({BaselineClassOutput: BaselineClassOutput(reason="부품 아님", class_code=None)})
    inputs = {"source_path": "data/samples/sample_24_price_notice.txt", "supplier": "SupplierD", "supplier_part_no": None}
    out = run_target(inputs, deps(tmp_path, "none", llm))
    assert llm.called == [BaselineClassOutput]
    assert out["class_code"] is None and out["issue_codes"] == ["low_confidence:-"] and out["auto_action"] == "auto_hold"


def test_a_part_number_outside_the_catalog_counts_as_no_candidate(tmp_path: Path) -> None:
    llm = SchemaLLM({BaselineClassOutput: BaselineClassOutput(reason="", class_code="HexBolt"),
                     BaselineExtractOutput: baseline_props(),
                     BaselineDedupeOutput: BaselineDedupeOutput(reason="", duplicate_of="P-99999999999", verdict="confirmed")})
    out = run_target(SAMPLE_06, deps(tmp_path, "none", llm))
    assert out["duplicate_of"] is None


def test_vocab_mode_uses_the_real_llm_nodes_but_no_normalize(tmp_path: Path) -> None:
    """ⓑ: 분류·추출은 지금 노드(온톨로지 어휘), 정규화·검증·중복 점수는 끔. spec_01의 gold LLM 출력으로 돈다."""
    gold = FakeLLM.from_gold("spec_01_hexbolt_clean")
    llm = SchemaLLM({ClassMappingOutput: gold.responses[ClassMappingOutput][0],
                     ExtractionOutput: gold.responses[ExtractionOutput][0],
                     BaselineDedupeOutput: BaselineDedupeOutput(reason="없음", duplicate_of=None, verdict=None)})
    inputs = {"source_path": "data/specs/spec_01_hexbolt_clean.md", "supplier": "SupplierA", "supplier_part_no": None}
    out = run_target(inputs, deps(tmp_path, "vocab", llm))
    assert llm.called == [ClassMappingOutput, ExtractionOutput, BaselineDedupeOutput]
    assert out["class_code"] == "HexBolt"
    assert out["props"]["pitch"] is None  # 값 표(피치 관례)를 쓰지 않는다. ⓒ는 1.5
    assert out["duplicate_of"] is None and out["auto_action"] == "approve"


def test_override_nodes_write_only_allowed_keys(tmp_path: Path) -> None:
    """바꾼 노드도 NODE_WRITES 안의 키만 쓴다(검토 payload·auto_decide가 읽는 State 형식 유지)."""
    from eval import modes

    state: dict[str, Any] = {"extracted": {}, "normalized": {}, "blocks": []}
    assert set(modes.passthrough_normalize(state, None)) <= NODE_WRITES["normalize"]  # type: ignore[arg-type]
    assert set(modes.no_validate(state, None)) <= NODE_WRITES["validate"]  # type: ignore[arg-type]
    assert set(modes.skip_reserve(state, None)) <= NODE_WRITES["reserve_part_no"]  # type: ignore[arg-type]
    assert modes.skip_reserve(state, None)["part_no"] == DRY_RUN_PART_NO  # type: ignore[arg-type]
    assert set(modes.skip_register(state, None)) <= NODE_WRITES["register"]  # type: ignore[arg-type]


# ---------------------------------------------------------------- 지표


def out(class_code: str | None = "HexBolt", dup: str | None = None, verdict: str | None = None,
        action: str = "approve", **props: Any) -> dict[str, Any]:
    return {"class_code": class_code, "duplicate_of": dup, "duplicate_verdict": verdict, "auto_action": action,
            "props": props}


def ref(class_code: str | None = "HexBolt", same: str | None = None, **props: Any) -> dict[str, Any]:
    return {"class_code": class_code, "same_part_as": same, "props": props}


def scores(outputs: list[dict[str, Any]], refs: list[dict[str, Any]]) -> dict[str, Any]:
    return {m["key"]: m["score"] for m in kan113_metrics(outputs, refs, REQUIRED)["results"]}


def test_duplicate_precision_recall_and_wrong_merges() -> None:
    s = scores([out(dup="P-1", verdict="confirmed"), out(dup="P-2", verdict="suspected"), out(), out(dup="P-9", verdict="confirmed")],
               [ref(same="P-1"), ref(same="P-3"), ref(same="P-4"), ref()])
    assert s["dup_precision"] == pytest.approx(1 / 3)  # 판정 3건 중 맞은 것 1건
    assert s["dup_recall"] == pytest.approx(1 / 3)  # 같은 부품 3건 중 찾은 것 1건
    assert s["wrong_merge_rate"] == pytest.approx(2 / 4)  # P-2(정답 P-3), P-9(정답 신규)
    assert s["wrong_merge_confirmed"] == 1.0


def test_required_missing_rate_counts_only_required_props_with_answers() -> None:
    """HexBolt 필수: threadSize·length·material·surfaceTreatment·pitch·strengthGrade. 정답이 null인 속성은 분모에서 빠진다."""
    full = {"threadSize": "M8", "length": 30, "material": "SUS304", "surfaceTreatment": "ZincPlated", "pitch": 1.25,
            "strengthGrade": "A2-70", "widthAcrossFlats": None}
    no_grade = {**full, "strengthGrade": None}
    s = scores([out(**{**full, "pitch": None}), out(**full)], [ref(**full), ref(**no_grade)])
    assert s["required_missing_rate"] == pytest.approx(1 / 11)  # 6 + 5 중 피치 1건
    s = scores([out(None, action="auto_hold")], [ref(None)])  # 부품 아님(정답 속성 없음)
    assert s["required_missing_rate"] is None


def test_human_review_and_wrong_auto_pass_are_reported_together() -> None:
    s = scores([out(dup="P-1", verdict="confirmed"), out(action="auto_hold"), out("HexFlangeBolt"), out(action=None)],  # type: ignore[arg-type]
               [ref(same="P-2"), ref(), ref(), ref()])
    assert s["human_review_rate"] == pytest.approx(2 / 4)  # 결정이 없으면(검토 전 실패) 사람에게 간 것
    assert s["wrong_auto_pass_rate"] == pytest.approx(2 / 4)  # 다른 품번에 자동 연결, 클래스 틀린 채 자동 승인


def test_wrong_auto_pass_looks_at_what_auto_decide_actually_registers() -> None:
    """auto_decide는 confirmed만 연결하고 suspected는 신규로 승인한다. 그래서 suspected는 정답이 신규면 맞고, 정답이 기존 품번이면 틀리다."""
    s = scores([out(dup="P-1", verdict="suspected"), out(dup="P-1", verdict="suspected")], [ref(), ref(same="P-1")])
    assert s["wrong_auto_pass_rate"] == pytest.approx(1 / 2)  # 같은 부품인데 신규로 등록된 두 번째만 틀림
    assert s["wrong_merge_rate"] == pytest.approx(1 / 2)  # 판정 단계의 오병합은 suspected도 센다(첫 번째)


def test_old_gold_uses_expected_duplicate_as_truth() -> None:
    s = scores([out(dup="P-1", verdict="suspected")], [{"class_code": "HexBolt", "props": {}, "duplicate_of": "P-1",
                                                         "duplicate_verdict": "suspected"}])
    assert s["dup_precision"] == 1.0 and s["dup_recall"] == 1.0


# ---------------------------------------------------------------- 결과 파일·결과표


class Row:
    def __init__(self, example_id: str, spec: str, outputs: dict[str, Any], reference: dict[str, Any]) -> None:
        self.run = type("Run", (), {"outputs": {**outputs, "ops_db": "x", "review_id": "y"}, "error": None})()
        self.example = type("Example", (), {"id": example_id, "metadata": {"spec": spec}, "outputs": reference})()

    def get(self, key: str) -> Any:
        return getattr(self, key)


def test_rows_get_repetition_numbers_and_the_report_has_a_column_per_mode() -> None:
    raw = [Row("e1", "s1", out(dup="P-1", verdict="confirmed"), ref(same="P-1")),
           Row("e2", "s2", out(dup="P-1", verdict="confirmed"), ref()),
           Row("e1", "s1", out(), ref(same="P-1")),
           Row("e2", "s2", out(), ref())]
    rows = to_rows(raw)
    assert [r["repetition"] for r in rows] == [1, 1, 2, 2] and "ops_db" not in rows[0]["outputs"]
    reps = by_repetition(rows, REQUIRED)
    assert [r["dup_recall"] for r in reps] == [1.0, 0.0]
    full = {"experiment": "x-full", "metadata": {"ontology_mode": "full", "model": "m"}, "repetitions": reps, "rows": rows}
    none = {"experiment": "x-none", "metadata": {"ontology_mode": "none", "model": "m"}, "repetitions": reps, "rows": rows}
    text = report([full, none])
    assert "| 중복 recall | 0.50 (0.00~1.00) | 0.50 (0.00~1.00) | ↑ |" in text
    assert "| 지표 | ⓐ LLM만 | ⓒ 온톨로지 전체 | 좋은 방향 |" in text  # 열 순서는 구성 순서(입력 순서와 무관)
    assert "| ⓐ LLM만 | s2 | P-1(confirmed) → None | 1 |" in text


# ---------------------------------------------------------------- 3단계 미리 보기: 같은 종류만 비교(full_class)·강도 등급 키 사본


def test_full_class_drops_candidates_of_another_class(monkeypatch: pytest.MonkeyPatch) -> None:
    from eval import modes

    def fake_dedupe(state: Any, runtime: Any) -> dict[str, Any]:
        dups = [{"part_no": "P-6", "class_code": "HexBolt", "verdict": "confirmed"},
                {"part_no": "P-12", "class_code": "HexFlangeBolt", "verdict": "suspected"}]
        issue = {"stage": "dedupe", "code": "duplicate_confirmed", "prop_key": None, "level": "warning", "message": "", "data": None}
        return {"duplicates": dups, "issues_by_stage": {"dedupe": [issue]}}

    monkeypatch.setattr(modes, "pipeline_dedupe", fake_dedupe)
    flange = modes.same_class_dedupe({"class_code": "HexFlangeBolt"}, None)  # type: ignore[arg-type]
    assert [d["part_no"] for d in flange["duplicates"]] == ["P-12"]
    assert flange["issues_by_stage"]["dedupe"] == []  # 남은 후보에 확정이 없으면 확정 중복 이슈도 없다
    hex_bolt = modes.same_class_dedupe({"class_code": "HexBolt"}, None)  # type: ignore[arg-type]
    assert [d["part_no"] for d in hex_bolt["duplicates"]] == ["P-6"]
    assert [i["code"] for i in hex_bolt["issues_by_stage"]["dedupe"]] == ["duplicate_confirmed"]
    assert set(node_overrides("full_class", [])) == {"dedupe", "reserve_part_no", "register"}


def test_strength_key_copy_adds_only_the_strength_grade_key(tmp_path: Path) -> None:
    """실험 사본은 원본 ontology/에 강도 등급 핵심 속성(과 그 계열 제약)만 더한다. 저장된 사본은 지금 원본으로 다시 만든 것과 같다."""
    from eval.variants import STRENGTH_KEY, STRENGTH_KEY_VERSION, VARIANTS_DIR, build_strength_key
    from registry.ontology.compile import compile_ontology
    from registry.stores.seed import plan_seed

    settings = load_settings(environ=TEST_ENV, dotenv_path=None)
    out = build_strength_key(PROJECT_ROOT / "ontology", tmp_path / STRENGTH_KEY)
    compiled = compile_ontology(out, issue_levels=settings.issue_levels)
    assert compiled.version == STRENGTH_KEY_VERSION
    assert [k["prop_key"] for k in compiled.key_properties("HexBolt")][-1] == "strengthGrade"
    assert [k["prop_key"] for k in compiled.key_properties("HexNut")] == \
        [k["prop_key"] for k in ONTOLOGY.compiled.key_properties("HexNut")]  # 너트 계열은 그대로
    assert len(plan_seed(compiled, SEED).parts) == 15
    saved = VARIANTS_DIR / STRENGTH_KEY
    for path in sorted(p for p in out.rglob("*") if p.is_file()):
        rel = path.relative_to(out)
        assert (saved / rel).read_bytes() == path.read_bytes(), f"저장된 사본이 원본과 어긋남: {rel}(uv run python eval/variants.py)"


def test_report_reads_one_results_folder(tmp_path: Path) -> None:
    """정식 실험은 eval/results/step1처럼 한 폴더에 모아 그 폴더만으로 표를 만든다(시험 실행과 섞이지 않게)."""
    import json

    from eval import report as report_cli

    rows = to_rows([Row("e1", "s1", out(dup="P-1", verdict="confirmed"), ref(same="P-1"))])
    data = {"experiment": "x", "metadata": {"ontology_mode": "full"}, "repetitions": by_repetition(rows, REQUIRED),
            "rows": rows}
    (tmp_path / "x.json").write_text(json.dumps(data), encoding="utf-8")
    out_md = tmp_path / "report.md"
    assert report_cli.main(["--results-dir", str(tmp_path), "--out", str(out_md)]) == 0
    assert "| 중복 recall | 1.00 | ↑ |" in out_md.read_text(encoding="utf-8")
    assert report_cli.main(["--results-dir", str(tmp_path / "empty")]) == 2


def test_git_commit_ignores_new_untracked_files() -> None:
    """결과 파일 같은 새 파일만 있으면 -dirty가 아니다(추적 중인 파일의 변경만 본다)."""
    import inspect

    from eval import run_eval

    assert "--untracked-files=no" in inspect.getsource(run_eval.git_commit)


# ---------------------------------------------------------------- 로컬 결과로 LangSmith 화면 값 재현(평가자 5개·사용량)


def test_legacy_scores_are_the_langsmith_evaluators_per_row() -> None:
    from eval.results import legacy_scores

    o = out(dup="P-1", verdict="confirmed", threadSize="M8", pitch=1.25)
    o["issue_codes"] = ["duplicate_confirmed:-"]
    r = {"class_code": "HexBolt", "props": {"threadSize": "M8", "pitch": None}, "expected_issue_codes": ["duplicate_confirmed:-"],
         "duplicate_of": "P-1", "duplicate_verdict": "confirmed"}
    s = legacy_scores(o, r)
    assert s["class_match"] == 1.0 and s["issue_f1"] == 1.0 and s["duplicate_verdict_accuracy"] == 1.0
    assert s["prop_accuracy"] == 0.5 and s["prop:threadSize"] == 1.0 and s["prop:pitch"] == 0.0
    assert s["no_fabrication"] == 1.0  # 정답이 null인 피치에 값을 냈다
    assert legacy_scores(o, ref(same="P-1"))["issue_f1"] is None  # gold_kan113은 이슈 코드를 채점하지 않는다


def test_usage_recorder_sums_tokens_from_llm_responses() -> None:
    from langchain_core.messages import AIMessage
    from langchain_core.outputs import ChatGeneration, LLMResult

    from eval.usage import UsageRecorder, cost_usd

    rec = UsageRecorder()
    msg = AIMessage(content="", usage_metadata={"input_tokens": 1000, "output_tokens": 200, "total_tokens": 1200,
                                                "input_token_details": {"cache_read": 400},
                                                "output_token_details": {"reasoning": 50}})
    rec.on_llm_end(LLMResult(generations=[[ChatGeneration(message=msg)]]))
    rec.on_llm_end(LLMResult(generations=[[ChatGeneration(message=AIMessage(content=""))]]))  # 사용량 없는 응답
    spent = rec.summary()
    assert spent == {"llm_calls": 2, "input_tokens": 1000, "output_tokens": 200, "total_tokens": 1200,
                     "cached_tokens": 400, "reasoning_tokens": 50}
    # Luna: 새 입력 600 × 0.10 + 캐시 400 × 0.01 + 출력 200 × 0.50 (100만 토큰당 USD)
    assert cost_usd("openai:gpt-6-luna", spent) == pytest.approx((600 * 0.10 + 400 * 0.01 + 200 * 0.50) / 1_000_000)
    assert cost_usd("openai:unknown-model", spent) is None


def test_run_measured_adds_latency_and_usage_without_changing_answers(tmp_path: Path) -> None:
    from eval.target import run_measured

    llm = SchemaLLM({BaselineClassOutput: BaselineClassOutput(reason="", class_code=None)})
    inputs = {"source_path": "data/samples/sample_24_price_notice.txt", "supplier": "SupplierD", "supplier_part_no": None}
    measured = run_measured(inputs, deps(tmp_path, "none", llm))
    plain = run_target(inputs, deps(tmp_path, "none", llm))
    assert measured["latency_s"] >= 0 and measured["llm_calls"] == 0  # 가짜 모델은 LangChain 모델 콜백을 부르지 않는다
    assert {k: measured[k] for k in ("class_code", "props", "issue_codes", "auto_action")} == \
        {k: plain[k] for k in ("class_code", "props", "issue_codes", "auto_action")}


def test_report_has_legacy_and_usage_sections_from_rows_only() -> None:
    """저장된 반복 요약 없이 행만 있어도 표를 다시 계산한다(지난 결과에 지표를 더해도 다시 돌리지 않는다)."""
    o = {**out(dup="P-1", verdict="confirmed"), "latency_s": 2.0, "llm_calls": 3, "input_tokens": 10, "output_tokens": 5,
         "total_tokens": 15, "cost_usd": 0.001}
    rows = to_rows([Row("e1", "s1", o, ref(same="P-1"))])
    text = report([{"experiment": "x", "metadata": {"ontology_mode": "full"}, "required_props": REQUIRED, "rows": rows}])
    assert "### LangSmith 평가자" in text and "| class_match | 1.00 | ↑ |" in text
    assert "| 처리 시간 P50(초) | 2.0 | ↓ |" in text and "| 비용 USD(반복 1회) | 0.0010 | ↓ |" in text


# ---------------------------------------------------------------- 파일 형식별 비교(같은 부품 × md·txt·xlsx·csv)


def test_format_samples_are_the_same_part_in_four_formats() -> None:
    """data/gold_kan113_formats: 부품 6개 × 형식 4개. 같은 부품의 정답은 형식이 달라도 같다. 사양서는 모두 운영 파서로 읽힌다."""
    from eval.build_dataset import gold_examples
    from registry.parsing.base import build_parsers

    examples = gold_examples(PROJECT_ROOT / "data" / "gold_kan113_formats")
    assert len(examples) == 24
    settings = load_settings(environ=TEST_ENV, dotenv_path=None)
    parsers = build_parsers(settings.upload, settings.split)
    by_part: dict[str, list[dict[str, Any]]] = {}
    for e in examples:
        path = PROJECT_ROOT / e["inputs"]["source_path"]
        assert parsers.parse(path), path
        by_part.setdefault(e["metadata"]["spec"].rsplit("_", 1)[0], []).append(e)
    assert len(by_part) == 6
    for part, items in by_part.items():
        assert sorted(Path(i["inputs"]["source_path"]).suffix for i in items) == [".csv", ".md", ".txt", ".xlsx"], part
        assert len({json.dumps(i["outputs"], sort_keys=True) for i in items}) == 1, part


def test_format_table_splits_rows_by_file_extension() -> None:
    from eval.results import format_table

    rows = to_rows([Row("e1", "fmt_a_md", out(dup="P-1", verdict="confirmed"), ref(same="P-1")),
                    Row("e2", "fmt_a_csv", out(), ref(same="P-1"))])
    rows[0]["source_path"], rows[1]["source_path"] = "data/x/fmt_a.md", "data/x/fmt_a.csv"
    text = format_table([{"experiment": "x", "metadata": {"ontology_mode": "full"}, "required_props": REQUIRED, "rows": rows}])
    assert "| ⓒ 온톨로지 전체 | csv | 1 |" in text and "| ⓒ 온톨로지 전체 | md | 1 |" in text
    assert text.count("| ⓒ 온톨로지 전체 |") == 2


# ---------------------------------------------------------------- 분류·기대 결과가 있는 정답(expected_route·case)


def test_route_matches_expected_handling() -> None:
    from eval.evaluators import route_matches

    link = {"same_part_as": "P-1", "expected_route": "auto_link"}
    assert route_matches({"auto_action": "approve", "duplicate_of": "P-1", "duplicate_verdict": "confirmed"}, link)
    assert not route_matches({"auto_action": "approve", "duplicate_of": "P-1", "duplicate_verdict": "suspected"}, link)
    assert route_matches({"auto_action": "approve", "duplicate_of": None}, {"same_part_as": None, "expected_route": "auto_new"})
    assert not route_matches({"auto_action": "approve", "duplicate_of": "P-2", "duplicate_verdict": "confirmed"},
                             {"same_part_as": None, "expected_route": "auto_new"})  # 확정 오병합
    assert route_matches({"auto_action": "auto_hold"}, {"expected_route": "human_fix"})
    assert not route_matches({"auto_action": "approve"}, {"expected_route": "human_reject"})


def test_case_table_appears_only_for_the_demo_dataset() -> None:
    from eval.results import case_table

    r1 = {**ref(same="P-1"), "case": "ok", "expected_route": "auto_link"}
    r2 = {**ref(), "case": "wrong", "expected_route": "human_reject"}
    rows = to_rows([Row("e1", "a", out(dup="P-1", verdict="confirmed"), r1), Row("e2", "b", out(action="auto_hold"), r2)])
    exp = {"experiment": "x", "metadata": {"ontology_mode": "full"}, "required_props": REQUIRED, "rows": rows}
    text = case_table([exp])
    assert "| ⓒ 온톨로지 전체 | 잘 되는 case | 1 | 1.00 |" in text and "| ⓒ 온톨로지 전체 | 잘못된 case | 1 | 1.00 |" in text
    plain = to_rows([Row("e1", "a", out(), ref())])
    assert case_table([{**exp, "rows": plain}]) == ""
