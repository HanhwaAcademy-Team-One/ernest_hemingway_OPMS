"""챗봇 시험용 읽기 통로 대역(PRD-chatbot 11절). ChatReadSource를 계약 모델 인스턴스로 구현한 메모리 구현이다.

- 생성자는 키워드만 받는다: 값이 없으면 빈 상태(못 찾으면 None, 목록은 빈 쪽)다.
- fail_with를 주면 읽기 메서드가 그 ChatSourceError를 올린다(fail_on으로 특정 메서드만 실패시킬 수 있다).
- 호출은 calls에 (메서드 이름, 인자)로 기록된다. 쓰기 메서드가 없음은 public_methods()로 확인한다.
- 여러 시험(스킬·서비스·API)이 함께 쓴다. 이 파일의 인터페이스를 바꾸면 쓰는 쪽 시험을 같이 본다.
- demo_source()는 contract_examples의 계약 예시로 채운 기본 대역이다.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Collection, Mapping, Sequence
from datetime import datetime, timezone, tzinfo
from zoneinfo import ZoneInfo
from typing import Any, TypeVar

from registry.chat.activity_types import ReviewActionItem, ReviewActionPage
from registry.chat.errors import ChatSourceError
from registry.chat.period import parse_utc
from registry.chat.source import PartValueCounts, SupplierPartCount, SupplyPage, SupplyRow, ValueCount
from registry.chat.skills.base import SkillContext, SkillResult
from registry.chat.skills.registry import SkillRegistry
from registry.contract_examples import examples
from registry.contracts import (
    QUEUE_TAB_GROUPS, ClassNode, DocumentPage, DocumentView, DraftView, OntologyProposalPage, OntologyProposalSummary, OntologySchemaView,
    OntologyVersionPage, OntologyVersionSummary, OntologyVersionView, PartPage, PartSearchCriterionIn, PartSearchIn, PartSearchPage,
    PartSummary, PartView, ReviewHistoryView, ReviewQueuePage, ReviewQueueQuery, SearchPropertyView, SplitProposalView,
)

T = TypeVar("T")
DEFAULT_PROPOSAL_STATUSES = frozenset({"draft", "invalid", "accepted", "declined"})  # statuses를 주지 않을 때의 기본(A-33과 같다)
WRITE_PREFIXES = ("create", "update", "delete", "write", "save", "set_", "approve", "reject", "upload", "confirm", "apply", "sync")


def example(name: str) -> Any:
    """contract_examples의 예시를 계약 모델 인스턴스로 읽는다. 예: example("DraftView.spec03_pending")."""
    model, data = examples()[name]
    return model.model_validate(data)


def _page(items: Sequence[T], page: int, size: int) -> tuple[list[T], int]:
    start = (page - 1) * size
    return list(items[start:start + size]), len(items)


def _descendants(nodes: Sequence[ClassNode], code: str) -> set[str]:
    """code와 그 하위 클래스 코드 전부."""
    def collect(node: ClassNode) -> set[str]:
        return {node.code}.union(*(collect(c) for c in node.children))

    def find(items: Sequence[ClassNode]) -> set[str]:
        for node in items:
            if node.code == code:
                return collect(node)
            found = find(node.children)
            if found:
                return found
        return set()

    return find(nodes)


class FakeChatReadSource:
    """ChatReadSource의 메모리 대역."""

    def __init__(
        self, *,
        review_queue: ReviewQueuePage | None = None,
        queue_items: Sequence[DocumentView] | None = None,
        review_details: Mapping[str, DraftView] | None = None,
        documents: Mapping[str, DocumentView] | None = None,
        splits: Mapping[str, SplitProposalView] | None = None,
        histories: Mapping[str, ReviewHistoryView] | None = None,
        status_counts: Mapping[str, Mapping[str, int]] | None = None,
        unclassified_status_counts: Mapping[str, int] | None = None,
        parts: Sequence[PartSummary] | None = None,
        part_views: Mapping[str, PartView] | None = None,
        classes: Sequence[ClassNode] | None = None,
        versions: Sequence[OntologyVersionSummary] | None = None,
        version_views: Mapping[str, OntologyVersionView] | None = None,
        schemas: Mapping[str, OntologySchemaView] | None = None,
        proposals: Sequence[OntologyProposalSummary] | None = None,
        search_properties: Mapping[str, Sequence[SearchPropertyView]] | None = None,
        search_page: PartSearchPage | Callable[[PartSearchIn], PartSearchPage] | None = None,
        value_counts: PartValueCounts | Callable[[str, str, Sequence[PartSearchCriterionIn]], PartValueCounts] | None = None,
        created_parts: Mapping[str, Sequence[str]] | None = None,
        supplier_counts: Sequence[SupplierPartCount] | None = None,
        supply_rows: Sequence[SupplyRow] | None = None,
        ambiguous_refs: Collection[str] = (),
        fail_with: ChatSourceError | None = None,
        fail_on: Collection[str] | None = None,
    ) -> None:
        self.review_queue_page = review_queue
        self.queue_items = None if queue_items is None else list(queue_items)  # 주면 tab·group·쪽을 적용해 돌려준다(클래스는 적용하지 않는다)
        self.review_details = dict(review_details or {})
        self.document_views = dict(documents or {})
        self.split_views = dict(splits or {})
        self.history_views = dict(histories or {})
        self.status_count_map = {k: dict(v) for k, v in (status_counts or {}).items()}  # 클래스 코드 → 상태별 건수(하위 클래스는 시험이 미리 합쳐 둔다)
        self.unclassified_counts = dict(unclassified_status_counts or {})
        self.part_summaries = list(parts or [])
        self.part_view_map = dict(part_views or {})
        self.class_nodes = list(classes or [])
        self.version_summaries = list(versions or [])
        self.version_view_map = dict(version_views or {})
        self.schema_map = dict(schemas or {})
        self.proposal_summaries = list(proposals or [])
        self.property_map = {k: list(v) for k, v in (search_properties or {}).items()}
        self.search_page = search_page
        self.value_counts = value_counts  # 주지 않으면 part_view_map·class_nodes로 센다(같음 조건만 맞춘다)
        self.created_parts = None if created_parts is None else {k: list(v) for k, v in created_parts.items()}
        self.supplier_count_rows = list(supplier_counts or [])
        self.supply_rows = list(supply_rows or [])  # (협력사, 부품) 단가. supplies가 협력사 코드·품번순으로 거르고 쪽으로 자른다
        self.ambiguous_refs = set(ambiguous_refs)
        self.fail_with = fail_with
        self.fail_on = None if fail_on is None else set(fail_on)
        self.calls: list[tuple[str, dict[str, Any]]] = []

    # ---------------------------------------------------------------- 기록·실패 주입

    def _enter(self, name: str, **args: Any) -> None:
        self.calls.append((name, args))
        if self.fail_with is not None and (self.fail_on is None or name in self.fail_on):
            raise self.fail_with

    def called(self, name: str) -> list[dict[str, Any]]:
        return [args for method, args in self.calls if method == name]

    @classmethod
    def public_methods(cls) -> set[str]:
        return {n for n in dir(cls) if not n.startswith("_") and callable(getattr(cls, n))}

    # ---------------------------------------------------------------- 번호 해석

    def _resolve(self, name: str, ref: str, pairs: Mapping[str, str]) -> str | None:
        self._enter(name, ref=ref)
        if ref in self.ambiguous_refs:
            raise ChatSourceError("AMBIGUOUS_DISPLAY_NO", "같은 표시 번호가 여러 건입니다. 전체 식별자로 지정해 주세요")
        if ref in pairs.values():
            return ref
        return pairs.get(ref)

    def resolve_review(self, ref: str) -> str | None:
        return self._resolve("resolve_review", ref, {d.review_no: d.review_id for d in self.review_details.values()})

    def resolve_document(self, ref: str) -> str | None:
        return self._resolve("resolve_document", ref, {d.doc_no: d.doc_id for d in self.document_views.values()})

    # ---------------------------------------------------------------- 진행 현황

    def review_queue(self, query: ReviewQueueQuery) -> ReviewQueuePage:
        self._enter("review_queue", query=query)
        if self.queue_items is not None:
            return self._queue_page(query)
        if self.review_queue_page is None:
            raise ChatSourceError("SOURCE_UNAVAILABLE", "조회 대상을 읽지 못했습니다")
        return self.review_queue_page

    def _queue_page(self, query: ReviewQueueQuery) -> ReviewQueuePage:
        """queue_items에서 tab·group을 적용하고 쪽으로 자른다. 집계는 예시의 값에 전체 건수만 맞춘다."""
        assert self.queue_items is not None
        groups = QUEUE_TAB_GROUPS[query.tab] if query.group is None else {query.group}
        rows = [d for d in self.queue_items if d.review_reasons is not None and d.review_reasons.group in groups
                or (query.tab == "all" and query.group is None and d.review_reasons is None)]
        items, total = _page(rows, query.page, query.size)
        counts = example("ReviewQueuePage.example").counts.model_copy(update={"total": len(self.queue_items)})
        return ReviewQueuePage(items=items, total=total, page=query.page, size=query.size, counts=counts)

    def review_detail(self, review_id: str) -> DraftView | None:
        self._enter("review_detail", review_id=review_id)
        return self.review_details.get(review_id)

    def documents(self, *, status: str | None, plan_state: str | None, page: int, size: int) -> DocumentPage:
        self._enter("documents", status=status, plan_state=plan_state, page=page, size=size)
        rows = [d for d in self.document_views.values()
                if (status is None or d.status == status) and (plan_state is None or d.plan_state == plan_state)]
        items, total = _page(rows, page, size)
        return DocumentPage(items=items, total=total, page=page, size=size)

    def document(self, doc_id: str) -> DocumentView | None:
        self._enter("document", doc_id=doc_id)
        return self.document_views.get(doc_id)

    def review_history(self, review_id: str) -> ReviewHistoryView | None:
        self._enter("review_history", review_id=review_id)
        return self.history_views.get(review_id)

    def review_actions(self, *, since: datetime | None, until: datetime | None, reviewers: Sequence[str] | None,
                       action: str | None, outcome: str | None, page: int, size: int, scan_limit: int) -> ReviewActionPage:
        """histories의 항목 전부를 결정 이력으로 본다(서버처럼 최신 결정부터). outcome 조건은 최신 scan_limit건 안에서만 가린다."""
        self._enter("review_actions", since=since, until=until, reviewers=None if reviewers is None else list(reviewers),
                    action=action, outcome=outcome, page=page, size=size, scan_limit=scan_limit)
        items = [ReviewActionItem(review_id=h.review_id, review_no=h.review_no, entry=e)
                 for h in self.history_views.values() for e in h.entries]
        items.sort(key=lambda i: i.entry.decided_at, reverse=True)

        def inside(item: ReviewActionItem) -> bool:
            moment = parse_utc(item.entry.decided_at)
            return (moment is not None and (since is None or moment >= since) and (until is None or moment < until)
                    and (reviewers is None or item.entry.reviewer in reviewers) and (action is None or item.entry.action == action))

        items = [i for i in items if inside(i)]
        complete, scanned = True, len(items)
        if outcome is not None:
            window = items[:scan_limit]
            complete, scanned = len(items) <= scan_limit, len(window)
            items = [i for i in window if i.entry.outcome == outcome]
        by_action: dict[str, int] = {}
        by_reviewer: dict[str, int] = {}
        for i in items:
            by_action[i.entry.action] = by_action.get(i.entry.action, 0) + 1
            by_reviewer[i.entry.reviewer] = by_reviewer.get(i.entry.reviewer, 0) + 1
        shown, total = _page(items, page, size)
        return ReviewActionPage(items=shown, total=total, page=page, size=size, complete=complete, scanned=scanned,
                                reviews=len({i.review_id for i in items}), by_action=by_action, by_reviewer=by_reviewer)

    def review_action_reviewers(self, *, limit: int) -> list[str]:
        self._enter("review_action_reviewers", limit=limit)
        return sorted({e.reviewer for h in self.history_views.values() for e in h.entries})[:limit]

    def document_status_counts(self, *, class_code: str | None, unclassified: bool = False) -> dict[str, int]:
        self._enter("document_status_counts", class_code=class_code, unclassified=unclassified)
        if unclassified:
            return dict(self.unclassified_counts)
        if class_code is not None:
            return dict(self.status_count_map.get(class_code, {}))
        total: dict[str, int] = {}
        for counts in [*self.status_count_map.values(), self.unclassified_counts]:
            for status, n in counts.items():
                total[status] = total.get(status, 0) + n
        return total

    def split(self, doc_id: str) -> SplitProposalView | None:
        self._enter("split", doc_id=doc_id)
        return self.split_views.get(doc_id)

    # ---------------------------------------------------------------- 등록 부품

    def parts(self, *, q: str | None, class_code: str | None, page: int, size: int) -> PartPage:
        self._enter("parts", q=q, class_code=class_code, page=page, size=size)
        codes = _descendants(self.class_nodes, class_code) if class_code else None
        rows = [p for p in self.part_summaries
                if (codes is None or p.class_code in codes) and (not q or q.casefold() in f"{p.part_no} {p.label}".casefold())]
        items, total = _page(rows, page, size)
        return PartPage(items=items, total=total, page=page, size=size)

    def part(self, part_no: str) -> PartView | None:
        self._enter("part", part_no=part_no)
        return self.part_view_map.get(part_no)

    def search_parts(self, body: PartSearchIn) -> PartSearchPage:
        self._enter("search_parts", body=body)
        if self.search_page is None:
            raise ChatSourceError("SOURCE_UNAVAILABLE", "조회 대상을 읽지 못했습니다")
        return self.search_page(body) if callable(self.search_page) else self.search_page

    def part_value_counts(self, class_code: str, prop_key: str, criteria: Sequence[PartSearchCriterionIn]) -> PartValueCounts:
        self._enter("part_value_counts", class_code=class_code, prop_key=prop_key, criteria=list(criteria))
        if self.value_counts is not None:
            return self.value_counts(class_code, prop_key, criteria) if callable(self.value_counts) else self.value_counts
        codes = _descendants(self.class_nodes, class_code)
        counts: dict[Any, int] = {}
        for view in self.part_view_map.values():
            values = {v.prop_key: v.value for v in view.values}
            if view.class_code in codes and all(str(values.get(c.prop_key)) == c.value for c in criteria):  # type: ignore[union-attr]
                counts[values.get(prop_key)] = counts.get(values.get(prop_key), 0) + 1
        ordered = sorted(counts.items(), key=lambda item: (-item[1], item[0] is None, str(item[0])))
        return PartValueCounts(class_code=class_code, prop_key=prop_key, counts=tuple(ValueCount(value=v, count=n) for v, n in ordered),
                               total=sum(counts.values()))

    def parts_batch(self, part_nos: Sequence[str]) -> dict[str, PartView]:
        self._enter("parts_batch", part_nos=list(part_nos))
        return {no: self.part_view_map[no] for no in dict.fromkeys(part_nos) if no in self.part_view_map}

    def review_created_parts(self, review_id: str) -> list[str] | None:
        self._enter("review_created_parts", review_id=review_id)
        if self.created_parts is not None and review_id in self.created_parts:
            return list(self.created_parts[review_id])
        derived = sorted(no for no, v in self.part_view_map.items() if v.created_by_review == review_id)
        return derived if derived or review_id in self.review_details else None

    def supplier_part_counts(self) -> list[SupplierPartCount]:
        self._enter("supplier_part_counts")
        return list(self.supplier_count_rows)

    def supplies(self, *, supplier: str | None, part_no: str | None, page: int, size: int) -> SupplyPage:
        self._enter("supplies", supplier=supplier, part_no=part_no, page=page, size=size)
        rows = sorted((r for r in self.supply_rows if (supplier is None or r.supplier == supplier) and (part_no is None or r.part_no == part_no)),
                      key=lambda r: (r.supplier, r.part_no))
        items, total = _page(rows, page, size)
        return SupplyPage(items=tuple(items), total=total, page=page, size=size)

    def search_properties(self, class_code: str) -> list[SearchPropertyView] | None:
        self._enter("search_properties", class_code=class_code)
        found = self.property_map.get(class_code)
        return None if found is None else list(found)

    def classes(self) -> list[ClassNode]:
        self._enter("classes")
        return list(self.class_nodes)

    # ---------------------------------------------------------------- 온톨로지

    def ontology_versions(self, *, page: int, size: int) -> OntologyVersionPage:
        self._enter("ontology_versions", page=page, size=size)
        items, total = _page(self.version_summaries, page, size)
        return OntologyVersionPage(items=items, total=total, page=page, size=size)

    def ontology_version(self, version: str) -> OntologyVersionView | None:
        self._enter("ontology_version", version=version)
        return self.version_view_map.get(version)

    def ontology_schema(self, version: str | None) -> OntologySchemaView | None:
        self._enter("ontology_schema", version=version)
        if version is not None:
            return self.schema_map.get(version)
        current = next((v.version for v in self.version_summaries if v.current), None)
        return self.schema_map.get(current) or next(iter(self.schema_map.values()), None)

    def ontology_proposals(self, *, statuses: list[str] | None, page: int, size: int) -> OntologyProposalPage:
        self._enter("ontology_proposals", statuses=statuses, page=page, size=size)
        wanted = set(statuses) if statuses else DEFAULT_PROPOSAL_STATUSES
        items, total = _page([p for p in self.proposal_summaries if p.status in wanted], page, size)
        return OntologyProposalPage(items=items, total=total, page=page, size=size)


def demo_source(**overrides: Any) -> FakeChatReadSource:
    """계약 예시로 채운 기본 대역. 키워드로 일부 값을 바꾼다."""
    draft: DraftView = example("DraftView.spec03_pending")
    queue_doc: DocumentView = example("DocumentView.spec03_in_review")
    multi: DocumentView = example("DocumentView.multi_candidate")
    split: SplitProposalView = example("SplitProposalView.spec09_table_rows")
    history: ReviewHistoryView = example("ReviewHistoryView.registered")
    part: PartView = example("PartView.p00000000001")
    versions: list[OntologyVersionSummary] = example("OntologyVersionPage.two_versions").items
    schema: OntologySchemaView = example("OntologySchemaView.small")
    proposals: list[OntologyProposalSummary] = example("OntologyProposalPage.default").items
    search: PartSearchPage = example("PartSearchPage.bolt_m8_stainless")
    summaries = [PartSummary(**h.model_dump(include=set(PartSummary.model_fields))) for h in search.items]
    base: dict[str, Any] = dict(
        review_queue=example("ReviewQueuePage.example"),
        review_details={draft.review_id: draft},
        documents={queue_doc.doc_id: queue_doc, multi.doc_id: multi},
        splits={split.doc_id: split},
        histories={history.review_id: history},
        parts=summaries,
        part_views={part.part_no: part},
        classes=[example("ClassNode.tree")],
        versions=versions,
        version_views={"0.4.0": example("OntologyVersionView.v0_4_0")},
        schemas={schema.version: schema},
        proposals=proposals,
        search_properties={"HexBolt": [example("SearchPropertyView.bolt")], "Bolt": [example("SearchPropertyView.bolt")]},
        search_page=search,
        supplier_counts=[SupplierPartCount(supplier="ACME", name="에이스볼트", supplier_part_count=2, part_count=2),
                         SupplierPartCount(supplier="NOVA", name="노바파스너", supplier_part_count=1, part_count=1)],
        supply_rows=[SupplyRow(supplier="ACME", part_no="P-00000000001", unit_price="1200", currency="KRW"),  # 통화가 섞인 단가(supplier_prices 시험)
                     SupplyRow(supplier="NOVA", part_no="P-00000000001", unit_price="0.9", currency="USD")],
    )
    return FakeChatReadSource(**{**base, **overrides})


# ---------------------------------------------------------------- 스킬 시험 도우미

NOW = datetime(2026, 11, 10, 9, 0, tzinfo=timezone.utc)
DISPLAY_NO_PREFIXES = ("rv-", "doc-")  # 표시 번호. 참조값·링크 id에 나오면 안 된다(원칙 13)


SEOUL = ZoneInfo("Asia/Seoul")  # chat_settings.yaml의 timezone과 같다(설정 시험이 맞춰 본다). NOW는 서울 11-10 18:00이다


def skill_ctx(source: Any = None, *, max_rows: int = 20, environment: str = "development",
              filter_scan_rows: int | None = 400, tz: tzinfo = SEOUL, preview_rows: int | None = 5, preview_facts: int | None = 4,
              history_scan_reviews: int | None = 1000, compare_max_parts: int | None = 6, batch_max_parts: int | None = 20, extreme_max_limit: int | None = 10,
              mates_scan_parts: int | None = 100, mates_max_shown: int | None = 10,
              mates_overview_specs: int | None = 3, mates_overview_items: int | None = 3, supplier_names: bool = True, now: datetime = NOW) -> SkillContext:
    """스킬 실행 환경. 시계는 NOW로 고정한다(now로 바꿀 수 있다). filter_scan_rows·시간대·미리 보기 수·history_scan_reviews·compare_max_parts·batch_max_parts·extreme_max_limit는 chat_settings.yaml의 값과 같게 둔다(설정 시험이 맞춰 본다)."""
    return SkillContext(source=source if source is not None else FakeChatReadSource(), environment=environment,  # type: ignore[arg-type]
                        max_rows=max_rows, now=lambda: now, filter_scan_rows=filter_scan_rows, timezone=tz,
                        preview_rows=preview_rows, preview_facts=preview_facts, history_scan_reviews=history_scan_reviews,
                        compare_max_parts=compare_max_parts, batch_max_parts=batch_max_parts,
                        extreme_max_limit=extreme_max_limit, mates_scan_parts=mates_scan_parts, mates_max_shown=mates_max_shown,
                        mates_overview_specs=mates_overview_specs, mates_overview_items=mates_overview_items,
                        supplier_names=supplier_names)


def run_skill(registry: SkillRegistry, skill_id: str, args: Mapping[str, Any], ctx: SkillContext) -> SkillResult:
    """등록부를 거쳐 실행한다(인자 검증·행 수 자르기 포함)."""
    return registry.run(skill_id, json.dumps(dict(args), ensure_ascii=False), ctx)


def cell_source_ids(result: SkillResult) -> set[str]:
    ids = {i for f in result.facts for i in f.value.source_ids}
    ids.update(i for t in result.tables for row in t.rows for c in row.values() for i in c.source_ids)
    return ids


def all_values(result: SkillResult) -> list[Any]:
    """결과에 나가는 모든 값(사실·표 셀·이유·링크 이름·참조값). 어떤 문자열이 새는지 볼 때 쓴다."""
    out: list[Any] = [f.value.value for f in result.facts] + [f.label for f in result.facts]
    out += [c.value for t in result.tables for row in t.rows for c in row.values()]
    out += [t.title for t in result.tables] + [c for t in result.tables for c in t.columns]
    out += [result.reason] + [link.label for link in result.links] + [r.value for r in result.references]
    return out


def check_result(result: SkillResult) -> None:
    """모든 스킬 결과가 지키는 모양: 셀 출처가 sources에 있고, 표 행 키가 columns와 같고, source_id 규칙을 따르고, 표시 번호가 키로 새지 않는다."""
    known = {s.source_id for s in result.sources}
    assert cell_source_ids(result) <= known, f"sources에 없는 source_id: {cell_source_ids(result) - known}"
    for s in result.sources:
        assert s.source_id == f"{s.kind}:{s.reference}"
    for table in result.tables:
        assert all(set(row) == set(table.columns) for row in table.rows)
    keys = [r.value for r in result.references] + [link.target.id for link in result.links if link.target.id]
    assert not [k for k in keys if k.startswith(DISPLAY_NO_PREFIXES)], f"표시 번호가 참조·링크에 샜다: {keys}"
