"""검토·예약·등록과 재실행(PRD Step 8). testcontainers Neo4j + 운영 DB(SQLite) + 체크포인터, LLM은 gold 출력."""

from __future__ import annotations

import dataclasses
import json
from collections.abc import Callable
from contextlib import nullcontext
from pathlib import Path
from typing import Any

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.runtime import Runtime

from registry import service
from registry.api.runner import Runner
from registry.config import PROJECT_ROOT
from registry.context import RegistryContext
from registry.graph import build_graph
from registry.nodes.register import register
from registry.nodes.reserve_part_no import reserve_part_no
from registry.nodes.review import review
from registry.ontology import loader
from registry.ontology.compiled import CompiledOntology
from registry.ontology.source import Neo4jOntologySource
from registry.origin import ORIGIN_REVIEW
from registry.state import PipelineState
from registry.stores.neo4j_client import Neo4jClient
from registry.stores.ops_repo import SqlOpsRepo
from registry.stores.product_repo import Neo4jProductRepo, RegisterRequest, RegisterResult
from registry.stores.registry_audit import Neo4jRegistryAudit
from registry.stores.seed import SEED_SOURCE, read_seed
from tests import scenarios as sc
from tests.conftest import SAMPLE_SPEC, part_no_format
from tests.fakes import FakeLLM, proposal_deps
from tests.ontology_util import BASE, compile_dir, copy_fixture, edit_yaml, replace_text, set_version

pytestmark = pytest.mark.neo4j

SEED_DIR = PROJECT_ROOT / "data" / "seed"
SPEC_DIR = PROJECT_ROOT / "data" / "specs"
GOLD_DIR = PROJECT_ROOT / "data" / "gold"
CLEAN = loader.GitState(commit="0" * 40, dirty=False)
FIXED_SPEC03 = {"material": "SUS304", "strengthGrade": "A2-70"}  # 오류 0건, P-00000000001과 confirmed
NEW_SPEC03 = {"material": "SUS316", "strengthGrade": "A4-80"}  # 오류 0건, 시드와 confirmed 아님


def sync(client: Neo4jClient, compiled: CompiledOntology) -> None:
    loader.sync(client, compiled, git=CLEAN, applied_by="test", allow_dirty=False, app_env="test")


def one(client: Neo4jClient, query: str, **params: Any) -> Any:
    record = client.read(lambda tx: tx.run(query, **params).single())
    return None if record is None else record[0]


def counts(client: Neo4jClient) -> tuple[int, int]:
    return one(client, "MATCH (n) RETURN count(n)"), one(client, "MATCH ()-[r]->() RETURN count(r)")


SEED_PART_COUNT = len(read_seed(SEED_DIR)[1])  # 시드 품목 수


def assert_review_parts(client: Neo4jClient, *by_review: str) -> None:
    """시드 밖의 :Part가 by_review의 검토 건들이 만든 것뿐이다(CR-002 D4·7절). 'seed' 리터럴이나 <> 없이 센다.
    전체 수 = 시드 수 + 새 품목 수, 새 품목마다 record_origin=review이고 created_by_review가 그 검토 건이다,
    P2 위반(review인데 created_by_review 없음)은 0건이다. 0건 단언을 <>로 쓰면 null 소유자 버그를 숨긴다."""
    assert one(client, "MATCH (p:Part) RETURN count(p)") == SEED_PART_COUNT + len(by_review)
    for review_id in by_review:
        assert one(client, "MATCH (p:Part) WHERE p.record_origin = $origin AND p.created_by_review = $review_id "
                           "RETURN count(p)", origin=ORIGIN_REVIEW, review_id=review_id) == 1
    assert one(client, "MATCH (p:Part) WHERE p.record_origin = $origin AND p.created_by_review IS NULL "
                       "RETURN count(p)", origin=ORIGIN_REVIEW) == 0


def part(client: Neo4jClient, part_no: str) -> dict[str, Any] | None:
    return Neo4jProductRepo(client, fmt=part_no_format()).get_part(part_no)


class Env:
    """sync + seed를 마친 Neo4j와 운영 DB, 체크포인터. 검토 건(Flow)을 여럿 만들 수 있다."""

    def __init__(self, client: Neo4jClient, ctx: RegistryContext, **overrides: Callable[..., dict[str, Any]]) -> None:
        self.client = client
        self.ops = SqlOpsRepo("sqlite://")
        self.base = dataclasses.replace(ctx, ontology=Neo4jOntologySource(client),
                                        products=Neo4jProductRepo(client, fmt=part_no_format()),
                                        ops=self.ops)
        self.audit = Neo4jRegistryAudit(client)  # reconcile의 예약 검사(제품 저장소와 같은 드라이버)
        self.saver = InMemorySaver()
        self.graph = build_graph(overrides).compile(checkpointer=self.saver)

    def flow(self, stem: str, **ctx_changes: Any) -> Flow:
        return Flow(self, stem, dataclasses.replace(self.base, llm=FakeLLM.from_gold(stem), **ctx_changes))

    def bump(self, tmp_path: Path, version: str, change: Callable[[Path], None] | None = None) -> CompiledOntology:
        """원본을 바꿔 version을 올리고 sync한다. 내용이 같으면 sync가 아무것도 하지 않으므로 기본은 표기 하나를 더한다."""
        src = copy_fixture(tmp_path / f"ontology-{version}")
        (change or add_length_term)(src)
        set_version(src, version)
        compiled = compile_dir(src)
        sync(self.client, compiled)
        return compiled


def add_length_term(src: Path) -> None:
    replace_text(src / "vocab" / "terms.csv", "property,length,전장,ko", "property,length,전장,ko\nproperty,length,총길이,ko")


class Flow:
    def __init__(self, env: Env, stem: str, ctx: RegistryContext) -> None:
        self.env, self.ctx = env, ctx
        gold = json.loads((GOLD_DIR / f"{stem}.json").read_text(encoding="utf-8"))
        self.result = service.start_run(env.graph, ctx, SPEC_DIR / gold["source"], supplier=gold["inputs"]["supplier"],
                                        supplier_part_no=gold["inputs"]["supplier_part_no"])
        self.review_id = self.result.review_id

    def resume(self, action: str, **fields: Any) -> Flow:
        self.result = service.resume_run(self.env.graph, self.ctx, self.review_id,
                                         {"action": action, "reviewer": "kim", **fields})
        return self

    def retry(self) -> Flow:
        self.result = service.retry_run(self.env.graph, self.ctx, self.review_id)
        return self

    @property
    def state(self) -> dict[str, Any]:
        return dict(self.env.graph.get_state({"configurable": {"thread_id": self.review_id}}).values)

    @property
    def status(self) -> str:
        return self.result.status

    def issues(self) -> list[str]:
        assert self.result.payload is not None, "검토에서 멈추지 않았다"
        return [i["code"] for i in self.result.payload["issues"]]

    def blockers(self) -> list[str]:
        assert self.result.payload is not None
        return list(self.result.payload["approve_blockers"])

    def part_no(self) -> str | None:
        return self.state.get("part_no")


@pytest.fixture
def seeded(clean_neo4j: Neo4jClient) -> Neo4jClient:
    sync(clean_neo4j, BASE)
    loader.seed_load(clean_neo4j, BASE, SEED_DIR, fmt=part_no_format())
    return clean_neo4j


@pytest.fixture
def env(seeded: Neo4jClient, ctx: RegistryContext) -> Env:
    return Env(seeded, ctx)


B10234_VALUES = {"threadSize": "M8", "length": 30.0, "material": "SUS304", "surfaceTreatment": "ZincPlated",
                 "strengthGrade": "A2-70", "pitch": 1.25, "threadDirection": "RightHand"}  # 정식 시드에 나사 방향(KAN-126)


# ---------------------------------------------------------------------------- e2e(gold LLM)


def test_e2e_spec03_edit_then_link(env: Env) -> None:
    flow = env.flow("spec_03_bom_sts")
    assert sorted(flow.blockers()) == ["missing_required:strengthGrade", "unresolved_concept:material"]
    flow.resume("edit", edits=FIXED_SPEC03)
    assert flow.blockers() == [] and flow.result.payload["duplicates"][0]["part_no"] == "P-00000000001"
    assert flow.result.payload["duplicates"][0]["verdict"] == "confirmed"
    flow.resume("approve", link_to="P-00000000001")
    assert flow.status == "registered" and flow.part_no() == "P-00000000001"
    assert part(env.client, "P-00000000001")["values"] == B10234_VALUES  # 기존 품번 값은 그대로
    assert one(env.client, "MATCH (:SourceDoc)-[:DESCRIBES]->(:Part {part_no: 'P-00000000001'}) RETURN count(*)") == 1
    assert one(env.client, "MATCH (sp:SupplierPart)-[:REFERS_TO]->(:Part {part_no: 'P-00000000001'}) RETURN count(sp)") == 1
    assert len(env.ops.list_review_actions(flow.review_id)) == 2
    assert env.ops.list_payload_rounds(flow.review_id) == [1, 2]
    stages = {e["stage"] for e in env.ops.list_evidence_events(flow.review_id)}
    assert {"extract", "normalize", "review", "register"} <= stages
    evidence = env.ops.get_evidence(flow.review_id)
    assert evidence["material"]["final_value"] == "SUS304" and evidence["material"]["source"] == "override"


def test_e2e_spec01_new_part_keeps_both_llm_attempts(env: Env) -> None:
    flow = env.flow("spec_01_hexbolt_clean").resume("approve")
    assert flow.status == "registered" and flow.part_no() == "P-00000000004"
    assert part(env.client, "P-00000000004")["class_code"] == "HexBolt"
    llm = {e["retry_count"] for e in env.ops.list_evidence_events(flow.review_id)
           if e["stage"] == "extract" and e["prop_key"] == "strengthGrade"}
    assert llm == {0, 1}
    task = env.ops.get_review_task(flow.review_id)
    assert task is not None and task["status"] == "registered" and task["reserved_part_no"] == "P-00000000004"


def test_e2e_spec04_links_to_flange_bolt_without_conflict(env: Env) -> None:
    flow = env.flow("spec_04_flange_inch").resume("approve", link_to="P-00000000003")
    assert flow.status == "registered"
    assert flow.state["issues_by_stage"]["reserve"] == []


def test_e2e_spec06_set_class_then_new_part(env: Env) -> None:
    flow = env.flow("spec_06_bolt_generic")
    assert flow.result.payload["allowed_actions"] == ["set_class", "reject"]
    flow.resume("set_class", class_code="HexBolt")
    assert flow.blockers() == []
    flow.resume("approve")
    assert flow.status == "registered" and flow.part_no() == "P-00000000004"


def test_e2e_classless_spec_reject(env: Env) -> None:
    """클래스 없음 → 사람이 반려 → rejected. 반려는 사람의 결정이라 부품 사양이 있는 spec_11(스프링핀)로 본다(사유 OTHER).
    사양서가 아닌 spec_07은 KAN-119부터 map_class에서 실패해 검토에 오지 않는다."""
    flow = env.flow("spec_11_spring_pin").resume("reject", reject_reason="OTHER")
    assert flow.status == "rejected"
    assert_review_parts(env.client)
    assert one(env.client, "MATCH (r:PartReservation {origin: 'review'}) RETURN count(r)") == 0  # 시드 예약만 있다
    task = env.ops.get_review_task(flow.review_id)
    assert task is not None and task["status"] == "rejected"


def test_e2e_spec08_edit_length_then_new_part(env: Env) -> None:
    flow = env.flow("spec_08_rule_violations").resume("edit", edits={"length": "40"})
    assert flow.blockers() == [] and set(flow.issues()) >= {"cross_rule", "unit_assumed"}
    flow.resume("approve")
    assert flow.status == "registered" and part(env.client, flow.part_no() or "")["values"]["length"] == 40.0


# ---------------------------------------------------------------------------- 되돌아온 건의 회복


def test_link_not_found_then_correct_link(env: Env) -> None:
    flow = env.flow("spec_03_bom_sts").resume("edit", edits=FIXED_SPEC03)
    flow.resume("approve", link_to="B-99999")
    assert "link_not_found" in flow.issues() and flow.blockers() == []
    assert part(env.client, "B-99999") is None
    flow.resume("approve", link_to="P-00000000001")
    assert flow.status == "registered"


def test_link_conflict_needs_accept(env: Env) -> None:
    flow = env.flow("spec_03_bom_sts").resume("edit", edits=FIXED_SPEC03)
    flow.resume("approve", link_to="P-00000000003")
    assert "link_conflict" in flow.issues()
    flow.resume("approve", link_to="P-00000000003", accept_conflicts=True)
    assert flow.status == "registered" and flow.part_no() == "P-00000000003"


def test_revalidation_failure_rolls_back_then_recovers(seeded: Neo4jClient, ctx: RegistryContext) -> None:
    calls = {"n": 0}

    def drop_required_once(state: PipelineState, runtime: Runtime[RegistryContext]) -> dict[str, Any]:
        calls["n"] += 1
        if calls["n"] == 1:  # 필수값을 지운 값으로 등록을 시도한다
            state = {**state, "normalized": {k: v for k, v in state["normalized"].items() if k != "strengthGrade"}}
        return register(state, runtime)

    env = Env(seeded, ctx, register=drop_required_once)
    flow = env.flow("spec_01_hexbolt_clean").resume("approve")
    assert flow.status == "in_review" and "revalidation_failed" in flow.issues()
    assert_review_parts(seeded)
    flow.resume("approve")
    assert flow.status == "registered"


HB0830 = "SupplierB|HB0830"  # 시드 P-00000000001의 협력사 품번 비교 키


def refers_to(client: Neo4jClient, key: str) -> list[dict[str, Any]]:
    return client.read(lambda tx: [r.data() for r in tx.run(
        "MATCH (:SupplierPart {key: $key})-[r:REFERS_TO]->(p:Part) "
        "RETURN p.part_no AS part_no, r.source AS source, r.review_id AS review_id ORDER BY part_no", key=key)])


def test_spec05_document_supplier_part(env: Env) -> None:
    flow = env.flow("spec_05_supplier_known")
    assert flow.result.payload["duplicates"][0]["supplier_part_source"] == "document"
    flow.resume("approve")
    assert "duplicate_unresolved" in flow.issues()
    assert one(env.client, "MATCH (r:PartReservation {origin: 'review'}) RETURN count(r)") == 0  # 시드 예약만 있다
    flow.resume("approve", link_to="P-00000000003", accept_conflicts=True, confirm_doc_supplier_part_no=True)
    assert "supplier_part_taken" in flow.issues()
    flow.resume("approve", link_to="P-00000000001", confirm_doc_supplier_part_no=True)
    assert flow.status == "registered"
    assert one(env.client, "MATCH (:SupplierPart {key: 'SupplierB|HB0830'})-[r:REFERS_TO]->() RETURN count(r)") == 1
    # CR-002 D9: 문서의 협력사 품번을 확인해 다시 연결해도 처음 출처(시드)가 남는다. 시드 연결에는 review_id가 없다(D8)
    assert refers_to(env.client, HB0830) == [{"part_no": "P-00000000001", "source": SEED_SOURCE, "review_id": None}]


def test_spec05_relink_and_seed_reload_keep_first_supplier_part_origin(env: Env) -> None:
    """CR-002 D9(N4-e2e): 시드 협력사 품번의 처음 출처는 두 번째 검토 건의 같은 연결(나중 건 우선 없음)에도,
    그 뒤 seed load를 다시 돌려도(왕복 없음) 그대로다."""
    first = refers_to(env.client, HB0830)
    assert first == [{"part_no": "P-00000000001", "source": SEED_SOURCE, "review_id": None}]
    for _ in range(2):  # 서로 다른 검토 건 둘이 같은 협력사 품번을 같은 품번에 확인한다
        flow = env.flow("spec_05_supplier_known").resume("approve", link_to="P-00000000001",
                                                         confirm_doc_supplier_part_no=True)
        assert flow.status == "registered"
        assert refers_to(env.client, HB0830) == first
    loader.seed_load(env.client, BASE, SEED_DIR, fmt=part_no_format())
    assert refers_to(env.client, HB0830) == first
    assert one(env.client, "MATCH (p:Part {part_no: 'P-00000000001'}) RETURN p.record_origin") == "seed"


def test_spec05_without_confirm_does_not_write_supplier_part(env: Env) -> None:
    before = one(env.client, "MATCH (:SupplierPart)-[r:REFERS_TO]->() RETURN count(r)")
    flow = env.flow("spec_05_supplier_known").resume("approve", link_to="P-00000000001")
    assert flow.status == "registered"
    assert one(env.client, "MATCH (:SupplierPart)-[r:REFERS_TO]->() RETURN count(r)") == before


def test_auto_mode_does_not_link_by_document_supplier_part(env: Env) -> None:
    flow = env.flow("spec_05_supplier_known", review_mode="auto")
    assert flow.status == "needs_review"


# ---------------------------------------------------------------------------- 규칙 버전


def test_version_change_while_waiting_repins_once(env: Env, tmp_path: Path) -> None:
    flow = env.flow("spec_01_hexbolt_clean")
    env.bump(tmp_path, "0.3.1")
    flow.resume("approve")
    assert "ontology_changed" in flow.issues() and flow.result.payload["ontology_version"] == "0.3.1"
    flow.resume("approve")
    assert flow.status == "registered"


def test_version_change_at_register_rolls_back_to_review(seeded: Neo4jClient, ctx: RegistryContext,
                                                         tmp_path: Path) -> None:
    holder: dict[str, Env] = {}

    def reserve_then_sync(state: PipelineState, runtime: Runtime[RegistryContext]) -> dict[str, Any]:
        out = reserve_part_no(state, runtime)
        if "bumped" not in holder:
            holder["bumped"] = holder["env"]
            holder["env"].bump(tmp_path, "0.3.1")
        return out

    env = holder["env"] = Env(seeded, ctx, reserve_part_no=reserve_then_sync)
    flow = env.flow("spec_01_hexbolt_clean").resume("approve")
    assert flow.status == "in_review" and flow.state["register_outcome"] == "rolled_back"
    assert "ontology_changed" in flow.issues()
    flow.resume("approve")  # 재고정 → 정규화부터 다시
    flow.resume("approve")
    assert flow.status == "registered"


def test_repin_drops_removed_property_from_part(env: Env, tmp_path: Path) -> None:
    flow = env.flow("spec_01_hexbolt_clean")
    assert flow.state["normalized"]["widthAcrossFlats"]["value"] == 16.0
    env.bump(tmp_path, "0.4.0", lambda src: edit_yaml(
        src / "constraints.yaml", lambda d: d["constraints"]["HexBolt"].pop("widthAcrossFlats")))
    flow.resume("approve")
    assert "unknown_property" in flow.issues()
    flow.resume("approve")
    assert flow.status == "registered"
    assert "widthAcrossFlats" not in part(env.client, flow.part_no() or "")["values"]


# ---------------------------------------------------------------------------- 멱등·재실행·정합


def test_register_twice_with_same_state_changes_nothing(env: Env) -> None:
    flow = env.flow("spec_01_hexbolt_clean").resume("approve")
    before = counts(env.client), env.ops.row_counts()
    again = register(flow.state, Runtime(context=flow.ctx))
    assert again["register_outcome"] == "committed"
    assert (counts(env.client), env.ops.row_counts()) == before


class CrashAfterCommit:
    """register_part가 Neo4j에 커밋한 직후 프로세스가 죽은 것처럼 한 번 예외를 낸다(운영 DB 기록 전)."""

    def __init__(self, inner: Neo4jProductRepo) -> None:
        self.inner, self.crashed = inner, False

    def __getattr__(self, name: str) -> Any:
        return getattr(self.inner, name)

    def register_part(self, request: RegisterRequest) -> RegisterResult:
        result = self.inner.register_part(request)
        if not self.crashed:
            self.crashed = True
            raise RuntimeError("커밋 직후 종료")
        return result


@pytest.mark.parametrize("bump_between", [False, True])
def test_crash_after_commit_then_retry(env: Env, tmp_path: Path, bump_between: bool) -> None:
    flow = env.flow("spec_01_hexbolt_clean", products=CrashAfterCommit(Neo4jProductRepo(env.client,
                                                                                        fmt=part_no_format())))
    with pytest.raises(RuntimeError):
        flow.resume("approve")
    task = env.ops.get_review_task(flow.review_id)
    assert task is not None and task["status"] == "failed"
    if bump_between:
        env.bump(tmp_path, "0.3.1")
    flow.retry()
    assert flow.status == "registered" and flow.part_no() == "P-00000000004"
    assert_review_parts(env.client, flow.review_id)


def test_reconcile_finds_and_applies_missing_ops_record(env: Env) -> None:
    flow = env.flow("spec_01_hexbolt_clean", products=CrashAfterCommit(Neo4jProductRepo(env.client,
                                                                                        fmt=part_no_format())))
    with pytest.raises(RuntimeError):
        flow.resume("approve")
    report = service.reconcile(env.graph, env.base, audit=env.audit, proposals=proposal_deps(env.base.ops).store)
    assert [m["part_no"] for m in report.mismatched] == ["P-00000000004"]
    applied = service.reconcile(env.graph, env.base, audit=env.audit, proposals=proposal_deps(env.base.ops).store, apply=True)
    assert applied.applied == [flow.review_id]
    assert service.reconcile(env.graph, env.base, audit=env.audit, proposals=proposal_deps(env.base.ops).store).mismatched == []
    task = env.ops.get_review_task(flow.review_id)
    assert task is not None and task["status"] == "registered" and task["part_no"] == "P-00000000004"


def test_failure_after_resume_continues_once(seeded: Neo4jClient, ctx: RegistryContext) -> None:
    crashed = {"done": False}

    def review_then_crash(state: PipelineState, runtime: Runtime[RegistryContext]) -> dict[str, Any]:
        out = review(state, runtime)  # 첫 실행은 interrupt로 멈춘다. 재개 뒤에는 기록까지 마친 결과가 온다
        if not crashed["done"]:
            crashed["done"] = True
            raise RuntimeError("review_action 기록 직후 종료")
        return out

    env = Env(seeded, ctx, review=review_then_crash)
    flow = env.flow("spec_01_hexbolt_clean")
    with pytest.raises(RuntimeError):
        flow.resume("approve")
    flow.retry()
    assert flow.status == "registered"
    assert len(env.ops.list_review_actions(flow.review_id)) == 1


def test_dry_run_leaves_the_master_untouched(env: Env) -> None:
    flow = env.flow("spec_01_hexbolt_clean", register_mode="dry_run")
    before = counts(env.client)
    flow.resume("approve")
    assert flow.state["register_outcome"] == "dry_run"
    assert counts(env.client)[0] == before[0] + 1  # 예약 노드(:PartReservation)만 생긴다
    assert_review_parts(env.client)


# ---------------------------------------------------------------------------- 회귀(C1·C2)와 등록 순간 중복


def test_c1_new_ops_db_does_not_touch_existing_parts(env: Env) -> None:
    first = env.flow("spec_01_hexbolt_clean").resume("approve")
    assert first.part_no() == "P-00000000004"
    p1 = part(env.client, "P-00000000004")
    env.ops = SqlOpsRepo("sqlite://")  # 운영 DB만 새로(체크포인트·Neo4j는 그대로)
    env.base = dataclasses.replace(env.base, ops=env.ops)
    second = env.flow("spec_08_rule_violations")
    assert env.ops.get_review_task(second.review_id)["review_no"] == "rv-0001"  # type: ignore[index]
    assert second.review_id != first.review_id
    second.resume("edit", edits={"length": "40"}).resume("approve")
    assert second.status == "registered" and second.part_no() == "P-00000000005"
    assert part(env.client, "P-00000000004") == p1
    assert one(env.client, "MATCH (:SourceDoc)-[:DESCRIBES]->(:Part {part_no: 'P-00000000004'}) RETURN count(*)") == 1
    report = service.reconcile(env.graph, env.base, audit=env.audit, proposals=proposal_deps(env.base.ops).store)
    assert report.mismatched == [] and [u["part_no"] for u in report.unknown] == ["P-00000000004"]


def test_c2_sequence_reset_collides_then_takes_a_new_number(seeded: Neo4jClient, ctx: RegistryContext) -> None:
    # CR-001 R2 뒤로는 예약 단계가 :Part가 있는 번호를 건너뛰어(:Sequence와 예약 노드가 함께 사라져도) 순번 되돌림만으로는
    # 등록 단계의 충돌까지 오지 않는다. 등록 단계의 created_by_review 확인은 예약 뒤 같은 번호의 :Part가 다른 경로로 생긴 경우의
    # 안전망으로 남으므로, 첫 등록 직전에 다른 검토 건의 :Part를 그 번호로 만들어 재현한다
    calls = {"n": 0}

    def foreign_part_once(state: PipelineState, runtime: Runtime[RegistryContext]) -> dict[str, Any]:
        calls["n"] += 1
        if calls["n"] == 1:
            seeded.write(lambda tx: tx.run(
                "MATCH (c:Class {code: 'HexBolt'}) "
                "CREATE (:Part {part_no: $p, created_by_review: 'R-other', created_at: datetime()})-[:INSTANCE_OF]->(c)",
                p=state["part_no"]).consume())
        return register(state, runtime)

    env = Env(seeded, ctx, register=foreign_part_once)
    flow = env.flow("spec_08_rule_violations").resume("edit", edits={"length": "40"})
    flow.resume("approve")
    assert "part_no_collision" in flow.issues() and flow.blockers() == []
    # 다른 검토 건의 품목을 덮어쓰지 않는다
    assert one(env.client, "MATCH (p:Part {part_no: 'P-00000000004'}) RETURN p.created_by_review") == "R-other"
    rows = env.client.read(lambda tx: [r.data() for r in tx.run(
        "MATCH (r:PartReservation {review_id: $r}) RETURN r.part_no AS part_no, r.status AS status, "
        "r.void_reason AS void_reason, r.voided_at IS NOT NULL AS has_voided_at ORDER BY part_no", r=flow.review_id)])
    assert rows == [{"part_no": "P-00000000004", "status": "void", "void_reason": "part_no_collision", "has_voided_at": True}]
    flow.resume("approve")
    assert flow.status == "registered" and flow.part_no() == "P-00000000005"
    statuses = env.client.read(lambda tx: [(r["part_no"], r["status"]) for r in tx.run(
        "MATCH (r:PartReservation {review_id: $r}) RETURN r.part_no AS part_no, r.status AS status ORDER BY part_no",
        r=flow.review_id)])
    assert statuses == [("P-00000000004", "void"), ("P-00000000005", "used")]  # 그 review_id의 void 1개 + used 1개(CR-001 T3)


def test_sequence_reset_skips_reserved_numbers(env: Env) -> None:
    """D20: 순번만 되돌려지고 예약 노드는 남아 있으면 예약 단계에서 이미 예약된 번호를 건너뛰어 충돌 없이 새 번호로 등록된다."""
    env.flow("spec_01_hexbolt_clean").resume("approve")
    p1 = part(env.client, "P-00000000004")
    env.client.write(lambda tx: tx.run("MATCH (s:Sequence {name: 'part'}) SET s.next = 1").consume())
    flow = env.flow("spec_08_rule_violations").resume("edit", edits={"length": "40"}).resume("approve")
    assert flow.status == "registered" and flow.part_no() == "P-00000000005"  # 승인 한 번에 등록(되돌아온 라운드 없음)
    assert part(env.client, "P-00000000004") == p1
    assert one(env.client, "MATCH (r:PartReservation {part_no: 'P-00000000004'}) RETURN count(r)") == 1


def test_duplicate_appearing_at_register_goes_stale_then_links(env: Env) -> None:
    a = env.flow("spec_03_bom_sts").resume("edit", edits=NEW_SPEC03)
    b = env.flow("spec_03_bom_sts").resume("edit", edits=NEW_SPEC03)
    assert all(d["verdict"] != "confirmed" for d in b.result.payload["duplicates"])
    a.resume("approve")
    assert a.status == "registered"
    b.resume("approve")
    assert "duplicate_appeared" in b.issues()
    top = b.result.payload["duplicates"][0]
    assert (top["part_no"], top["verdict"]) == (a.part_no(), "confirmed")
    b.resume("approve", link_to=a.part_no())
    assert b.status == "registered"
    assert_review_parts(env.client, a.review_id)  # 새 품목은 a가 만들었고 b는 연결했다


# ---------------------------------------------------------------------------- CR-001 U3: 반려 폐기(T6), 실행기 동기 모드


def reservations_of(client: Neo4jClient, review_id: str) -> list[tuple[str, str, str | None, bool]]:
    return client.read(lambda tx: [(r["part_no"], r["status"], r["void_reason"], r["voided"]) for r in tx.run(
        "MATCH (r:PartReservation {review_id: $r}) RETURN r.part_no AS part_no, r.status AS status, "
        "r.void_reason AS void_reason, r.voided_at IS NOT NULL AS voided ORDER BY part_no", r=review_id)])


def test_reject_after_returned_registration_voids_reservation(seeded: Neo4jClient, ctx: RegistryContext) -> None:
    """예약 뒤 되돌아온 검토 건을 반려하면 그 예약이 void(rejected)가 된다(T6). 운영 DB는 rejected, review_action은 두 건."""
    fmt = part_no_format()
    start = one(seeded, "MATCH (s:Sequence {name: 'part'}) RETURN s.next")  # 시드 다음 번호
    calls = {"n": 0}

    def drop_required_once(state: PipelineState, runtime: Runtime[RegistryContext]) -> dict[str, Any]:
        calls["n"] += 1
        if calls["n"] == 1:
            state = {**state, "normalized": {k: v for k, v in state["normalized"].items() if k != "strengthGrade"}}
        return register(state, runtime)

    env = Env(seeded, ctx, register=drop_required_once)
    flow = env.flow("spec_01_hexbolt_clean").resume("approve")
    assert "revalidation_failed" in flow.issues()
    assert reservations_of(seeded, flow.review_id) == [(fmt.format(start), "active", None, False)]

    flow.resume("reject", reject_reason="OTHER")
    assert flow.status == "rejected"
    assert reservations_of(seeded, flow.review_id) == [(fmt.format(start), "void", "rejected", True)]
    task = env.ops.get_review_task(flow.review_id)
    assert task is not None and task["status"] == "rejected"
    assert [a["action"] for a in env.ops.list_review_actions(flow.review_id)] == ["approve", "reject"]
    # 다시 폐기해도 아무것도 하지 않는다(active에만 매치)
    assert env.base.products is not None
    assert env.base.products.void_active_reservation(flow.review_id, "rejected") is None


def test_runner_sync_two_reviews_get_consecutive_used_numbers(env: Env, tmp_path: Path) -> None:
    """CR-001 동시성 2(R6)의 Neo4j판: 실행기 동기 모드에서 서로 다른 검토 건 둘의 승인을 테스트가 정한 순서로 돌린다."""
    fmt = part_no_format()
    run_ctx = dataclasses.replace(env.base, llm=sc.two_new_parts_llm())
    runner = Runner(run_ctx, lambda: nullcontext(env.graph), max_queue=5, sync=True,
                    proposals=proposal_deps(run_ctx.ops))
    second_doc = tmp_path / "spec_m8_40.txt"
    second_doc.write_text(sc.SECOND_SPEC_TEXT, encoding="utf-8")
    start = one(env.client, "MATCH (s:Sequence {name: 'part'}) RETURN s.next") or 1

    order = sc.approve_two_in_order(runner, run_ctx, SAMPLE_SPEC, second_doc)
    runner.close()

    expected = [fmt.format(start), fmt.format(start + 1)]  # 서로 다르고, 승인 순서대로 연속
    tasks = [env.ops.get_review_task(review_id) for review_id in order]
    assert [(t["status"], t["part_no"]) for t in tasks if t is not None] == [("registered", p) for p in expected]
    for review_id, part_no in zip(order, expected, strict=True):
        assert reservations_of(env.client, review_id) == [(part_no, "used", None, False)]
        assert one(env.client, "MATCH (p:Part {part_no: $p}) RETURN p.created_by_review", p=part_no) == review_id
    assert one(env.client, "MATCH (s:Sequence {name: 'part'}) RETURN s.next") == start + 2


def test_register_rescore_uses_the_same_head_scope(clean_neo4j: Neo4jClient, ctx: RegistryContext) -> None:
    """:DedupeLock 아래 재판정의 후보 범위도 고정 값이 같은 클래스뿐이다(CR-NEXT H8). 같은 머리 품번이 있으면 지금처럼 stale,
    다른 머리 품번만 있으면 duplicate_appeared 없이 등록된다."""
    from registry.ids import new_ulid
    from registry.nodes.register import build_request
    from registry.stores import product_queries as q
    from tests.ontology_util import head_snapshot
    from tests.unit.test_dedupe_head_scope import head_ctx, register_state

    head = head_snapshot()
    sync(clean_neo4j, head)
    dims = {"threadSize": "M8", "length": 30.0, "material": "SUS304", "surfaceTreatment": "ZincPlated", "pitch": 1.25}

    def put(class_code: str, part_no: str) -> None:
        clean_neo4j.write(lambda tx: tx.run(q.UPSERT_PART, class_code=class_code, part_no=part_no, review_id=new_ulid(),
                                            origin=ORIGIN_REVIEW, values=dims, blocking_key="Bolt|threadSize=M8").consume())

    repo = Neo4jProductRepo(clean_neo4j, fmt=part_no_format())
    run_ctx = head_ctx(ctx, repo)
    put("SocketHeadBolt", "S-1")  # 다른 머리
    request = build_request(register_state(repo, "HexBolt"), run_ctx, head)
    assert request.class_codes == ["HexBolt"]
    assert repo.register_part(request).outcome == "committed"
    put("HexBolt", "H-1")  # 같은 머리(위에서 등록한 품번은 같은 값이라 이미 confirmed 후보다)
    stale = repo.register_part(build_request(register_state(repo, "HexBolt"), run_ctx, head))
    assert (stale.outcome, stale.code) == ("stale", "duplicate_appeared")
    assert {d["part_no"] for d in stale.data["duplicates"]} >= {"H-1"}
    assert "S-1" not in {d["part_no"] for d in stale.data["duplicates"]}
