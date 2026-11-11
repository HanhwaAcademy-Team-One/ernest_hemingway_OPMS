"""part_extreme이 실제 검색 계산과 만나는 시험 본문. 메모리 저장소(단위)와 Neo4j(통합)가 같은 기대를 쓴다."""

from __future__ import annotations

from typing import Any

from registry.chat.skills.part_extreme import PartExtremeSkill
from registry.chat.skills.registry import SkillRegistry
from tests.chat_fakes import check_result, run_skill, skill_ctx
from tests.part_extreme_util import SearchBackedSource

registry = SkillRegistry()
registry.register(PartExtremeSkill())


def ask(source: SearchBackedSource, **args: Any) -> Any:
    result = run_skill(registry, "part_extreme", args, skill_ctx(source))  # type: ignore[arg-type]
    check_result(result)
    return result


def part_nos(result: Any) -> list[str]:
    table = next(t for t in result.tables if "극값 부품" in t.title)
    return sorted(row["품번"].value for row in table.rows)


def facts(result: Any) -> dict[str, Any]:
    return {f.label: f.value.value for f in result.facts}


def check_longest_and_shortest(source: SearchBackedSource) -> None:
    longest = ask(source, term="볼트", prop_key="길이")
    assert longest.outcome == "found" and part_nos(longest) == ["T-B5"]  # 길이 40
    assert facts(longest)["볼트 길이 최댓값"] == "40 mm" and facts(longest)["값이 없어 비교에서 뺀 부품 수"] == 1  # T-B6은 길이가 없다
    shortest = ask(source, term="볼트", prop_key="길이", direction="min")
    assert part_nos(shortest) == ["T-B1", "T-B4"]  # 30.0이 둘(블로킹 값 대소문자만 다름). 30.2·30.21은 같은 값이 아니다
    assert facts(shortest)["볼트 길이 최솟값"] == "30 mm" and facts(shortest)["해당 부품 수"] == 2


def check_top_n_distinguishes_close_values(source: SearchBackedSource) -> None:
    """허용오차 없는 범위로 읽으므로 30.0·30.2·30.21이 서로 다른 값이다: 상위 3개의 값별 부품 수가 정확하다."""
    result = ask(source, term="볼트", prop_key="길이", direction="min", limit=3)
    assert part_nos(result) == ["T-B1", "T-B2", "T-B4"]  # 30(2건)만으로 3건이 안 돼 다음 값 30.2(1건)까지. 30.21(T-B3)은 넘친다
    assert facts(result)["고른 값별 부품 수"] == "30 mm: 2개 · 30.2 mm: 1개"


def check_condition_filters_distribution(source: SearchBackedSource) -> None:
    result = ask(source, term="볼트", prop_key="길이", criteria=[{"property": "재질", "value": "SCM435"}])
    assert part_nos(result) == ["T-B5"] and facts(result)["볼트 길이 최댓값"] == "40 mm"
    narrowed = ask(source, term="볼트", prop_key="길이", criteria=[{"property": "길이", "max": "35", "unit": "mm"}])
    assert narrowed.outcome == "found" and part_nos(narrowed) == ["T-B3"]  # 같은 속성 조건은 정확한 범위로 대체된다(계약이 거절하지 않는다)
    assert facts(narrowed)["볼트 길이 최댓값"] == "30.21 mm"


def check_non_numeric_is_not_compared(source: SearchBackedSource) -> None:
    result = ask(source, term="볼트", prop_key="재질")
    assert result.outcome == "ambiguous" and "비교할 수 없어요" in (result.reason or "")
