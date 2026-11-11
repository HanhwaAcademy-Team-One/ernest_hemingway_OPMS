"""계열별 풀이(KAN-130 S10): 계열 뿌리가 여럿인 상위 분류('체결 부품', '기계 부품')를 계열마다 나눠 센다.

- 검색 계산은 서버가 한다. 상위 분류에서 속성 검색을 걸면 서버가 하위 리프의 유효 속성 합집합으로 계열마다 읽어 합친다
  (part_search.search_properties·fetch_plan). 이 모듈은 그 결과에 계열별 건수와 '조건을 쓸 수 없는 계열'을 사실로 더하는 도우미다.
- 계열 뿌리는 읽기 통로의 ontology_schema(클래스의 family_root)에서 읽는다. 클래스·속성 이름으로 분기하지 않는다(원칙 1).
- 계열이 둘 미만이면 아무것도 더하지 않는다(한 계열 안의 질문은 기존 그대로다).
- 계열별 읽기가 실패하면 보조 사실만 빼고 본 답은 낸다(로그만 남긴다).
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass

from registry.chat.errors import ChatSourceError
from registry.chat.skills.base import SkillContext
from registry.chat.skills.common import Draft, flatten_classes
from registry.contracts import ClassNode

log = logging.getLogger(__name__)

SEPARATOR = " · "


@dataclass(frozen=True)
class FamilyCounts:
    """계열별 건수(트리 순서)와 조건을 쓸 수 없어 센 적 없는 계열 이름."""

    counts: tuple[tuple[str, int], ...]
    skipped: tuple[str, ...]


def _subtree(node: ClassNode) -> set[str]:
    return {n.code for n, _, _ in flatten_classes([node])}


def family_roots(ctx: SkillContext, code: str) -> list[ClassNode]:
    """code 아래 리프들의 계열 뿌리 노드(트리 순서). 계열이 둘 미만이거나 계열 뿌리가 code 밖이면 빈 목록.

    서로 겹치는 계열(다른 계열 뿌리의 하위인 뿌리)은 바깥 계열에 포함시킨다. 어느 쪽이든 건수를 더해 중복이 없다."""
    tree = ctx.source.classes()
    start = next((n for n, _, _ in flatten_classes(tree) if n.code == code), None)
    if start is None or start.leaf:
        return []
    try:
        view = ctx.source.ontology_schema(None)
    except ChatSourceError as exc:
        log.warning("계열 뿌리를 읽지 못했어요: %s", exc.code)
        return []
    if view is None:
        return []
    inside = _subtree(start)
    by_code = {n.code: n for n, _, _ in flatten_classes([start])}
    roots = {c.family_root for c in view.classes if c.leaf and c.code in inside and c.family_root}
    if len(roots) < 2 or not roots <= inside:
        return []
    nodes = [node for node_code, node in by_code.items() if node_code in roots]  # by_code는 트리 순서(깊이 우선)다
    return [n for n in nodes if not any(n.code != other.code and n.code in _subtree(other) for other in nodes)]


def family_counts(ctx: SkillContext, code: str, count: Callable[[str], int | None]) -> FamilyCounts | None:
    """계열마다 count(계열 뿌리 코드)를 불러 건수를 모은다. count가 None을 주면 그 계열은 조건을 쓸 수 없는 계열이다.
    계열이 둘 미만이거나 읽기가 실패하면 None(보조 사실을 내지 않는다)."""
    roots = family_roots(ctx, code)
    if not roots:
        return None
    counts: list[tuple[str, int]] = []
    skipped: list[str] = []
    try:
        for node in roots:
            total = count(node.code)
            if total is None:
                skipped.append(node.label)
            else:
                counts.append((node.label, total))
    except ChatSourceError as exc:
        log.warning("계열별 건수를 읽지 못했어요: %s", exc.code)
        return None
    return FamilyCounts(tuple(counts), tuple(skipped))


def add_family_facts(draft: Draft, found: FamilyCounts | None, what: str) -> None:
    """계열별 건수와 제외한 계열을 사실로 더한다. what은 '일치 부품 수'처럼 센 것의 이름이다."""
    if found is None:
        return
    if found.counts:
        draft.fact(f"계열별 {what}", SEPARATOR.join(f"{name} {total}건" for name, total in found.counts))
    if found.skipped:
        draft.fact("이 조건을 쓸 수 없어 제외한 분류", SEPARATOR.join(found.skipped))
