"""part_mates 시험이 쓰는 세계(KAN-130 S7): 실제 짝 규칙(tests/fixtures/ontology를 컴파일한 스키마 뷰)과 볼트·너트·와셔 등록 부품.

가짜 읽기 통로가 서버를 흉내 낸다: 같음 검색(분류와 하위 분류, 쪽 넘김)·값 분포·일괄 읽기. 판정은 스킬이 하므로 가짜는 판정하지 않는다.
"""

from __future__ import annotations

from collections.abc import Sequence
from functools import lru_cache
from typing import Any

from registry.api.ontology_views import schema_view
from registry.chat.source import PartValueCounts, ValueCount
from registry.config import PROJECT_ROOT
from registry.contracts import (
    ClassNode, OntologySchemaView, PartSearchCriterionView, PartSearchHit, PartSearchIn, PartSearchPage, PartSummary, PartValueView, PartView,
    SearchOption, SearchPropertyView,
)
from registry.ontology.compile import compile_ontology
from tests.chat_fakes import FakeChatReadSource

CREATED = "2026-10-01T09:00:00+09:00"
FIXTURE_ONTOLOGY = PROJECT_ROOT / "tests" / "fixtures" / "ontology"


@lru_cache(maxsize=1)
def fixture_view() -> OntologySchemaView:
    """0.13.0 규칙(짝·분류 특성·대체)이 든 시험 온톨로지의 스키마 뷰."""
    return schema_view(compile_ontology(FIXTURE_ONTOLOGY))


# ---------------------------------------------------------------- 부품


def val(key: str, label: str, datatype: str, value: Any, display: str | None = None, unit: str | None = None) -> PartValueView:
    return PartValueView(prop_key=key, label=label, datatype=datatype, value=value, unit=unit, display=display if display is not None else str(value))


def make_part(part_no: str, class_code: str, class_label: str, thread: str | None, pitch: float | None, *extra: PartValueView) -> PartView:
    values = []
    if thread is not None:
        values.append(val("threadSize", "나사 규격", "string", thread))
    if pitch is not None:
        values.append(val("pitch", "피치", "decimal", pitch, f"{pitch:g} mm", "mm"))
    values.extend(extra)
    return PartView(part_no=part_no, label=f"{class_label} {part_no}", class_code=class_code, class_label=class_label, path=[class_code],
                    path_labels=[class_label], values=values, supplier_parts=[], documents=[], created_at=CREATED, created_by_review=None, origin="seed")


def sus() -> PartValueView:
    return val("material", "재질", "concept", "SUS304", "SUS304")


BOLTS = [
    make_part("P-00000000001", "HexBolt", "육각볼트", "M8", 1.25, sus()),
    make_part("P-00000000002", "HexBolt", "육각볼트", "M10", 1.5),
    make_part("P-00000000003", "HexFlangeBolt", "육각플랜지볼트", "M8", 1.25),
    make_part("P-00000000004", "HexBolt", "육각볼트", "M8", 1.0),  # 가는 나사
    make_part("P-00000000005", "HexBolt", "육각볼트", "M6", None),  # 피치 값 없음
]
NUTS = [
    make_part("N-0001", "HexNut", "육각너트", "M8", 1.25),
    make_part("N-0002", "HexNut", "육각너트", "M8", 1.0),
    make_part("N-0003", "WingNut", "나비너트", "M8", 1.25),
    make_part("N-0004", "HexNut", "육각너트", "M8", None),  # 피치 값 없음
    make_part("N-0005", "HexNut", "육각너트", "M10", 1.5),
    make_part("N-0006", "HexFlangeNut", "육각플랜지너트", "M8", 1.25),
    make_part("N-0007", "HexNut", "육각너트", "M8", 1.250),  # 0.5와 0.50처럼 같은 값
]
WASHERS = [
    make_part("W-0001", "FlatWasher", "평와셔", "M8", None),
    make_part("W-0002", "ToothLockWasher", "톱니와셔", "M8", None),
    make_part("W-0003", "SpringWasher", "스프링와셔", "M10", None),
]
ALL_PARTS = [*BOLTS, *NUTS, *WASHERS]


# ---------------------------------------------------------------- 가짜 서버


def class_nodes(view: OntologySchemaView, parts: Sequence[PartView]) -> list[ClassNode]:
    """스키마 뷰의 클래스 계층에 등록 부품 수(하위 포함)를 얹은 트리."""
    children: dict[str | None, list[str]] = {}
    for cls in view.classes:
        children.setdefault(cls.parent, []).append(cls.code)
    labels = {c.code: c.label for c in view.classes}

    def build(code: str) -> ClassNode:
        kids = [build(c) for c in children.get(code, [])]
        own = sum(1 for p in parts if p.class_code == code)
        return ClassNode(code=code, label=labels[code], leaf=not kids, part_count=own + sum(k.part_count for k in kids), children=kids)

    return [build(code) for code in children.get(None, [])]


def descendants(nodes: Sequence[ClassNode], code: str) -> set[str]:
    def flat(n: ClassNode) -> set[str]:
        return {n.code}.union(*(flat(c) for c in n.children))

    def find(items: Sequence[ClassNode]) -> set[str]:
        for n in items:
            if n.code == code:
                return flat(n)
            found = find(n.children)
            if found:
                return found
        return set()

    return find(nodes)


def search_prop(key: str, label: str, datatype: str = "string", *, unit: str | None = None) -> SearchPropertyView:
    numeric = datatype == "decimal"
    return SearchPropertyView(prop_key=key, label=label, datatype=datatype, canonical_unit=unit, kinds=["equals", "range"] if numeric else ["equals"],
                              key=True, blocking=False, partial=False,
                              options=[SearchOption(code="SUS304", label="SUS304", expands_to=["SUS304"])] if datatype == "concept" else [])


SEARCH_PROPS = [search_prop("threadSize", "나사 규격"), search_prop("pitch", "피치", "decimal", unit="mm"), search_prop("material", "재질", "concept")]


class MatesWorld:
    """가짜 읽기 통로 + 서버 흉내(같음 검색·쪽 넘김·값 분포). 호출은 source.calls에 쌓인다."""

    def __init__(self, parts: Sequence[PartView] = ALL_PARTS, view: OntologySchemaView | None = None, **kw: Any) -> None:
        self.view = view or fixture_view()
        self.parts = list(parts)
        self.tree = class_nodes(self.view, self.parts)
        self.search_log: list[PartSearchIn] = []
        props = {cls.code: SEARCH_PROPS for cls in self.view.classes}
        summaries = [PartSummary(part_no=p.part_no, label=p.label, class_code=p.class_code, class_label=p.class_label, path_labels=p.path_labels,
                                 created_at=p.created_at) for p in self.parts]
        self.source = FakeChatReadSource(classes=self.tree, search_properties=props, part_views={p.part_no: p for p in self.parts}, parts=summaries,
                                         schemas={self.view.version: self.view}, search_page=self._search, value_counts=self._counts, **kw)

    def _scope(self, class_code: str, criteria: Any) -> list[PartView]:
        codes = descendants(self.tree, class_code)
        out = []
        for part in self.parts:
            values = {v.prop_key: v.value for v in part.values}
            if part.class_code in codes and all(str(values.get(c.prop_key)) == c.value for c in criteria):
                out.append(part)
        return out

    def _counts(self, class_code: str, prop_key: str, criteria: Any) -> PartValueCounts:
        found = self._scope(class_code, criteria)
        tally: dict[Any, int] = {}
        for part in found:
            value = next((v.value for v in part.values if v.prop_key == prop_key), None)
            tally[value] = tally.get(value, 0) + 1
        ordered = sorted(tally.items(), key=lambda item: (-item[1], item[0] is None, str(item[0])))
        return PartValueCounts(class_code=class_code, prop_key=prop_key, counts=tuple(ValueCount(value=v, count=n) for v, n in ordered), total=len(found))

    def _search(self, body: PartSearchIn) -> PartSearchPage:
        self.search_log.append(body)
        hits = self._scope(body.class_code, body.criteria)
        size = body.size or 20
        window = hits[(body.page - 1) * size:body.page * size]
        items = [PartSearchHit(part_no=p.part_no, label=p.label, class_code=p.class_code, class_label=p.class_label, path_labels=p.path_labels,
                               created_at=p.created_at, score=1.0, matched=[]) for p in window]
        shown = [PartSearchCriterionView(prop_key=c.prop_key, label=c.prop_key, datatype="string", kind=c.kind, values=[], min=None, max=None,
                                         unit=None, display=c.prop_key, notes=[], inferred=False, blocking=False) for c in body.criteria]
        return PartSearchPage(items=items, total=len(hits), page=body.page, size=size, class_code=body.class_code, mode="all", criteria=shown,
                              scanned=len(hits))
