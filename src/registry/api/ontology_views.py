"""온톨로지 버전 열람의 화면 모델 변환(CR-007 4.8절, A-29~A-32). 순수 함수이고 판정은 diff.py·compare.py가 한다.

카탈로그·비교 서비스·저장소는 인자로 받는다(상태는 조립된 객체가 갖는다, V2). 쓰기와 체크포인터가 없다(V19·V21).
예외(VersionNotFound·SnapshotUnreadable·SnapshotBusy·ComparisonBusy)는 그대로 올려 보내고 라우트가 오류 응답으로 바꾼다.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable, Iterable, Sequence
from typing import Any

from registry.contracts import (
    OntologyChangeView, OntologyCounts, OntologyDiffSectionCount, OntologyDiffView, OntologySchemaView,
    OntologyVersionPage, OntologyVersionSummary, OntologyVersionView, SchemaClassView, SchemaConceptView,
    SchemaEffectivePropertyView, SchemaEntityView, SchemaKeyPropertyView, SchemaPropertyView, SchemaRelationAttributeView,
    SchemaRelationPairView, SchemaRelationView, SchemaRuleView, SchemaTermTargetView, SchemaTermView, SchemaUnitView,
    VersionProposalRef,
)
from registry.ontology.catalog import SLICE_BOUND, SnapshotUnreadable, VersionMeta, VersionNotFound
from registry.ontology.compare import OntologyVersionDeps, introduced
from registry.ontology.compile import COMPILER_VERSION
from registry.ontology.compiled import CompiledOntology, CompiledRelation
from registry.ontology.diff import Change, bump_of, bump_sufficient, codes_of, version_key
from registry.proposals.records import ProposalRecord
from registry.stores.ops_repo import OpsRepo

log = logging.getLogger(__name__)

VersionKey = tuple[int, int, int]


def canonical_json(value: Any) -> str:
    """정규 JSON(V10). 키 정렬, 원문 문자 그대로, 공백 없음."""
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def version_summary(meta: VersionMeta) -> OntologyVersionSummary:
    return OntologyVersionSummary(
        version=meta.version, hash=meta.hash, current=meta.current, applied_at=meta.applied_at,
        applied_by=meta.applied_by, git_commit=meta.git_commit, git_dirty=meta.git_dirty,
        compiler_version=meta.compiler_version, previous_version=meta.previous_version)


def version_page(deps: OntologyVersionDeps, page: int, size: int) -> OntologyVersionPage:
    """A-29. 오프셋은 SLICE_BOUND로 자르므로 아주 큰 page는 오류 없이 빈 items다(V17)."""
    rows, total = deps.catalog.page(min((page - 1) * size, SLICE_BOUND), size)
    return OntologyVersionPage(items=[version_summary(m) for m in rows], total=total, page=page, size=size)


def counts(snapshot: CompiledOntology) -> OntologyCounts:
    return OntologyCounts(
        classes=len(snapshot.classes), leaf_classes=sum(1 for c in snapshot.classes.values() if c.leaf),
        properties=len(snapshot.properties), concepts=len(snapshot.concepts), schemes=len(codes_of(snapshot).schemes),
        units=len(snapshot.units), rules=len(snapshot.rules), terms=len(snapshot.terms))


# ---------------------------------------------------------------- 제안 연결(V13)


def _applied_key(record: ProposalRecord) -> VersionKey | None:
    """기록 버전의 semver 키. semver가 아니면(또는 없으면) 경고 로그를 남기고 None(그 행은 건너뛴다, 500이 나지 않게)."""
    try:
        return version_key(record.applied_version or "")
    except ValueError:
        log.warning("제안 %s의 applied_version %r이 semver가 아니어서 버전 연결에서 건너뛴다",
                    record.proposal_id, record.applied_version)
        return None


def proposal_refs(records: Iterable[ProposalRecord], ops: OpsRepo, *, in_range: Callable[[str, VersionKey], bool],
                  target: CompiledOntology | None, base: CompiledOntology | None,
                  base_readable: bool = True) -> list[VersionProposalRef]:
    """applied 행 중 기록 버전이 범위 안(in_range)이거나 introduced가 참인 것. proposal_id순.

    target은 상세의 그 버전(비교의 위 버전) 스냅샷이고 None이면 읽지 못한 것이다. base는 이전(아래) 버전 스냅샷이고
    None이면 기준이 없다는 뜻이다. 기준이 있는데 읽지 못했으면 base_readable=False. 읽지 못한 쪽이 있으면 introduced는
    None이다. review_no는 documents_by_ids 한 번으로 일괄 조회한다(검토 건이 없으면 None).
    """
    picked: list[tuple[ProposalRecord, bool | None]] = []
    for record in records:
        if record.status != "applied":
            continue
        key = _applied_key(record)
        if key is None:
            continue
        found = None if target is None or not base_readable else introduced(record.new_codes, target, base)
        if in_range(record.applied_version or "", key) or found is True:
            picked.append((record, found))
    docs = ops.documents_by_ids(sorted({r.doc_id for r, _ in picked}))
    review_nos = {d["review_id"]: d["review_no"] for d in docs}
    return [VersionProposalRef(
        proposal_id=r.proposal_id, review_id=r.review_id, review_no=review_nos.get(r.review_id),
        target_class=r.target_class, new_codes=list(r.new_codes), decided_by=r.decided_by,
        applied_version=r.applied_version or "", introduced=found,
    ) for r, found in sorted(picked, key=lambda item: item[0].proposal_id)]


def _previous_snapshot(deps: OntologyVersionDeps, meta: VersionMeta) -> tuple[CompiledOntology | None, bool]:
    """(이전 버전 스냅샷, 읽었는가). 이전 버전이 없으면 (None, True). 읽을 수 없거나 그사이 사라졌으면 (None, False).
    대기 시한(SnapshotBusy)은 그대로 올린다(503)."""
    if meta.previous_version is None:
        return None, True
    previous = deps.catalog.get(meta.previous_version)
    if previous is None:
        return None, False
    try:
        return deps.catalog.snapshot(previous), True
    except (SnapshotUnreadable, VersionNotFound) as exc:
        log.warning("이전 버전 %s의 스냅샷을 읽지 못해 제안의 introduced를 정하지 않는다: %s", previous.version, exc)
        return None, False


def version_view(deps: OntologyVersionDeps, meta: VersionMeta, proposals: Sequence[ProposalRecord],
                 ops: OpsRepo) -> OntologyVersionView:
    """A-30. 스냅샷을 읽을 수 없으면 counts=None·snapshot_problem(200). 그사이 사라짐(VersionNotFound)은 그대로 올린다."""
    try:
        snapshot: CompiledOntology | None = deps.catalog.snapshot(meta)
        problem = None
    except SnapshotUnreadable as exc:
        log.warning("온톨로지 버전 %s의 스냅샷을 읽을 수 없다(%s): %s", meta.version, exc.reason, exc.detail)
        snapshot, problem = None, exc.reason
    base, base_readable = _previous_snapshot(deps, meta) if snapshot is not None else (None, False)
    refs = proposal_refs(proposals, ops, in_range=lambda text, _key: text == meta.version, target=snapshot,
                         base=base, base_readable=base_readable)
    return OntologyVersionView(summary=version_summary(meta), counts=None if snapshot is None else counts(snapshot),
                               snapshot_problem=problem, current_compiler_version=COMPILER_VERSION, proposals=refs)


# ---------------------------------------------------------------- 스키마(V14)


def _class_order(snapshot: CompiledOntology) -> list[tuple[str, int]]:
    """(코드, 깊이). 루트부터 깊이 우선, 형제는 코드순. 부모가 스냅샷에 없는 클래스도 루트로 본다(순환은 지나간 표로 끊는다)."""
    children: dict[str | None, list[str]] = {}
    for code, cls in snapshot.classes.items():
        parent = cls.parent if cls.parent in snapshot.classes else None
        children.setdefault(parent, []).append(code)
    out: list[tuple[str, int]] = []
    seen: set[str] = set()
    stack = [(code, 0) for code in sorted(children.get(None, []), reverse=True)]
    while stack:
        code, depth = stack.pop()
        if code in seen:
            continue
        seen.add(code)
        out.append((code, depth))
        stack.extend((child, depth + 1) for child in sorted(children.get(code, []), reverse=True))
    out.extend((code, 0) for code in sorted(set(snapshot.classes) - seen))  # 루트에 닿지 않는 순환(컴파일이 막는다)
    return out


def _schema_class(snapshot: CompiledOntology, code: str, depth: int) -> SchemaClassView:
    cls = snapshot.classes[code]
    return SchemaClassView(
        code=code, label=cls.label.get("ko") or code, label_en=cls.label.get("en"), parent=cls.parent, depth=depth,
        leaf=cls.leaf, family_root=cls.family_root, definition=cls.definition,
        properties=[SchemaEffectivePropertyView(prop_key=key, required=p.required, min=p.min, max=p.max,
                                                severity=dict(p.severity)) for key, p in sorted(cls.properties.items())],
        key_properties=[SchemaKeyPropertyView(prop=k.prop, blocking=k.blocking, weight=k.weight, tolerance=k.tolerance,
                                              tolerance_type=k.tolerance_type) for k in cls.key_properties],
        distinguishing=list(cls.distinguishing), own_distinguishing=list(cls.own_distinguishing),
        sibling_markers=list(cls.sibling_markers), rules=list(cls.rules), terms=list(cls.terms),
        declared_json=canonical_json(cls.declared))


def schema_view(snapshot: CompiledOntology) -> OntologySchemaView:
    """A-31. 스키마 전체. 순서는 서버가 정한다(클래스 깊이 우선, 나머지는 키순)."""
    return OntologySchemaView(
        version=snapshot.version, hash=snapshot.hash, severity_defaults=dict(snapshot.severity_defaults),
        classes=[_schema_class(snapshot, code, depth) for code, depth in _class_order(snapshot)],
        properties=[SchemaPropertyView(
            key=key, label=p.label.get("ko") or key, label_en=p.label.get("en"), datatype=p.datatype,
            canonical_unit=p.canonical_unit, assume_unit=p.assume_unit, scheme=p.scheme, pattern=p.pattern,
            value_patterns_json=canonical_json(p.value_patterns), terms=list(p.terms),
        ) for key, p in sorted(snapshot.properties.items())],
        concepts=[SchemaConceptView(code=code, scheme=c.scheme, pref_label=c.pref_label, broader=c.broader,
                                    selectable=c.selectable, is_none=c.is_none, terms=list(c.terms))
                  for code, c in sorted(snapshot.concepts.items(), key=lambda item: (item[1].scheme, item[0]))],
        rules=[SchemaRuleView(rule_id=rid, type=r.type, applies_to=r.applies_to, severity=r.severity, message=r.message,
                              spec_json=canonical_json(r.spec)) for rid, r in sorted(snapshot.rules.items())],
        units=[SchemaUnitView(key=key, unit=u.unit, dimension=u.dimension, canonical_unit=u.canonical_unit,
                              factor=u.factor) for key, u in sorted(snapshot.units.items())],
        terms=[SchemaTermView(norm=norm, text=t.text,
                              targets=[SchemaTermTargetView(type=x.type, code=x.code) for x in t.targets])
               for norm, t in sorted(snapshot.terms.items())],
        relations=[_schema_relation(code, r) for code, r in sorted(snapshot.relations.items())],
        entities=[SchemaEntityView(code=code, label=e.label.get("ko") or code, label_en=e.label.get("en"),
                                   definition=e.definition) for code, e in sorted(snapshot.entities.items())],
    )


def _schema_relation(code: str, rel: CompiledRelation) -> SchemaRelationView:
    return SchemaRelationView(
        code=code, label=rel.label.get("ko") or code, label_en=rel.label.get("en"), definition=rel.definition,
        kind=rel.kind, symmetric=rel.symmetric, terms=list(rel.terms),
        pairs=[SchemaRelationPairView(from_class=p.from_class, to_class=p.to_class, match=list(p.match),
                                      prefer=list(p.prefer)) for p in rel.pairs],
        attributes=[SchemaRelationAttributeView(prop=key, required=a.required, min=a.min, min_exclusive=a.min_exclusive,
                                                max=a.max) for key, a in sorted(rel.attributes.items())])


# ---------------------------------------------------------------- 비교(V8~V12·V24)


def change_view(change: Change) -> OntologyChangeView:
    """None은 '그쪽에 없음', "null"은 JSON null(V10)."""
    return OntologyChangeView(
        section=change.section, code=change.code, field=change.field, kind=change.kind,  # type: ignore[arg-type]
        level=change.level, target=change.target,  # type: ignore[arg-type]
        before_json=canonical_json(change.before) if change.before_present else None,
        after_json=canonical_json(change.after) if change.after_present else None)


def diff_view(deps: OntologyVersionDeps, base_meta: VersionMeta, target_meta: VersionMeta,
              proposals: Sequence[ProposalRecord], ops: OpsRepo) -> OntologyDiffView:
    """A-32. 스냅샷 base → target 순서로 읽고(먼저 실패한 쪽이 409), 결과 캐시·세마포어는 comparer가 맡는다.
    올림 셋·content_equal·compiler_mismatch·제안은 요청마다 붙인다. 제안 구간은 (아래, 위]이다."""
    base = deps.catalog.snapshot(base_meta)
    target = deps.catalog.snapshot(target_meta)
    result = deps.comparer.compare(base, target)
    content_equal = base_meta.hash == target_meta.hash
    actual = bump_of(base_meta.version, target_meta.version)
    (lo_key, lo), (hi_key, hi) = sorted([(version_key(base_meta.version), base), (version_key(target_meta.version), target)],
                                        key=lambda item: item[0])
    # 같은 버전이면 구간이 비고, 기준과 대상이 같아 introduced도 거짓이라 제안이 없다
    refs = proposal_refs(proposals, ops, in_range=lambda _text, key: lo_key < key <= hi_key, target=hi, base=lo)
    return OntologyDiffView(
        base=version_summary(base_meta), target=version_summary(target_meta), content_equal=content_equal,
        required_bump=result.required_bump, actual_bump=actual,
        bump_sufficient=bump_sufficient(result.required_bump, actual, same_hash=content_equal),
        compiler_mismatch=base_meta.compiler_version != target_meta.compiler_version,
        total_changes=result.total_changes, truncated=result.truncated,
        sections=[OntologyDiffSectionCount(section=s, added=a, removed=r, changed=c)  # type: ignore[arg-type]
                  for s, a, r, c in result.sections],
        changes=[change_view(c) for c in result.changes], proposals=refs)
