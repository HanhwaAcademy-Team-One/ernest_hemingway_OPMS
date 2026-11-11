"""온톨로지 스킬 3개(PRD-chatbot 5절): ontology_schema, ontology_versions, ontology_proposals.

온톨로지는 읽기 통로로만 본다(YAML을 읽지 않는다). 클래스·속성 이름으로 분기하지 않고 입력을 스키마의 코드·이름과 맞춰 볼 뿐이다.
제안 문장(대상 이름 등)은 화면에 보이는 답에만 쓴다: 이 모듈은 제안을 저장하거나 다른 곳에 옮기지 않는다.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace

from pydantic import BaseModel, ConfigDict, Field

from registry.chat.skills.base import SkillContext, SkillResult, SkillSpec
from registry.chat.skills.common import Draft, ReadSkill, match_text, page_size
from registry.chat.skills.labels import DATATYPE_LABELS, LEVEL_LABELS, PROPOSAL_STATUS_LABELS, label_of, yes_no
from registry.chat.skills.links import screen_link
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
        draft.link("ontology_version", f"스키마 {view.version} 화면 열기", view.version)
        if args.class_code is None:
            return _overview(draft, view)
        matches = match_text(view.classes, args.class_code, lambda c: c.code, lambda c: c.label)
        if not matches:
            return draft.finish("empty", f"버전 {view.version}에서 클래스 '{args.class_code}'을(를) 찾지 못했어요. '클래스 계층 알려줘'로 클래스 코드를 확인할 수 있어요.")
        if len(matches) > 1:
            draft.table("후보 클래스", ["클래스 코드", "이름"], [[c.code, c.label] for c in matches])
            return draft.finish("ambiguous", f"'{args.class_code}'에 해당하는 클래스가 여러 개예요. 클래스 코드 중 하나로 다시 지정해 주세요.")
        return _class_detail(draft, view, matches[0])


def _overview(draft: Draft, view: OntologySchemaView) -> SkillResult:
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
    _scheme_table(draft, view)
    return draft.finish(headline=f"온톨로지 {view.version} 버전에는 클래스 {len(view.classes)}개, 속성 {len(view.properties)}개가 있어요.")


def _scheme_table(draft: Draft, view: OntologySchemaView) -> None:
    """개념 체계별 개수와 선택할 수 있는 개념 코드(앞에서 ctx.max_rows개). '이 속성에 어떤 값을 쓰나' 질문에 답하는 요약이다."""
    limit = draft.ctx.max_rows
    rows: list[list[ChatScalar]] = []
    for scheme in dict.fromkeys(c.scheme for c in view.concepts):
        members = [c for c in view.concepts if c.scheme == scheme]
        codes = [c.code for c in members if c.selectable]
        more = f" 외 {len(codes) - limit}개" if len(codes) > limit else ""
        rows.append([scheme, len(members), len(codes), ", ".join(codes[:limit]) + more])
    if rows:
        draft.table("개념 체계", ["개념 체계", "개념 수", "선택 가능한 개념 수", "선택 가능한 개념 코드"], rows)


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
    return draft.finish(headline=f"{cls.label} ({cls.code}) 클래스는 속성 {len(cls.properties)}개를 가져요.")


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
        for item in page.items:
            draft.ref("ontology_version", item.version)
        _version_links(draft)
        return draft.finish(headline=_versions_headline(page.total, current), exact_link=args.page == 1)  # 목록 화면은 1쪽부터 보인다

    @staticmethod
    def _one(draft: Draft, ctx: SkillContext, version: str) -> SkillResult:
        view = ctx.source.ontology_version(version)
        if view is None:
            return draft.finish("empty", f"온톨로지 버전 '{version}'을 찾지 못했어요. 버전 없이 목록을 먼저 보세요.")
        _version_facts(draft, view)
        if view.proposals:
            draft.table("이 버전에 반영된 제안", ["제안 대상 클래스", "새 코드", "검토 번호", "처음 생긴 버전"],
                        [[p.target_class or "-", ", ".join(p.new_codes), p.review_no or "-", _introduced(p.introduced)] for p in view.proposals])
            for proposal in view.proposals:
                draft.ref("proposal", proposal.proposal_id)
        draft.ref("ontology_version", view.summary.version)
        draft.link("ontology_version", f"스키마 {view.summary.version} 화면 열기", view.summary.version)
        return draft.finish(headline=_version_headline(view))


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


def _version_facts(draft: Draft, view: OntologyVersionView) -> None:
    s = view.summary
    draft.fact("버전", s.version)
    draft.fact("현재 버전 여부", yes_no(s.current))
    draft.fact("적용 시각", s.applied_at or "-")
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


class OntologyProposalsSkill(ReadSkill[OntologyProposalsArgs]):
    what = "온톨로지 제안 목록"
    spec = SkillSpec(
        skill_id="ontology_proposals",
        description="문서에서 받은 온톨로지 변경 제안의 목록(상태·대상 클래스·기준 버전·검사 결과 수)을 알려 준다. "
                    "판단 대기 제안이 몇 건인지, 어떤 제안이 있는지 묻는 질문에 쓴다. 제안을 승인하거나 반영하지는 못한다.",
        suggestion="온톨로지 제안 목록 알려줘", input_schema=OntologyProposalsArgs, data_kinds=("ontology",))

    def read(self, args: OntologyProposalsArgs, ctx: SkillContext) -> SkillResult:
        draft = Draft(ctx, "ontology", "ontology_proposals", "온톨로지 제안")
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
        for item in page.items:
            draft.ref("proposal", item.proposal_id)
        exact = _proposal_links(draft, args, page.items, page.total)
        return draft.finish(headline=f"{shown} 제안은 {page.total}건이에요.", exact_link=exact)


def _proposal_links(draft: Draft, args: OntologyProposalsArgs, items: Sequence[OntologyProposalSummary], total: int) -> bool:
    """한 건이면 그 제안 화면, 여럿이면 제안 목록(화면의 상태 칩이 거는 status가 있으면 그 상태가 걸린 목록).
    돌려주는 값은 링크가 적용한 조건을 전부 담았는지(바로 이동해도 되는지)다(KAN-130): 화면 칩에 없는 상태·2쪽 이상은 담지 못한다."""
    if len(items) == 1 and total == 1:
        draft.link("ontology_proposal", "온톨로지 제안 화면 열기", items[0].proposal_id)
        return True
    label = f"{label_of(PROPOSAL_STATUS_LABELS, args.status)} 제안 보기" if args.status else ""
    return screen_link(draft, "ontology_proposals", "온톨로지 제안 화면 열기", label, {"status": args.status}, expressible=args.page == 1)


__all__ = ["OntologyProposalsSkill", "OntologySchemaSkill", "OntologyVersionsSkill"]
