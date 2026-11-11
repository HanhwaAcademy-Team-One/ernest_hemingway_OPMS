"""통계·온톨로지·안내 스킬의 상세 양식이 함께 쓰는 작은 도우미(KAN-130 S14). 문법 자체는 form.py가 정하고, 여기는 값을 줄로 놓기 전의 계산만 한다.

- cut_facts: 양식이 항목을 줄였을 때 `외 N건`의 N이 같은 결과의 사실에 근거하도록 전체 수와 보인 수를 사실로 더한다(값 대조가 두 정수의 차를 허용한다).
- compact: 빈 블록을 뺀다.
- percent_value·percent_text: 비율은 코드가 센 개수로만 계산한 파생 값이다. 표에는 소수 한 자리 실수로, 줄에는 같은 값을 `g` 서식으로 싣는다.
"""

from __future__ import annotations

from collections.abc import Iterable

from registry.chat.skills.common import Draft

PERCENT_DIGITS = 1  # 비율의 소수 자릿수(표와 줄이 같은 값을 쓴다)


def cut_facts(draft: Draft, label: str, total: int, shown: int) -> None:
    """total건 중 shown건만 양식에 보였으면(줄였으면) `{label} 수`와 `보인 {label} 수`를 사실로 더한다. 줄이지 않았으면 아무것도 더하지 않는다."""
    if total > shown:
        if all(f.label != f"{label} 수" for f in draft.facts):  # 이미 같은 이름의 전체 수 사실이 있으면 겹쳐 더하지 않는다
            draft.fact(f"{label} 수", total)
        draft.fact(f"보인 {label} 수", shown)


def compact(blocks: Iterable[str]) -> list[str]:
    """빈 블록(항목이 없어 form.section이 빈 문자열로 돌려준 섹션)을 뺀다. SkillResult.detail에는 비지 않은 블록만 싣는다."""
    return [b for b in blocks if b]


def percent_value(count: int, basis: int) -> float:
    """count가 basis에서 차지하는 비율(%). 소수 한 자리로 반올림한다. basis가 0이면 0."""
    return round(100 * count / basis, PERCENT_DIGITS) if basis else 0.0


def percent_text(value: float) -> str:
    """비율 줄 표기: 50.0 -> '50', 33.3 -> '33.3'."""
    return f"{value:g}"


__all__ = ["PERCENT_DIGITS", "compact", "cut_facts", "percent_text", "percent_value"]
