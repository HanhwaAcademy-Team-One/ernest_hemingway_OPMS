"""클래스 묶음 해석(PRD-chatbot 5절 `work_summary`). 용어 하나('볼트', '너트')가 가리키는 클래스를 모두 모은다.

- pick_class는 여러 클래스에 걸리면 되묻고 끝난다. 여기서는 되묻지 않고 한 묶음으로 본다.
- 코드·이름(라벨)과 용어를 대소문자·공백을 무시하고 맞춘다. 정확히 같은 것과 일부만 겹치는 것(부분 일치)을 모두 모은다.
- 일치한 클래스의 하위 클래스는 따로 세지 않는다. 다른 일치 클래스의 하위가 아닌 '최상위 일치 클래스'(roots)만 남기고,
  구성원(member_codes)은 roots와 그 모든 하위다. roots는 서로 겹치지 않아 건수를 합산해도 중복이 없다.
- 클래스·속성 이름으로 분기하지 않는다(원칙 1). 입력 문자열을 트리의 코드·라벨과 맞춰 볼 뿐이다.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from registry.chat.skills.base import SkillContext
from registry.contracts import ClassNode

LABEL_JOINER = "·"  # 여러 클래스 이름을 이어 붙이는 구분자


@dataclass(frozen=True)
class ClassFamily:
    """용어에 일치한 클래스 묶음. roots는 트리 순서(깊이 우선)다."""

    roots: tuple[ClassNode, ...]
    member_codes: frozenset[str]  # roots와 그 모든 하위 클래스의 코드
    label: str  # 사람이 읽는 이름: 하나면 그 이름, 여럿이면 앞쪽 몇 개와 '외 N개'
    exact: bool  # roots가 모두 코드나 이름이 용어와 정확히 같은 클래스다(아니면 이름이 비슷한 클래스까지 포함했다)


def _norm(text: str) -> str:
    """대소문자와 공백을 무시해 비교하는 꼴."""
    return "".join(text.split()).casefold()


def _matches(node: ClassNode, wanted: str) -> tuple[bool, bool]:
    """(일치 여부, 정확 일치 여부). 코드나 이름이 용어와 같으면 정확, 용어를 포함하면 부분 일치다."""
    names = (_norm(node.code), _norm(node.label))
    exact = wanted in names
    return exact or any(wanted in name for name in names), exact


def _walk(nodes: Sequence[ClassNode], wanted: str, inside: bool, roots: list[ClassNode], members: set[str], exacts: set[str]) -> None:
    """트리를 깊이 우선으로 돈다. inside는 일치한 상위 클래스 아래라는 뜻(그 아래는 root가 아니다)."""
    for node in nodes:
        hit, exact = _matches(node, wanted)
        if hit and exact:
            exacts.add(node.code)
        if hit and not inside:
            roots.append(node)
        if hit or inside:
            members.add(node.code)
        _walk(node.children, wanted, inside or hit, roots, members, exacts)


def family_label(roots: Sequence[ClassNode], limit: int) -> str:
    """묶음 이름. limit개까지 이름을 잇고 남으면 '외 N개'를 붙인다."""
    shown = [node.label for node in roots[:max(limit, 1)]]
    rest = len(roots) - len(shown)
    text = LABEL_JOINER.join(shown)
    return f"{text} 외 {rest}개" if rest > 0 else text


def match_family(nodes: Sequence[ClassNode], term: str, label_limit: int) -> ClassFamily | None:
    """클래스 트리에서 용어에 일치하는 묶음. 일치가 없거나 용어가 비어 있으면 None. 순수 함수다."""
    wanted = _norm(term)
    if not wanted:
        return None
    roots: list[ClassNode] = []
    members: set[str] = set()
    exacts: set[str] = set()
    _walk(nodes, wanted, False, roots, members, exacts)
    if not roots:
        return None
    return ClassFamily(roots=tuple(roots), member_codes=frozenset(members), label=family_label(roots, label_limit),
                       exact=all(node.code in exacts for node in roots))


def label_limit(ctx: SkillContext) -> int:
    """묶음 이름에 보이는 클래스 수: 사실 한 줄의 미리 보기 수(ctx.preview_facts), 없으면 표 행 상한."""
    return ctx.preview_facts if ctx.preview_facts is not None else ctx.max_rows


def resolve_class_family(ctx: SkillContext, term: str) -> ClassFamily | None:
    """읽기 통로의 클래스 트리로 묶음을 찾는다."""
    return match_family(ctx.source.classes(), term, label_limit(ctx))
