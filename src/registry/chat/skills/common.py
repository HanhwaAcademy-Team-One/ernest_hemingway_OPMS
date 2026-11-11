"""스킬 공통 도구(PRD-chatbot 5절 '스킬 규칙'). 결과를 쌓는 Draft, 저장소 장애를 error로 바꾸는 ReadSkill, 클래스 해석.

- Draft: 출처 하나를 정하고 facts·tables·references·links를 쌓는다. 모든 셀에 source_ids를 붙이고 표 행 수를 ctx.max_rows로 자른다
  (등록부 가드와 겹쳐도 안전하다: 이미 잘렸으면 가드는 아무것도 하지 않는다).
- ReadSkill: run()이 ChatSourceError를 outcome="error"로 바꾼다. "없음"(None)과 "실패"를 섞지 않는다.
- 클래스 이름은 데이터로만 다룬다. 입력 문자열을 클래스 트리의 코드·라벨과 맞춰 볼 뿐 특정 클래스로 분기하지 않는다(원칙 1).
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from typing import Generic, Literal, TypeVar

from pydantic import BaseModel

from registry.chat.errors import ChatSourceError
from registry.chat.skills.base import SkillContext, SkillResult, SkillSpec, make_source
from registry.chat.skills.classfamily import label_limit, match_family
from registry.chat.skills.registry import TRUNCATED_MESSAGE
from registry.contracts import (
    ChatCell, ChatEnvironment, ChatFact, ChatLink, ChatLinkTarget, ChatReference, ChatReferenceKind, ChatScalar,
    ChatScreen, ChatSource, ChatSourceKind, ChatTable, ChatVerification, ChatWarning, ClassNode,
)

log = logging.getLogger(__name__)

# A-08·A-11·A-21의 쪽 크기 상한(ReviewQueueQuery.size의 le와 같다. 시험이 고정한다). ctx.max_rows가 이보다 커도 읽기 통로에는 이만큼만 묻는다
SOURCE_PAGE_SIZE_MAX = 200
AMBIGUOUS_DISPLAY_NO = "AMBIGUOUS_DISPLAY_NO"  # 읽기 통로가 표시 번호 충돌에 쓰는 오류 코드(api/chat_source.py)
STATIC_SOURCE_KINDS: frozenset[ChatSourceKind] = frozenset({"human_guide", "system_policy"})  # 조회 시각이 없는 정적 출처
ArgsT = TypeVar("ArgsT", bound=BaseModel)
T = TypeVar("T")
Outcome = Literal["found", "empty", "ambiguous", "error"]
SourceIds = str | Sequence[str] | None  # 셀의 출처: 기본 출처(None), 하나, 여럿


def page_size(ctx: SkillContext) -> int:
    """읽기 통로에 묻는 쪽 크기. 표 행 상한(ctx.max_rows)과 같게 두어 한 쪽이 곧 한 표다."""
    return min(ctx.max_rows, SOURCE_PAGE_SIZE_MAX)


def unit_str(value: str | None, unit: str | None) -> str:
    """값 문자열 뒤에 단위를 붙인다(단위가 없거나 값이 비면 값만)."""
    return f"{value} {unit}" if value and unit else (value or "")


class Draft:
    """스킬 한 번의 결과를 쌓는 도구. 기본 출처 하나가 있고 add_source로 더 둘 수 있다."""

    def __init__(self, ctx: SkillContext, kind: ChatSourceKind, reference: str, label: str,
                 verification: ChatVerification = "server_authoritative") -> None:
        self.ctx = ctx
        self.sources: list[ChatSource] = []
        self.sid = self.add_source(kind, reference, label, verification)
        self.facts: list[ChatFact] = []
        self.tables: list[ChatTable] = []
        self.references: list[ChatReference] = []
        self.links: list[ChatLink] = []
        self.warnings: list[ChatWarning] = []

    def add_source(self, kind: ChatSourceKind, reference: str, label: str,
                   verification: ChatVerification = "server_authoritative") -> str:
        """출처를 더하고 source_id를 돌려준다. 정적 안내(human_guide)·코드가 정한 정책(system_policy)은 observed_at이 없다."""
        observed = None if kind in STATIC_SOURCE_KINDS else self.ctx.now()
        source = make_source(kind, reference, label, self.environment, verification, observed)
        if all(s.source_id != source.source_id for s in self.sources):
            self.sources.append(source)
        return source.source_id

    @property
    def environment(self) -> ChatEnvironment:
        return self.ctx.environment

    def cell(self, value: ChatScalar, sid: SourceIds = None) -> ChatCell:
        """셀 하나. sid를 주지 않으면 기본 출처, 여러 출처의 값이 섞인 셀이면 source_id 목록을 준다."""
        ids = [self.sid] if sid is None else [sid] if isinstance(sid, str) else list(sid)
        return ChatCell(value=value, source_ids=ids)

    def fact(self, label: str, value: ChatScalar, sid: SourceIds = None) -> None:
        self.facts.append(ChatFact(label=label, value=self.cell(value, sid)))

    def table(self, title: str, columns: Sequence[str], rows: Sequence[Sequence[ChatScalar]], *, more: bool = False,
              sid: SourceIds = None) -> None:
        """표를 더한다. 행은 열 순서의 값 목록이다. ctx.max_rows를 넘는 행은 자르고, 자르거나 more(다른 쪽에 더 있음)이면 truncated다."""
        limit = self.ctx.max_rows
        shown = rows[:limit]
        built = [{col: self.cell(value, sid) for col, value in zip(columns, row, strict=True)} for row in shown]
        cut = more or len(rows) > limit
        self.tables.append(ChatTable(title=title, columns=list(columns), rows=built, truncated=cut))
        if cut and all(w.code != "TRUNCATED_RESULT" for w in self.warnings):
            self.warnings.append(ChatWarning(code="TRUNCATED_RESULT", message=TRUNCATED_MESSAGE))

    def ref(self, kind: ChatReferenceKind, value: str) -> None:
        """후속 질문용 참조값(서버가 발행한 식별자: ULID·품번·버전). 같은 값은 한 번만."""
        item = ChatReference(kind=kind, value=value)
        if item not in self.references:
            self.references.append(item)

    def link(self, screen: ChatScreen, label: str, target_id: str | None = None) -> None:
        """이동 버튼. 대상의 존재를 읽기 통로로 확인한 뒤에만 부른다. 같은 대상은 한 번만."""
        item = ChatLink(label=label, target=ChatLinkTarget(screen=screen, id=target_id))
        if all(existing.target != item.target for existing in self.links):
            self.links.append(item)

    def finish(self, outcome: Outcome = "found", reason: str | None = None, headline: str | None = None, *,
               exact_link: bool = True, detail: Sequence[str] = ()) -> SkillResult:
        """결과를 낸다. headline은 found일 때 답의 첫 줄(서버 값으로 만든 해요체 한 줄)이다.
        exact_link가 False면 링크가 물은 내역을 정확히 담지 못하는 화면이라 바로 이동하지 않는다(KAN-130).
        detail은 코드가 만든 상세 양식 블록들이다(form.py로 만든다. found일 때만 싣는다)."""
        return SkillResult(outcome=outcome, facts=self.facts, tables=self.tables, references=self.references,
                           links=self.links, sources=self.sources, warnings=self.warnings, reason=reason, headline=headline,
                           exact_link=exact_link, detail=list(detail) if outcome == "found" else [])


def resolve_ref(draft: Draft, resolver: Callable[[str], str | None], ref: str, what: str, hint: str) -> str | SkillResult:
    """표시 번호·ULID를 ULID로 바꾼다. 없으면 empty, 번호가 여러 건에 겹치면 ambiguous 결과를 돌려준다."""
    try:
        found = resolver(ref)
    except ChatSourceError as exc:
        if exc.code == AMBIGUOUS_DISPLAY_NO:
            return draft.finish("ambiguous", f"{what} '{ref}': {exc.message}")
        raise
    if found is None:
        return draft.finish("empty", f"{what} '{ref}'을(를) 찾지 못했어요. {hint}")
    return found


def error_result(what: str, exc: ChatSourceError) -> SkillResult:
    """저장소 장애. 문장은 '없음'이 아니라 '조회하지 못했어요'다. 코드와 서버 고정 문장만 싣는다."""
    log.warning("스킬 조회 실패: %s (%s)", what, exc.code)
    return SkillResult(outcome="error", reason=f"{what}을(를) 조회하지 못했어요. {exc.message} (오류 코드 {exc.code})")


class ReadSkill(Generic[ArgsT]):
    """읽기 전용 스킬 뼈대. 하위 클래스는 spec·what·read만 채운다."""

    spec: SkillSpec
    what: str  # 오류 문장에 쓸 조회 이름. 예: "검토 대기 목록"

    def run(self, args: BaseModel, ctx: SkillContext) -> SkillResult:
        try:
            return self.read(args, ctx)  # type: ignore[arg-type]  # 등록부가 input_schema로 검증한 인자다
        except ChatSourceError as exc:
            return error_result(self.what, exc)

    def read(self, args: ArgsT, ctx: SkillContext) -> SkillResult:
        raise NotImplementedError


# ---------------------------------------------------------------- 클래스 해석(코드·라벨을 데이터로 맞춘다)


def match_property(items: Sequence[T], text: str, code: Callable[[T], str], label: Callable[[T], str]) -> list[T]:
    """속성 이름 해석. match_text로 못 찾으면 공백을 무시한 이름에 입력이 들어 있는 속성을 찾는다('규격' -> '나사 규격').
    둘 이상이면 모호하므로 전부 돌려준다(호출한 쪽이 되묻는다)."""
    found = match_text(items, text, code, label)
    squashed = _squash(text)
    return found or [i for i in items if squashed and squashed in _squash(label(i))]


def flatten_classes(nodes: Sequence[ClassNode], depth: int = 0, parent: str | None = None) -> list[tuple[ClassNode, int, str | None]]:
    """클래스 트리를 깊이 우선으로 펼친다: (노드, 깊이, 상위 코드)."""
    out: list[tuple[ClassNode, int, str | None]] = []
    for node in nodes:
        out.append((node, depth, parent))
        out.extend(flatten_classes(node.children, depth + 1, node.code))
    return out


def _squash(text: str) -> str:
    """공백을 모두 없애고 대소문자를 무시하는 꼴('체결부품'과 '체결 부품'을 같게 본다)."""
    return "".join(text.split()).casefold()


def match_text(items: Sequence[T], text: str, code: Callable[[T], str], label: Callable[[T], str]) -> list[T]:
    """입력이 가리키는 항목. 코드 정확 일치 -> 대소문자 무시 코드 -> 이름 -> 공백까지 무시한 코드·이름 순으로 처음 걸리는 단계의 전부(둘 이상이면 모호)."""
    wanted = text.strip()
    squashed = _squash(wanted)
    for matches in (
        [i for i in items if code(i) == wanted],
        [i for i in items if code(i).casefold() == wanted.casefold()],
        [i for i in items if label(i).casefold() == wanted.casefold()],
        [i for i in items if squashed and squashed in (_squash(code(i)), _squash(label(i)))],
    ):
        if matches:
            return matches
    return []


def find_classes(nodes: Sequence[ClassNode], text: str) -> list[ClassNode]:
    """입력이 가리키는 클래스(트리 전체에서)."""
    return match_text([node for node, _, _ in flatten_classes(nodes)], text, lambda n: n.code, lambda n: n.label)


def pick_class(ctx: SkillContext, text: str) -> str | SkillResult:
    """입력 문자열을 클래스 코드로 해석한다. 하나로 정해지면 코드, 없으면 empty·여럿이면 ambiguous(후보 표) 결과를 돌려준다.
    코드·이름(공백 무시)이 맞는 클래스가 없으면 이름에 입력을 포함한 클래스(classfamily)를 찾는다: '부품'처럼 상위 분류를 부르는 말이다.
    그 최상위 일치 클래스가 하나면 그것을, 여럿이면 후보 표로 되묻는다."""
    tree = ctx.source.classes()
    matches = find_classes(tree, text)
    if not matches:
        family = match_family(tree, text, label_limit(ctx))
        matches = list(family.roots) if family is not None else []
    if len(matches) == 1:
        return matches[0].code
    draft = Draft(ctx, "ontology", "class_tree", "클래스 계층")
    if not matches:
        return draft.finish("empty", f"클래스 '{text}'을(를) 찾지 못했어요. '클래스 계층 알려줘'로 등록된 클래스 코드를 확인할 수 있어요.")
    draft.table("후보 클래스", ["클래스 코드", "이름", "등록 부품 수"], [[n.code, n.label, n.part_count] for n in matches])
    return draft.finish("ambiguous", f"'{text}'에 해당하는 클래스가 여러 개예요. 클래스 코드 중 하나로 다시 지정해 주세요.")
