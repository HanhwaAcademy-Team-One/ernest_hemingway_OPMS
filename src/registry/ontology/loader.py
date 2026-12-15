"""registry ontology sync·diff와 seed load(PRD 10.4절). 원본 → 컴파일 → Neo4j 한 방향. Neo4j의 온톨로지를 직접 고치지 않는다."""

from __future__ import annotations

import json
import logging
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from neo4j import ManagedTransaction

from registry.ontology import ddl, queries
from registry.ontology.compile import COMPILER_VERSION, RESERVED_KEYS
from registry.ontology.compiled import CompiledOntology
from registry.ontology.diff import (
    RANK, Diff, PartUsage, bump_of, diff_compiled, history_of, protection_violations, revalidation_impacts, revived_codes,
)
from registry.ontology.rules.base import other_classes_of
from registry.ops_commands import MIGRATE_PARTS
from registry.origin import ORIGIN_REVIEW, ORIGIN_SEED, check_origin
from registry.part_no import PartNoFormat
from registry.stores import product_queries
from registry.stores.neo4j_client import Neo4jClient
from registry.stores.product_repo import lock_part_sequence, seed_reservation_seqs
from registry.stores.seed import SEED_SOURCE, PartRow, SeedError, SeedPlan, plan_seed

log = logging.getLogger(__name__)


class SyncRefused(RuntimeError):
    """sync를 적용하지 않는다(버전 올림 부족, 제품 보호, 더러운 작업 트리 등). Neo4j는 그대로다."""


@dataclass(frozen=True)
class GitState:
    commit: str | None
    dirty: bool


def git_state(paths: list[Path], repo: Path) -> GitState:
    """paths(온톨로지 원본과 컴파일러)의 커밋과 변경 여부. git 저장소 밖이면 재현할 수 없으므로 dirty로 본다."""
    try:
        commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True,
                                check=True).stdout.strip()
        status = subprocess.run(["git", "status", "--porcelain", "--", *map(str, paths)], cwd=repo,
                                capture_output=True, text=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        return GitState(commit=None, dirty=True)
    return GitState(commit=commit, dirty=bool(status.strip()))


@dataclass
class Report:
    """diff와 sync가 함께 쓰는 판단 결과."""

    current_version: str | None
    new_version: str
    diff: Diff
    required: str  # 필요한 최소 올림 수준
    actual: str  # 실제 올림 수준(none·patch·minor·major·lower)
    unchanged: bool  # 해시가 같다
    violations: list[str] = field(default_factory=list)
    impacts: list[str] = field(default_factory=list)  # 막지 않는 영향(기존 품목 재검증, CR-003 K4)
    warnings: list[str] = field(default_factory=list)  # 막지 않는 경고(되살린 코드, CR-003 E18)

    @property
    def problems(self) -> list[str]:
        """sync를 막는 이유. 비어 있으면 적용할 수 있다."""
        if self.unchanged:
            return []  # 아무것도 쓰지 않는다
        if self.current_version is None:
            return list(self.violations)
        out: list[str] = []
        if self.actual == "lower":
            out.append(f"버전이 낮아졌다({self.current_version} → {self.new_version})")
        elif self.actual == "none":
            out.append(f"내용이 바뀌었는데 버전이 {self.new_version} 그대로다. 버전을 올려라(최소 {self.required})")
        elif RANK[self.actual] < RANK[self.required]:
            out.append(f"버전 올림이 부족하다: 실제 {self.actual}, 필요 {self.required}")
        return out + self.violations

    def lines(self) -> list[str]:
        head = f"{self.current_version or '(없음)'} → {self.new_version}"
        if self.unchanged:
            return [f"{head}: 변경 없음"]
        if self.current_version is None:
            return [f"{head}: 처음 반영", *(f"  막힘: {line}" for line in self.problems)]
        out = [f"{head}: 필요한 올림 {self.required}, 실제 {self.actual}"]
        out += [f"  {c.describe()}" for c in self.diff.changes]
        out += [f"  영향: {line}" for line in self.impacts]
        out += [f"  경고: {line}" for line in self.warnings]
        out += [f"  막힘: {line}" for line in self.problems]
        return out


# ---------------------------------------------------------------- 읽기


def _current(tx: ManagedTransaction) -> CompiledOntology | None:
    record = tx.run(queries.CURRENT_VERSION).single()
    return CompiledOntology.from_json(record["snapshot"]) if record else None


def _usage(tx: ManagedTransaction) -> PartUsage:
    def collect(query: str, key: str) -> dict[str, list[str]]:
        return {r[key]: list(r["part_nos"]) for r in tx.run(query)}

    props = {k: v for k, v in collect(queries.PROPERTY_USAGE, "key").items() if k not in RESERVED_KEYS}
    return PartUsage(classes=collect(queries.CLASS_USAGE, "code"), concepts=collect(queries.CONCEPT_USAGE, "code"),
                     properties=props)


def _parts(tx: ManagedTransaction) -> list[tuple[str, str, dict[str, Any]]]:
    """[(part_no, class_code, :Part 속성 전체)]. 메타 필드(RESERVED_KEYS)는 revalidation_impacts가 뺀다."""
    return [(r["part_no"], r["class_code"], dict(r["values"])) for r in tx.run(queries.PART_VALUES)]


def _revived(tx: ManagedTransaction, current: CompiledOntology | None, compiled: CompiledOntology) -> list[str]:
    """한 번 지워졌던 코드를 새 원본이 다시 쓰면 경고한다(CR-003 E18. 같은 뜻으로 되살리는 정당한 경우가 있어 막지 않는다)."""
    history = history_of(CompiledOntology.from_json(r["snapshot"]) for r in tx.run(queries.ALL_VERSION_SNAPSHOTS))
    return [f"지워졌던 코드 {target}을(를) 다시 쓴다(옛 참조가 새 뜻을 가리키지 않는지 확인한다)"
            for target in revived_codes(history, current, compiled).targets()]


def _report(tx: ManagedTransaction, compiled: CompiledOntology) -> Report:
    current = _current(tx)
    diff = diff_compiled(current, compiled)
    return Report(
        current_version=current.version if current else None, new_version=compiled.version, diff=diff,
        required=diff.level, actual=bump_of(current.version, compiled.version) if current else "none",
        unchanged=current is not None and current.hash == compiled.hash,
        violations=protection_violations(current, compiled, _usage(tx)),
        impacts=revalidation_impacts(current, compiled, _parts(tx)),
        warnings=_revived(tx, current, compiled),
    )


def diff(client: Neo4jClient, compiled: CompiledOntology) -> Report:
    """registry ontology diff(= sync --dry-run). Neo4j에 쓰지 않는다."""
    return client.read(_report, compiled=compiled)


# ---------------------------------------------------------------- 쓰기


def graph_rows(compiled: CompiledOntology) -> dict[str, list[dict[str, Any]]]:
    """컴파일 결과를 Neo4j 노드·관계 행으로 바꾼다(순수 함수)."""
    classes, props, concepts = compiled.classes, compiled.properties, compiled.concepts
    has_property = []
    for code, cls in classes.items():
        for prop, declared in cls.declared.items():
            row = {k: v for k, v in declared.items() if k != "severity"}
            row |= {f"sev_{c}": level for c, level in (declared.get("severity") or {}).items()}
            has_property.append({"class_code": code, "prop": prop, "props": row})
    return {
        "classes": [{"code": c, "label_ko": v.label.get("ko"), "label_en": v.label.get("en"), "definition": v.definition,
                     "leaf": v.leaf, "family_root": v.family_root} for c, v in classes.items()],
        "properties": [{"key": k, "label_ko": v.label.get("ko"), "label_en": v.label.get("en"), "datatype": v.datatype,
                        "canonical_unit": v.canonical_unit, "pattern": v.pattern} for k, v in props.items()],
        "schemes": [{"code": s} for s in sorted({c.scheme for c in concepts.values()})],
        "concepts": [{"code": c, "pref_label": v.pref_label, "selectable": v.selectable, "is_none": v.is_none}
                     for c, v in concepts.items()],
        "terms": [{"norm": n, "text": t.text} for n, t in compiled.terms.items()],
        "rules": [{"id": i, "type": r.type, "spec_json": json.dumps(r.spec, ensure_ascii=False, sort_keys=True),
                   "severity": r.severity, "message": r.message} for i, r in compiled.rules.items()],
        "subclass_of": [{"child": c, "parent": v.parent} for c, v in classes.items() if v.parent],
        "values_from": [{"prop": k, "scheme": v.scheme} for k, v in props.items() if v.scheme],
        "has_property": has_property,
        "key_property": [{"class_code": c, "prop": kp.prop, "props": kp.model_dump(exclude={"prop"})}
                         for c, v in classes.items() if v.family_root == c for kp in v.key_properties],
        "distinguished_by": [{"class_code": c, "prop": p} for c, v in classes.items() for p in v.own_distinguishing],
        "in_scheme": [{"code": c, "scheme": v.scheme} for c, v in concepts.items()],
        "broader": [{"code": c, "broader": v.broader} for c, v in concepts.items() if v.broader],
        "denotes": [{"norm": n, "type": t.type, "code": t.code} for n, e in compiled.terms.items() for t in e.targets],
        "applies_to": [{"id": i, "class_code": r.applies_to} for i, r in compiled.rules.items()],
        "with_class": [{"id": i, "class_code": c} for i, r in compiled.rules.items() for c in other_classes_of(i, r)],
        "entities": [{"code": c, "label_ko": e.label.get("ko"), "label_en": e.label.get("en"), "definition": e.definition}
                     for c, e in compiled.entities.items()],
        "relations": [{"code": c, "label_ko": r.label.get("ko"), "label_en": r.label.get("en"),
                       "definition": r.definition, "kind": r.kind, "symmetric": r.symmetric}
                      for c, r in compiled.relations.items()],
        **_relation_link_rows(compiled),
    }


def _relation_link_rows(compiled: CompiledOntology) -> dict[str, list[dict[str, Any]]]:
    """관계의 쌍(FROM·TO)과 속성(HAS_ATTRIBUTE) 행. 저장형 관계의 from은 개체, 그 밖은 클래스다."""
    from_class, from_entity, to_class, attributes = [], [], [], []
    for code, rel in compiled.relations.items():
        for i, pair in enumerate(rel.pairs):
            row = {"code": code, "pair": i, "target": pair.from_class, "match": list(pair.match),
                   "prefer": list(pair.prefer)}
            (from_entity if pair.from_class in compiled.entities else from_class).append(row)
            to_class.append({"code": code, "pair": i, "target": pair.to_class})
        attributes += [{"code": code, "prop": prop, "props": {k: v for k, v in attr.model_dump().items() if v is not None}}
                       for prop, attr in rel.attributes.items()]
    return {"relation_from_class": from_class, "relation_from_entity": from_entity, "relation_to": to_class,
            "has_attribute": attributes}


_NODES = (
    ("classes", "code", queries.UPSERT_CLASSES, queries.DELETE_STALE_CLASSES),
    ("properties", "key", queries.UPSERT_PROPERTIES, queries.DELETE_STALE_PROPERTIES),
    ("schemes", "code", queries.UPSERT_SCHEMES, queries.DELETE_STALE_SCHEMES),
    ("concepts", "code", queries.UPSERT_CONCEPTS, queries.DELETE_STALE_CONCEPTS),
    ("terms", "norm", queries.UPSERT_TERMS, queries.DELETE_STALE_TERMS),
    ("rules", "id", queries.UPSERT_RULES, queries.DELETE_STALE_RULES),
    ("entities", "code", queries.UPSERT_ENTITIES, queries.DELETE_STALE_ENTITIES),
    ("relations", "code", queries.UPSERT_RELATIONS, queries.DELETE_STALE_RELATIONS),
)
_LINKS = (
    ("subclass_of", queries.LINK_SUBCLASS_OF),
    ("values_from", queries.LINK_VALUES_FROM),
    ("has_property", queries.LINK_HAS_PROPERTY),
    ("key_property", queries.LINK_KEY_PROPERTY),
    ("distinguished_by", queries.LINK_DISTINGUISHED_BY),
    ("in_scheme", queries.LINK_IN_SCHEME),
    ("broader", queries.LINK_BROADER),
    ("applies_to", queries.LINK_APPLIES_TO),
    ("with_class", queries.LINK_WITH_CLASS),
    ("relation_from_class", queries.LINK_RELATION_FROM_CLASS),
    ("relation_from_entity", queries.LINK_RELATION_FROM_ENTITY),
    ("relation_to", queries.LINK_RELATION_TO),
    ("has_attribute", queries.LINK_HAS_ATTRIBUTE),
)
_DENOTES = {"class": queries.LINK_DENOTES_CLASS, "concept": queries.LINK_DENOTES_CONCEPT,
            "property": queries.LINK_DENOTES_PROPERTY}


def _apply(tx: ManagedTransaction, compiled: CompiledOntology, git: GitState, applied_by: str) -> Report:
    # 첫 문장으로 현재 버전을 잠근다(CR-003 E8). 진행 중인 등록이 커밋한 뒤에 스냅샷·사용량을 읽고, 이 sync가 커밋할 때까지
    # 등록은 버전 확인 앞에서 기다린다. 처음 sync(현재 버전 없음)는 잠글 노드가 없고 등록도 있을 수 없다
    tx.run(queries.LOCK_CURRENT_VERSION).consume()
    report = _report(tx, compiled)
    if report.problems:
        raise SyncRefused("\n".join(report.problems))  # 트랜잭션 롤백, Neo4j 그대로
    if report.unchanged:
        return report
    rows = graph_rows(compiled)
    for statement in queries.DELETE_RELATIONSHIPS:
        tx.run(statement).consume()
    for name, key, upsert, delete_stale in _NODES:
        tx.run(upsert, rows=rows[name]).consume()
        tx.run(delete_stale, keys=[r[key] for r in rows[name]]).consume()
    for name, statement in _LINKS:
        tx.run(statement, rows=rows[name]).consume()
    for kind, statement in _DENOTES.items():
        tx.run(statement, rows=[r for r in rows["denotes"] if r["type"] == kind]).consume()
    tx.run(queries.RETIRE_CURRENT_VERSION).consume()
    tx.run(queries.RECORD_VERSION, version=compiled.version, hash=compiled.hash, snapshot=compiled.to_json(),
           git_commit=git.commit, git_dirty=git.dirty, compiler_version=COMPILER_VERSION, applied_by=applied_by).consume()
    return report


def sync(client: Neo4jClient, compiled: CompiledOntology, *, git: GitState, applied_by: str, allow_dirty: bool,
         app_env: str) -> Report:
    """PRD 10.4절 1~6. 더러운 작업 트리는 실패하고, --allow-dirty는 APP_ENV=dev에서만 받아 기록에 남긴다."""
    if allow_dirty and app_env != "dev":
        raise SyncRefused(f"--allow-dirty는 APP_ENV=dev에서만 쓸 수 있다(지금 {app_env})")
    if git.dirty and not allow_dirty:
        raise SyncRefused("작업 트리에 커밋하지 않은 온톨로지·컴파일러 변경이 있다. 커밋한 뒤 sync한다(git으로 재현할 수 있게)")
    client.schema(ddl.ALL)
    return client.write(_apply, compiled=compiled, git=git, applied_by=applied_by)


# ---------------------------------------------------------------- seed load(10.4절 7번)


def _write_seed(tx: ManagedTransaction, plan: SeedPlan, fmt: PartNoFormat) -> int:
    # 형식 검사(V1)는 쓰기 전에, 형식 판단은 :Sequence 잠금 직후에(CR-001 5절). 하나라도 실패하면 트랜잭션 전체가 롤백된다
    seqs = seed_reservation_seqs(fmt, [row.part_no for row in plan.parts])
    lock_part_sequence(tx, fmt)
    tx.run(product_queries.UPSERT_SUPPLIERS,
           rows=[{"code": c, "name": n} for c, n in sorted(plan.suppliers.items())]).consume()
    check_origin(ORIGIN_SEED)
    # 시드 품목에는 소유 검토 건이 없다(created_by_review·REFERS_TO.review_id 없음, CR-002 D3·D8)
    errors: list[str] = []  # 문제를 모두 모아 한 번에 보고하고 트랜잭션 전체를 롤백한다(출처 문제가 다른 오류에 묻히지 않게)
    for row in plan.parts:
        errors += _write_seed_part(tx, row)
    if errors:
        raise SeedError(errors)
    _reserve_seed_part_nos(tx, seqs)
    return len(plan.parts)


def _write_seed_part(tx: ManagedTransaction, row: PartRow) -> list[str]:
    """시드 품목 하나를 쓰고 문제 목록을 돌려준다. 출처가 seed가 아닌 기존 :Part(D7)에는 값·연결을 더 쓰지 않는다."""
    record = tx.run(product_queries.UPSERT_PART, part_no=row.part_no, class_code=row.class_code, values=row.values,
                    blocking_key=row.blocking_key, review_id=None, origin=ORIGIN_SEED).single()
    if record is None:
        return [f"{row.part_no}: Neo4j에 클래스 {row.class_code}가 없다(ontology sync 먼저)"]
    problem = _seed_origin_problem(row.part_no, record["record_origin"])
    if problem is not None:
        return [problem]
    errors = []
    linked = tx.run(product_queries.RELINK_CONCEPT_VALUES, part_no=row.part_no, concepts=row.concepts,
                    concept_props=row.concept_props).single()["linked"]
    if linked != len(row.concepts):
        errors.append(f"{row.part_no}: Neo4j에 없는 개념을 가리킨다({row.concepts})")
    for sp in row.supplier_parts:
        taken = tx.run(product_queries.LINK_SUPPLIER_PART, part_no=row.part_no, source=SEED_SOURCE,
                       review_id=None, **sp).single()["taken"]
        if taken:
            errors.append(f"{row.part_no}: 협력사 품번 {sp['supplier_part_no']}이(가) 이미 {taken}에 연결돼 있다")
    return errors


def _seed_origin_problem(part_no: str, record_origin: str | None) -> str | None:
    """UPSERT_PART가 돌려준 출처가 seed가 아니면 그 이유(D7). 검토 건·들여온 품목을 시드 값으로 덮어쓰지 않는다.
    출처가 없으면 이전 전 데이터라 추정하지 않고 migrate parts를 안내한다. 비교는 Python에서 한다(D4, None도 걸린다)."""
    if record_origin == ORIGIN_SEED:
        return None
    if record_origin is None:
        return (f"{part_no}: 이미 있는 :Part에 출처 기록(record_origin)이 없다(이전 전 데이터). "
                f"`{MIGRATE_PARTS}`를 먼저 실행한다")
    return f"{part_no}: 출처가 {record_origin}인 품목이 이미 있다(시드 값으로 덮어쓰지 않는다)"


def _reserve_seed_part_nos(tx: ManagedTransaction, seqs: dict[str, int]) -> None:
    """T0: 현재 형식의 시드 품번마다 origin=seed, review_id=null인 used 예약을 MERGE하고 순번을 그 다음으로 올린다.
    같은 번호를 검토 건이 이미 예약했으면(시드와 발급 번호의 충돌) 실패한다."""
    if not seqs:
        return
    check_origin(ORIGIN_SEED)
    clashes = []
    for part_no in seqs:
        record = tx.run(product_queries.MERGE_SEED_RESERVATION, part_no=part_no, origin=ORIGIN_SEED,
                        review_origin=ORIGIN_REVIEW).single()
        if record["origin"] != ORIGIN_SEED:
            clashes.append(f"{part_no}: 검토 건 {record['review_id']}이(가) 이미 예약한 번호다({record['status']})")
    if clashes:
        raise SeedError(clashes)
    tx.run(product_queries.RAISE_PART_SEQUENCE, next=max(seqs.values()) + 1).consume()


def seed_load(client: Neo4jClient, snapshot: CompiledOntology, seed_dir: Path, *, fmt: PartNoFormat) -> SeedPlan:
    """시드를 현재 스냅샷과 품번 형식으로 검사한 뒤 트랜잭션 하나로 MERGE한다(멱등). 오류가 있으면 아무것도 쓰지 않는다.
    fmt는 부르는 쪽이 넘긴다(운영은 settings.part_no.to_format())."""
    plan = plan_seed(snapshot, seed_dir)
    client.schema(ddl.ALL)
    kept = client.read(lambda tx: {r["code"]: r["name"] for r in tx.run(product_queries.SUPPLIER_NAMES,
                                                                      codes=sorted(plan.suppliers))})
    client.write(_write_seed, plan=plan, fmt=fmt)
    # 협력사 이름은 이미 있으면 덮어쓰지 않는다(registry supplier add로 만든 이름을 지킨다). yaml과 다르면 알린다
    for code, name in sorted(plan.suppliers.items()):
        if kept.get(code) is not None and kept[code] != name:
            warning = f"협력사 {code}의 이름은 Neo4j의 {kept[code]!r}을(를) 유지한다(suppliers.yaml은 {name!r}, 덮어쓰지 않는다)"
            log.warning(warning)
            plan.warnings.append(warning)
    return plan
