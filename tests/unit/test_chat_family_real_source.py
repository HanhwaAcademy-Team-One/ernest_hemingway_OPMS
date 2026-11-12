"""상위 분류 질문('M8 규격을 가지는 체결부품 보여줘')이 실제 읽기 통로(ApiChatReadSource)·실제 검색 계산·메모리 저장소로 맞게 답하는지(KAN-130 S10).

데모 백엔드(data/seed 볼트 3건)에 시연 시드(data/demo_seed: 볼트·너트·와셔 38건 중 겹치지 않는 것)를 메모리 저장소로 더해 쓴다.
서버는 상위 분류에서도 하위 리프의 속성 합집합으로 계열마다 읽어 합친다. 막혀 있던 곳은 '체결부품'이 클래스 '체결 부품'으로 풀리지 않던 것이다.
LLM·Neo4j·네트워크가 없다.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest

from eval import chat_eval
from registry.api.chat_source import ApiChatReadSource
from registry.api.views import current_snapshot
from registry.chat.skills.part_stats import PartStatsSkill
from registry.chat.skills.parts import PartSearchSkill, PartsListSkill
from registry.chat.skills.registry import SkillRegistry
from registry.config import PROJECT_ROOT
from registry.origin import ORIGIN_SEED
from registry.stores.memory_product_repo import _Part
from registry.stores.seed import plan_seed
from tests.chat_fakes import check_result, run_skill, skill_ctx
from tests.conftest import TEST_ENV
from tests.ontology_util import BASE

registry = SkillRegistry()
for skill in (PartSearchSkill(), PartsListSkill(), PartStatsSkill()):
    registry.register(skill)


@pytest.fixture(scope="module")
def source() -> Iterator[ApiChatReadSource]:
    with chat_eval.open_demo_fixture(environ=TEST_ENV) as fixture:
        ctx = fixture.svc.ctx
        snapshot = current_snapshot(ctx)
        for part in plan_seed(BASE, PROJECT_ROOT / "data" / "demo_seed").parts:
            values = dict(part.values)
            ctx.products.master.parts[part.part_no] = _Part(part.part_no, part.class_code, values, snapshot.blocking_key(part.class_code, values), None,
                                                             created_at="2026-10-01T09:00:00Z", record_origin=ORIGIN_SEED)
        yield ApiChatReadSource(fixture.svc)


def run(source: ApiChatReadSource, skill_id: str, args: dict[str, Any]) -> Any:
    result = run_skill(registry, skill_id, args, skill_ctx(source))
    check_result(result)
    return result


def facts(result: Any) -> dict[str, Any]:
    return {f.label: f.value.value for f in result.facts}


def test_m8_family_search_finds_bolts_nuts_and_washers(source: ApiChatReadSource) -> None:
    """'M8 규격을 가지는 체결부품 보여줘': 계열마다 3건씩 모두 9건이고 이동은 버튼만이다."""
    result = run(source, "part_search", {"class_code": "체결부품", "criteria": [{"property": "규격", "value": "M8"}]})
    f = facts(result)
    assert result.outcome == "found" and result.headline == "조건에 맞는 부품은 9건이에요."
    assert f["일치한 부품 수"] == 9 and f["계열별 일치 부품 수"] == "볼트 3건 · 너트 3건 · 와셔 3건"
    classes = {row["클래스 코드"].value for row in result.tables[0].rows}
    assert classes == {"HexBolt", "HexFlangeBolt", "HexNut", "HexFlangeNut", "FlatWasher", "SpringWasher", "ToothLockWasher"}
    assert result.exact_link is False and [link.target.screen for link in result.links] == ["parts"]


def test_range_on_a_property_only_bolts_have_skips_the_other_families(source: ApiChatReadSource) -> None:
    result = run(source, "part_search", {"class_code": "기계 부품", "criteria": [{"property": "길이", "min": "20", "max": "40", "unit": "mm"}]})
    f = facts(result)
    assert result.outcome == "found" and f["검색 클래스"] == "MechanicalPart"
    assert f["일치한 부품 수"] == 8 and f["계열별 일치 부품 수"] == "커버 0건 · 볼트 8건 · 위치 결정 핀 0건" and f["이 조건을 쓸 수 없어 제외한 분류"] == "너트 · 와셔"


def test_list_and_count_by_family_name(source: ApiChatReadSource) -> None:
    listed = run(source, "parts_list", {"q": "M8", "class_code": "체결부품"})
    assert listed.outcome == "found" and facts(listed)["계열별 등록 부품 수"] == "볼트 3건 · 너트 3건 · 와셔 3건"
    counted = run(source, "part_stats", {"class_code": "체결부품", "criteria": [{"property": "threadSize", "value": "M8"}]})
    assert counted.outcome == "found" and facts(counted)["조건에 맞는 등록 부품 수"] == 9
    assert facts(counted)["계열별 등록 부품 수"] == "볼트 3건 · 너트 3건 · 와셔 3건"


def test_one_family_keeps_the_old_answer(source: ApiChatReadSource) -> None:
    result = run(source, "part_search", {"class_code": "볼트", "criteria": [{"property": "threadSize", "value": "M8"}]})
    f = facts(result)
    assert f["일치한 부품 수"] == 3 and "계열별 일치 부품 수" not in f
