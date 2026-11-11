"""온톨로지 스킬 3개(PRD-chatbot 5절): ontology_schema, ontology_versions, ontology_proposals.

온톨로지는 읽기 통로로만 본다(YAML을 읽지 않는다). 클래스·속성 이름으로 분기하지 않고 입력을 스키마의 코드·이름과 맞춰 볼 뿐이다.
제안 문장(대상 이름 등)은 화면에 보이는 답에만 쓴다: 이 모듈은 제안을 저장하거나 다른 곳에 옮기지 않는다.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from registry.chat import form
from registry.chat.skills.base import SkillContext, SkillResult, SkillSpec
from registry.chat.skills.common import Draft, ReadSkill, match_text, page_size
from registry.chat.skills.formtools import PATH_SEPARATOR, compact, cut_facts, list_limit, local_stamp
from registry.chat.skills.ontology_proposal_find import find_by_target
from registry.chat.skills.labels import DATATYPE_LABELS, LEVEL_LABELS, PROPOSAL_STATUS_LABELS, label_of, yes_no
from registry.chat.skills.links import SCHEMA_TAB, detail_link, screen_link
from registry.contracts import (
    CHAT_ID_MAX, PAGE_MAX, ChatScalar, OntologyProposalSummary, OntologySchemaView, OntologyVersionSummary, OntologyVersionView, ProposalStatus,
    SchemaClassView, SchemaConceptView, SchemaKeyPropertyView, SchemaPropertyView,
)

DEFAULT_PROPOSAL_FILTER = "판단할 것(기본)"  # 상태를 주지 않으면 읽기 통로가 쓰는 기본 묶음(A-33과 같다)


# ---------------------------------------------------------------- ontology_schema


class OntologySchemaArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    class_code: str | None = Field(default=None, min_length=1, max_length=CHAT_ID_MAX,
                                   description="이 클래스의 설명(속성·필수 여부·허용 범위·개념·규칙)을 본다. 클래스 코드나 이름. 생략하면 스키마 개요.")
    version: str | None = Field(default=None, min_length=1, max_length=CHAT_ID_MAX, description="온톨로지 버전(예 0.4.0). 생략하면 현재 버전.")


class OntologySchemaSkill(ReadSkill[OntologySchemaArgs]):
    what = "온톨로지 스키마"
    spec = SkillSpec(
        skill_id="ontology_schema",
        description="온톨로지 스키마를 알려 준다: 클래스(정의·상위·핵심 속성), 속성(자료형·단위·필수 여부·허용 범위), 개념, 규칙. "
                    "한 클래스가 어떤 속성을 가지는지, 어떤 값이 허용되는지, 어떤 규칙이 있는지 묻는 질문에 쓴다. 버전을 주지 않으면 현재 버전이다.",
        suggestion="볼트 클래스 속성 알려줘", input_schema=OntologySchemaArgs, data_kinds=("ontology",))

    def read(self, args: OntologySchemaArgs, ctx: SkillContext) -> SkillResult:
        # 클래스를 한정하지 않은 스키마 전체 질문은 버전 상세 화면(스키마 구조)이 그대로 보이는 내용이라 바로 이동해도 된다.
        # 한 클래스의 속성·규칙만 물었으면 화면이 그 클래스만 보이지 못해 버튼만 둔다(KAN-130 S11)
        return replace(self._read(args, ctx), exact_link=args.class_code is None)

    def _read(self, args: OntologySchemaArgs, ctx: SkillContext) -> SkillResult:
        draft = Draft(ctx, "ontology", "ontology_schema", "온톨로지 스키마")
        view = ctx.source.ontology_schema(args.version)
        if view is None:
            which = f"버전 '{args.version}'" if args.version else "현재 버전"
            return draft.finish("empty", f"온톨로지 {which}의 스키마를 찾지 못했어요. '온톨로지 버전 목록 알려줘'로 기록된 버전을 확인할 수 있어요.")
        draft.ref("ontology_version", view.version)
        if args.class_code is None:  # 스키마 구조를 물으면 버전 상세 화면의 스키마 탭이 그 내용이다(KAN-130 S14)
            detail_link(draft, "ontology_version", f"스키마 {view.version} 화면 열기", view.version, {"tab": SCHEMA_TAB})
            return _overview(draft, ctx, view)
        draft.link("ontology_version", f"스키마 {view.version} 화면 열기", view.version)
        matches = match_text(view.classes, args.class_code, lambda c: c.code, lambda c: c.label)
        if not matches:
            return draft.finish("empty", f"버전 {view.version}에서 클래스 '{args.class_code}'을(를) 찾지 못했어요. '클래스 계층 알려줘'로 클래스 코드를 확인할 수 있어요.")
        if len(matches) > 1:
            draft.table("후보 클래스", ["클래스 코드", "이름"], [[c.code, c.label] for c in matches])
            return draft.finish("ambiguous", f"'{args.class_code}'에 해당하는 클래스가 여러 개예요. 클래스 코드 중 하나로 다시 지정해 주세요.")
        return _class_detail(draft, view, matches[0])


def _overview(draft: Draft, ctx: SkillContext, view: OntologySchemaView) -> SkillResult:
    draft.fact("스키마 버전", view.version)
    draft.fact("클래스 수", len(view.classes))
    draft.fact("리프 클래스 수", sum(1 for c in view.classes if c.leaf))
    draft.fact("속성 수", len(view.properties))
    draft.fact("개념 수", len(view.concepts))
    draft.fact("개념 체계 수", len({c.scheme for c in view.concepts}))
    draft.fact("규칙 수", len(view.rules))
    draft.fact("단위 수", len(view.units))
    draft.fact("표기 수", len(view.terms))
    draft.table("클래스", ["클래스 코드", "이름", "상위 클래스 코드", "깊이", "리프 여부"],
                [[c.code, c.label, c.parent or "-", c.depth, yes_no(c.leaf)] for c in view.classes])
    draft.table("속성", ["속성 코드", "이름", "자료형", "기준 단위", "개념 체계"],
                [[p.key, p.label, label_of(DATATYPE_LABELS, p.datatype), p.canonical_unit or "-", p.scheme or "-"] for p in view.properties])
    schemes = _scheme_table(draft, view)
    return draft.finish(headline=f"온톨로지 {view.version} 버전에는 클래스 {len(view.classes)}개, 속성 {len(view.properties)}개가 있어요.",
                        detail=_overview_detail(draft, ctx, view, schemes))


def _scheme_table(draft: Draft, view: OntologySchemaView) -> list[tuple[str, int, int]]:
    """개념 체계별 개수와 선택할 수 있는 개념 코드(앞에서 ctx.max_rows개). '이 속성에 어떤 값을 쓰나' 질문에 답하는 요약이다.
    체계마다 (이름, 개념 수, 선택 가능한 개념 수)를 돌려준다."""
    limit = draft.ctx.max_rows
    rows: list[list[ChatScalar]] = []
    counts: list[tuple[str, int, int]] = []
    for scheme in dict.fromkeys(c.scheme for c in view.concepts):
        members = [c for c in view.concepts if c.scheme == scheme]
        codes = [c.code for c in members if c.selectable]
        more = f" 외 {len(codes) - limit}개" if len(codes) > limit else ""
        rows.append([scheme, len(members), len(codes), ", ".join(codes[:limit]) + more])
        counts.append((scheme, len(members), len(codes)))
    if rows:
        draft.table("개념 체계", ["개념 체계", "개념 수", "선택 가능한 개념 수", "선택 가능한 개념 코드"], rows)
    return counts


def _class_path(view: OntologySchemaView, code: str) -> str:
    """클래스의 상위 경로 `체결 부품 > 볼트 > 육각볼트`. 상위 코드를 스키마에서 거슬러 올라간다(순환이 있어도 클래스 수를 넘기지 않는다)."""
    by_code = {c.code: c for c in view.classes}
    labels: list[str] = []
    current: str | None = code
    while current is not None and current in by_code and len(labels) <= len(by_code):
        labels.append(by_code[current].label)
        current = by_code[current].parent
    return PATH_SEPARATOR.join(reversed(labels))


def _overview_detail(draft: Draft, ctx: SkillContext, view: OntologySchemaView, schemes: Sequence[tuple[str, int, int]]) -> list[str]:
    """스키마 개요 양식: 버전의 구성 수 -> 리프 클래스 경로(표의 첫 max_rows행 안) -> 개념 체계. 수는 모두 같은 결과의 사실이다."""
    counts = form.section(f"버전 {view.version}", form.bullets([
        f"클래스 {len(view.classes)}개(리프 {sum(1 for c in view.classes if c.leaf)}개)", f"속성 {len(view.properties)}개",
        f"개념 {len(view.concepts)}개(개념 체계 {len(schemes)}개)", f"규칙 {len(view.rules)}개", f"단위 {len(view.units)}개", f"표기 {len(view.terms)}개"]))
    leaves = [c for c in view.classes if c.leaf]
    shown = [c for c in view.classes[:ctx.max_rows] if c.leaf]
    cut_facts(draft, "리프 클래스", len(leaves), len(shown))
    classes = [_class_path(view, c.code) for c in shown] + ([form.more(len(leaves) - len(shown))] if len(leaves) > len(shown) else [])
    limit = list_limit(ctx)
    cut_facts(draft, "개념 체계", len(schemes), min(len(schemes), limit))
    scheme_lines = [form.item(name, [f"개념 {total}개", f"선택 가능 {selectable}개"]) for name, total, selectable in schemes[:limit]]
    if len(schemes) > limit:
        scheme_lines.append(form.more(len(schemes) - limit))
    return compact([counts, form.section("클래스", classes), form.section(f"개념 체계 ({len(schemes)}개)", scheme_lines)])


def _class_detail(draft: Draft, view: OntologySchemaView, cls: SchemaClassView) -> SkillResult:
    props = {p.key: p for p in view.properties}
    draft.fact("스키마 버전", view.version)
    draft.fact("클래스 코드", cls.code)
    draft.fact("이름", cls.label)
    if cls.label_en:
        draft.fact("영문 이름", cls.label_en)
    draft.fact("상위 클래스", cls.parent or "-")
    draft.fact("깊이", cls.depth)
    draft.fact("리프 여부", yes_no(cls.leaf))
    if cls.definition:
        draft.fact("정의", cls.definition)
    draft.fact("핵심 속성", ", ".join(_name(props, k.prop) for k in cls.key_properties) or "-")
    draft.fact("구분 속성", ", ".join(_name(props, key) for key in cls.distinguishing) or "-")
    key_props = {k.prop: k for k in cls.key_properties}
    draft.table("속성", ["속성 코드", "이름", "자료형", "기준 단위", "필수 여부", "최소", "최대", "핵심 속성", "블로킹 속성"],
                [_property_row(props.get(e.prop_key), e.prop_key, e.required, e.min, e.max, key_props) for e in cls.properties])
    _rule_table(draft, view, cls)
    _concept_tables(draft, view, [props[e.prop_key] for e in cls.properties if e.prop_key in props])
    return draft.finish(headline=f"{cls.label} ({cls.code}) 클래스는 속성 {len(cls.properties)}개를 가져요.", detail=_class_detail_form(draft, view, cls, props, key_props))


def _class_detail_form(draft: Draft, view: OntologySchemaView, cls: SchemaClassView, props: dict[str, SchemaPropertyView],
                       key_props: dict[str, SchemaKeyPropertyView]) -> list[str]:
    """클래스 양식: 클래스 머리(경로·깊이·정의·핵심 속성) -> 속성 목록(필수 여부·자료형·단위·허용 범위). 속성은 표(속성)의 첫 max_rows행 안만 보인다."""
    quote = draft.ctx.quote_max_chars
    notes = [f"정의: {form.one_line(cls.definition, quote)}"] if cls.definition else []
    if cls.key_properties:
        notes.append(f"핵심 속성: {', '.join(_name(props, k.prop) for k in cls.key_properties)}")
    if cls.distinguishing:
        notes.append(f"구분 속성: {', '.join(_name(props, key) for key in cls.distinguishing)}")
    head = form.section(f"{cls.label} ({cls.code})", [
        _class_path(view, cls.code), form.describe([f"버전 {view.version}", f"깊이 {cls.depth}", "리프 클래스" if cls.leaf else "하위 클래스 있음"]), *form.bullets(notes)])
    shown = cls.properties[:draft.ctx.max_rows]
    cut_facts(draft, "속성", len(cls.properties), len(shown))
    lines = [form.item(e.prop_key, _property_line(props.get(e.prop_key), e.required, e.min, e.max, e.prop_key in key_props)) for e in shown]
    if len(cls.properties) > len(shown):
        lines.append(form.more(len(cls.properties) - len(shown)))
    return compact([head, form.section(f"속성 ({len(cls.properties)}개)", lines)])


def _property_line(prop: SchemaPropertyView | None, required: bool, low: float | None, high: float | None, keyed: bool) -> list[str]:
    """속성 한 줄 설명: 이름 · 자료형 · 단위 · 필수 여부 · 허용 범위(최소·최대) · 핵심 속성. 값이 없는 칸은 뺀다."""
    label = prop.label if prop else ""
    kind = label_of(DATATYPE_LABELS, prop.datatype) if prop else ""
    unit = (prop.canonical_unit or "") if prop else ""
    return [label, kind, unit, "필수" if required else "선택", "" if low is None else f"최소 {low:g}", "" if high is None else f"최대 {high:g}",
            "핵심 속성" if keyed else ""]


def _name(props: dict[str, SchemaPropertyView], key: str) -> str:
    prop = props.get(key)
    return f"{prop.label}({key})" if prop else key


def _property_row(prop: SchemaPropertyView | None, key: str, required: bool, low: float | None, high: float | None,
                  key_props: dict[str, SchemaKeyPropertyView]) -> list[ChatScalar]:
    keyed = key_props.get(key)
    return [key, prop.label if prop else key, label_of(DATATYPE_LABELS, prop.datatype if prop else None),
            (prop.canonical_unit if prop else None) or "-", yes_no(required), low, high,
            yes_no(keyed is not None), yes_no(keyed is not None and keyed.blocking)]


def _rule_table(draft: Draft, view: OntologySchemaView, cls: SchemaClassView) -> None:
    rules = [r for r in view.rules if r.rule_id in set(cls.rules)]
    if rules:
        draft.table("적용 규칙", ["규칙 코드", "등급", "설명"], [[r.rule_id, label_of(LEVEL_LABELS, r.severity), r.message] for r in rules])


def _concept_tables(draft: Draft, view: OntologySchemaView, props: Sequence[SchemaPropertyView]) -> None:
    """개념형 속성의 체계마다 개념 표를 하나씩(체계 순서는 속성 순서)."""
    for scheme in dict.fromkeys(p.scheme for p in props if p.scheme):
        concepts = [c for c in view.concepts if c.scheme == scheme]
        draft.table(f"개념({scheme})", ["개념 코드", "이름", "상위 개념 코드", "선택 가능"], [_concept_row(c) for c in concepts])


def _concept_row(c: SchemaConceptView) -> list[str]:
    return [c.code, c.pref_label, c.broader or "-", yes_no(c.selectable)]


# ---------------------------------------------------------------- ontology_versions


class OntologyVersionsArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: str | None = Field(default=None, min_length=1, max_length=CHAT_ID_MAX,
                                description="이 버전 한 건(요약·개수·반영된 제안)을 본다. 생략하면 버전 목록.")
    page: int = Field(default=1, ge=1, le=PAGE_MAX, description="목록 쪽 번호(1부터). version을 주면 쓰지 않는다.")


class OntologyVersionsSkill(ReadSkill[OntologyVersionsArgs]):
    what = "온톨로지 버전"
    spec = SkillSpec(
        skill_id="ontology_versions",
        description="sync로 기록된 온톨로지 버전의 목록, 현재 버전, 버전 한 건의 요약(적용 시각·클래스/속성/개념 수·반영된 제안)을 알려 준다. "
                    "지금 규칙 버전이 무엇인지, 어떤 버전이 있는지 묻는 질문에 쓴다.",
        suggestion="현재 온톨로지 버전 알려줘", input_schema=OntologyVersionsArgs, data_kinds=("ontology",))

    def read(self, args: OntologyVersionsArgs, ctx: SkillContext) -> SkillResult:
        draft = Draft(ctx, "ontology", "ontology_versions", "온톨로지 버전")
        if args.version is not None:
            return self._one(draft, ctx, args.version)
        page = ctx.source.ontology_versions(page=args.page, size=page_size(ctx))
        if page.total == 0:
            _version_links(draft)  # 비어 있어도 목록 화면이 그 내용이다(KAN-130 S11)
            return draft.finish("empty", "기록된 온톨로지 버전이 없어요.", exact_link=args.page == 1)
        if not page.items:
            return draft.finish("empty", f"{page.page}쪽에는 버전이 없어요(전체 {page.total}건). 앞쪽 번호로 다시 물어보세요.")
        draft.fact("기록된 버전 수", page.total)
        current = next((v.version for v in page.items if v.current), None)
        if current is not None:
            draft.fact("현재 버전", current)
        draft.fact("현재 쪽", page.page)
        draft.table("온톨로지 버전", ["버전", "현재 버전", "적용 시각", "이전 버전"], [_version_row(v) for v in page.items],
                    more=page.total > (page.page - 1) * page.size + len(page.items))
        draft.table("버전 적용 시각(현지)", ["버전", "적용 시각"], [[v.version, local_stamp(ctx, v.applied_at) or "-"] for v in page.items])  # 양식의 시각은 현지 시각이라 표에 같이 싣는다
        for item in page.items:
            draft.ref("ontology_version", item.version)
        _version_links(draft)
        detail = _versions_detail(draft, ctx, page.items, page.total, page.page)
        return draft.finish(headline=_versions_headline(page.total, current), exact_link=args.page == 1, detail=detail)  # 목록 화면은 1쪽부터 보인다

    @staticmethod
    def _one(draft: Draft, ctx: SkillContext, version: str) -> SkillResult:
        view = ctx.source.ontology_version(version)
        if view is None:
            return draft.finish("empty", f"온톨로지 버전 '{version}'을 찾지 못했어요. 버전 없이 목록을 먼저 보세요.")
        _version_facts(draft, ctx, view)
        if view.proposals:
            draft.table("이 버전에 반영된 제안", ["제안 대상 클래스", "새 코드", "검토 번호", "처음 생긴 버전"],
                        [[p.target_class or "-", ", ".join(p.new_codes), p.review_no or "-", _introduced(p.introduced)] for p in view.proposals])
            for proposal in view.proposals:
                draft.ref("proposal", proposal.proposal_id)
        draft.ref("ontology_version", view.summary.version)
        draft.link("ontology_version", f"스키마 {view.summary.version} 화면 열기", view.summary.version)
        return draft.finish(headline=_version_headline(view), detail=_version_detail(draft, ctx, view))


def _versions_detail(draft: Draft, ctx: SkillContext, items: Sequence[OntologyVersionSummary], total: int, page: int) -> list[str]:
    """버전 목록 양식: 현재 버전(이 쪽에 있을 때) -> 버전 이력(버전 줄 + 적용 시각·이전 버전 줄). 1쪽에서 줄인 만큼은 `외 N건`이다."""
    current = next((v for v in items if v.current), None)
    now = form.section("현재 버전", [form.item(current.version, [f"적용 {local_stamp(ctx, current.applied_at)}" if current.applied_at else ""])] if current else [])
    shown = items[:list_limit(ctx)]
    lines = [form.item(v.version, [f"적용 {local_stamp(ctx, v.applied_at)}" if v.applied_at else "", f"이전 버전 {v.previous_version}" if v.previous_version else ""]) for v in shown]
    if page == 1 and total > len(shown):
        cut_facts(draft, "버전", total, len(shown), total_label="기록된 버전 수")
        lines.append(form.more(total - len(shown)))
    return compact([now, form.section(form.count_title("버전 이력", total), lines)])


def _version_detail(draft: Draft, ctx: SkillContext, view: OntologyVersionView) -> list[str]:
    """버전 한 건 양식: 버전 머리(현재 여부·적용 시각·이전 버전) -> 구성 수 -> 이 버전에 반영된 제안(대상 클래스 코드·새 코드·검토 번호)."""
    s = view.summary
    head = form.section(f"버전 {s.version}", form.bullets([
        "현재 버전이에요." if s.current else "현재 버전이 아니에요.", f"적용 시각: {local_stamp(ctx, s.applied_at)}" if s.applied_at else "",
        f"이전 버전: {s.previous_version}" if s.previous_version else "",
        f"스냅샷을 읽지 못했어요(문제 코드 {view.snapshot_problem})" if view.snapshot_problem is not None else ""]))
    c = view.counts
    counts = form.section("구성", form.bullets([] if c is None else [
        f"클래스 {c.classes}개(리프 {c.leaf_classes}개)", f"속성 {c.properties}개", f"개념 {c.concepts}개(개념 체계 {c.schemes}개)", f"규칙 {c.rules}개",
        f"단위 {c.units}개", f"표기 {c.terms}개"]))
    shown = view.proposals[:list_limit(ctx)]
    cut_facts(draft, "반영된 제안", len(view.proposals), len(shown))
    lines = [form.item(p.target_class or "-", [f"새 코드 {', '.join(p.new_codes)}" if p.new_codes else "", f"검토 번호 {p.review_no}" if p.review_no else "",
                                              "이 버전에서 처음 생겼어요" if p.introduced else ""]) for p in shown]
    if len(view.proposals) > len(shown):
        lines.append(form.more(len(view.proposals) - len(shown)))
    return compact([head, counts, form.section(f"이 버전에 반영된 제안 ({len(view.proposals)}건)", lines)])


def _versions_headline(total: int, current: str | None) -> str:
    """found 첫 줄: 기록된 버전 수와 현재 버전(서버 값. 이 쪽에 현재 버전이 없으면 말하지 않는다)."""
    if current is None:
        return f"기록된 온톨로지 버전은 {total}개예요."
    return f"기록된 온톨로지 버전은 {total}개이고, 현재는 {current} 버전이에요."


def _introduced(flag: bool | None) -> str:
    return "-" if flag is None else yes_no(flag)


def _version_row(v: OntologyVersionSummary) -> list[str]:
    return [v.version, yes_no(v.current), v.applied_at or "-", v.previous_version or "-"]


def _version_headline(view: OntologyVersionView) -> str:
    """found 첫 줄: 버전의 클래스·속성 수(스냅샷을 읽지 못해 개수가 없으면 개수 없이 버전만 말한다)."""
    version = view.summary.version
    if view.counts is None:
        return f"온톨로지 버전 {version}의 정보를 알려 드려요."
    return f"온톨로지 버전 {version}에는 클래스 {view.counts.classes}개, 속성 {view.counts.properties}개가 있어요."


def _version_facts(draft: Draft, ctx: SkillContext, view: OntologyVersionView) -> None:
    s = view.summary
    draft.fact("버전", s.version)
    draft.fact("현재 버전 여부", yes_no(s.current))
    draft.fact("적용 시각", s.applied_at or "-")
    if s.applied_at:
        draft.fact("적용 시각(현지)", local_stamp(ctx, s.applied_at))  # 양식의 시각은 현지 시각이라 사실에도 싣는다
    draft.fact("이전 버전", s.previous_version or "-")
    if view.snapshot_problem is not None:
        draft.fact("스냅샷 문제", view.snapshot_problem)  # 코드 그대로(parse_failed·hash_mismatch). 읽을 수 없어 개수는 없다
    if view.counts is not None:
        c = view.counts
        for label, value in (("클래스 수", c.classes), ("리프 클래스 수", c.leaf_classes), ("속성 수", c.properties),
                             ("개념 수", c.concepts), ("개념 체계 수", c.schemes), ("단위 수", c.units), ("규칙 수", c.rules),
                             ("표기 수", c.terms)):
            draft.fact(label, value)


def _version_links(draft: Draft) -> None:
    """버전 목록을 물었으면 버전이 하나뿐이어도 목록 화면이다(KAN-130 S11: "스키마 버전 목록 보여줘"는 목록으로 이동한다). 상세는 버전을 짚어 물을 때."""
    draft.link("ontology_versions", "스키마 버전 화면 열기")


# ---------------------------------------------------------------- ontology_proposals


class OntologyProposalsArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: ProposalStatus | None = Field(
        default=None,
        description="제안 상태. draft=판단 대기, invalid=검사 실패, accepted=등록 승인(반영 대기), declined=웹 반려, applied=새 규칙에 반영됨 등. "
                    "생략하면 판단할 것(draft·invalid·accepted·declined).")
    page: int = Field(default=1, ge=1, le=PAGE_MAX, description="쪽 번호(1부터)")
    target: str | None = Field(default=None, min_length=1, max_length=CHAT_ID_MAX,
                               description="대상 클래스 코드·이름. 주면 모든 상태에서 그 제안 한 건을 찾는다.")
    screen: Literal["review", "proposal"] = Field(default="review", description="target 한 건에서 열 화면. review=제안을 낸 검토 건(문서), proposal=제안 화면.")


class OntologyProposalsSkill(ReadSkill[OntologyProposalsArgs]):
    what = "온톨로지 제안 목록"
    spec = SkillSpec(
        skill_id="ontology_proposals",
        description="문서에서 받은 온톨로지 변경 제안의 목록(상태·대상 클래스·기준 버전·검사 결과 수)을 알려 준다. "
                    "판단 대기 제안이 몇 건인지, 어떤 제안이 있는지 묻는 질문에 쓴다. 제안을 승인하거나 반영하지는 못한다.",
        suggestion="온톨로지 제안 목록 알려줘", input_schema=OntologyProposalsArgs, data_kinds=("ontology",))

    def read(self, args: OntologyProposalsArgs, ctx: SkillContext) -> SkillResult:
        draft = Draft(ctx, "ontology", "ontology_proposals", "온톨로지 제안")
        if args.target is not None:  # 대상 클래스로 찾기: 상태 기본 필터를 풀어 모든 상태에서 찾는다(ontology_proposal_find)
            return find_by_target(draft, ctx, args.target, args.status, args.screen)
        statuses = None if args.status is None else [args.status]
        page = ctx.source.ontology_proposals(statuses=statuses, page=args.page, size=page_size(ctx))
        shown = DEFAULT_PROPOSAL_FILTER if args.status is None else f"{label_of(PROPOSAL_STATUS_LABELS, args.status)}({args.status})"
        if page.total == 0:
            exact = _proposal_links(draft, args, [], 0)  # 비어 있어도 (필터된) 제안 목록 화면이 그 내용이다(KAN-130 S11)
            return draft.finish("empty", f"상태 '{shown}'에 해당하는 온톨로지 제안이 없어요. 다른 상태로 다시 물어보세요.", exact_link=exact)
        if not page.items:
            return draft.finish("empty", f"{page.page}쪽에는 제안이 없어요(전체 {page.total}건). 앞쪽 번호로 다시 물어보세요.")
        draft.fact("조회 상태", shown)
        draft.fact("조건에 맞는 제안 수", page.total)
        draft.fact("현재 쪽", page.page)
        rows = [[label_of(PROPOSAL_STATUS_LABELS, p.status), p.target_class or "-", p.target_label or "-", p.base_version,
                 p.review_no or "-", p.requested_by, p.requested_at, p.counts.check_errors, p.counts.check_warnings] for p in page.items]
        draft.table("온톨로지 제안", ["상태", "대상 클래스", "대상 이름", "기준 버전", "검토 번호", "요청자", "요청 시각", "검사 오류 수", "검사 경고 수"],
                    rows, more=page.total > (page.page - 1) * page.size + len(page.items))
        draft.table("제안 요청 시각(현지)", ["제안", "요청 시각"], [[p.review_no or p.proposal_id, local_stamp(ctx, p.requested_at)] for p in page.items])  # 양식의 시각은 현지 시각이라 표에 같이 싣는다
        for item in page.items:
            draft.ref("proposal", item.proposal_id)
        exact = _proposal_links(draft, args, page.items, page.total)
        return draft.finish(headline=f"{shown} 제안은 {page.total}건이에요.", exact_link=exact, detail=_proposals_detail(draft, ctx, page.items, page.total, page.page))


def _proposals_detail(draft: Draft, ctx: SkillContext, items: Sequence[OntologyProposalSummary], total: int, page: int) -> list[str]:
    """제안 목록 양식: 제안마다 번호 줄 + 상태·대상 클래스 코드·기준 버전·요청자·요청 시각 줄. 제안 문장(대상 이름·라벨·정의)은 반영 전이라 싣지 않는다(원칙 16)."""
    shown = items[:list_limit(ctx)]
    lines = [form.item(p.review_no or p.proposal_id, [label_of(PROPOSAL_STATUS_LABELS, p.status), f"대상 클래스 {p.target_class}" if p.target_class else "",
                                                      f"기준 버전 {p.base_version}", p.requested_by, local_stamp(ctx, p.requested_at),
                                                      f"검사 오류 {p.counts.check_errors}건" if p.counts.check_errors else ""]) for p in shown]
    if page == 1 and total > len(shown):
        cut_facts(draft, "제안", total, len(shown), total_label="조건에 맞는 제안 수")
        lines.append(form.more(total - len(shown)))
    return compact([form.section(form.count_title("제안", total), lines)])


def _proposal_links(draft: Draft, args: OntologyProposalsArgs, items: Sequence[OntologyProposalSummary], total: int) -> bool:
    """한 건이면 그 제안 화면, 여럿이면 제안 목록(화면의 상태 칩이 거는 status가 있으면 그 상태가 걸린 목록).
    돌려주는 값은 링크가 적용한 조건을 전부 담았는지(바로 이동해도 되는지)다(KAN-130): 화면 칩에 없는 상태·2쪽 이상은 담지 못한다."""
    if len(items) == 1 and total == 1:
        draft.link("ontology_proposal", "온톨로지 제안 화면 열기", items[0].proposal_id)
        return True
    label = f"{label_of(PROPOSAL_STATUS_LABELS, args.status)} 제안 보기" if args.status else ""
    return screen_link(draft, "ontology_proposals", "온톨로지 제안 화면 열기", label, {"status": args.status}, expressible=args.page == 1)


__all__ = ["OntologyProposalsSkill", "OntologySchemaSkill", "OntologyVersionsSkill"]
