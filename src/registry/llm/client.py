"""채팅 모델 조립, 구조화 출력, 실행당 호출 상한, 프롬프트 읽기(PRD 부록 A, 11절 '호출 상한', Step 5).

- get_chat_model(settings): init_chat_model(settings.LLM_MODEL, **settings.llm). 모델이 거부하는 설정(추론 모델의 temperature 등)은
  처음 거부될 때 빼고 다시 부르고 경고 로그를 남긴다. 거부 결과는 모델별로 프로세스 안에서 기억한다(모델 객체를 새로 만들어도)
- structured(llm, schema): with_structured_output(schema, method="json_schema", strict=True)
- CallBudget: 그래프 실행 한 번(최초 실행 또는 재개 한 번, run_id 단위)의 LLM 호출 수가 llm.max_calls_per_invocation을 넘으면
  LLMCallLimitExceeded(재시도하지 않는 오류). 응답을 받은 호출만 센다(T10). 재시도 정책의 일시 오류(retry.is_transient)로
  실패한 시도는 세지 않고, 그 횟수는 재시도 정책(settings.retry.max_attempts)이 묶는다
- load_prompt(name): front matter의 version과 본문 해시, '## system'·'## user' 구간의 ChatPromptTemplate
- PROMPT_NAMES는 검토 건마다 기록되는 파이프라인 프롬프트(prompt_versions), AGENT_PROMPT_NAMES는 그래프 밖 온톨로지 제안
  서비스의 프롬프트다(CR-003 E27). versions.lock과 잠금 검사는 두 목록 모두를 본다
"""

from __future__ import annotations

import hashlib
import logging
import re
import threading
from collections import OrderedDict
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any, Protocol

import yaml
from langchain_core.prompts import ChatPromptTemplate, PromptTemplate
from langchain_core.runnables import Runnable, RunnableConfig, RunnableLambda
from pydantic import BaseModel

from registry.config import Settings
from registry.retry import is_transient

log = logging.getLogger(__name__)

PROMPT_DIR = Path(__file__).parent / "prompts"
PROMPT_NAMES = ("class_mapping", "extract", "extract_retry")  # review_task에 기록되는 프롬프트(prompt_versions)
AGENT_PROMPT_NAMES = ("ontology_proposal", "chat_plan", "chat_answer", "chat_talk")  # 그래프 밖 서비스(온톨로지 제안·챗봇)의 프롬프트. prompt_versions()에 넣지 않는다(E27)
LOCKED_PROMPT_NAMES = (*PROMPT_NAMES, *AGENT_PROMPT_NAMES)  # versions.lock이 잠그는 프롬프트
VERSIONS_LOCK = PROMPT_DIR / "versions.lock"
REJECTED_PARAM = re.compile(r"Unsupported (?:value|parameter): '(\w+)'")
BUDGET_MEMORY = 1024  # 호출 수를 기억하는 최근 실행 수(오래된 실행부터 잊는다)


class LLM(Protocol):
    """노드가 context.llm으로 받는 모델. 운영은 SettingsChatModel, 테스트·데모는 GoldLLM 등 가짜 구현."""

    def with_structured_output(self, schema: type[BaseModel], **kwargs: Any) -> Runnable[Any, Any]: ...


# ---------------------------------------------------------------------------- 모델

_REJECTED: dict[str, set[str]] = {}  # 모델 -> 그 모델이 거부한 설정. 프로세스 안에서 한 번 확인하면 다시 보내지 않는다
_REJECTED_LOCK = threading.Lock()


class SettingsChatModel:
    """settings.llm으로 만든 채팅 모델. 모델이 거부한 설정은 빼고 다시 부르고, 모델별로 기억한다."""

    def __init__(self, model: str, params: dict[str, Any]) -> None:
        self.model = model
        self._params = dict(params)

    @property
    def params(self) -> dict[str, Any]:
        """실제로 보내는 설정(이 모델이 거부한 것을 뺀 것)."""
        return {k: v for k, v in self._params.items() if k not in self.dropped}

    @property
    def dropped(self) -> list[str]:
        return sorted(_REJECTED.get(self.model, set()) & set(self._params))

    def _chat(self) -> Any:
        from langchain.chat_models import init_chat_model

        return init_chat_model(self.model, **self.params)

    def _drop(self, exc: Exception) -> bool:
        """오류가 '이 설정은 받지 않는다'이고 그 설정을 보내고 있었으면 기억하고 True."""
        match = REJECTED_PARAM.search(str(exc))
        if match is None or match.group(1) not in self.params:
            return False
        with _REJECTED_LOCK:
            _REJECTED.setdefault(self.model, set()).add(match.group(1))
        log.warning("모델 %s이(가) 설정 %s=%r을(를) 거부해 빼고 다시 부른다(이 프로세스에서는 다시 보내지 않는다)",
                    self.model, match.group(1), self._params[match.group(1)])
        return True

    def with_structured_output(self, schema: type[BaseModel], **kwargs: Any) -> Runnable[Any, Any]:
        def invoke(messages: Any, config: RunnableConfig) -> Any:
            while True:
                try:
                    return self._chat().with_structured_output(schema, **kwargs).invoke(messages, config)
                except Exception as exc:
                    if not self._drop(exc):
                        raise

        return RunnableLambda(invoke, name=f"{schema.__name__}")


def get_chat_model(settings: Settings) -> SettingsChatModel:
    # max_retries=0: SDK 내부 재시도(openai 기본 2회)를 끄고 재시도를 노드 재시도 정책(retry.py) 한 층으로 모은다(D17).
    # 끄지 않으면 노드 3회 × SDK 3회로 겹치고, SDK 안의 재시도는 호출 상한·LangSmith 기록 밖에서 일어난다
    # timeout: langchain-openai는 기본값 None을 그대로 넘겨 SDK가 무제한으로 기다린다. 타임아웃이 나야 노드 재시도가 돈다(D18)
    # temperature: null이면 보내지 않는다. 추론 모델(GPT-6.1 Terra·Sol)은 받지 않는다(D19)
    params: dict[str, Any] = {"reasoning_effort": settings.llm.reasoning_effort,
                              "max_retries": 0, "timeout": settings.llm.request_timeout}
    if settings.llm.temperature is not None:
        params["temperature"] = settings.llm.temperature
    return SettingsChatModel(settings.LLM_MODEL, params)


def structured(llm: LLM, schema: type[BaseModel]) -> Runnable[Any, Any]:
    return llm.with_structured_output(schema, method="json_schema", strict=True)


# ---------------------------------------------------------------------------- 호출 상한

class LLMCallLimitExceeded(RuntimeError):
    """실행 한 번의 LLM 호출이 상한을 넘었다. 반복 처리가 API 크레딧을 쓰는 것을 막는 오류라 재시도하지 않는다."""


class CallBudget:
    def __init__(self, limit: int) -> None:
        self.limit = limit
        self._counts: OrderedDict[str, int] = OrderedDict()
        self._lock = threading.Lock()

    @staticmethod
    def _key(run_id: str | None, thread_id: str | None) -> str:
        """run_id가 없는 실행(Studio의 재시도 등)은 검토 건 단위로 센다(상한에 더 일찍 닿을 뿐 늦게 닿지 않는다)."""
        return f"run:{run_id}" if run_id is not None else f"thread:{thread_id}"

    def check(self, run_id: str | None, thread_id: str | None) -> None:
        """호출 전 검사. 이미 상한만큼 응답을 받았으면 모델을 부르지 않고 멈춘다(상한을 넘는 호출은 크레딧을 쓰지 않는다)."""
        with self._lock:
            count = self._counts.get(self._key(run_id, thread_id), 0)
        if count >= self.limit:
            raise LLMCallLimitExceeded(f"실행 한 번의 LLM 호출이 상한 {self.limit}회를 넘었습니다({count + 1}번째)")

    def charge(self, run_id: str | None, thread_id: str | None) -> int:
        """응답을 받은 호출 하나를 센다."""
        if run_id is None:
            log.warning("run_id 없는 실행이라 LLM 호출 수를 검토 건(%s) 단위로 센다", thread_id)
        key = self._key(run_id, thread_id)
        with self._lock:
            count = self._counts.pop(key, 0) + 1
            self._counts[key] = count
            while len(self._counts) > BUDGET_MEMORY:
                self._counts.popitem(last=False)
        if count > self.limit:
            raise LLMCallLimitExceeded(f"실행 한 번의 LLM 호출이 상한 {self.limit}회를 넘었습니다({count}번째)")
        return count


# ---------------------------------------------------------------------------- 프롬프트

@dataclass(frozen=True)
class Prompt:
    name: str
    version: str
    sha256: str  # front matter를 뺀 본문의 해시. 바뀌면 version을 올린다(versions.lock)
    body: str

    def chat(self) -> ChatPromptTemplate:
        """'## system'·'## user' 구간. 변수({이름}) 밖의 중괄호는 글자 그대로다(JSON 예시 등)."""
        sections = dict(re.findall(r"^## (system|user)\n(.*?)(?=^## (?:system|user)\n|\Z)", self.body, re.S | re.M))
        if set(sections) != {"system", "user"}:
            raise ValueError(f"{self.name}: '## system'과 '## user' 구간이 필요하다")
        return ChatPromptTemplate.from_messages([(role, escape_braces(sections[role].strip())) for role in ("system", "user")])

    def fragment(self) -> PromptTemplate:
        """구간 없이 본문 전체(재추출 구간처럼 다른 프롬프트에 끼워 넣는 조각)."""
        return PromptTemplate.from_template(escape_braces(self.body.strip()))


def escape_braces(text: str) -> str:
    """{이름} 변수만 남기고 나머지 중괄호를 두 번 써서 f-string 템플릿에서 글자로 읽히게 한다."""
    parts = re.split(r"(\{[a-z_]+\})", text)
    return "".join(p if re.fullmatch(r"\{[a-z_]+\}", p) else p.replace("{", "{{").replace("}", "}}") for p in parts)


def parse_prompt(name: str, text: str) -> Prompt:
    match = re.match(r"^---\n(.*?)\n---\n(.*)\Z", text, re.S)
    if match is None:
        raise ValueError(f"{name}: front matter(---)가 없다")
    meta = yaml.safe_load(match.group(1))
    if meta.get("name") != name:
        raise ValueError(f"{name}: front matter의 name이 {meta.get('name')!r}이다")
    body = match.group(2)
    return Prompt(name=name, version=str(meta["version"]), sha256=hashlib.sha256(body.encode("utf-8")).hexdigest(),
                  body=body)


@cache
def load_prompt(name: str) -> Prompt:
    return parse_prompt(name, (PROMPT_DIR / f"{name}.md").read_text(encoding="utf-8"))


def prompt_versions() -> dict[str, str]:
    """검토 건에 기록하는 파이프라인 프롬프트의 version. Agent 프롬프트(AGENT_PROMPT_NAMES)는 넣지 않는다."""
    return {name: load_prompt(name).version for name in PROMPT_NAMES}


def prompt_hashes() -> dict[str, str]:
    return {name: load_prompt(name).sha256 for name in PROMPT_NAMES}


def invoke_structured(llm: LLM, budget: CallBudget, run_id: str | None, thread_id: str | None, prompt: Prompt,
                      schema: type[BaseModel], messages: Any, *, retry_count: int | None = None,
                      configurable: dict[str, Any] | None = None) -> Any:
    """호출 상한을 검사하고 구조화 출력으로 부른 뒤, 응답을 받았으면 센다. LangSmith에는 프롬프트 이름·version이 metadata로 남는다.

    retry_count를 주면(추출: 첫 시도 0, 재추출 1) metadata에 남긴다. 재추출 구간은 extract 프롬프트에 끼워 넣어 prompt 이름만으로는
    첫 추출과 재추출을 나눌 수 없기 때문이다(Step 9 단계별 지연).

    configurable은 그래프 밖에서 부르는 쪽(온톨로지 제안 서비스)이 thread_id(review_id)를 넘길 때 쓴다. 그래프 안의 노드는
    실행 config를 물려받으므로 넘기지 않는다(데모 백엔드의 GoldLibrary가 thread_id로 검토 건을 찾는다).

    일시 오류(타임아웃·연결·429·5xx)는 응답을 받지 못한 시도라 세지 않는다. 노드 재시도 정책이 다시 부른다.
    그 밖의 오류(스키마 불일치, 400류 요청 오류, 거부 응답)는 모델이 답한 호출이라 세고, 재시도하지 않는다.
    """
    budget.check(run_id, thread_id)
    metadata: dict[str, Any] = {"prompt": prompt.name, "prompt_version": prompt.version}
    if retry_count is not None:
        metadata["retry_count"] = retry_count
    config: RunnableConfig = {"run_name": prompt.name, "metadata": metadata}
    if configurable is not None:
        config["configurable"] = dict(configurable)
    try:
        out = structured(llm, schema).invoke(messages, config)
    except Exception as exc:
        if not is_transient(exc):
            budget.charge(run_id, thread_id)
        raise
    budget.charge(run_id, thread_id)
    return out


# ---------------------------------------------------------------------------- versions.lock

def read_lock() -> dict[str, dict[str, str]]:
    import json

    return json.loads(VERSIONS_LOCK.read_text(encoding="utf-8")) if VERSIONS_LOCK.exists() else {}


def lock_problems(lock: dict[str, dict[str, str]]) -> list[str]:
    """본문이 바뀌었는데 version이 그대로인 프롬프트, lock과 다른 프롬프트를 찾는다."""
    problems = []
    for name in LOCKED_PROMPT_NAMES:
        prompt, locked = load_prompt(name), lock.get(name)
        if locked is None:
            problems.append(f"{name}: versions.lock에 없다(registry prompts lock)")
        elif prompt.sha256 != locked["sha256"] and prompt.version == locked["version"]:
            problems.append(f"{name}: 본문이 바뀌었는데 version이 {prompt.version} 그대로다. version을 올린 뒤 registry prompts lock")
        elif (prompt.version, prompt.sha256) != (locked["version"], locked["sha256"]):
            problems.append(f"{name}: versions.lock이 낡았다(registry prompts lock)")
    return problems


def write_lock() -> dict[str, dict[str, str]]:
    """version을 올리지 않고 본문만 바꾼 프롬프트가 있으면 쓰지 않는다."""
    import json

    stale = [p for p in lock_problems(read_lock()) if "version이" in p]
    if stale:
        raise ValueError("\n".join(stale))
    lock = {name: {"version": load_prompt(name).version, "sha256": load_prompt(name).sha256}
            for name in LOCKED_PROMPT_NAMES}
    VERSIONS_LOCK.write_text(json.dumps(lock, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    return lock
