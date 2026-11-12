"""챗봇 평가(KAN-110, PRD-chatbot 11절). 데모 백엔드 데이터에 실제 LLM으로 ChatService를 돌려 문항별로 채점한다.

    uv run python eval/chat_eval.py --split smoke
    uv run python eval/chat_eval.py --split full --model openai:gpt-6-luna --rounds 2
    uv run python eval/chat_eval.py --list                # 문항만 보기(서비스·LLM 없음)
    uv run python eval/chat_eval.py --fixture-only        # 데모 상태만 만들어 id를 보기(LLM 없음)

사용자가 직접 실행한다(OPENAI_API_KEY 필요, LLM 비용이 든다). 에이전트가 실행하지 않는다.

채점은 답 문장이 아니라 실행된 skill_ids, outcome, facts·표 셀·참조 값, 링크, navigate로 한다. 문항은 data/chat/eval/*.yaml이다.
대상 데이터는 데모 백엔드(REGISTRY_BACKEND=gold의 InMemoryProductRepo 시드 + 온톨로지 파일)에 data/specs 사양서 10개를 올려 처리한
상태다(open_demo_fixture). 분할 자동 확정은 끈다: 단일 사양서 8건은 검토 대기, 여러 부품 사양서 2건은 분할 확인 대기로 남는다.
Neo4j·운영 DB를 건드리지 않는다(임시 폴더의 SQLite). 모델은 --model 또는 .env의 CHAT_LLM_MODEL이다.

문항 형식(EvalCase), 값 맞춤 규칙, 틀 문자열({ontology_version}, {review:rv-0003}, {document:doc-0009})은 아래 모델의 docstring을 본다.
"""

from __future__ import annotations

import argparse
import logging
import os
import re
import sys
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, Protocol

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from registry.chat.service import MOVE_WORDS, NO_MOVE_WORDS  # noqa: E402
from registry.config import DOTENV_PATH, PROJECT_ROOT  # noqa: E402
from registry.contracts import (  # noqa: E402
    CHAT_HISTORY_TURNS_MAX, CHAT_REFERENCES_MAX, CHAT_SKILLS_MAX, ChatAskIn, ChatAskOut, ChatContextIn, ChatContextScreen, ChatLink,
    ChatLinkTarget, ChatScreen, ChatTurnIn,
)

log = logging.getLogger(__name__)

CASES_DIR = PROJECT_ROOT / "data" / "chat" / "eval"
CASE_FILES = ("site.yaml", "followup.yaml", "kan130_navigate.yaml", "kan130_screens.yaml", "kan130_context.yaml", "kan130_extreme.yaml", "kan130_mates.yaml", "kan130_family.yaml", "kan130_agent.yaml", "kan130_proposals.yaml")  # 이 순서로 읽는다
SPECS_DIR = PROJECT_ROOT / "data" / "specs"
SPEC_PREFIX = "spec_"  # data/specs의 사양서만 올린다(.gitkeep 제외)

# PRD-chatbot 5절의 스킬 21개 + KAN-130 supplier_stats·review_outcome·part_extreme·part_mates. 문항의 skill_id는 이 안에 있어야 한다
SKILL_IDS: tuple[str, ...] = (
    "site_guide",
    "class_tree",
    "parts_list",
    "part_detail",
    "part_search",
    "part_compare",
    "part_stats",
    "part_origin",
    "supplier_stats",
    "part_extreme",
    "part_mates",
    "ontology_schema",
    "ontology_search",
    "ontology_rules",
    "ontology_relations",
    "ontology_versions",
    "ontology_proposals",
    "review_queue",
    "review_detail",
    "documents",
    "document_status",
    "open_screen",
    "review_activity",
    "work_summary",
    "review_outcome",
)
class _NavigationWording:
    """이동을 요청하는 표현(보여줘·띄워줘·열어줘·이동해줘·넘어가줘). 문항의 wants_navigation이 이 표현의 유무와 맞아야 한다.
    '알려줘'는 조회라 표현이 아니다. 이동을 막는 말("이동하지 말고", "조회만")이 있으면 표현이 없는 것으로 본다(KAN-130).
    서비스(chat/service.py confirm_navigation)가 쓰는 정규식과 같은 것을 쓴다."""

    def search(self, text: str) -> re.Match[str] | None:
        return None if NO_MOVE_WORDS.search(text) else MOVE_WORDS.search(text)


NAVIGATION_PATTERN = _NavigationWording()
SPLITS = ("smoke", "full")
TEMPLATE = re.compile(r"\{([a-z_]+(?::[a-z0-9-]+)?)\}")  # {ontology_version}, {review:rv-0003}, {document:doc-0009}
VALUE_ALTERNATIVE_SEPARATOR = "|"

Intent = Literal["skills", "unsupported", "clarify"]
ExpectedOutcome = Literal["found", "empty", "unsupported", "ambiguous"]


# ---------------------------------------------------------------- 문항 모델


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class OracleCall(_Strict):
    """정답 계획의 스킬 호출 하나. args는 스킬 input_schema에 맞는 값(기본값은 생략)."""

    skill_id: str
    args: dict[str, Any] = Field(default_factory=dict)
    # 호출 잇기(ChatPlan.SkillCall과 같다): 앞 호출 번호와 그 결과의 품번을 받을 인자 이름. 둘 다 없으면 독립 호출이다
    from_call: int | None = None
    into_arg: str | None = None


class OraclePlan(_Strict):
    """정답 계획(PRD-chatbot 6절 ChatPlan과 같은 모양). 오라클 시험이 가짜 LLM에 이 계획을 그대로 내게 한다."""

    intent: Intent
    wants_navigation: bool
    calls: list[OracleCall] = Field(default_factory=list)

    @model_validator(mode="after")
    def _calls_follow_intent(self) -> OraclePlan:
        if self.intent == "skills" and not 1 <= len(self.calls) <= CHAT_SKILLS_MAX:
            raise ValueError(f"intent=skills면 호출이 1~{CHAT_SKILLS_MAX}개다")
        if self.intent != "skills" and self.calls:
            raise ValueError(f"intent={self.intent}면 호출이 없다")
        return self


class ExpectLink(_Strict):
    """기대 링크. id가 없으면 화면만 맞으면 된다(목록 화면 또는 아무 대상). id는 틀 문자열을 쓸 수 있다.

    - query: 있으면 링크 대상의 query(화면 조건 ChatLinkTarget.query)가 이 값과 정확히 같아야 한다(필터된 화면으로 가는 링크).
    - no_query: true면 링크 대상에 query가 없어야 한다(조건을 화면이 표현하지 못해 필터 없이 목록으로만 보내는 링크).
    - 둘 다 없으면 query는 따지지 않는다. query와 no_query는 함께 쓰지 않는다.
    """

    screen: ChatScreen
    id: str | None = None
    query: dict[str, str] | None = None
    no_query: bool = False

    @model_validator(mode="after")
    def _query_xor_no_query(self) -> ExpectLink:
        if self.query is not None and self.no_query:
            raise ValueError("query와 no_query는 함께 쓰지 않는다")
        return self

    def matches(self, target: ChatLinkTarget, variables: Mapping[str, str]) -> bool:
        """링크 대상이 이 기대와 맞는다(화면·id·query)."""
        if target.screen != self.screen or (self.id is not None and target.id != render(self.id, variables)):
            return False
        if self.query is not None:
            return target.query == self.query
        return not (self.no_query and target.query is not None)


class Expect(_Strict):
    """기대 결과. 답 문장은 채점하지 않는다.

    - skill_ids: 실행된 스킬 id 집합과 같아야 한다(순서·횟수 무시). 거절·되묻기면 빈 목록.
    - facts_contain: 값 전체 일치. 비교 대상은 facts·표 셀의 값과 references의 값이다(라벨은 아니다). 숫자는 수로 비교한다(30 == 30.0).
    - facts_substring: 같은 대상의 부분 일치(문자열 안에 포함).
    - facts_absent: 같은 대상 어디에도 부분 일치로도 없어야 한다.
    - "a|b"는 둘 중 하나면 된다(스킬이 키 또는 라벨로 내보낼 수 있는 값). 값에 "|"를 쓰지 않는다.
    - links: 각각 응답 links의 대상 중에 있어야 한다(query·no_query는 ExpectLink). navigate: true면 응답 navigate가 있고(links가 있으면 그중 하나, query도 맞아야 한다), false면 null이다.
    """

    skill_ids: list[str]
    outcome: ExpectedOutcome
    facts_contain: list[str] = Field(default_factory=list)
    facts_substring: list[str] = Field(default_factory=list)
    facts_absent: list[str] = Field(default_factory=list)
    links: list[ExpectLink] = Field(default_factory=list)
    navigate: bool = False

    @model_validator(mode="after")
    def _consistent(self) -> Expect:
        if self.outcome == "unsupported" and self.skill_ids:
            raise ValueError("unsupported면 skill_ids가 비어 있다(스킬을 부르지 않는다)")
        if self.outcome in ("found", "empty") and not self.skill_ids:
            raise ValueError(f"{self.outcome}이면 skill_ids가 있다")
        if (self.facts_contain or self.facts_substring) and self.outcome != "found":
            raise ValueError("값 기대(facts_contain·facts_substring)는 outcome=found일 때만 둔다")
        if self.navigate and self.outcome not in ("found", "empty"):  # 서비스의 NAVIGABLE_OUTCOMES와 같다(KAN-130 S11: 비어 있는 목록 화면으로도 이동한다)
            raise ValueError("navigate true는 outcome=found·empty일 때만 둔다")
        if len(set(self.skill_ids)) != len(self.skill_ids):
            raise ValueError("skill_ids에 중복이 있다")
        return self


class EvalContext(_Strict):
    """문항의 화면 컨텍스트(KAN-130): 사용자가 이 화면을 보면서 묻는다. 모든 질문에 같은 컨텍스트를 보낸다. id는 틀 문자열을 쓸 수 있다."""

    screen: ChatContextScreen
    id: str


class EvalCase(_Strict):
    """평가 문항 하나. questions 길이가 2면 이어 묻기(마지막 질문의 답만 채점)다. oracle은 질문마다 하나.
    context가 있으면 ChatAskIn.context로 보낸다(없으면 화면 정보 없이 묻는 것이다)."""

    id: str = Field(pattern=r"^[a-z][a-z0-9-]*$")
    questions: list[str] = Field(min_length=1, max_length=2)
    context: EvalContext | None = None
    oracle: list[OraclePlan]
    expect: Expect
    smoke: bool = False
    basis: list[str] = Field(min_length=1)  # 기대 값의 근거(데이터 파일·상태). 근거 없는 문항을 만들지 않는다

    @model_validator(mode="after")
    def _oracle_matches_expect(self) -> EvalCase:
        if len(self.oracle) != len(self.questions):
            raise ValueError("oracle은 질문마다 하나다")
        last = self.oracle[-1]
        planned = {c.skill_id for c in last.calls}
        if planned != set(self.expect.skill_ids):
            raise ValueError(f"마지막 oracle의 스킬 {sorted(planned)}이 expect.skill_ids {sorted(self.expect.skill_ids)}와 다르다")
        if (last.intent == "skills") != bool(self.expect.skill_ids):
            raise ValueError("마지막 oracle의 intent와 expect.skill_ids가 어긋난다")
        if self.expect.navigate and not last.wants_navigation:
            raise ValueError("navigate true인데 마지막 oracle이 wants_navigation을 켜지 않았다")
        for plan in self.oracle:
            for call in plan.calls:
                if call.skill_id not in SKILL_IDS:
                    raise ValueError(f"모르는 skill_id: {call.skill_id}")
        for skill_id in self.expect.skill_ids:
            if skill_id not in SKILL_IDS:
                raise ValueError(f"모르는 skill_id: {skill_id}")
        return self


class CaseFile(_Strict):
    cases: list[EvalCase]


def load_case_file(path: Path) -> list[EvalCase]:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    return CaseFile.model_validate(raw).cases


def load_cases(split: str = "full", directory: Path = CASES_DIR) -> list[EvalCase]:
    """smoke는 smoke: true인 문항만, full은 전부. 파일 사이에서도 id는 유일해야 한다."""
    if split not in SPLITS:
        raise ValueError(f"split은 {SPLITS} 중 하나다: {split!r}")
    cases: list[EvalCase] = []
    for name in CASE_FILES:
        cases.extend(load_case_file(directory / name))
    seen: set[str] = set()
    for case in cases:
        if case.id in seen:
            raise ValueError(f"문항 id가 겹친다: {case.id}")
        seen.add(case.id)
    return [c for c in cases if split == "full" or c.smoke]


# ---------------------------------------------------------------- 틀 문자열


def render(text: str, variables: Mapping[str, str]) -> str:
    """{key}를 데모 상태의 값으로 바꾼다. 모르는 key면 KeyError(문항 오타를 조용히 넘기지 않는다)."""
    return TEMPLATE.sub(lambda m: variables[m.group(1)], text)


def render_any(value: Any, variables: Mapping[str, str]) -> Any:
    """문자열 안의 틀을 재귀로 바꾼다(oracle args용)."""
    if isinstance(value, str):
        return render(value, variables)
    if isinstance(value, list):
        return [render_any(v, variables) for v in value]
    if isinstance(value, dict):
        return {k: render_any(v, variables) for k, v in value.items()}
    return value


def template_keys(case: EvalCase) -> set[str]:
    """문항 안의 모든 틀 key(검사·고정 상태 확인용)."""
    texts: list[str] = [*case.questions]
    texts += [*case.expect.facts_contain, *case.expect.facts_substring, *case.expect.facts_absent]
    texts += [link.id for link in case.expect.links if link.id]
    if case.context is not None:
        texts.append(case.context.id)
    stack: list[Any] = [call.args for plan in case.oracle for call in plan.calls]
    while stack:
        item = stack.pop()
        if isinstance(item, str):
            texts.append(item)
        elif isinstance(item, list):
            stack.extend(item)
        elif isinstance(item, dict):
            stack.extend(item.values())
    return {m.group(1) for text in texts for m in TEMPLATE.finditer(text)}


# ---------------------------------------------------------------- 데모 상태


@dataclass
class DemoFixture:
    """데모 백엔드에 사양서를 올려 처리한 상태. svc는 ApiServices(읽기 통로 ApiChatReadSource가 위임한다)다.

    ids: "review:rv-0003" → review_id(ULID), "document:doc-0009" → doc_id. variables: 문항 틀 문자열의 값(ids + ontology_version).
    """

    svc: Any
    ids: dict[str, str]
    variables: dict[str, str]


def _without_auto_confirm(settings: Any) -> Any:
    """분할 자동 확정을 끈 사본. 여러 부품 사양서가 분할 확인 대기(plan_state=proposed)로 남는다."""
    auto = settings.split.auto_confirm.model_copy(update={"enabled": False, "resolve_ambiguous": False})
    return settings.model_copy(update={"split": settings.split.model_copy(update={"auto_confirm": auto})})


def _gold_environ(environ: Mapping[str, str] | None) -> dict[str, str]:
    """environ을 주지 않으면 .env를 환경에 올리고(override=False) os.environ을 쓴다. 어느 쪽이든 REGISTRY_BACKEND=gold로 둔다."""
    if environ is None:
        from dotenv import load_dotenv

        if DOTENV_PATH.exists():
            load_dotenv(DOTENV_PATH, override=False)
        environ = os.environ
    return {**environ, "REGISTRY_BACKEND": "gold"}


@contextmanager
def open_demo_fixture(environ: Mapping[str, str] | None = None) -> Iterator[DemoFixture]:
    """data/specs의 사양서를 파일 이름 순으로 올려 하나씩 처리한다(동기 실행기). LLM·Neo4j·네트워크 없이 돈다.

    같은 순서로 올리므로 표시 번호가 고정이다: spec_NN → doc-00NN·rv-00NN(NN=01~10). 여러 부품 사양서(spec_09·spec_10)는
    분할 확인을 기다리므로 처리 요청이 SPLIT_CONFIRM_REQUIRED로 거절되는 것이 정상이다.
    """
    from registry.api import requests
    from registry.api.deps import ApiServices
    from registry.api.errors import ApiException
    from registry.api.gates import ConcurrencyGate
    from registry.api.runner import Runner
    from registry.config import load_settings
    from registry.context import build_backend, require

    settings = _without_auto_confirm(load_settings(environ=_gold_environ(environ), dotenv_path=None))
    backend = build_backend(settings)
    runner = Runner(backend.ctx, backend.open_graph, max_queue=settings.api.max_queue, sync=True,
                    proposals=backend.proposals)
    try:
        svc = ApiServices(ctx=backend.ctx, runner=runner, settings=settings, proposals=backend.proposals,
                          ontology_versions=backend.ontology_versions,
                          download_gate=ConcurrencyGate(settings.api.max_concurrent_downloads),
                          batch_gate=ConcurrencyGate(settings.upload.batch.max_concurrent),
                          search_gate=ConcurrencyGate(settings.part_search.max_concurrent),
                          proposal_graphs=backend.proposal_graphs)
        ids: dict[str, str] = {}
        for path in sorted(SPECS_DIR.glob(f"{SPEC_PREFIX}*")):
            with path.open("rb") as stream:
                doc = requests.upload(svc, path.name, stream, None, None)
            ids[f"document:{doc.doc_no}"] = doc.doc_id
            ids[f"review:{doc.review_no}"] = doc.review_id
            try:
                requests.process(svc, doc.doc_id)
            except ApiException as exc:
                if exc.body.error.code != "SPLIT_CONFIRM_REQUIRED":
                    raise
            runner.run_pending()
        version = require(backend.ctx.ontology, "ontology").current_version()
        yield DemoFixture(svc=svc, ids=ids, variables={**ids, "ontology_version": version})
    finally:
        runner.close()
        backend.close()


# ---------------------------------------------------------------- 채점


def _normalize(value: Any) -> str:
    """셀 값 → 비교용 문자열. 정수로 떨어지는 실수는 정수로(30.0 → "30")."""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def value_pool(out: ChatAskOut) -> list[str]:
    """값 맞춤의 비교 대상: facts의 값, 표 셀의 값, references의 값(서버가 발행한 식별자). 라벨은 넣지 않는다."""
    pool = [_normalize(f.value.value) for f in out.facts if f.value.value is not None]
    pool += [_normalize(cell.value) for table in out.tables for row in table.rows for cell in row.values()
             if cell.value is not None]
    pool += [ref.value for ref in out.references]
    return pool


def _same(expected: str, actual: str) -> bool:
    if expected == actual:
        return True
    try:
        return float(expected) == float(actual)
    except ValueError:
        return False


def _alternatives(expected: str) -> list[str]:
    return expected.split(VALUE_ALTERNATIVE_SEPARATOR)


def has_value(expected: str, pool: Sequence[str]) -> bool:
    return any(_same(alt, actual) for alt in _alternatives(expected) for actual in pool)


def has_substring(expected: str, pool: Sequence[str]) -> bool:
    return any(alt in actual for alt in _alternatives(expected) for actual in pool)


def _links_ok(expected: Sequence[ExpectLink], actual: Sequence[ChatLink], variables: Mapping[str, str]) -> bool:
    return all(any(want.matches(link.target, variables) for link in actual) for want in expected)


def _navigate_ok(case: EvalCase, out: ChatAskOut, variables: Mapping[str, str]) -> bool:
    if not case.expect.navigate:
        return out.navigate is None
    if out.navigate is None:
        return False
    if not case.expect.links:
        return True
    navigate = out.navigate
    return any(link.matches(navigate, variables) for link in case.expect.links)


CHECK_NAMES = ("skill_ids", "outcome", "values", "links", "navigate")


@dataclass
class CaseResult:
    case_id: str
    round_no: int
    checks: dict[str, bool | None] = field(default_factory=dict)  # None이면 그 문항은 이 검사를 하지 않는다
    skill_ids: list[str] = field(default_factory=list)
    outcome: str | None = None
    error: str | None = None
    notes: list[str] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return self.error is None and all(ok is not False for ok in self.checks.values())


def score(case: EvalCase, out: ChatAskOut, variables: Mapping[str, str], round_no: int = 1) -> CaseResult:
    """마지막 질문의 답 하나를 채점한다(순수 함수)."""
    result = CaseResult(case.id, round_no, skill_ids=list(out.skill_ids), outcome=out.outcome)
    expect = case.expect
    result.checks["skill_ids"] = set(out.skill_ids) == set(expect.skill_ids)
    result.checks["outcome"] = out.outcome == expect.outcome
    pool = value_pool(out)
    contain = [render(v, variables) for v in expect.facts_contain]
    substring = [render(v, variables) for v in expect.facts_substring]
    absent = [render(v, variables) for v in expect.facts_absent]
    missing = [v for v in contain if not has_value(v, pool)] + [v for v in substring if not has_substring(v, pool)]
    unexpected = [v for v in absent if has_substring(v, pool)]
    if expect.facts_contain or expect.facts_substring or expect.facts_absent:
        result.checks["values"] = not missing and not unexpected
        result.notes += [f"없음: {v}" for v in missing] + [f"있으면 안 됨: {v}" for v in unexpected]
    else:
        result.checks["values"] = None
    result.checks["links"] = _links_ok(expect.links, out.links, variables) if expect.links else None
    result.checks["navigate"] = _navigate_ok(case, out, variables)
    return result


class ChatServiceLike(Protocol):
    def ask(self, body: ChatAskIn) -> ChatAskOut: ...


def run_case(service: ChatServiceLike, case: EvalCase, variables: Mapping[str, str], round_no: int = 1) -> CaseResult:
    """문항 하나를 한 번 돌린다. 이어 묻기면 첫 질문의 skill_ids·references를 history로 넘긴다(앞 답 문장은 넘기지 않는다)."""
    history: list[ChatTurnIn] = []
    out: ChatAskOut | None = None
    try:
        context = None if case.context is None else ChatContextIn(screen=case.context.screen, id=render(case.context.id, variables))
        for question in case.questions:
            out = service.ask(ChatAskIn(question=render(question, variables),
                                        history=history[-CHAT_HISTORY_TURNS_MAX:], context=context))
            history.append(ChatTurnIn(question=render(question, variables),
                                      skill_ids=list(dict.fromkeys(out.skill_ids))[:CHAT_SKILLS_MAX],
                                      references=out.references[:CHAT_REFERENCES_MAX]))
    except Exception as exc:  # noqa: BLE001 - 평가는 한 문항의 실패(제한 시간·계약 위반 등)로 멈추지 않고 실패로 센다
        log.exception("문항 %s 실행 실패", case.id)
        return CaseResult(case.id, round_no, error=f"{type(exc).__name__}: {exc}")
    assert out is not None  # questions는 최소 1개
    return score(case, out, variables, round_no)


# ---------------------------------------------------------------- 요약


def rate(results: Sequence[CaseResult], name: str) -> tuple[int, int]:
    """(맞은 수, 검사한 수). 그 검사를 하지 않는 문항(None)과 실행 실패는 분모에서 뺀다."""
    checked = [r.checks[name] for r in results if r.error is None and r.checks.get(name) is not None]
    return sum(1 for ok in checked if ok), len(checked)


def format_summary(results: Sequence[CaseResult]) -> str:
    lines = []
    passed = sum(r.passed for r in results)
    lines.append(f"통과 {passed}/{len(results)} ({_percent(passed, len(results))})")
    labels = {"skill_ids": "skill_ids 일치", "outcome": "outcome 일치", "values": "값 일치", "links": "링크 일치",
              "navigate": "navigate 일치"}
    for name in CHECK_NAMES:
        ok, total = rate(results, name)
        lines.append(f"  {labels[name]} {ok}/{total} ({_percent(ok, total)})")
    errors = sum(1 for r in results if r.error is not None)
    if errors:
        lines.append(f"  실행 실패 {errors}건")
    return "\n".join(lines)


def _percent(ok: int, total: int) -> str:
    return f"{100 * ok / total:.0f}%" if total else "-"


def format_result(result: CaseResult, case: EvalCase) -> str:
    head = f"{'OK ' if result.passed else 'BAD'} {case.id}#{result.round_no} | {' → '.join(case.questions)}"
    if result.passed:
        return head
    if result.error is not None:
        return f"{head}\n     오류: {result.error}"
    failed = [name for name, ok in result.checks.items() if ok is False]
    detail = (f"     실패: {', '.join(failed)} | 실행 skill_ids={result.skill_ids} outcome={result.outcome} "
              f"(기대 {case.expect.skill_ids} {case.expect.outcome})")
    notes = "".join(f"\n     {note}" for note in result.notes)
    return f"{head}\n{detail}{notes}"


# ---------------------------------------------------------------- 통합 지점
# 아래 import 대상(registry.chat.factory·registry.api.chat_source)은 에이전트 V·A가 만든다(PRD-chatbot 2·9절 이름).
# 파일이 먼저 쓰였으므로 이름과 인자는 대상이 생긴 뒤 확인한다(통합 때 이 함수 하나만 맞추면 된다).


def build_service(fixture: DemoFixture, model: str | None, llm: Any | None = None) -> ChatServiceLike:
    """데모 상태를 읽는 ChatService. llm을 주지 않으면 실제 모델이다(--model이 있으면 CHAT_LLM_MODEL을 덮어쓴다).
    llm은 시험이 정답 계획 가짜 LLM을 끼우는 자리다. 평가는 environment=evaluation이다."""
    from registry.api.chat_source import ApiChatReadSource
    from registry.chat.factory import build_chat_service
    from registry.chat.settings import load_chat_settings

    if model:
        os.environ["CHAT_LLM_MODEL"] = model
    settings = load_chat_settings().model_copy(update={"environment": "evaluation"})
    source = ApiChatReadSource(fixture.svc)
    if llm is None:
        return build_chat_service(source=source, settings=settings)  # type: ignore[no-any-return]
    return build_chat_service(source=source, settings=settings, llm=llm)  # type: ignore[no-any-return]


# ---------------------------------------------------------------- CLI


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--split", choices=SPLITS, default="smoke")
    parser.add_argument("--model", default=None, help="CHAT_LLM_MODEL을 덮어쓴다. 예: openai:gpt-6-luna")
    parser.add_argument("--rounds", type=int, default=1, help="문항마다 반복 수(기본 1)")
    parser.add_argument("--only", default=None, help="쉼표로 나눈 문항 id만 돌린다")
    parser.add_argument("--list", action="store_true", help="문항만 보여 주고 끝낸다(서비스·LLM 없음)")
    parser.add_argument("--fixture-only", action="store_true", help="데모 상태만 만들어 id를 보여 주고 끝낸다(LLM 없음)")
    args = parser.parse_args(argv)
    if args.rounds < 1:
        parser.error("--rounds는 1 이상이다")
    return args


def select_cases(split: str, only: str | None) -> list[EvalCase]:
    cases = load_cases(split)
    if only:
        wanted = {name.strip() for name in only.split(",") if name.strip()}
        unknown = wanted - {c.id for c in load_cases("full")}
        if unknown:
            raise SystemExit(f"모르는 문항 id: {', '.join(sorted(unknown))}")
        cases = [c for c in load_cases("full") if c.id in wanted]
    return cases


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    cases = select_cases(args.split, args.only)
    if args.list:
        for case in cases:
            print(f"{case.id:32} {'smoke' if case.smoke else '     '} {' → '.join(case.questions)}")
        print(f"{len(cases)}문항")
        return 0
    with open_demo_fixture() as fixture:
        if args.fixture_only:
            for key in sorted(fixture.variables):
                print(f"{key} = {fixture.variables[key]}")
            return 0
        try:
            service = build_service(fixture, args.model)
        except ImportError as exc:  # V·A가 만드는 모듈이 아직 없거나 이름이 다르다
            print(f"챗봇 서비스를 만들지 못했다(통합 지점 build_service 확인): {exc}", file=sys.stderr)
            return 2
        results: list[CaseResult] = []
        for case in cases:
            for round_no in range(1, args.rounds + 1):
                result = run_case(service, case, fixture.variables, round_no)
                results.append(result)
                print(format_result(result, case))
    print(format_summary(results))
    return 0 if all(r.passed for r in results) else 1


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING)
    sys.exit(main())
