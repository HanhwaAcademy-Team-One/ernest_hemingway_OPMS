"""T10: 호출 상한은 응답을 받은 호출만 세고, 일시 오류 재시도는 재시도 정책(노드당 max_attempts)이 묶는다.

spec_01(재추출 사양서, 매핑 1 + 추출 2 = 상한 3)을 gold LLM 출력으로 돌리고, 정해진 호출에서만 오류를 끼워 넣는다.
재시도 간격은 0으로 줄이되(테스트 속도), 재시도 대상 판정과 최대 횟수는 운영 정책 그대로다.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import openai
import pytest
from langchain_core.exceptions import OutputParserException
from langchain_core.runnables import Runnable, RunnableLambda
from langgraph.checkpoint.memory import InMemorySaver
from pydantic import BaseModel

from registry import graph as graph_module
from registry import service
from registry.config import PROJECT_ROOT, get_settings, load_settings
from registry.context import RegistryContext, require
from registry.graph import build_graph
from registry.llm.client import CallBudget
from registry.llm.gold_llm import GoldLLM
from registry.llm.schemas import ClassMappingOutput, ExtractionOutput
from registry.ontology.source import FileOntologySource
from registry.parsing.base import build_parsers
from registry.stores.memory_product_repo import InMemoryProductRepo
from registry.stores.ops_repo import SqlOpsRepo
from tests.conftest import TEST_ENV, part_no_format

STEM = "spec_01_hexbolt_clean"
GOLD_DIR = PROJECT_ROOT / "data" / "gold"
REQUEST = httpx.Request("POST", "https://api.openai.com/v1/responses")


def rate_limited() -> Exception:
    return openai.RateLimitError("rate limited", response=httpx.Response(429, request=REQUEST), body=None)


class FlakyLLM:
    """inner를 감싸, schema의 호출 순서(0부터)가 failures에 있으면 그 오류를 낸다. 오류를 낸 시도는 inner까지 가지 않는다."""

    def __init__(self, inner: GoldLLM, schema: type[BaseModel], failures: dict[int, Exception] | None = None,
                 always: Exception | None = None) -> None:
        self.inner, self.schema, self.failures, self.always = inner, schema, dict(failures or {}), always
        self.attempts = 0  # schema 호출 시도 수(오류 포함)

    def with_structured_output(self, schema: type[BaseModel], **kwargs: Any) -> Runnable[Any, Any]:
        runnable = self.inner.with_structured_output(schema, **kwargs)

        def call(messages: Any) -> Any:
            if schema is self.schema:
                index, self.attempts = self.attempts, self.attempts + 1
                if self.always is not None:
                    raise self.always
                if index in self.failures:
                    raise self.failures.pop(index)
            return runnable.invoke(messages)

        return RunnableLambda(call)


@pytest.fixture(autouse=True)
def _no_retry_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    real = graph_module.node_retry_policy
    monkeypatch.setattr(graph_module, "node_retry_policy",
                        lambda cfg: real(cfg)._replace(initial_interval=0.0, jitter=False))


def make_ctx(llm: Any, work_dir: Path) -> RegistryContext:
    ontology = FileOntologySource(PROJECT_ROOT / "ontology")
    settings = load_settings(environ=TEST_ENV, dotenv_path=None)
    return RegistryContext(
        settings=settings, ontology=ontology,
        products=InMemoryProductRepo.from_seed(ontology.compiled, PROJECT_ROOT / "data" / "seed", fmt=part_no_format()),
        ops=SqlOpsRepo(f"sqlite:///{(work_dir / 'ops.sqlite').as_posix()}"),
        llm=llm, llm_budget=CallBudget(settings.llm.max_calls_per_invocation),
        parsers=build_parsers(settings.upload, settings.split), review_mode="interrupt",
    )


REVIEW_ID = "01JTESTT10RETRY00000000000"


def run_spec01(ctx: RegistryContext) -> service.RunResult:
    gold = json.loads((GOLD_DIR / f"{STEM}.json").read_text(encoding="utf-8"))
    graph = build_graph().compile(checkpointer=InMemorySaver())
    return service.start_run(graph, ctx, PROJECT_ROOT / "data" / "specs" / gold["source"], review_id=REVIEW_ID,
                             supplier=gold["inputs"]["supplier"], supplier_part_no=gold["inputs"]["supplier_part_no"])


def failed_reason(ctx: RegistryContext) -> str:
    task = require(ctx.ops, "ops").get_review_task(REVIEW_ID)
    assert task is not None and task["status"] == "failed"
    return str(task["failed_reason"])


def charged(ctx: RegistryContext) -> list[int]:
    """실행별로 센 호출 수(이 테스트는 실행 하나)."""
    return list(require(ctx.llm_budget, "llm_budget")._counts.values())


@pytest.mark.parametrize(("schema", "failure"), [
    (ClassMappingOutput, rate_limited()),
    (ExtractionOutput, openai.APITimeoutError(request=REQUEST)),
], ids=["매핑 429", "추출 타임아웃"])
def test_transient_retry_is_not_charged(tmp_path: Path, schema: type[BaseModel], failure: Exception) -> None:
    gold = GoldLLM.from_file(GOLD_DIR / f"{STEM}.llm.json")
    llm = FlakyLLM(gold, schema, failures={0: failure})
    ctx = make_ctx(llm, tmp_path)
    result = run_spec01(ctx)
    assert result.payload is not None and result.state["status"] == "in_review"  # failed가 아니라 첫 검토에서 멈춘다
    assert result.state["retry_count"] == 1  # 재추출까지 갔다
    assert gold.calls == {"class_mapping": 1, "extract": 2}  # 논리 호출 수(GoldLLM 검증 그대로)
    assert charged(ctx) == [3]  # 상한 검사에 쓰인 수: 응답을 받은 호출만
    assert llm.attempts == (2 if schema is ClassMappingOutput else 3)  # 오류 난 시도 1회가 더 있었다


def test_schema_mismatch_is_charged_and_not_retried(tmp_path: Path) -> None:
    gold = GoldLLM.from_file(GOLD_DIR / f"{STEM}.llm.json")
    llm = FlakyLLM(gold, ClassMappingOutput, failures={0: OutputParserException("응답이 스키마와 다르다")})
    ctx = make_ctx(llm, tmp_path)
    with pytest.raises(OutputParserException):
        run_spec01(ctx)
    assert llm.attempts == 1  # 재시도 정책이 잡지 않는다
    assert charged(ctx) == [1]  # 모델이 답한 호출이라 센다
    assert failed_reason(ctx).startswith("OutputParserException")


def test_bad_request_is_charged_and_not_retried(tmp_path: Path) -> None:
    gold = GoldLLM.from_file(GOLD_DIR / f"{STEM}.llm.json")
    bad = openai.BadRequestError("bad request", response=httpx.Response(400, request=REQUEST), body=None)
    llm = FlakyLLM(gold, ExtractionOutput, failures={0: bad})
    ctx = make_ctx(llm, tmp_path)
    with pytest.raises(openai.BadRequestError):
        run_spec01(ctx)
    assert llm.attempts == 1
    assert charged(ctx) == [2]  # 매핑 1 + 거부된 추출 1
    assert failed_reason(ctx).startswith("BadRequestError")


def test_transient_retries_stop_at_policy_limit(tmp_path: Path) -> None:
    gold = GoldLLM.from_file(GOLD_DIR / f"{STEM}.llm.json")
    llm = FlakyLLM(gold, ClassMappingOutput, always=rate_limited())
    ctx = make_ctx(llm, tmp_path)
    with pytest.raises(openai.RateLimitError):
        run_spec01(ctx)
    assert llm.attempts == get_settings().retry.max_attempts  # 노드당 3회에서 멈춘다
    assert charged(ctx) == []  # 응답을 하나도 받지 못했다
    assert failed_reason(ctx).startswith("RateLimitError")
