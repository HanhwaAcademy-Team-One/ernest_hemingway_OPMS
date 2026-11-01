"""평가 전용 Neo4j(PRD 12절 '평가 격리', Step 9).

prepare: 평가 DB를 비우고 sync + seed load 한다. 비우기는 접속 URI가 NEO4J_EVAL_URI이고 DB에 (:EvalMarker)가 있을 때만 한다.
마커가 없으면 빈 DB에서만 마커를 만든다(처음 prepare). 운영 DB를 실수로 가리켜도 마커가 없고 비어 있지 않으니 지우지 않는다.

평가 PostgreSQL(CR-009 G32, EVAL_DATABASE_URL): 비어 있지 않으면 prepare_ops_db가 같은 규칙(평가 표지 registry_eval_marker 또는 빈 DB,
운영 표지 registry_ops_marker가 있으면 무조건 거부)으로 평가 PostgreSQL을 비우고 HEAD로 맞춘다(registry.stores.eval_ops_db).
registry eval prepare는 Neo4j를 비우기 전에 preflight_ops_db로 거부 여부를 먼저 본다(거부면 Neo4j도 건드리지 않는다).

check: run_eval이 시작할 때 평가 DB의 현재 온톨로지 해시와 시드 지문이 원본과 같은지 본다. 시드 지문은 원본 시드(plan_seed)와
DB의 :Part·협력사 품번을 같은 정규 JSON으로 만든 SHA-256이다. 평가가 남긴 품목이나 다른 데이터가 섞이면 달라진다.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from registry.config import Settings
from registry.ontology import loader
from registry.ontology.compile import RESERVED_KEYS
from registry.ontology.compiled import CompiledOntology
from registry.ontology.source import Neo4jOntologySource, OntologyVersionNotFound
from registry.stores.neo4j_client import Neo4jClient
from registry.stores.seed import SeedPlan, plan_seed

if TYPE_CHECKING:
    from registry.stores.eval_ops_db import OpsPrepareReport

MARKER_EXISTS = "MATCH (m:EvalMarker) RETURN count(m) > 0 AS marked"
NODE_COUNT = "MATCH (n) RETURN count(n) AS n"
CREATE_MARKER = "MERGE (m:EvalMarker) ON CREATE SET m.created_at = datetime()"
# 평가 DB 초기화(registry eval prepare만 쓴다). 마커는 남긴다
WIPE_EXCEPT_MARKER = "MATCH (n) WHERE NOT n:EvalMarker DETACH DELETE n RETURN count(*) AS deleted"
PART_COUNT = "MATCH (p:Part) RETURN count(p) AS n"
PARTS_FOR_FINGERPRINT = """
MATCH (p:Part)-[:INSTANCE_OF]->(c:Class)
OPTIONAL MATCH (sp:SupplierPart)-[:REFERS_TO]->(p)
RETURN p.part_no AS part_no, c.code AS class_code, properties(p) AS props, collect(sp.key) AS supplier_keys
ORDER BY part_no
"""


class EvalRefused(RuntimeError):
    """평가 DB가 아니거나 표시가 없어 비우지 않는다."""


def preflight_ops_db(settings: Settings) -> bool:
    """평가 PostgreSQL 미리 보기(읽기만, CR-009 G32). EVAL_DATABASE_URL이 비면 False(건너뜀), 비워도 되면 True, 아니면 EvalRefused."""
    if not settings.EVAL_DATABASE_URL:
        return False
    from registry.stores import eval_ops_db  # SQLAlchemy는 평가 PostgreSQL을 쓸 때만 읽는다

    try:
        eval_ops_db.preflight(settings.EVAL_DATABASE_URL, settings.DATABASE_URL, settings.postgres)
    except eval_ops_db.EvalOpsRefused as exc:
        raise EvalRefused(str(exc)) from None
    return True


def prepare_ops_db(settings: Settings) -> OpsPrepareReport | None:
    """평가 PostgreSQL을 비우고 HEAD + 체크포인터 표 + 평가 표지로 맞춘다(CR-009 G32). EVAL_DATABASE_URL이 비면 None."""
    if not settings.EVAL_DATABASE_URL:
        return None
    from registry.stores import eval_ops_db

    try:
        return eval_ops_db.prepare(settings.EVAL_DATABASE_URL, settings.DATABASE_URL, settings.postgres)
    except eval_ops_db.EvalOpsRefused as exc:
        raise EvalRefused(str(exc)) from None


@dataclass(frozen=True)
class PrepareReport:
    deleted: int
    marker_created: bool
    ontology_version: str
    ontology_hash: str
    seed_parts: int

    def lines(self) -> list[str]:
        return [f"평가 DB 준비: 노드 {self.deleted}개 삭제{', 마커 새로 만듦' if self.marker_created else ''}",
                f"온톨로지 {self.ontology_version} ({self.ontology_hash}), 시드 품목 {self.seed_parts}건"]


def _fingerprint(rows: list[dict[str, Any]]) -> str:
    text = json.dumps(sorted(rows, key=lambda r: r["part_no"]), ensure_ascii=False, sort_keys=True, default=str)
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


def seed_fingerprint(plan: SeedPlan) -> str:
    return _fingerprint([{"part_no": p.part_no, "class_code": p.class_code, "values": p.values,
                          "supplier_keys": sorted(sp["key"] for sp in p.supplier_parts)} for p in plan.parts])


def db_fingerprint(client: Neo4jClient) -> str:
    records = client.read(lambda tx: [r.data() for r in tx.run(PARTS_FOR_FINGERPRINT)])
    return _fingerprint([{"part_no": r["part_no"], "class_code": r["class_code"],
                          "values": {k: v for k, v in r["props"].items() if k not in RESERVED_KEYS},
                          "supplier_keys": sorted(k for k in r["supplier_keys"] if k)} for r in records])


def part_count(client: Neo4jClient) -> int:
    return int(client.read(lambda tx: tx.run(PART_COUNT).single()["n"]))


def _guard(client: Neo4jClient, settings: Settings) -> tuple[bool, int]:
    if client.uri != settings.NEO4J_EVAL_URI:
        raise EvalRefused(f"평가 DB가 아니다: {client.uri} (NEO4J_EVAL_URI={settings.NEO4J_EVAL_URI})")
    marked = bool(client.read(lambda tx: tx.run(MARKER_EXISTS).single()["marked"]))
    nodes = int(client.read(lambda tx: tx.run(NODE_COUNT).single()["n"]))
    if not marked and nodes:
        raise EvalRefused(f"{client.uri}: (:EvalMarker)가 없고 노드가 {nodes}개 있다. 평가 DB가 아니면 비우지 않는다")
    return marked, nodes


def prepare(client: Neo4jClient, settings: Settings, compiled: CompiledOntology, seed_dir: Path, *,
            git: loader.GitState, applied_by: str, allow_dirty: bool) -> PrepareReport:
    marked, _ = _guard(client, settings)
    if not marked:
        client.write(lambda tx: tx.run(CREATE_MARKER).consume())
    deleted = int(client.write(lambda tx: tx.run(WIPE_EXCEPT_MARKER).single()["deleted"]))
    loader.sync(client, compiled, git=git, applied_by=applied_by, allow_dirty=allow_dirty, app_env=settings.APP_ENV)
    plan = loader.seed_load(client, compiled, seed_dir, fmt=settings.part_no.to_format())
    return PrepareReport(deleted=deleted, marker_created=not marked, ontology_version=compiled.version,
                         ontology_hash=compiled.hash, seed_parts=len(plan.parts))


def check(client: Neo4jClient, compiled: CompiledOntology, seed_dir: Path) -> list[str]:
    """평가 DB가 원본과 같은 상태인지. 다른 점을 돌려준다(비어 있으면 평가해도 된다)."""
    problems = []
    if not client.read(lambda tx: tx.run(MARKER_EXISTS).single()["marked"]):
        problems.append("(:EvalMarker)가 없다")
    source = Neo4jOntologySource(client)
    try:
        current = source.load(source.current_version())
    except OntologyVersionNotFound:
        return [*problems, "온톨로지 버전이 없다"]
    if current.hash != compiled.hash:
        problems.append(f"온톨로지 해시가 다르다: DB {current.version} {current.hash}, 원본 {compiled.version} {compiled.hash}")
    want, have = seed_fingerprint(plan_seed(compiled, seed_dir)), db_fingerprint(client)
    if want != have:
        problems.append(f"시드 지문이 다르다: DB {have}, 원본 {want}")
    return problems
