"""시연용 가상 부품(data/demo_seed)이 현재 온톨로지 검사를 통과하고 정식 시드(data/seed)와 함께 적재될 수 있는지. Neo4j 없이.

데모 시드는 다른 테스트가 읽지 않아서, 온톨로지가 바뀌면(필수 속성 추가 등) 적재할 때에야 깨진 것을 알게 된다.
운영 Neo4j에는 정식 시드 다음에 데모 시드를 적재하므로(data/samples/README.md) 두 시드가 서로 부딪히지 않아야 한다.
"""

from __future__ import annotations

from registry.config import PROJECT_ROOT
from registry.stores.memory_product_repo import InMemoryProductRepo
from registry.stores.seed import PartRow, SeedPlan, plan_seed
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


def _verdicts(demo: SeedPlan, class_a: str, class_b: str) -> dict[tuple[str, str], dict[str, str]]:
    """(a 품번, b 품번) -> {규칙 id: 판정}. a·b는 클래스 상위 이름(Bolt·Nut·Washer)."""
    from registry.ontology.rules import mates_with

    def under(part: PartRow, ancestor: str) -> bool:
        return ancestor in BASE.classes[part.class_code].path

    out: dict[tuple[str, str], dict[str, str]] = {}
    for a in (p for p in demo.parts if under(p, class_a)):
        for b in (p for p in demo.parts if under(p, class_b)):
            judged = mates_with.judge_pair(BASE, a.class_code, a.values, b.class_code, b.values)
            out[(a.part_no, b.part_no)] = {rid: j.verdict for rid, j in judged.items()}
    return out


def test_demo_seed_has_nuts_and_washers_with_varied_mating() -> None:
    # 챗봇 '짝 부품' 질문(KAN-130 S6) 시연용: 너트·와셔가 있고 짝 판정이 여러 갈래로 나와야 한다
    demo = plan_seed(BASE, DEMO_SEED_DIR)
    by_class = {code: [p for p in demo.parts if p.class_code == code] for code in {p.class_code for p in demo.parts}}
    for code in ("HexNut", "HexFlangeNut", "WingNut", "FlatWasher", "SpringWasher", "ToothLockWasher"):
        assert by_class.get(code), code
    nut = _verdicts(demo, "Bolt", "Nut")
    assert {v["bolt_nut"] for v in nut.values()} >= {"fits", "mismatch", "unrelated"}  # 맞음·피치 어긋남·호칭 다름
    assert nut[("P-00000000010", "P-00000000016")] == {"bolt_nut": "fits"}  # M5 0.8
    assert nut[("P-00000000015", "P-00000000023")] == {"bolt_nut": "mismatch"}  # M8 1.25 볼트 ↔ M8 1.0 가는 나사 너트
    washer = _verdicts(demo, "Bolt", "Washer")
    assert washer[("P-00000000015", "P-00000000025")] == {"bolt_washer": "fits"}
    # 호칭별 짝: M16 볼트는 너트·와셔 후보가 하나도 없고, M20 볼트는 와셔만 있다
    sizes = {p.part_no: p.values["threadSize"] for p in demo.parts}
    fits_nut = {a for (a, b), v in nut.items() if v["bolt_nut"] == "fits"}
    fits_washer = {a for (a, b), v in washer.items() if v["bolt_washer"] == "fits"}
    assert sizes["P-00000000009"] == "M16" and "P-00000000009" not in fits_nut | fits_washer
    assert sizes["P-00000000011"] == "M20" and "P-00000000011" not in fits_nut and "P-00000000011" in fits_washer


def test_demo_seed_has_no_same_class_identical_core_parts() -> None:
    # 같은 클래스에서 핵심 속성이 모두 같은 품번이 둘이면 서로 확정 중복이 된다
    demo = plan_seed(BASE, DEMO_SEED_DIR)
    seen: dict[tuple[str, tuple[tuple[str, str], ...]], str] = {}
    for part in demo.parts:
        keys = [k.prop for k in BASE.classes[part.class_code].key_properties]
        core = (part.class_code, tuple((k, str(part.values.get(k))) for k in keys))
        assert core not in seen, f"{part.part_no}와 {seen.get(core)}의 핵심 속성이 같다"
        seen[core] = part.part_no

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


def test_relation_mates_agree_with_mates_with_rule_on_demo_seed() -> None:
    # 두 정의가 같은 시드에서 같은 짝을 낸다: 관계 matesWith(KAN-126)의 '성립'은 규칙 mates_with(KAN-130)의 '맞음'과 같다
    # (볼트·너트는 나사 지름·피치, 볼트·와셔는 나사 지름. 나사 방향은 시드의 볼트·너트가 모두 오른나사라 판정에 영향이 없다)
    from registry.ontology.rules import mates_with

    parts = [*plan_seed(BASE, SEED_DIR).parts, *plan_seed(BASE, DEMO_SEED_DIR).parts]
    bolts = [p for p in parts if p.class_code in BASE.descendants("Bolt")]
    others = [p for p in parts if p.class_code in [*BASE.descendants("Nut"), *BASE.descendants("Washer")]]
    checked = 0
    for bolt in bolts:
        for other in others:
            relation = BASE.relation_match("matesWith", bolt.class_code, bolt.values, other.class_code, other.values)
            rule = mates_with.judge_pair(BASE, bolt.class_code, bolt.values, other.class_code, other.values)
            assert (relation is not None and relation["status"] == "match") == any(
                j.verdict == "fits" for j in rule.values()), (bolt.part_no, other.part_no)
            checked += 1
    assert checked > 0
