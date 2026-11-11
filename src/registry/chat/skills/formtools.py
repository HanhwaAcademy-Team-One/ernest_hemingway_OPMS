"""통계·온톨로지·안내 스킬의 상세 양식이 함께 쓰는 작은 도우미(KAN-130 S14). 문법 자체는 form.py가 정하고, 여기는 값을 줄로 놓기 전의 계산만 한다.

- cut_facts: 양식이 항목을 줄였을 때 `외 N건`의 N이 같은 결과의 사실에 근거하도록 전체 수와 보인 수를 사실로 더한다(값 대조가 두 정수의 차를 허용한다).
- compact: 빈 블록을 뺀다.
- percent_value·percent_text: 비율은 코드가 센 개수로만 계산한 파생 값이다. 표에는 소수 한 자리 실수로, 줄에는 같은 값을 `g` 서식으로 싣는다.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence

from registry.chat import form
from registry.chat.period import format_local
from registry.chat.skills.base import SkillContext
from registry.chat.skills.common import Draft, flatten_classes
from registry.contracts import ClassNode

LIST_ITEMS_MAX = 10  # 항목마다 두 줄(식별자 줄 + 설명 줄)인 목록이 상세 양식에 보이는 항목 수 상한. 기본 answer_detail_max_chars(2400) 안에 여러 섹션이 들게 정한 값(part_mates의 mates_max_shown 기본과 같다)
PERCENT_DIGITS = 1  # 비율의 소수 자릿수(표와 줄이 같은 값을 쓴다)


def list_limit(ctx: SkillContext) -> int:
    """두 줄짜리 항목 목록이 양식에 보일 항목 수: 표 행 상한(ctx.max_rows)과 LIST_ITEMS_MAX 중 작은 쪽. 양식은 표에 있는 행만 보인다."""
    return min(ctx.max_rows, LIST_ITEMS_MAX)


def local_stamp(ctx: SkillContext, text: str | None) -> str:
    """서버의 UTC 시각 문자열을 현지 시각(`MM-DD HH:MM`)으로. 값이 없으면 빈 문자열(그 칸은 줄에서 빠진다). 표에도 같은 문자열을 싣는다(양식의 값은 표에 있어야 한다)."""
    return "" if not text else format_local(text, ctx.now(), ctx.timezone)


def cut_facts(draft: Draft, label: str, total: int, shown: int, total_label: str | None = None) -> None:
    """total건 중 shown건만 양식에 보였으면(줄였으면) `{label} 수`와 `보인 {label} 수`를 사실로 더한다. 줄이지 않았으면 아무것도 더하지 않는다.
    전체 수가 이미 다른 이름(total_label)의 사실로 있으면 그 이름을 알려 준다(겹쳐 더하지 않는다)."""
    name = total_label or f"{label} 수"
    if total > shown:
        if all(f.label != name for f in draft.facts):  # 이미 같은 이름의 전체 수 사실이 있으면 겹쳐 더하지 않는다
            draft.fact(name, total)
        draft.fact(f"보인 {label} 수", shown)


def compact(blocks: Iterable[str]) -> list[str]:
    """빈 블록(항목이 없어 form.section이 빈 문자열로 돌려준 섹션)을 뺀다. SkillResult.detail에는 비지 않은 블록만 싣는다."""
    return [b for b in blocks if b]


PATH_SEPARATOR = " > "  # 클래스 경로 줄에서 상위와 하위를 잇는 말


def class_tree_blocks(draft: Draft, nodes: Sequence[ClassNode], roots: Sequence[ClassNode], max_rows: int) -> list[str]:
    """class_tree의 상세 양식. 리프 클래스마다 `체결 부품 > 볼트 > 육각볼트 (3개)` 한 줄(상위는 전체 트리에서 읽는다)과 합계 섹션.
    줄은 표(클래스 계층)의 첫 max_rows행 안에 있는 리프만 보이고 나머지는 `외 N건`이다(전체 리프 수는 사실 `리프 클래스 수`)."""
    info = {n.code: (n, parent) for n, _, parent in flatten_classes(nodes)}
    flat = [n for n, _, _ in flatten_classes(roots)]
    leaves = [n for n in flat if n.leaf]
    visible = [n for n in flat[:max_rows] if n.leaf]

    def path(code: str) -> str:
        labels: list[str] = []
        current: str | None = code
        while current is not None:
            node, current = info[current]
            labels.append(node.label)
        return PATH_SEPARATOR.join(reversed(labels))

    cut_facts(draft, "리프 클래스", len(leaves), len(visible))
    lines = [f"{path(n.code)} ({n.part_count}개)" for n in visible]
    if len(leaves) > len(visible):
        lines.append(form.more(len(leaves) - len(visible)))
    total = form.bullets([f"클래스는 {len(flat)}개(리프 {len(leaves)}개)예요.", f"등록 부품은 {sum(n.part_count for n in roots)}개예요."])
    return compact([form.section("클래스 계층", lines), form.section("합계", total)])


def percent_value(count: int, basis: int) -> float:
    """count가 basis에서 차지하는 비율(%). 소수 한 자리로 반올림한다. basis가 0이면 0."""
    return round(100 * count / basis, PERCENT_DIGITS) if basis else 0.0


def percent_text(value: float) -> str:
    """비율 줄 표기: 50.0 -> '50', 33.3 -> '33.3'."""
    return f"{value:g}"


__all__ = ["LIST_ITEMS_MAX", "PATH_SEPARATOR", "PERCENT_DIGITS", "class_tree_blocks", "compact", "cut_facts", "list_limit", "local_stamp", "percent_text", "percent_value"]
