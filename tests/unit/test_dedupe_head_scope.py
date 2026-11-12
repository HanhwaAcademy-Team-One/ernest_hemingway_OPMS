"""dedupe 후보 범위를 고정 값이 같은 클래스로 좁힌다(CR-NEXT H8, 6.3절). 고정 값이 있는 tests/fixtures/ontology_head 기반.

사실: similarity.score_candidates는 다른 클래스 후보를 이미 suspected까지만 보낸다(class_capped). 그래서 '머리가 다른 같은 규격'은
지금도 confirmed가 아니라 class_capped suspected로 뜬다. 범위 분할은 그 후보를 점수 계산 전에 아예 빼 검토자의 노이즈를 없앤다.
"""

from __future__ import annotations

from typing import Any

import pytest
from langgraph.runtime import Runtime

from registry.context import RegistryContext
from registry.ids import new_ulid
from registry.nodes.dedupe import dedupe
from registry.nodes.register import build_request, register
from registry.ontology.compiled import CompiledOntology
from registry.similarity import dedupe_scope
from registry.stores.memory_product_repo import InMemoryProductRepo, _Part
from registry.stores.seed import supplier_part_key
from tests.conftest import part_no_format
from tests.ontology_util import BASE, FakeOntologySource, head_snapshot
from tests.unit.test_dedupe import nv, values

HEAD = head_snapshot()
DIMS = {"threadSize": "M8", "length": 30, "material": "SUS304", "surfaceTreatment": "ZincPlated", "pitch": 1.25}
SHORT = {**DIMS, "length": 25}
SOCKET_ONLY = ("P-00000000001", "SocketHeadBolt", DIMS)
HEX_SAME = ("P-00000000002", "HexBolt", DIMS)
HEX_SHORT = ("P-00000000003", "HexBolt", SHORT)
HAND_SAME = ("P-00000000004", "HandTightBolt", DIMS)  # 고정 값이 없는 클래스
WING_SAME = ("P-00000000005", "WingBolt", DIMS)  # 고정 값이 없는 클래스(HandTightBolt 하위)


def no_fixed(snapshot: CompiledOntology) -> CompiledOntology:
    """같은 온톨로지에서 고정 값만 지운 스냅샷(H8 이전의 후보 범위를 재현한다)."""
    classes = {code: cls.model_copy(update={"properties": {k: e.model_copy(update={"fixed": None})
                                                           for k, e in cls.properties.items()}})
               for code, cls in snapshot.classes.items()}
    return snapshot.model_copy(update={"classes": classes})


def repo_with(snapshot: CompiledOntology, *parts: tuple[str, str, dict[str, Any]]) -> InMemoryProductRepo:
    repo = InMemoryProductRepo(fmt=part_no_format())
    for part_no, class_code, vals in parts:
        repo.master.parts[part_no] = _Part(part_no, class_code, dict(vals), snapshot.blocking_key(class_code, vals),
                                           None, record_origin="seed")
    return repo


def head_ctx(ctx: RegistryContext, repo: InMemoryProductRepo, snapshot: CompiledOntology = HEAD) -> RegistryContext:
    import dataclasses

    source = FakeOntologySource(current=snapshot.version, versions={snapshot.version: snapshot})
    return dataclasses.replace(ctx, ontology=source, products=repo)


def run(ctx: RegistryContext, class_code: str, normalized: dict[str, Any] | None = None, **state: Any) -> dict[str, Any]:
    full = {"ontology_version": HEAD.version, "class_code": class_code, "normalized": normalized or values(),
            "supplier": None, "supplier_part_no": None, "doc_supplier_part_no": None, "issues_by_stage": {}, **state}
    return dedupe(full, Runtime(context=ctx))


def found(out: dict[str, Any]) -> list[tuple[str, str, bool]]:
    return [(d["part_no"], d["verdict"], d["class_capped"]) for d in out["duplicates"]]


# ---------------------------------------------------------------- 범위 계산과 회귀


def test_scope_carries_dedupe_class_codes() -> None:
    scope = dedupe_scope(HEAD, "SocketHeadBolt", values())
    assert scope is not None and scope.family_root == "Bolt" and scope.blocking_key == "Bolt|threadSize=M8"
    assert scope.class_codes == ["SocketHeadBolt"] == HEAD.dedupe_class_codes("SocketHeadBolt")
    hand = dedupe_scope(HEAD, "WingBolt", values())
    assert hand is not None and hand.class_codes == HEAD.dedupe_class_codes("WingBolt")


def test_without_fixed_values_the_scope_is_the_whole_family() -> None:
    """고정 값이 없는 온톨로지(실제 ontology/와 같은 구성)에서는 지금과 같은 집합이다(순서는 비교하지 않는다)."""
    checked = 0
    for snapshot in (no_fixed(BASE), no_fixed(HEAD)):
        for code in snapshot.classes:
            scope = dedupe_scope(snapshot, code, values())
            root = snapshot.family_root(code)
            if root is None:
                assert scope is None
                continue
            assert scope is not None and set(scope.class_codes) == set(snapshot.descendants(root))
            assert len(scope.class_codes) == len(set(scope.class_codes)) and scope.class_codes[0] == code
            checked += 1
    assert checked > 20


# ---------------------------------------------------------------- dedupe 시나리오(4.4절 표)


def test_other_head_with_same_dimensions_is_no_candidate(ctx: RegistryContext) -> None:
    """같은 치수, 머리 다름: 후보에서 제외. 범위 분할 전에는 class_capped suspected로 떴다."""
    repo = repo_with(HEAD, SOCKET_ONLY)
    before = run(head_ctx(ctx, repo, no_fixed(HEAD)), "HexBolt")
    assert found(before) == [("P-00000000001", "suspected", True)] and before["duplicates"][0]["score"] == 1.0
    after = run(head_ctx(ctx, repo), "HexBolt")
    assert after["duplicates"] == [] and after["issues_by_stage"]["dedupe"] == []


def test_same_head_same_dimensions_is_confirmed(ctx: RegistryContext) -> None:
    out = run(head_ctx(ctx, repo_with(HEAD, SOCKET_ONLY, HEX_SAME)), "HexBolt")
    assert found(out) == [("P-00000000002", "confirmed", False)]
    assert [i["code"] for i in out["issues_by_stage"]["dedupe"]] == ["duplicate_confirmed"]
    out = run(head_ctx(ctx, repo_with(HEAD, SOCKET_ONLY, HEX_SAME)), "SocketHeadBolt")
    assert found(out) == [("P-00000000001", "confirmed", False)]


def test_same_head_with_other_length_stays_suspected(ctx: RegistryContext) -> None:
    out = run(head_ctx(ctx, repo_with(HEAD, SOCKET_ONLY, HEX_SAME, HEX_SHORT)), "HexBolt")
    assert found(out) == [("P-00000000002", "confirmed", False), ("P-00000000003", "suspected", False)]
    assert out["duplicates"][1]["score"] == 0.8


def test_classes_without_fixed_value_only_meet_each_other(ctx: RegistryContext) -> None:
    """고정 값이 없는 클래스(HandTightBolt·WingBolt)는 '고정 없음' 집합끼리만 후보이고, 머리가 고정된 클래스와는 서로 후보가 아니다."""
    ctx = head_ctx(ctx, repo_with(HEAD, SOCKET_ONLY, HEX_SAME, HAND_SAME, WING_SAME))
    assert found(run(ctx, "HandTightBolt")) == [("P-00000000004", "confirmed", False),
                                                ("P-00000000005", "suspected", True)]
    assert found(run(ctx, "WingBolt")) == [("P-00000000004", "suspected", True), ("P-00000000005", "confirmed", False)]  # 같은 점수는 품번순
    assert found(run(ctx, "HexBolt")) == [("P-00000000002", "confirmed", False)]


def test_supplier_part_no_path_ignores_the_class_scope(ctx: RegistryContext) -> None:
    """협력사 품번이 이미 다른 머리 품번에 연결돼 있으면 범위 분할과 무관하게 찾는다(via=supplier_part_no, confirmed)."""
    repo = repo_with(HEAD, SOCKET_ONLY)
    repo.master.supplier_parts[supplier_part_key("SupplierB", "SB-1") or ""] = "P-00000000001"
    out = run(head_ctx(ctx, repo), "HexBolt", supplier="SupplierB", supplier_part_no="SB-1")
    assert [(d["part_no"], d["verdict"], d["via"]) for d in out["duplicates"]] == \
        [("P-00000000001", "confirmed", "supplier_part_no")]


def test_missing_blocking_value_scans_only_the_same_head(ctx: RegistryContext) -> None:
    out = run(head_ctx(ctx, repo_with(HEAD, SOCKET_ONLY, HEX_SAME)), "HexBolt",
              values(threadSize=nv("threadSize", None)))
    assert [d["part_no"] for d in out["duplicates"]] == ["P-00000000002"]


def test_node_passes_scope_class_codes_to_the_repo(ctx: RegistryContext) -> None:
    repo = repo_with(HEAD, SOCKET_ONLY, HEX_SAME)
    seen: list[list[str]] = []
    real = repo.find_candidates

    def spy(class_codes: list[str], blocking_key: str | None) -> list[dict[str, Any]]:
        seen.append(list(class_codes))
        return real(class_codes, blocking_key)

    repo.find_candidates = spy  # type: ignore[method-assign]
    run(head_ctx(ctx, repo), "HexBolt")
    assert seen == [["HexBolt"]]


# ---------------------------------------------------------------- register 재확인(:DedupeLock 아래와 같은 범위)


def register_state(repo: InMemoryProductRepo, class_code: str) -> dict[str, Any]:
    review_id = new_ulid()
    return {"review_id": review_id, "doc_id": new_ulid(), "part_no": repo.reserve_part_no(review_id),
            "class_code": class_code, "normalized": values(threadDirection=nv("threadDirection", "RightHand"),
                                                          headType=nv("headType", "Hex")),
            "ontology_version": HEAD.version, "decision": {},
            "supplier": None, "supplier_part_no": None, "doc_supplier_part_no": None, "issues_by_stage": {}}


def test_register_request_uses_the_dedupe_class_codes(ctx: RegistryContext) -> None:
    ctx = head_ctx(ctx, repo_with(HEAD))
    assert build_request(register_state(ctx.products, "SocketHeadBolt"), ctx, HEAD).class_codes == ["SocketHeadBolt"]  # type: ignore[arg-type]
    legacy = no_fixed(BASE)  # 실제 ontology/(0.20.0)는 머리 모양을 고정해 계열 전체가 아니므로 고정 값을 지운 사본으로 본다
    request = build_request(register_state(ctx.products, "HexBolt"), ctx, legacy)  # type: ignore[arg-type]
    assert set(request.class_codes) == set(legacy.descendants("Bolt")) and request.class_codes[0] == "HexBolt"
    assert request.lock_key == "Bolt|threadSize=M8"  # 잠금 키는 그대로다


def test_register_ignores_a_part_with_another_head(ctx: RegistryContext) -> None:
    """다른 머리 품번이 등록돼 있어도 duplicate_appeared가 나지 않고 등록된다. 같은 머리면 지금처럼 stale이다."""
    repo = repo_with(HEAD, SOCKET_ONLY)
    ctx = head_ctx(ctx, repo)
    request = build_request(register_state(repo, "HexBolt"), ctx, HEAD)
    result = repo.register_part(request)
    assert result.outcome == "committed" and result.code is None, result


def test_register_stays_stale_for_the_same_head(ctx: RegistryContext) -> None:
    repo = repo_with(HEAD, SOCKET_ONLY, HEX_SAME)
    ctx = head_ctx(ctx, repo)
    out = register(register_state(repo, "HexBolt"), Runtime(context=ctx))  # type: ignore[arg-type]
    assert out["register_outcome"] == "stale"
    issue = out["issues_by_stage"]["register"][0]
    assert issue["code"] == "duplicate_appeared" and issue["data"]["duplicates"][0]["part_no"] == "P-00000000002"


@pytest.mark.parametrize("snapshot", [no_fixed(BASE), no_fixed(HEAD)], ids=["real-like", "head-without-fixed"])
def test_register_without_fixed_values_still_sees_the_sibling_class(ctx: RegistryContext, snapshot: CompiledOntology) -> None:
    """고정 값이 없으면 지금과 같다: 다른 클래스의 같은 규격은 confirmed가 못 되므로(class_capped) stale이 아니다."""
    repo = repo_with(snapshot, ("P-00000000009", "HexFlangeBolt", DIMS))
    ctx = head_ctx(ctx, repo, snapshot)
    state = register_state(repo, "HexBolt")
    state["ontology_version"] = snapshot.version
    request = build_request(state, ctx, snapshot)  # type: ignore[arg-type]
    assert [d["part_no"] for d in request.rescore(repo.find_candidates(request.class_codes, request.blocking_key))] \
        == ["P-00000000009"]
