"""챗봇 서비스 시험 공용 도구(KAN-110, 에이전트 V). 계획·답·서비스 시험이 함께 쓴다.

- chat_schemas: tests/fakes.py의 FakeLLM은 RESPONSE_KEYS에 든 스키마만 받는다. 챗봇 스키마를 시험 동안만 넣는다(FakeLLM 자체는 그대로 쓴다).
- StubSkill: 정해 둔 SkillResult를 내고 호출을 기록하는 시험용 스킬. 스킬 12개 구현과 무관하게 서비스를 검증한다.
- plan_of/draft_of: 가짜 LLM에 넣을 계획·답 객체를 짧게 만든다.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pytest
from pydantic import BaseModel, ConfigDict

from registry.chat.answering import ChatAnswerDraft, ChatTalkDraft
from registry.chat.planning import ChatPlan, SkillCall
from registry.chat.settings import ChatSettings, load_chat_settings
from registry.chat.skills.base import SkillContext, SkillResult, SkillSpec, make_source
from registry.chat.skills.registry import SkillRegistry
from registry.contracts import ChatCell, ChatFact, ChatLink, ChatLinkTarget, ChatReference, ChatTable
from registry.llm.gold_llm import RESPONSE_KEYS

NOW = datetime(2026, 11, 10, 9, 0, tzinfo=timezone.utc)
SRC = "registry_state:demo"


@pytest.fixture
def chat_schemas(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """FakeLLM이 ChatPlan·ChatAnswerDraft·ChatTalkDraft를 받게 한다(시험 안에서만)."""
    monkeypatch.setitem(RESPONSE_KEYS, ChatPlan, "chat_plan")
    monkeypatch.setitem(RESPONSE_KEYS, ChatAnswerDraft, "chat_answer")
    monkeypatch.setitem(RESPONSE_KEYS, ChatTalkDraft, "chat_talk")
    yield


def chat_settings(**overrides: Any) -> ChatSettings:
    """배포 chat_settings.yaml(CHAT_LLM_MODEL은 기본값). overrides는 최상위 필드 교체다."""
    base = load_chat_settings(environ={}, path=Path(__file__).parents[1] / "chat_settings.yaml")
    return base.model_copy(update=overrides) if overrides else base


class DemoArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    q: str | None = None
    n: int = 0


def cell(value: Any, source: str = SRC) -> ChatCell:
    return ChatCell(value=value, source_ids=[source])


def fact(label: str, value: Any, source: str = SRC) -> ChatFact:
    return ChatFact(label=label, value=cell(value, source))


def table(title: str, columns: list[str], rows: list[list[Any]], source: str = SRC) -> ChatTable:
    return ChatTable(title=title, columns=columns, truncated=False,
                     rows=[{c: cell(v, source) for c, v in zip(columns, row, strict=True)} for row in rows])


def link(label: str, screen: str, ident: str | None = None) -> ChatLink:
    return ChatLink(label=label, target=ChatLinkTarget(screen=screen, id=ident))  # type: ignore[arg-type]


def ref(kind: str, value: str) -> ChatReference:
    return ChatReference(kind=kind, value=value)  # type: ignore[arg-type]


def found(*, facts: list[ChatFact] | None = None, tables: list[ChatTable] | None = None,
          links: list[ChatLink] | None = None, references: list[ChatReference] | None = None,
          source: str = SRC) -> SkillResult:
    kind, reference = source.split(":", 1)
    return SkillResult(outcome="found", facts=facts if facts is not None else [fact("건수", 2, source)],
                       tables=tables or [], links=links or [], references=references or [],
                       sources=[make_source(kind, reference, "시험", "development", "server_authoritative", NOW)])  # type: ignore[arg-type]


def outcome_result(outcome: str, reason: str | None = None, source: str = SRC) -> SkillResult:
    kind, reference = source.split(":", 1)
    return SkillResult(outcome=outcome, reason=reason,  # type: ignore[arg-type]
                       sources=[make_source(kind, reference, "시험", "development", "server_authoritative", NOW)])  # type: ignore[arg-type]


class StubSkill:
    """정해 둔 결과(또는 예외)를 내고 받은 인자를 기록하는 스킬. result가 callable이면 호출해서 쓴다."""

    def __init__(self, skill_id: str, result: SkillResult | Callable[[], SkillResult] | Exception, *,
                 timeout_seconds: float | None = None, description: str = "시험용 스킬이다. 정해 둔 결과를 낸다.",
                 suggestion: str | None = None, yields_parts: bool = False, chain_arg: str | None = None) -> None:
        self.spec = SkillSpec(skill_id=skill_id, description=description, suggestion=suggestion or f"{skill_id} 알려줘",
                              input_schema=DemoArgs,
                              data_kinds=("registry_state",), timeout_seconds=timeout_seconds,
                              yields_parts=yields_parts, chain_arg=chain_arg)
        self._result = result
        self.calls: list[DemoArgs] = []

    def run(self, args: BaseModel, ctx: SkillContext) -> SkillResult:
        assert isinstance(args, DemoArgs)
        self.calls.append(args)
        if isinstance(self._result, Exception):
            raise self._result
        return self._result() if callable(self._result) else self._result


def registry_of(*skills: StubSkill) -> SkillRegistry:
    reg = SkillRegistry()
    for skill in skills:
        reg.register(skill)
    return reg


def plan_of(intent: str = "skills", calls: list[tuple[Any, ...]] | None = None, nav: bool = False) -> ChatPlan:
    """calls는 (skill_id, args_json) 목록이다. 앞 호출 결과를 잇는 호출은 (skill_id, args_json, from_call, into_arg)로 쓴다."""
    def one(item: tuple[Any, ...]) -> SkillCall:
        skill_id, args_json, *chain = item
        return SkillCall(skill_id=skill_id, args_json=args_json, from_call=chain[0] if chain else None,
                         into_arg=chain[1] if chain else None)
    return ChatPlan(intent=intent, wants_navigation=nav,  # type: ignore[arg-type]
                    calls=[one(item) for item in (calls or [])])


def draft_of(text: str) -> ChatAnswerDraft:
    return ChatAnswerDraft(answer=text)


def talk_of(text: str) -> ChatTalkDraft:
    return ChatTalkDraft(answer=text)
