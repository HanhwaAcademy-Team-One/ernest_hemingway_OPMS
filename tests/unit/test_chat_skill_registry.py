"""챗봇 스킬 등록부(KAN-110, PRD-chatbot 5절): 중복·extra 거절, 인자 검증, 행 수 자르기, 가드 순서, catalog 모양."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import pytest
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from registry.chat.errors import ChatSourceError, SkillArgsInvalid
from registry.chat.skills.base import SkillContext, SkillResult, SkillSpec, make_source
from registry.chat.skills.registry import SkillRegistry
from registry.contracts import ChatCell, ChatFact, ChatLink, ChatLinkTarget, ChatTable

NOW = datetime(2026, 11, 10, 9, 0, tzinfo=timezone.utc)
SRC = "registry_state:demo"


class Args(BaseModel):
    model_config = ConfigDict(extra="forbid")
    count: int = Field(ge=0, le=100)
    q: str | None = None


class LooseArgs(BaseModel):  # extra 기본값(ignore)이라 등록할 수 없다
    count: int = 0


class AllowArgs(BaseModel):
    model_config = ConfigDict(extra="allow")


def table(rows: int, title: str = "표") -> ChatTable:
    return ChatTable(title=title, columns=["번호"], truncated=False,
                     rows=[{"번호": ChatCell(value=i, source_ids=[SRC])} for i in range(rows)])


class FakeSkill:
    """count 인자만큼 행이 있는 표를 내는 가짜 스킬. 받은 호출을 기록한다."""

    def __init__(self, skill_id: str = "demo", schema: type[BaseModel] = Args, *, max_rows: int | None = None,
                 log: list[str] | None = None) -> None:
        self.spec = SkillSpec(skill_id=skill_id, description="시험용 스킬이다. 행 수만큼 표를 만든다.",
                              suggestion=f"{skill_id} 알려줘" if skill_id.isascii() else "시험 질문", input_schema=schema,
                              data_kinds=("registry_state",), max_rows=max_rows)
        self.calls: list[BaseModel] = []
        self.log = log if log is not None else []

    def run(self, args: BaseModel, ctx: SkillContext) -> SkillResult:
        self.calls.append(args)
        self.log.append("run")
        count = getattr(args, "count", 0)
        return SkillResult(
            outcome="found", tables=[table(count)] if count else [],
            facts=[ChatFact(label="개수", value=ChatCell(value=count, source_ids=[SRC]))],
            sources=[make_source("registry_state", "demo", "시험", ctx.environment, "server_authoritative", ctx.now())])


def ctx(max_rows: int = 3) -> SkillContext:
    return SkillContext(source=None, environment="development", max_rows=max_rows, now=lambda: NOW)  # type: ignore[arg-type]


def registry_with(*skills: FakeSkill) -> SkillRegistry:
    reg = SkillRegistry()
    for skill in skills:
        reg.register(skill)
    return reg


# ---------------------------------------------------------------- 등록


def test_register_get_and_ids_are_sorted() -> None:
    a, b = FakeSkill("beta"), FakeSkill("alpha")
    reg = registry_with(a, b)
    assert reg.ids() == ["alpha", "beta"]
    assert reg.get("beta") is a
    with pytest.raises(KeyError):
        reg.get("missing")


def test_duplicate_skill_id_is_rejected() -> None:
    reg = registry_with(FakeSkill("demo"))
    with pytest.raises(ValueError, match="demo"):
        reg.register(FakeSkill("demo"))
    assert reg.ids() == ["demo"]


@pytest.mark.parametrize("schema", [LooseArgs, AllowArgs])
def test_input_model_without_extra_forbid_is_rejected(schema: type[BaseModel]) -> None:
    reg = SkillRegistry()
    with pytest.raises(ValueError, match="forbid"):
        reg.register(FakeSkill("loose", schema))
    assert reg.ids() == []


@pytest.mark.parametrize("skill_id", ["Demo", "1demo", "de-mo", "", "데모"])
def test_spec_skill_id_pattern(skill_id: str) -> None:
    with pytest.raises(ValidationError):
        FakeSkill(skill_id)


def test_spec_description_length_and_frozen() -> None:
    kwargs: dict[str, Any] = {"skill_id": "demo", "suggestion": "시험 질문", "input_schema": Args, "data_kinds": ("registry_state",)}
    for bad in ("짧다", "가" * 401):
        with pytest.raises(ValidationError):
            SkillSpec(description=bad, **kwargs)
    spec = SkillSpec(description="가" * 10, **kwargs)
    with pytest.raises(ValidationError):
        spec.skill_id = "other"  # type: ignore[misc]


def test_spec_suggestion_is_required_and_short() -> None:
    """예시 질문(suggestion)은 필수이고 1~28자다."""
    kwargs: dict[str, Any] = {"skill_id": "demo", "description": "가" * 10, "input_schema": Args, "data_kinds": ("registry_state",)}
    with pytest.raises(ValidationError):
        SkillSpec(**kwargs)
    for bad in ("", "가" * 29):
        with pytest.raises(ValidationError):
            SkillSpec(suggestion=bad, **kwargs)
    assert SkillSpec(suggestion="가", **kwargs).suggestion == "가"
    assert SkillSpec(suggestion="가" * 28, **kwargs).suggestion == "가" * 28


def test_registry_suggestions_keep_registration_order_and_drop_repeats() -> None:
    """예시 질문은 등록 순서(ids()의 알파벳 순서가 아니다)이고 같은 문장은 한 번만이다."""
    reg = SkillRegistry()
    for sid, text in (("zeta", "첫째 질문"), ("alpha", "둘째 질문"), ("beta", "둘째 질문")):
        skill = FakeSkill(sid)
        skill.spec = skill.spec.model_copy(update={"suggestion": text})
        reg.register(skill)
    assert reg.ids() == ["alpha", "beta", "zeta"]
    assert reg.suggestions() == ["첫째 질문", "둘째 질문"]


# ---------------------------------------------------------------- 인자 검증


@pytest.mark.parametrize("raw", ['{"count": -1}', '{"count": "x"}', '{"q": "a"}', '{"count": 1, "extra": 1}', "not json", "[]"])
def test_invalid_args_raise_skill_args_invalid_and_skill_is_not_run(raw: str) -> None:
    skill = FakeSkill()
    reg = registry_with(skill)
    with pytest.raises(SkillArgsInvalid) as exc:
        reg.run("demo", raw, ctx())
    assert exc.value.skill_id == "demo" and exc.value.errors
    assert skill.calls == []


def test_invalid_args_errors_name_the_field_but_not_the_value() -> None:
    reg = registry_with(FakeSkill())
    with pytest.raises(SkillArgsInvalid) as exc:
        reg.run("demo", '{"count": "SECRET-VALUE"}', ctx())
    text = " ".join(exc.value.errors)
    assert "count" in text and "SECRET-VALUE" not in text and "SECRET-VALUE" not in str(exc.value)


def test_unknown_skill_id_raises_skill_args_invalid() -> None:
    with pytest.raises(SkillArgsInvalid) as exc:
        SkillRegistry().run("nope", "{}", ctx())
    assert exc.value.skill_id == "nope"


def test_valid_args_reach_the_skill_as_a_model() -> None:
    skill = FakeSkill()
    result = registry_with(skill).run("demo", '{"count": 2, "q": "x"}', ctx())
    assert skill.calls == [Args(count=2, q="x")]
    assert result.outcome == "found" and result.sources[0].observed_at == NOW.isoformat()


# ---------------------------------------------------------------- 행 수 자르기


def test_rows_over_the_limit_are_cut_with_flag_and_warning() -> None:
    result = registry_with(FakeSkill()).run("demo", '{"count": 5}', ctx(max_rows=3))
    assert [row["번호"].value for row in result.tables[0].rows] == [0, 1, 2]
    assert result.tables[0].truncated is True
    assert [w.code for w in result.warnings] == ["TRUNCATED_RESULT"]


def test_rows_at_the_limit_are_untouched() -> None:
    result = registry_with(FakeSkill()).run("demo", '{"count": 3}', ctx(max_rows=3))
    assert len(result.tables[0].rows) == 3 and result.tables[0].truncated is False and result.warnings == []


def test_spec_max_rows_overrides_the_context_default() -> None:
    result = registry_with(FakeSkill(max_rows=2)).run("demo", '{"count": 5}', ctx(max_rows=10))
    assert len(result.tables[0].rows) == 2 and result.tables[0].truncated is True


def test_truncation_warns_once_even_for_several_tables_and_keeps_other_fields() -> None:
    class Multi(FakeSkill):
        def run(self, args: BaseModel, ctx: SkillContext) -> SkillResult:
            return SkillResult(outcome="found", tables=[table(5, "a"), table(1, "b"), table(4, "c")],
                               links=[ChatLink(label="x", target=ChatLinkTarget(screen="documents"))], reason="사유")

    result = registry_with(Multi()).run("demo", '{"count": 1}', ctx(max_rows=3))
    assert [len(t.rows) for t in result.tables] == [3, 1, 3]
    assert [t.truncated for t in result.tables] == [True, False, True]
    assert len(result.warnings) == 1 and result.links and result.reason == "사유"


def test_original_result_is_not_mutated_by_truncation() -> None:
    big = table(5)

    class Fixed(FakeSkill):
        def run(self, args: BaseModel, ctx: SkillContext) -> SkillResult:
            return SkillResult(outcome="found", tables=[big])

    registry_with(Fixed()).run("demo", '{"count": 1}', ctx(max_rows=2))
    assert len(big.rows) == 5 and big.truncated is False


# ---------------------------------------------------------------- 가드


class RecordingGuard:
    def __init__(self, name: str, log: list[str], *, reject: bool = False) -> None:
        self.name, self.log, self.reject = name, log, reject

    def before(self, spec: SkillSpec, args: BaseModel) -> None:
        self.log.append(f"{self.name}.before")
        if self.reject:
            raise PermissionError("거절")

    def after(self, spec: SkillSpec, result: SkillResult) -> SkillResult:
        self.log.append(f"{self.name}.after:{len(result.tables[0].rows) if result.tables else 0}")
        return result


def test_guards_run_before_skill_and_after_truncation_in_order() -> None:
    log: list[str] = []
    reg = registry_with(FakeSkill(log=log))
    reg.run("demo", '{"count": 5}', ctx(max_rows=2), guards=[RecordingGuard("g1", log), RecordingGuard("g2", log)])
    assert log == ["g1.before", "g2.before", "run", "g1.after:2", "g2.after:2"]  # after는 잘린 결과를 본다


def test_guard_before_can_reject_and_skill_is_not_run() -> None:
    log: list[str] = []
    reg = registry_with(FakeSkill(log=log))
    with pytest.raises(PermissionError):
        reg.run("demo", '{"count": 1}', ctx(), guards=[RecordingGuard("g1", log, reject=True), RecordingGuard("g2", log)])
    assert log == ["g1.before"]


def test_guard_before_is_not_called_for_invalid_args() -> None:
    log: list[str] = []
    reg = registry_with(FakeSkill(log=log))
    with pytest.raises(SkillArgsInvalid):
        reg.run("demo", '{"count": -1}', ctx(), guards=[RecordingGuard("g1", log)])
    assert log == []


def test_guard_after_result_is_returned() -> None:
    class Replacing:
        def before(self, spec: SkillSpec, args: BaseModel) -> None:
            return None

        def after(self, spec: SkillSpec, result: SkillResult) -> SkillResult:
            return SkillResult(outcome="empty", reason="가드가 바꿨다")

    result = registry_with(FakeSkill()).run("demo", '{"count": 1}', ctx(), guards=[Replacing()])
    assert result.outcome == "empty" and result.reason == "가드가 바꿨다"


def test_skill_exceptions_propagate_for_the_service_to_convert() -> None:
    class Failing(FakeSkill):
        def run(self, args: BaseModel, ctx: SkillContext) -> SkillResult:
            raise ChatSourceError("DB_DOWN", "조회하지 못했습니다")

    with pytest.raises(ChatSourceError) as exc:
        registry_with(Failing()).run("demo", '{"count": 1}', ctx())
    assert exc.value.code == "DB_DOWN" and exc.value.message == "조회하지 못했습니다"


# ---------------------------------------------------------------- catalog·make_source


def test_catalog_shape() -> None:
    catalog = registry_with(FakeSkill("beta"), FakeSkill("alpha")).catalog()
    assert [entry["skill_id"] for entry in catalog] == ["alpha", "beta"]
    entry = catalog[0]
    assert set(entry) == {"skill_id", "description", "args_schema"}
    assert entry["description"] == "시험용 스킬이다. 행 수만큼 표를 만든다."
    schema = entry["args_schema"]
    assert schema["type"] == "object" and set(schema["properties"]) == {"count", "q"}
    assert schema["required"] == ["count"] and schema["additionalProperties"] is False


def test_catalog_drops_auto_titles_but_keeps_descriptions_and_property_names() -> None:
    """자동 title은 정보가 없어 카탈로그에서 뺀다(KAN-130 S7). 속성 이름이 title인 경우와 설명·제약은 그대로다."""
    from registry.chat.skills.registry import without_titles

    schema = {"title": "Args", "type": "object", "properties": {
        "title": {"title": "Title", "type": "string", "description": "제목", "maxLength": 5},
        "items": {"title": "Items", "type": "array", "items": {"$ref": "#/$defs/Item"}}}, "$defs": {"Item": {"title": "Item", "type": "object", "properties": {
            "title": {"title": "Title", "type": "string"}}}}}
    assert without_titles(schema) == {"type": "object", "properties": {
        "title": {"type": "string", "description": "제목", "maxLength": 5}, "items": {"type": "array", "items": {"$ref": "#/$defs/Item"}}},
        "$defs": {"Item": {"type": "object", "properties": {"title": {"type": "string"}}}}}
    assert "title" in schema and schema["properties"]["title"]["title"] == "Title"  # 입력은 바꾸지 않는다
    generated = registry_with(FakeSkill("alpha")).catalog()[0]["args_schema"]
    assert "title" not in generated and all("title" not in prop for prop in generated["properties"].values())


def test_make_source_builds_server_side_ids() -> None:
    src = make_source("part_master", "parts_list", "등록 부품(Neo4j)", "development", "server_authoritative", NOW)
    assert src.source_id == "part_master:parts_list" and src.reference == "parts_list"
    assert src.observed_at == NOW.isoformat() and src.environment == "development"
    static = make_source("human_guide", "upload", "사용 안내", "production", "human_reviewed")
    assert static.observed_at is None and static.verification == "human_reviewed"
    assert make_source("system_policy", "x", "정책", "evaluation", "server_authoritative", "2026-11-10").observed_at == "2026-11-10"


def test_default_registry_has_a_short_unique_suggestion_for_every_skill() -> None:
    """기본 스킬 26개 모두 사용자가 칠 법한 짧은 예시 질문(1~28자)을 갖고, 서로 다르며, 등록 순서의 앞쪽이 사용 안내·검토 대기다."""
    from registry.chat.skills import build_default_registry
    from registry.chat.skills.base import SUGGESTION_MAX_CHARS

    reg = build_default_registry()
    texts = [reg.get(sid).spec.suggestion for sid in reg.ids()]
    assert len(texts) == 26 and len(set(texts)) == 26
    assert all(0 < len(t) <= SUGGESTION_MAX_CHARS and t == t.strip() for t in texts)
    assert reg.suggestions()[:3] == ["부품 등록은 어떻게 해?", "검토 대기 알려줘", "rv-0003 승인할 수 있어?"]
    assert sorted(reg.suggestions()) == sorted(texts)
