"""part_mates가 실제 읽기 통로(ApiChatReadSource)와 실제 검색 계산(part_search)·메모리 저장소로 맞는 부품을 찾는지(KAN-130 S7).

가짜 대역이 서버를 흉내 내지 않고 값의 모양을 확인한다: 검색의 같음 조건(blocking), 일괄 읽기(PartView)의 값 형(피치는 수), 값 분포, 클래스별 부품 수.
데모 상태(볼트 세 건)에 시험용 너트·와셔를 메모리 저장소에 더해 쓴다. LLM·Neo4j·네트워크가 없다.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest

from eval import chat_eval
from registry.api.chat_source import ApiChatReadSource
from registry.api.views import current_snapshot
from registry.chat.skills.part_mates import PartMatesSkill
from registry.chat.skills.registry import SkillRegistry
from registry.origin import ORIGIN_SEED
from registry.stores.memory_product_repo import _Part
from tests.chat_fakes import check_result, run_skill, skill_ctx
from tests.conftest import TEST_ENV

registry = SkillRegistry()
registry.register(PartMatesSkill())

EXTRA = [  # (품번, 클래스, 호칭, 피치)
    ("T-N1", "HexNut", "M8", 1.25), ("T-N2", "HexNut", "M8", 1.0), ("T-N3", "WingNut", "M8", 1.25), ("T-N4", "HexNut", "M10", 1.5),
    ("T-W1", "FlatWasher", "M8", None), ("T-W2", "FlatWasher", "M10", None),
]


@pytest.fixture(scope="module")
def source() -> Iterator[ApiChatReadSource]:
    with chat_eval.open_demo_fixture(environ=TEST_ENV) as fixture:
        ctx = fixture.svc.ctx
        snapshot = current_snapshot(ctx)
        for part_no, class_code, thread, pitch in EXTRA:
            values: dict[str, Any] = {"threadSize": thread, "material": "SUS304", "surfaceTreatment": "ZincPlated"}
            if pitch is not None:
                values["pitch"] = pitch
            ctx.products.master.parts[part_no] = _Part(part_no, class_code, values, snapshot.blocking_key(class_code, values), None,
                                                       created_at="2026-10-01T09:00:00Z", record_origin=ORIGIN_SEED)
        yield ApiChatReadSource(fixture.svc)


def run(source: ApiChatReadSource, args: dict[str, Any]) -> Any:
    result = run_skill(registry, "part_mates", args, skill_ctx(source))
    check_result(result)
    return result


def facts(result: Any) -> dict[str, Any]:
    return {f.label: f.value.value for f in result.facts}


def test_part_base_finds_fits_mismatch_and_nothing_for_other_sizes(source: ApiChatReadSource) -> None:
    """P-00000000001(M8, 피치 1.25): 호칭이 M8인 너트 3건 중 피치까지 같은 것은 육각·나비너트(하위 분류 포함), 가는 나사는 어긋남. M10 너트는 후보가 아니다."""
    result = run(source, {"part_no": "P-00000000001", "partner_term": "너트"})
    f = facts(result)
    assert result.outcome == "found"
    assert f["너트 맞는 부품 수"] == 2 and f["맞는 너트"] == "T-N1 · T-N3" and f["나사 규격 같은 너트 수"] == 3
    assert f["너트 어긋난 부품"] == "T-N2(피치)" and "T-N4" not in str(f)
    assert f["기준 값"] == "나사 규격 M8 · 피치 1.25 mm"


def test_washers_match_by_thread_size_only(source: ApiChatReadSource) -> None:
    result = run(source, {"part_no": "P-00000000002", "partner_term": "와셔"})  # M10 볼트
    assert result.outcome == "found" and facts(result)["맞는 와셔"] == "T-W2"


def test_spec_base_with_one_pitch_uses_the_distribution(source: ApiChatReadSource) -> None:
    """M8 볼트 둘(P-…01·P-…03)은 피치가 모두 1.25라 한 규격이다. 실제 값 분포(part_value_counts)로 정해진다."""
    result = run(source, {"term": "볼트", "criteria": [{"property": "나사 규격", "value": "M8"}]})
    f = facts(result)
    assert result.outcome == "found" and f["기준 부품 수"] == 2 and f["기준 값"] == "나사 규격 M8 · 피치 1.25 mm"
    assert f["너트 맞는 부품 수"] == 2 and f["와셔 맞는 부품 수"] == 1
    assert result.headline == "볼트(나사 규격 M8 · 피치 1.25 mm)에 맞는 부품은 너트 2건 · 와셔 1건이에요."


def test_term_only_with_several_values_gives_the_overview(source: ApiChatReadSource) -> None:
    """KAN-130 S9: 볼트에는 규격이 M8·M10 둘이라 기준을 하나로 정할 수 없다. 되묻지 않고 실제 값 분포(part_value_counts)로 양쪽에 등록된
    규격을 훑어 규격 섹션으로 보인다(M8: 볼트와 너트·와셔, M10: 볼트와 너트·와셔 모두 짝이 있다)."""
    result = run(source, {"term": "볼트"})
    f = facts(result)
    assert result.outcome == "found" and f["양쪽에 등록된 규격 수"] == 2 and f["살펴본 규격 수"] == 2
    assert [b.splitlines()[0] for b in result.detail] == ["■ M8", "■ M10", "■ 짝인 이유"]
    assert any("T-N1" in line for line in result.detail[0].splitlines()) and any("T-W2" in line for line in result.detail[1].splitlines())
    assert {t.title for t in result.tables} == {"규격별 짝 부품"}


def test_nut_base_finds_bolts_through_the_rule_pair(source: ApiChatReadSource) -> None:
    result = run(source, {"part_no": "T-N1", "partner_term": "볼트"})
    f = facts(result)
    assert result.outcome == "found" and f["볼트 맞는 부품 수"] == 2 and f["맞는 볼트"] == "P-00000000001 · P-00000000003"
