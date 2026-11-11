"""클래스 고정 값 백필(CR-NEXT 머리 모양 H19, registry migrate fixed-values). 기존 :Part에 클래스의 고정 값을 채운다.

고정 값은 constraints.yaml의 fixed(개념 코드)이고 CompiledOntology.fixed_values(class_code)가 읽는다. 신규 등록은 normalize가 채우므로
이 명령은 고정 값이 생기기 전에 등록된 :Part만 다룬다. dedupe는 백필과 무관하게 클래스로 후보 범위를 나누므로(H8) 이 명령은 정합의
선행 조건이 아니라 검색·내보내기 품질용이다. 운영 순서: 서버·CLI를 끄고 백업한 뒤 계획 → --apply → registry reconcile.

:Part마다, 그 클래스의 고정 값 속성마다 다음 넷 중 하나다(classify, 순수 함수).
- fill: 값도 개념 연결(:HAS_VALUE)도 없다 → 값을 쓰고 연결을 만든다
- relink: 값은 이미 고정 값인데 개념 연결이 없다 → 연결만 만든다
- same: 값도 연결도 이미 고정 값이다 → 아무것도 하지 않는다
- conflict: 다른 값이 있다(값이나 연결이) → 덮어쓰지 않고 보고만 한다(사람이 판단)
고정 값에 해당하는 :Concept 노드가 Neo4j에 없으면(ontology sync 전) 쓰지 않고 concept_missing으로 보고한다.

쓰는 것은 속성 하나와 :HAS_VALUE 하나뿐이다. record_origin·created_by_review·rev·blocking_key·updated_at은 건드리지 않는다(출처·소유는 CR-002).
:Part에 쓰는 값은 CompiledOntology.project()를 거친다(원칙 15). 현재 명세에 없는 속성은 쓰지 않는다.
기본은 dry run이고 아무것도 쓰지 않는다. apply면 품목 묶음(batch_size)마다 한 쓰기 트랜잭션에서 현재 버전 잠금(sync와 직렬화)을 잡고
버전이 스냅샷과 같은지 확인한 뒤 다시 읽고 분류해 쓴다. 멱등하다: 중간에 멈추면 다시 실행해 이어서 채운다.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from registry.ontology import queries as ontology_queries
from registry.ontology.compiled import CompiledOntology
from registry.stores.neo4j_client import Neo4jClient

Kind = Literal["fill", "relink", "same", "conflict", "concept_missing"]
WRITABLE: tuple[Kind, ...] = ("fill", "relink")
DEFAULT_BATCH_SIZE = 500  # 한 트랜잭션이 쓰는 (품목, 속성) 수. 기계적 묶음 크기라 규칙이 아니다(--batch-size로 바꾼다)

# 고정 값 속성의 현재 상태를 읽는다. $specs = [{class_code, prop, code}]. $part_nos가 null이면 전부, 아니면 그 품번만.
# p[s.prop]은 동적 속성 접근이지만 키는 파라미터로만 바인딩한다(쿼리 문자열을 조립하지 않는다)
FIXED_VALUE_ROWS = """
UNWIND $specs AS s
MATCH (c:Class {code: s.class_code})<-[:INSTANCE_OF]-(p:Part)
WHERE $part_nos IS NULL OR p.part_no IN $part_nos
OPTIONAL MATCH (x:Concept {code: s.code})
OPTIONAL MATCH (p)-[:HAS_VALUE {prop: s.prop}]->(lx:Concept)
WITH s, p, p[s.prop] AS current, x IS NOT NULL AS concept_exists, collect(lx.code) AS linked
RETURN p.part_no AS part_no, s.class_code AS class_code, s.prop AS prop, s.code AS code,
       current, concept_exists, linked
ORDER BY part_no, prop
"""

# 쓰기: 값이 비었거나 이미 같을 때만 쓴다(다른 값은 덮어쓰지 않는다). 연결은 MERGE라 다시 해도 같다. 클래스가 바뀐 품목은 건너뛴다
WRITE_FIXED_VALUES = """
UNWIND $rows AS row
MATCH (p:Part {part_no: row.part_no})-[:INSTANCE_OF]->(:Class {code: row.class_code})
MATCH (x:Concept {code: row.code})
WHERE p[row.prop] IS NULL OR p[row.prop] = row.code
SET p[row.prop] = row.code
MERGE (p)-[:HAS_VALUE {prop: row.prop}]->(x)
RETURN row.part_no AS part_no, row.prop AS prop
"""


class FixedValueMigrationError(RuntimeError):
    """쓰기를 시작하지 못했거나 도중에 멈췄다(현재 온톨로지 버전이 스냅샷과 다름 등). 이미 쓴 묶음은 남고 다시 실행하면 이어진다."""


@dataclass(frozen=True)
class FixedValueRow:
    """(품목, 고정 값 속성) 하나의 현재 상태."""

    part_no: str
    class_code: str
    prop: str
    code: str  # 클래스의 고정 값(개념 코드)
    current: Any  # :Part에 저장된 값(없으면 None)
    linked: tuple[str, ...]  # 그 속성으로 이어진 :HAS_VALUE의 개념 코드들
    concept_exists: bool

    @classmethod
    def from_record(cls, record: dict[str, Any]) -> FixedValueRow:
        return cls(part_no=str(record["part_no"]), class_code=str(record["class_code"]), prop=str(record["prop"]),
                   code=str(record["code"]), current=record["current"], linked=tuple(sorted({str(c) for c in record["linked"]})),
                   concept_exists=bool(record["concept_exists"]))


def classify(row: FixedValueRow) -> Kind:
    """한 행을 나눈다(순수 함수). 다른 값이 있으면 어느 쪽이든 conflict이고, 개념 노드가 없으면 쓸 수 없다."""
    value_ok = row.current is None or row.current == row.code
    link_ok = all(code == row.code for code in row.linked)
    if not (value_ok and link_ok):
        return "conflict"
    already = row.current == row.code and row.linked == (row.code,)
    if already:
        return "same"
    if not row.concept_exists:
        return "concept_missing"
    return "fill" if row.current is None else "relink"


def specs_of(snapshot: CompiledOntology) -> tuple[list[dict[str, str]], list[str]]:
    """(읽기 대상 [{class_code, prop, code}], 고정 값이 있는 클래스 코드). 현재 명세(project)에 있는 속성만 대상이다."""
    specs: list[dict[str, str]] = []
    classes: list[str] = []
    for class_code in sorted(snapshot.classes):
        fixed = snapshot.fixed_values(class_code)
        kept, _dropped = snapshot.project(class_code, dict(fixed))
        if kept:
            classes.append(class_code)
        specs += [{"class_code": class_code, "prop": prop, "code": str(code)} for prop, code in sorted(kept.items())]
    return specs, classes


def blocking_props(snapshot: CompiledOntology, specs: Sequence[dict[str, str]]) -> list[dict[str, str]]:
    """고정 값 속성이 그 클래스의 블로킹 속성이면(p.blocking_key에 들어가는 값) 이 명령이 값을 채워도 blocking_key가 낡는다.
    그런 (클래스, 속성)은 쓰지 않고 보고만 한다."""
    out = []
    for spec in specs:
        keys = {kp["prop_key"] for kp in snapshot.key_properties(spec["class_code"]) if kp["blocking"]}
        if spec["prop"] in keys:
            out.append({"class_code": spec["class_code"], "prop": spec["prop"]})
    return out


@dataclass(frozen=True)
class ClassTally:
    class_code: str
    fixed: dict[str, str]  # {속성 키: 개념 코드}
    parts: int = 0
    counts: dict[str, int] = field(default_factory=dict)  # Kind → (품목, 속성) 수


@dataclass(frozen=True)
class FixedValueMigration:
    applied: bool
    ontology_version: str
    classes: list[ClassTally] = field(default_factory=list)  # 고정 값이 있는 클래스마다(품목이 없어도)
    writable: list[dict[str, str]] = field(default_factory=list)  # 쓸(쓴) [{part_no, class_code, prop, code}]. 계획 시점 기준
    conflicts: list[dict[str, Any]] = field(default_factory=list)  # 다른 값이 있어 쓰지 않음 [{part_no, class_code, prop, fixed, current, linked}]
    concept_missing: list[dict[str, str]] = field(default_factory=list)  # 개념 노드가 없어 쓰지 않음 [{part_no, class_code, prop, code}]
    skipped_blocking: list[dict[str, str]] = field(default_factory=list)  # 블로킹 속성이라 대상에서 뺀 [{class_code, prop}]
    written: int | None = None  # apply에서 실제로 쓴(값을 쓰고 연결을 이은) (품목, 속성) 수. dry run이면 None

    @property
    def changes(self) -> int:
        """바뀌는(바뀐) 수. 다 채운 뒤 다시 돌리면 0이다(충돌·개념 없음은 쓰지 않으므로 세지 않는다)."""
        return len(self.writable) if self.written is None else self.written

    @property
    def total(self) -> dict[str, int]:
        out: Counter[str] = Counter()
        for tally in self.classes:
            out.update(tally.counts)
        return {kind: out.get(kind, 0) for kind in ("fill", "relink", "same", "conflict", "concept_missing")}

    def lines(self) -> list[str]:
        total, parts = self.total, sum(t.parts for t in self.classes)
        head = "적용" if self.applied else "dry run(쓰지 않음)"
        out = [f"{head}: 온톨로지 {self.ontology_version}, 고정 값이 있는 클래스 {len(self.classes)}개, 대상 품목 {parts}건 — "
               f"채울 값 {total['fill']}건, 연결만 이을 값 {total['relink']}건, 이미 같은 값 {total['same']}건, "
               f"다른 값이 있어 건드리지 않는 값 {total['conflict']}건, 개념 노드가 없어 쓰지 않는 값 {total['concept_missing']}건"]
        if self.written is not None:
            out.append(f"  실제로 쓴 값 {self.written}건(계획 {len(self.writable)}건)")
        for tally in self.classes:
            fixed = ", ".join(f"{prop}={code}" for prop, code in tally.fixed.items())
            counts = tally.counts
            out.append(f"  {tally.class_code}: {fixed} — 품목 {tally.parts}건(채움 {counts.get('fill', 0)}, "
                       f"연결 {counts.get('relink', 0)}, 같음 {counts.get('same', 0)}, 충돌 {counts.get('conflict', 0)}, "
                       f"개념 없음 {counts.get('concept_missing', 0)})")
        out += [f"  ? 다른 값이 있음(쓰지 않음, 사람이 판단) {row['part_no']} {row['prop']}={row['current']!r} "
                f"연결={row['linked']} (고정 값 {row['fixed']})" for row in self.conflicts]
        out += [f"  ? 개념 노드 없음(쓰지 않음, ontology sync 뒤 다시) {row['part_no']} {row['prop']}={row['code']}"
                for row in self.concept_missing]
        out += [f"  ? 블로킹 속성이라 대상에서 뺌(blocking_key가 낡는다) {row['class_code']}.{row['prop']}"
                for row in self.skipped_blocking]
        return out


def _rows(tx: Any, specs: list[dict[str, str]], part_nos: list[str] | None) -> list[FixedValueRow]:
    if not specs:
        return []
    return [FixedValueRow.from_record(r.data()) for r in tx.run(FIXED_VALUE_ROWS, specs=specs, part_nos=part_nos)]


def plan_fixed_values(snapshot: CompiledOntology, rows: Sequence[FixedValueRow], classes: Sequence[str],
                      skipped: list[dict[str, str]], *, applied: bool = False, written: int | None = None) -> FixedValueMigration:
    """읽은 행을 계획으로 모은다(순수 함수)."""
    skip = {(s["class_code"], s["prop"]) for s in skipped}
    kinds: dict[str, Counter[str]] = {c: Counter() for c in classes}
    parts: dict[str, set[str]] = {c: set() for c in classes}
    writable: list[dict[str, str]] = []
    conflicts: list[dict[str, Any]] = []
    missing: list[dict[str, str]] = []
    for row in rows:
        if (row.class_code, row.prop) in skip:
            continue
        kind = classify(row)
        kinds[row.class_code][kind] += 1
        parts[row.class_code].add(row.part_no)
        base = {"part_no": row.part_no, "class_code": row.class_code, "prop": row.prop}
        if kind in WRITABLE:
            writable.append({**base, "code": row.code})
        elif kind == "conflict":
            conflicts.append({**base, "fixed": row.code, "current": row.current, "linked": list(row.linked)})
        elif kind == "concept_missing":
            missing.append({**base, "code": row.code})
    tallies = [ClassTally(class_code=c, fixed=snapshot.fixed_values(c), parts=len(parts[c]), counts=dict(kinds[c]))
               for c in classes]
    return FixedValueMigration(applied=applied, ontology_version=snapshot.version, classes=tallies, writable=writable,
                               conflicts=conflicts, concept_missing=missing, skipped_blocking=skipped, written=written)


def _targets(snapshot: CompiledOntology) -> tuple[list[dict[str, str]], list[str], list[dict[str, str]]]:
    """(읽을 specs, 고정 값이 있는 클래스, 블로킹이라 뺀 (클래스, 속성))."""
    specs, classes = specs_of(snapshot)
    skipped = blocking_props(snapshot, specs)
    skip = {(s["class_code"], s["prop"]) for s in skipped}
    return [s for s in specs if (s["class_code"], s["prop"]) not in skip], classes, skipped


def _batches(rows: Sequence[dict[str, str]], size: int) -> Iterator[list[dict[str, str]]]:
    for start in range(0, len(rows), size):
        yield list(rows[start:start + size])


def _write_batch(tx: Any, snapshot: CompiledOntology, specs: list[dict[str, str]], batch: list[dict[str, str]]) -> int:
    """한 묶음: 현재 버전 잠금 → 버전 확인 → 다시 읽고 분류 → 쓰기 가능한 것만 쓴다. 실제로 쓴 수를 돌려준다."""
    tx.run(ontology_queries.LOCK_CURRENT_VERSION).consume()  # sync와 직렬화(CR-003 E8). 판정은 다음 줄에서 다시 읽은 버전으로
    current = tx.run(ontology_queries.CURRENT_VERSION_ONLY).single()
    if current is None or current["version"] != snapshot.version:
        raise FixedValueMigrationError(
            f"현재 온톨로지 버전이 {current['version'] if current else None}이라 계획한 {snapshot.version}과 다르다. 처음부터 다시 계획한다")
    wanted = {(b["part_no"], b["prop"]) for b in batch}
    part_nos = sorted({b["part_no"] for b in batch})
    fresh = [r for r in _rows(tx, specs, part_nos) if (r.part_no, r.prop) in wanted and classify(r) in WRITABLE]
    if not fresh:
        return 0
    rows = [{"part_no": r.part_no, "class_code": r.class_code, "prop": r.prop, "code": r.code} for r in fresh]
    return len(tx.run(WRITE_FIXED_VALUES, rows=rows).data())


def migrate_fixed_values(client: Neo4jClient, snapshot: CompiledOntology, *, apply: bool,
                         batch_size: int = DEFAULT_BATCH_SIZE) -> FixedValueMigration:
    """기본은 dry run(읽기만). apply면 묶음마다 한 쓰기 트랜잭션으로 채운다. 멱등하다."""
    if batch_size < 1:
        raise ValueError("batch_size는 1 이상이다")
    specs, classes, skipped = _targets(snapshot)
    rows = client.read(_rows, specs=specs, part_nos=None)
    plan = plan_fixed_values(snapshot, rows, classes, skipped)
    if not apply:
        return plan
    written = 0
    for batch in _batches(plan.writable, batch_size):
        written += client.write(_write_batch, snapshot=snapshot, specs=specs, batch=batch)
    return plan_fixed_values(snapshot, rows, classes, skipped, applied=True, written=written)
