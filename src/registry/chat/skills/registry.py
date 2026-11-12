"""스킬 등록부(PRD-chatbot 5절). 스킬을 모으고, 인자를 검증해 실행하고, 계획 프롬프트용 카탈로그와 예시 질문을 낸다.

실행 순서(run): 인자 JSON을 input_schema로 검증 → guards.before → skill.run → 기본 가드(표 행 수 자르기) → guards.after.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import replace
from typing import Any

from pydantic import BaseModel, ValidationError

from registry.chat.errors import SkillArgsInvalid
from registry.chat.skills.base import Skill, SkillContext, SkillGuard, SkillResult, SkillSpec
from registry.contracts import ChatWarning

log = logging.getLogger(__name__)

TRUNCATED_MESSAGE = "결과가 많아 앞쪽 일부만 보여 드려요."
# 스키마 안에서 이름→스키마 표를 이루는 키: 그 아래의 키는 속성·정의 이름이라 'title'이어도 지우지 않는다
_NAMED_SCHEMAS = ("properties", "$defs", "definitions", "patternProperties")


def without_titles(node: Any) -> Any:
    """JSON Schema에서 pydantic이 필드 이름으로 자동 생성한 title을 뺀다(정보가 없고 카탈로그 크기만 늘린다. KAN-130 S7).
    속성 설명(description)·제약·기본값은 그대로다. 속성 이름이 title인 경우는 지우지 않는다."""
    if isinstance(node, list):
        return [without_titles(item) for item in node]
    if not isinstance(node, dict):
        return node
    out: dict[str, Any] = {}
    for key, value in node.items():
        if key == "title" and isinstance(value, str):
            continue
        out[key] = {name: without_titles(sub) for name, sub in value.items()} if key in _NAMED_SCHEMAS and isinstance(value, dict) else without_titles(value)
    return out


class SkillRegistry:
    """skill_id → Skill. 등록 순서와 무관하게 ids()·catalog()는 skill_id 순서로 낸다(프롬프트가 흔들리지 않게)."""

    def __init__(self) -> None:
        self._skills: dict[str, Skill] = {}

    def register(self, skill: Skill) -> None:
        """중복 id와 extra!="forbid" 입력 모델은 거절한다(ValueError)."""
        spec = skill.spec
        if spec.skill_id in self._skills:
            raise ValueError(f"이미 등록된 스킬 id입니다: {spec.skill_id}")
        if spec.input_schema.model_config.get("extra") != "forbid":
            raise ValueError(f"스킬 {spec.skill_id}의 입력 모델은 model_config extra=\"forbid\"여야 합니다")
        self._skills[spec.skill_id] = skill

    def get(self, skill_id: str) -> Skill:
        """등록된 스킬. 없으면 KeyError(계획 검증은 ids()로 먼저 거른다)."""
        return self._skills[skill_id]

    def ids(self) -> list[str]:
        return sorted(self._skills)

    def suggestions(self) -> list[str]:
        """사용자에게 보여 줄 짧은 예시 질문. 등록 순서이며 같은 문장은 한 번만 낸다(어떤 예시를 고를지 결정적이도록)."""
        return list(dict.fromkeys(skill.spec.suggestion for skill in self._skills.values()))

    def catalog(self) -> list[dict[str, Any]]:
        """계획 프롬프트에 JSON 배열로 넣는 목록. 설명은 사람이 검토한 문장이고 args_schema는 입력 모델의 JSON Schema다(자동 title은 뺀다)."""
        return [self._entry(sid) for sid in self.ids()]

    def _entry(self, skill_id: str) -> dict[str, Any]:
        """카탈로그 원소 하나. 호출 잇기에 쓰는 표시(yields_parts·chain_arg)는 값이 있는 스킬에만 붙인다."""
        spec = self._skills[skill_id].spec
        entry: dict[str, Any] = {"skill_id": skill_id, "description": spec.description,
                                 "args_schema": without_titles(spec.input_schema.model_json_schema())}
        if spec.yields_parts:
            entry["yields_parts"] = True
        if spec.chain_arg is not None:
            entry["chain_arg"] = spec.chain_arg
        return entry

    def run(self, skill_id: str, raw_args_json: str, ctx: SkillContext,
            guards: Sequence[SkillGuard] = ()) -> SkillResult:
        """스킬 하나를 실행한다. 알 수 없는 id·잘못된 인자는 SkillArgsInvalid, 스킬이 던진 예외는 그대로 올린다(서비스가 error로 바꾼다)."""
        skill = self._skills.get(skill_id)
        if skill is None:
            raise SkillArgsInvalid(skill_id, ["알 수 없는 스킬 id입니다"])
        args = self._parse_args(skill.spec, raw_args_json)
        for guard in guards:
            guard.before(skill.spec, args)
        result = limit_rows(skill.spec, skill.run(args, ctx), ctx.max_rows)
        for guard in guards:
            result = guard.after(skill.spec, result)
        return result

    @staticmethod
    def _parse_args(spec: SkillSpec, raw_args_json: str) -> BaseModel:
        try:
            return spec.input_schema.model_validate_json(raw_args_json)
        except ValidationError as exc:
            # 입력 값 원문은 싣지 않는다(위치와 사유만). 계획 LLM에게 되돌리는 문장이다
            errors = [f"{'.'.join(str(p) for p in e['loc']) or '(본문)'}: {e['msg']}" for e in exc.errors(include_input=False)]
            raise SkillArgsInvalid(spec.skill_id, errors) from None


def limit_rows(spec: SkillSpec, result: SkillResult, default_max_rows: int) -> SkillResult:
    """기본 가드: 표 행 수를 상한으로 자르고 truncated=True와 TRUNCATED_RESULT 경고를 붙인다.

    상한은 spec.max_rows, 없으면 default_max_rows(settings.skills.default_max_rows를 담은 SkillContext.max_rows)다.
    """
    limit = spec.max_rows if spec.max_rows is not None else default_max_rows
    cut = False
    tables = []
    for table in result.tables:
        if len(table.rows) > limit:
            table = table.model_copy(update={"rows": table.rows[:limit], "truncated": True})
            cut = True
        tables.append(table)
    if not cut:
        return result
    log.info("스킬 %s의 표를 %d행으로 잘랐다", spec.skill_id, limit)
    warnings = [*result.warnings, ChatWarning(code="TRUNCATED_RESULT", message=TRUNCATED_MESSAGE)]
    return replace(result, tables=tables, warnings=warnings)
