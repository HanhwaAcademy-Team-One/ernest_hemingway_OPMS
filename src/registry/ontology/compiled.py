"""컴파일된 온톨로지 스냅샷(PRD 10.2절)과 읽기 API(10.5절). 불변이고 JSON으로 왕복한다.

해시는 파일 바이트가 아니라 내용(version·hash·warnings 제외)을 키 정렬한 정규 JSON의 SHA-256이다.
순서가 뜻이 없는 목록(표기, 규칙 id 등)은 컴파일러가 정렬해 두므로 CSV 행 순서나 주석은 해시에 영향이 없다.
"""

from __future__ import annotations

import hashlib
import json
import re
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from registry.ontology.terms import MIN_TERM_LENGTH, normalize_term, term_in_text  # MIN_TERM_LENGTH는 이 경로로도 가져온다

Level = Literal["error", "warning"]
RelationKind = Literal["computed", "stored"]


class _Frozen(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class EffectiveProperty(_Frozen):
    """조상 경로를 따라 필드 단위로 병합한 제약."""

    required: bool
    min: float | None
    max: float | None
    severity: dict[str, Level]


class KeyProperty(_Frozen):
    prop: str
    blocking: bool
    weight: float
    tolerance: float | None
    tolerance_type: Literal["absolute", "relative"] | None


class CompiledClass(_Frozen):
    label: dict[str, str | None]
    definition: str
    parent: str | None
    leaf: bool
    path: list[str]  # 루트부터 자신까지
    family_root: str | None  # key_properties를 정의한 가장 가까운 조상(자신 포함)
    properties: dict[str, EffectiveProperty]
    declared: dict[str, dict[str, Any]]  # 원본에 적힌 제약 그대로(Neo4j HAS_PROPERTY용)
    key_properties: list[KeyProperty]  # 상속된 핵심 속성(순서 = part_label 순서)
    distinguishing: list[str]  # 조상 경로의 구분 속성 합
    own_distinguishing: list[str]  # 이 클래스에 적힌 구분 속성(Neo4j DISTINGUISHED_BY용)
    sibling_markers: list[str]  # 형제 리프의 구분 속성 중 이 클래스에 없는 것
    rules: list[str]
    terms: list[str]  # normalize_term한 표기


class CompiledLookup(_Frozen):
    """spec.LookupSpec를 그대로 옮긴 것. table의 값 목록은 컴파일러가 정렬해 둔다."""

    key: str
    scheme: str
    default: str | None
    table: dict[str, dict[str, list[float]]]


class CompiledProperty(_Frozen):
    label: dict[str, str | None]
    datatype: Literal["string", "decimal", "concept"]
    canonical_unit: str | None
    assume_unit: bool
    scheme: str | None
    pattern: str | None
    value_patterns: list[dict[str, Any]]
    terms: list[str]
    # KAN-104에서 더한 필드. 없으면(None) content()에서 빼서 옛 스냅샷(0.6.0 이하)의 해시가 그대로다
    lookup: CompiledLookup | None = None
    # KAN-126에서 더한 필드. 원문에 값이 없을 때 관례로 채우는 개념 코드. 없으면(None) content()에서 뺀다(lookup과 같다)
    omitted_default: str | None = None


class CompiledConcept(_Frozen):
    scheme: str
    pref_label: str
    broader: str | None
    selectable: bool
    is_none: bool
    terms: list[str]


class CompiledUnit(_Frozen):
    unit: str  # 원래 표기
    dimension: str
    canonical_unit: str
    factor: float


class TermTarget(_Frozen):
    type: Literal["class", "concept", "property"]
    code: str


class TermEntry(_Frozen):
    text: str  # 대표 원문 표기(사람이 보는 값)
    targets: list[TermTarget]


class CompiledRule(_Frozen):
    type: str
    applies_to: str
    severity: Level
    message: str
    spec: dict[str, Any]  # 유형별 필드


class CompiledRelationPair(_Frozen):
    """spec.RelationPairSpec를 옮긴 것(KAN-126). 하위 클래스는 from_class·to_class의 규칙을 물려받는다.
    저장형 관계의 from_class는 부품 클래스가 아니라 개체(entities)다."""

    from_class: str
    to_class: str
    match: list[str]  # 성립 조건(적힌 순서). 저장형은 빈 목록
    prefer: list[str]  # 권장 조건(적힌 순서). 성립 여부에 쓰지 않는다


class CompiledRelationAttribute(_Frozen):
    """저장형 관계의 속성 하나(spec.RelationAttributeSpec). 자료형·체계는 properties[키]가 갖는다."""

    required: bool
    min: float | None
    min_exclusive: float | None  # 이 값보다 커야 한다(양수 = 0)
    max: float | None


class CompiledEntity(_Frozen):
    """부품이 아닌 개체의 종류(협력사). 클래스가 아니라 leaf_classes·분류 후보·클래스 트리에 들어가지 않는다."""

    label: dict[str, str | None]
    definition: str


class CompiledRelation(_Frozen):
    label: dict[str, str | None]
    definition: str
    symmetric: bool
    terms: list[str]  # normalize_term한 표기(코드·라벨 포함)
    pairs: list[CompiledRelationPair]
    # 저장형 관계에서 더한 필드. 값이 기본이면(계산형, 속성 없음) content()·to_json()에서 빼서 옛 스냅샷의 해시가 그대로다
    kind: RelationKind = "computed"
    attributes: dict[str, CompiledRelationAttribute] = {}


RelationStatus = Literal["match", "mismatch", "unknown"]


class CompiledOntology(_Frozen):
    version: str
    hash: str
    severity_defaults: dict[str, Level]
    classes: dict[str, CompiledClass]
    properties: dict[str, CompiledProperty]
    concepts: dict[str, CompiledConcept]
    units: dict[str, CompiledUnit]  # 키는 normalize_term(unit)
    terms: dict[str, TermEntry]  # normalize_term(표기) -> 가리키는 대상
    rules: dict[str, CompiledRule]
    # KAN-126에서 더한 필드. 비어 있으면 content()에서 빼서 옛 스냅샷(0.11.0 이하)의 해시가 그대로다
    relations: dict[str, CompiledRelation] = {}
    # 저장형 관계(협력사·단가)에서 더한 필드. 비어 있으면 content()에서 빼서 옛 스냅샷(0.15.0 이하)의 해시가 그대로다
    entities: dict[str, CompiledEntity] = {}
    warnings: list[str] = []  # 컴파일 경고. 해시에 넣지 않는다

    def content(self) -> dict[str, Any]:
        data = self.model_dump(mode="json", exclude={"version", "hash", "warnings"})
        for prop in data["properties"].values():
            for late in ("lookup", "omitted_default"):  # 나중에 더한 필드는 값이 있을 때만 해시에 넣는다(옛 스냅샷 무결성 확인)
                if prop.get(late) is None:
                    prop.pop(late, None)
        if not data["relations"]:
            data.pop("relations")
        else:
            for rel in data["relations"].values():
                if rel["kind"] == "computed":
                    rel.pop("kind")
                if not rel["attributes"]:
                    rel.pop("attributes")
        if not data["entities"]:
            data.pop("entities")
        return data

    def to_json(self) -> str:
        # 나중에 더한 필드는 값이 없으면 필드째 뺀다. 관계·생략 관례값·저장형 관계가 없는 스냅샷은 그 필드를 더하기 전과 같은
        # JSON으로 저장된다(from_json은 기본값으로 읽는다)
        exclude: dict[str, Any] = {"properties": {k: {"omitted_default"} for k, p in self.properties.items()
                                                if p.omitted_default is None}}
        if not self.relations:
            exclude["relations"] = True
        else:
            exclude["relations"] = {code: {name for name, empty in (("kind", rel.kind == "computed"),
                                                                    ("attributes", not rel.attributes)) if empty}
                                    for code, rel in self.relations.items()}
        if not self.entities:
            exclude["entities"] = True
        return self.model_dump_json(exclude=exclude)

    @classmethod
    def from_json(cls, text: str) -> CompiledOntology:
        return cls.model_validate_json(text)

    # ------------------------------------------------------------ 읽기 API(PRD 10.5절). 전부 순수 함수

    def _label(self, code: str) -> str:
        cls = self.classes.get(code)
        return (cls.label.get("ko") or code) if cls else code

    def leaf_classes(self) -> list[dict[str, Any]]:
        return [{"class_code": code, "label": self._label(code), "terms": list(c.terms), "path": list(c.path),
                 "definition": c.definition, "distinguishing": list(c.distinguishing)}
                for code, c in self.classes.items() if c.leaf]

    def class_info(self, code: str) -> dict[str, Any] | None:
        cls = self.classes.get(code)
        if cls is None:
            return None
        return {"class_code": code, "label": self._label(code), "label_en": cls.label.get("en"), "path": list(cls.path),
                "path_labels": [self._label(c) for c in cls.path], "leaf": cls.leaf, "family_root": cls.family_root,
                "definition": cls.definition, "distinguishing": list(cls.distinguishing)}

    def is_leaf(self, code: str) -> bool:
        cls = self.classes.get(code)
        return cls is not None and cls.leaf

    def family_root(self, code: str) -> str | None:
        cls = self.classes.get(code)
        return cls.family_root if cls else None

    def descendants(self, code: str) -> list[str]:
        """자신을 포함한 하위 클래스 코드(자신 먼저, 나머지는 코드순)."""
        if code not in self.classes:
            return []
        below = sorted(c for c, cls in self.classes.items() if c != code and code in cls.path)
        return [code, *below]

    def key_properties(self, class_code: str) -> list[dict[str, Any]]:
        cls = self.classes.get(class_code)
        return [{"prop_key": kp.prop, "blocking": kp.blocking, "weight": kp.weight, "tolerance": kp.tolerance,
                 "tolerance_type": kp.tolerance_type} for kp in (cls.key_properties if cls else [])]

    def blocking_key(self, class_code: str, values: dict[str, Any]) -> str | None:
        """"<family_root>|<prop>=<value>|…"(속성 이름순). 블로킹 값이 하나라도 없으면 None."""
        root = self.family_root(class_code)
        blocking = sorted(kp["prop_key"] for kp in self.key_properties(class_code) if kp["blocking"])
        if root is None or not blocking or any(values.get(p) is None for p in blocking):
            return None
        return "|".join([root, *(f"{p}={values[p]}" for p in blocking)])

    def sibling_markers(self, class_code: str) -> list[str]:
        cls = self.classes.get(class_code)
        return list(cls.sibling_markers) if cls else []

    def allowed(self, prop_key: str) -> list[dict[str, str]]:
        """개념형 속성의 선택 가능한 개념 [{code, label}](코드순). 그 외 빈 목록."""
        spec = self.properties.get(prop_key)
        if spec is None or spec.scheme is None:
            return []
        return [{"code": code, "label": c.pref_label} for code, c in self.concepts.items()
                if c.scheme == spec.scheme and c.selectable]

    def property_specs(self, class_code: str) -> list[dict[str, Any]]:
        """유효 속성 명세. 핵심 속성을 key_properties 순서로 먼저, 나머지는 키 순서."""
        cls = self.classes.get(class_code)
        if cls is None:
            return []
        keys = [kp.prop for kp in cls.key_properties if kp.prop in cls.properties]
        keys += [k for k in cls.properties if k not in keys]
        out = []
        for key in keys:
            eff, spec = cls.properties[key], self.properties[key]
            out.append({"prop_key": key, "label": spec.label.get("ko") or key, "required": eff.required,
                        "datatype": spec.datatype, "canonical_unit": spec.canonical_unit, "assume_unit": spec.assume_unit,
                        "scheme": spec.scheme, "allowed": self.allowed(key), "terms": list(spec.terms),
                        "pattern": spec.pattern, "min": eff.min, "max": eff.max})
        return out

    def project(self, class_code: str, values: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
        """(kept, dropped). 현재 명세에 있는 키만 남긴다(:Part에 쓰는 값의 경계)."""
        known = self.classes[class_code].properties if class_code in self.classes else {}
        kept = {k: v for k, v in values.items() if k in known}
        return kept, {k: v for k, v in values.items() if k not in known}

    def part_label(self, class_code: str, values: dict[str, Any]) -> str:
        """클래스 라벨 + 핵심 속성값(key_properties 순서). 개념은 라벨, 숫자는 값 + 기준 단위. 값이 없으면 건너뛴다."""
        words = [self._label(class_code)]
        for kp in self.key_properties(class_code):
            value = values.get(kp["prop_key"])
            if value is None:
                continue
            spec = self.properties[kp["prop_key"]]
            if spec.datatype == "concept":
                concept = self.concepts.get(str(value))
                words.append(concept.pref_label if concept else str(value))
            elif spec.datatype == "decimal" and isinstance(value, int | float):
                words.append(f"{value:g}{spec.canonical_unit or ''}")
            else:
                words.append(str(value))
        return " ".join(words)

    def convert_unit(self, value: float, unit: str, canonical_unit: str) -> float | None:
        """units.csv로 기준 단위 값으로 바꾼다. 표에 없거나 기준 단위가 다르면 None."""
        row = self.units.get(normalize_term(unit))
        if row is None or row.canonical_unit != canonical_unit:
            return None
        return float(Decimal(str(value)) * Decimal(str(row.factor)))

    def _selectable_under(self, code: str, path: frozenset[str] = frozenset()) -> list[str]:
        """선택 가능한 개념이면 자신, 아니면 그 아래의 선택 가능한 개념들.

        BROADER 순환은 compile이 막는다(1차). path(지나온 개념)는 2차 방어로, 순환 검사 전에 만든 스냅샷(from_json)에서도 끝난다.
        """
        concept = self.concepts[code]
        if concept.selectable:
            return [code]
        path = path | {code}
        return sorted({c for child, x in self.concepts.items() if x.broader == code and child not in path
                       for c in self._selectable_under(child, path)})

    def selectable_under(self, code: str) -> list[str]:
        """그 개념(자신 포함) 아래의 선택 가능한 개념 코드(코드순). 없는 코드면 빈 목록.
        검색 칸 선택지의 펼침(expands_to)과 코드로 준 검색 조건의 펼침이 같은 함수를 쓴다(CR-005 PS18·PS24)."""
        return sorted(self._selectable_under(code)) if code in self.concepts else []

    def resolve_term(self, prop_key: str, text: str) -> dict[str, Any]:
        """{code, candidates, ambiguous}. 선택 가능한 개념 하나면 그 코드, 선택 불가 개념이거나 둘 이상이면 모호, 없으면 None."""
        unresolved: dict[str, Any] = {"code": None, "candidates": [], "ambiguous": False}
        spec = self.properties.get(prop_key)
        entry = self.terms.get(normalize_term(text))
        if spec is None or spec.scheme is None or entry is None:
            return unresolved
        hits = [t.code for t in entry.targets if t.type == "concept" and self.concepts[t.code].scheme == spec.scheme]
        candidates = sorted({c for code in hits for c in self._selectable_under(code)})
        if len(hits) == 1 and candidates == hits:
            return {"code": hits[0], "candidates": [], "ambiguous": False}
        if not candidates:
            return unresolved
        return {"code": None, "candidates": candidates, "ambiguous": True}

    def lookup_row(self, prop_key: str, key_value: Any) -> dict[str, list[float]] | None:
        """값 표(lookup)에서 key 값의 줄 {열 코드: [값, …]}. 표가 없거나 그 key 값이 표에 없으면 None."""
        spec = self.properties.get(prop_key)
        if spec is None or spec.lookup is None or key_value is None:
            return None
        return spec.lookup.table.get(str(key_value))

    def lookup_column(self, prop_key: str, text: str) -> str | None:
        """원문 표기가 값 표의 열 이름(체계 개념, 예: '세목' -> Fine) 하나를 가리키면 그 개념 코드."""
        spec = self.properties.get(prop_key)
        entry = self.terms.get(normalize_term(text))
        if spec is None or spec.lookup is None or entry is None:
            return None
        hits = sorted({t.code for t in entry.targets
                       if t.type == "concept" and self.concepts[t.code].scheme == spec.lookup.scheme})
        return hits[0] if len(hits) == 1 else None

    def none_concept(self, prop_key: str) -> str | None:
        spec = self.properties.get(prop_key)
        if spec is None or spec.scheme is None:
            return None
        return next((code for code, c in self.concepts.items() if c.scheme == spec.scheme and c.is_none), None)

    def apply_value_patterns(self, prop_key: str, text: str) -> dict[str, Any] | None:
        """value_patterns를 위에서부터 시도한다(대소문자 무시). 정규식 역추적을 막으려고 먼저 max_value_length로 자른다."""
        from registry.config import get_settings

        spec = self.properties.get(prop_key)
        if spec is None:
            return None
        sample = text.strip()[: get_settings().normalize.max_value_length]
        for vp in spec.value_patterns:
            match = re.match(vp["match"], sample, flags=re.IGNORECASE)
            if match:
                value = re.sub(r"\{(\d+)\}", lambda m: match.group(int(m.group(1))) or "", vp["to"])
                return {"value": value, "inferred": bool(vp.get("inferred"))}
        return None

    def property_seen(self, prop_key: str, blocks: list[Any]) -> bool:
        """그 속성의 라벨·표기가 블록 텍스트에 있는가. 정규화 후 MIN_TERM_LENGTH자 미만 표기는 오탐이 많아 무시한다."""
        spec = self.properties.get(prop_key)
        if spec is None:
            return False
        terms = [t for t in spec.terms if len(t) >= MIN_TERM_LENGTH]
        texts = [b["text"] if isinstance(b, dict) else str(b) for b in blocks]
        return any(term_in_text(term, text) for term in terms for text in texts)

    def class_terms(self) -> list[str]:
        """조상을 포함한 모든 클래스의 표기(정규화된 값, 중복 없이 정렬). 문서 분할이 제목·행의 클래스 언급을 찾는 데 쓴다."""
        return sorted({t for cls in self.classes.values() for t in cls.terms})

    def property_terms(self) -> list[str]:
        """모든 속성의 표기(중복 없이 정렬). 정규화 후 MIN_TERM_LENGTH자 미만 표기는 오탐이 많아 뺀다(property_seen과 같은 기준)."""
        return sorted({t for spec in self.properties.values() for t in spec.terms if len(t) >= MIN_TERM_LENGTH})

    # ------------------------------------------------------------ 관계(KAN-126). 계산형: 부품 사이에 저장하지 않고 판정한다

    def relation_rule(self, relation: str, a_class: str, b_class: str) -> CompiledRelationPair | None:
        """a→b 방향에 쓰는 규칙. 하위 클래스는 조상의 규칙을 물려받고, 대칭 관계면 to→from 방향도 쓴다(뒤집어 돌려준다).
        한 쌍에 맞는 규칙이 둘 이상이 되지 않게 compile이 막는다."""
        rel = self.relations.get(relation)
        a, b = self.classes.get(a_class), self.classes.get(b_class)
        if rel is None or rel.kind != "computed" or a is None or b is None:
            return None
        for pair in rel.pairs:
            if pair.from_class in a.path and pair.to_class in b.path:
                return pair
            if rel.symmetric and pair.to_class in a.path and pair.from_class in b.path:
                return pair.model_copy(update={"from_class": pair.to_class, "to_class": pair.from_class})
        return None

    def related_classes(self, relation: str, class_code: str) -> list[str]:
        """그 클래스와 관계를 맺을 수 있는 상대 클래스(하위 포함, 코드순). 대칭 관계면 양쪽 방향을 모두 본다."""
        rel, cls = self.relations.get(relation), self.classes.get(class_code)
        if rel is None or rel.kind != "computed" or cls is None:
            return []
        out: set[str] = set()
        for pair in rel.pairs:
            if pair.from_class in cls.path:
                out.update(self.descendants(pair.to_class))
            if rel.symmetric and pair.to_class in cls.path:
                out.update(self.descendants(pair.from_class))
        return sorted(out)

    def relation_match(self, relation: str, a_class: str, a_values: dict[str, Any],
                       b_class: str, b_values: dict[str, Any]) -> dict[str, Any] | None:
        """{status, from_class, to_class, conditions}. 쓸 규칙이 없으면 None.

        conditions는 [{prop_key, required, a, b, hit}]다. 성립 조건(match)은 정규형 값 정확 일치(blocking_key와 같은 ==),
        권장 조건(prefer)은 개념이면 같은 최상위 개념(SUS304·SUS316 → Stainless)도 일치로 본다.
        hit은 같으면 True, 다르면 False, 한쪽 값이 없거나 자료형이 달라(숫자 1.25와 문자열 "1.25") 비교할 수 없으면
        None이다(추측하지 않는다, 원칙 4).
        status는 성립 조건 중 하나라도 False면 mismatch, 아니고 None이 있으면 unknown, 모두 True면 match다.
        """
        pair = self.relation_rule(relation, a_class, b_class)
        if pair is None:
            return None
        conditions = [self._relation_condition(prop, True, a_values.get(prop), b_values.get(prop)) for prop in pair.match]
        conditions += [self._relation_condition(prop, False, a_values.get(prop), b_values.get(prop))
                       for prop in pair.prefer]
        hits = [c["hit"] for c in conditions if c["required"]]
        status: RelationStatus = ("mismatch" if any(h is False for h in hits)
                                  else "unknown" if any(h is None for h in hits) else "match")
        return {"status": status, "from_class": pair.from_class, "to_class": pair.to_class, "conditions": conditions}

    def _relation_condition(self, prop: str, required: bool, a: Any, b: Any) -> dict[str, Any]:
        if a is None or b is None or not _comparable(a, b):
            hit = None  # 값이 없거나 자료형이 달라(숫자 1.25와 문자열 "1.25") 비교할 수 없으면 추측하지 않는다
        elif not required and self.properties[prop].datatype == "concept":
            hit = self._concept_root(str(a)) == self._concept_root(str(b))
        else:
            hit = a == b
        return {"prop_key": prop, "required": required, "a": a, "b": b, "hit": hit}

    def _concept_root(self, code: str) -> str:
        """BROADER를 끝까지 따라간 최상위 개념(없는 코드면 그대로). 순환은 compile이 막고, seen은 2차 방어다."""
        seen: set[str] = set()
        while (concept := self.concepts.get(code)) is not None and concept.broader and code not in seen:
            seen.add(code)
            code = concept.broader
        return code

    # ------------------------------------------------------------ 저장형 관계(협력사 SUPPLIES). 선은 제품 데이터이고 여기엔 정의만 있다

    def stored_relation_leaves(self, relation: str) -> list[str]:
        """저장형 관계의 to 쪽에 올 수 있는 리프 부품 클래스(코드순). to에 상위 클래스를 적으면 하위 리프가 물려받는다
        (계산형 관계와 같은 상속). 저장형이 아니거나 없는 관계면 빈 목록."""
        rel = self.relations.get(relation)
        if rel is None or rel.kind != "stored":
            return []
        return sorted({c for pair in rel.pairs for c in self.descendants(pair.to_class) if self.classes[c].leaf})

    def stored_relation_attributes(self, relation: str) -> list[dict[str, Any]]:
        """저장형 관계의 속성 명세 [{prop_key, label, datatype, scheme, allowed, required, min, min_exclusive, max}](키순).
        자료형·체계는 properties에서, 필수·범위는 관계에서 온다. 저장형이 아니거나 없는 관계면 빈 목록."""
        rel = self.relations.get(relation)
        if rel is None or rel.kind != "stored":
            return []
        return [{"prop_key": key, "label": self.properties[key].label.get("ko") or key,
                 "datatype": self.properties[key].datatype, "scheme": self.properties[key].scheme,
                 "allowed": self.allowed(key), "required": attr.required, "min": attr.min,
                 "min_exclusive": attr.min_exclusive, "max": attr.max}
                for key, attr in sorted(rel.attributes.items())]

    def validate(self, class_code: str, props: dict[str, Any]) -> list[Any]:
        """PRD 10.5절 검사표. 반환은 stage=validate 이슈 목록."""
        from registry.ontology.validation import validate

        return validate(self, class_code, props)


def _is_number(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def _comparable(a: Any, b: Any) -> bool:
    """관계 조건에서 두 값을 비교할 수 있는가(KAN-126). 숫자끼리(1과 1.0 포함)이거나 같은 자료형이면 참이다."""
    return (_is_number(a) and _is_number(b)) or (not _is_number(a) and not _is_number(b) and type(a) is type(b))


def content_hash(content: dict[str, Any]) -> str:
    canonical = json.dumps(content, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return "sha256:" + hashlib.sha256(canonical.encode("utf-8")).hexdigest()
