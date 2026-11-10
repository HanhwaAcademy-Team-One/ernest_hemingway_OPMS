"""시연용 가상 부품(data/demo_seed)이 현재 온톨로지 검사를 통과하고 정식 시드(data/seed)와 함께 적재될 수 있는지. Neo4j 없이.

데모 시드는 다른 테스트가 읽지 않아서, 온톨로지가 바뀌면(필수 속성 추가 등) 적재할 때에야 깨진 것을 알게 된다.
운영 Neo4j에는 정식 시드 다음에 데모 시드를 적재하므로(data/samples/README.md) 두 시드가 서로 부딪히지 않아야 한다.
"""

from __future__ import annotations

from registry.config import PROJECT_ROOT
from registry.stores.memory_product_repo import InMemoryProductRepo
from registry.stores.seed import SeedPlan, plan_seed
from tests.conftest import part_no_format
from tests.ontology_util import BASE

SEED_DIR = PROJECT_ROOT / "data" / "seed"
DEMO_SEED_DIR = PROJECT_ROOT / "data" / "demo_seed"


def _supplier_part_keys(plan: SeedPlan) -> set[str]:
    return {sp["key"] for part in plan.parts for sp in part.supplier_parts}


def test_demo_seed_passes_current_ontology() -> None:
    plan = plan_seed(BASE, DEMO_SEED_DIR)  # 검사에 걸리면 SeedError
    assert plan.parts and plan.warnings == []
    repo = InMemoryProductRepo.from_seed(BASE, DEMO_SEED_DIR, fmt=part_no_format())  # 품번 형식 검사까지
    assert sorted(repo.master.parts) == sorted(part.part_no for part in plan.parts)


def test_demo_seed_suppliers_keep_seed_names() -> None:
    # seed load는 협력사 이름을 덮어쓰므로, 같은 코드가 다른 이름이면 적재 순서에 따라 화면의 이름이 바뀐다
    seed, demo = plan_seed(BASE, SEED_DIR), plan_seed(BASE, DEMO_SEED_DIR)
    shared = seed.suppliers.keys() & demo.suppliers.keys()
    assert shared and {code: demo.suppliers[code] for code in shared} == {code: seed.suppliers[code] for code in shared}


def test_demo_seed_does_not_overlap_seed() -> None:
    # 같은 DB에 함께 적재하므로 품번이 겹치면 정식 시드 값을 덮어쓰고, 협력사 품번이 겹치면 적재가 실패한다
    seed, demo = plan_seed(BASE, SEED_DIR), plan_seed(BASE, DEMO_SEED_DIR)
    assert {p.part_no for p in seed.parts}.isdisjoint(p.part_no for p in demo.parts)
    assert _supplier_part_keys(seed).isdisjoint(_supplier_part_keys(demo))


def test_demo_seed_has_parts_with_several_suppliers() -> None:
    # 한 품번을 여러 협력사가 공급하는 경우(KAN-117)가 시연 데이터에 남아 있어야 한다
    demo = plan_seed(BASE, DEMO_SEED_DIR)
    assert any(len({sp["supplier"] for sp in part.supplier_parts}) >= 2 for part in demo.parts)


def _mates() -> dict[str, dict[str, str]]:
    """{볼트 품번: {상대 품번: 판정}}. 두 시드를 함께 적재한 상태에서 볼트와 너트·와셔 사이의 체결 짝 판정(KAN-126)."""
    parts = [*plan_seed(BASE, SEED_DIR).parts, *plan_seed(BASE, DEMO_SEED_DIR).parts]
    bolts = [p for p in parts if p.class_code in BASE.descendants("Bolt")]
    others = [p for p in parts if p.class_code not in BASE.descendants("Bolt")]
    out: dict[str, dict[str, str]] = {}
    for bolt in bolts:
        for other in others:
            result = BASE.relation_match("matesWith", bolt.class_code, bolt.values, other.class_code, other.values)
            if result is not None and result["status"] != "mismatch":
                out.setdefault(bolt.part_no, {})[other.part_no] = result["status"]
    return out


def test_demo_seed_shows_mates_counterexample_and_no_mate() -> None:
    # 시연에서 보일 경우: 짝이 있는 볼트, 가는 나사 너트(반례), 짝이 없는 볼트(data/samples/README.md '체결 짝 시연')
    mates = _mates()
    assert mates["P-00000000007"] == {"P-00000000016": "match", "P-00000000021": "match"}  # 너트·톱니와셔
    assert mates["P-00000000009"] == {"P-00000000017": "match"}  # 플랜지너트
    assert mates["P-00000000006"] == {"P-00000000019": "match"}  # 평와셔
    assert mates["P-00000000001"] == {"P-00000000020": "match"}  # 스프링와셔. 가는 나사 너트 P-00000000018은 빠진다
    assert not any("P-00000000018" in found for found in mates.values())  # 반례: 맞는 볼트가 없다
    assert {"P-00000000004", "P-00000000010", "P-00000000011"}.isdisjoint(mates)  # M6·M5·M20: 짝 없음


def test_demo_seed_mates_share_a_supplier() -> None:
    # 같은 협력사에서 볼트와 짝을 함께 살 수 있는 경우와 아닌 경우가 함께 있어야 한다
    parts = {p.part_no: {sp["supplier"] for sp in p.supplier_parts}
             for p in [*plan_seed(BASE, SEED_DIR).parts, *plan_seed(BASE, DEMO_SEED_DIR).parts]}
    pairs = [(bolt, other) for bolt, found in _mates().items() for other in found]
    assert any(parts[b] & parts[o] for b, o in pairs) and any(not parts[b] & parts[o] for b, o in pairs)
