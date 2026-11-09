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
