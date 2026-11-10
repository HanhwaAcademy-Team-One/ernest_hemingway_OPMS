"""부품 속성 검색(CR-005 #8, PS3~PS15·PS19~PS24). 순수 함수와 ProductRepo Protocol을 받는 search 하나.

- 검색 칸(search_properties): 범위 안 리프들의 유효 속성 합집합. 범위 클래스 자신의 명세 순서 → 하위 리프의 나머지(PS3·PS18)
- 해석(interpret): 추출과 같은 정규화 함수(registry.normalizing)로 조건을 정규형으로 바꾼다. 의미 오류는 모아 한 번에(PS14)
- 계획(fetch_plan): 계열의 블로킹 속성 전부에 같음 조건이 있으면 blocking_key()로 키를 만들어 좁힌다(PS10)
- 일치(match): 블로킹 속성은 정규형 정확 일치(PS20), 그 밖은 PS6. 범위는 허용오차 없음(PS5)
- 점수·남김·정렬(score·keep·search): PS7·PS8·PS9·PS12
- 속성 값별 개수(value_counts, 챗봇 통계): 조건이 없으면 저장소 집계, 있으면 search와 같은 일치 판단으로 남긴 행을 센다

판단은 이 모듈 한 곳에서 한다(저장소는 후보만 읽는다). 클래스·속성·개념 이름으로 분기하지 않고 스냅샷만 본다(원칙 1·2).
이 모듈은 registry.nodes·registry.state·registry.issues·registry.api·langgraph·neo4j·sqlalchemy를 import하지 않는다
(import 경계 테스트). 계약 모델(PartSearchIn)을 받는 것은 search 하나다.
"""

from __future__ import annotations

import itertools
import math
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Literal, Protocol

from registry.config import NormalizeSettings, PartSearchSettings, Settings
from registry.contracts import PartSearchIn
from registry.normalizing import (MAX_INTEGER_DIGITS, Result, clean_text, is_null_token, normalize_concept,
                                  normalize_decimal, normalize_string)
from registry.ontology.compiled import CompiledOntology
from registry.similarity import same_value
from registry.stores.product_repo import CandidateScope, ProductRepo
from registry.stores.product_repo import SearchTimedOut as SearchTimedOut  # 라우트가 503으로 바꾼다(B2-FIX-B)

# contracts.CriterionErrorReason과 같은 값·같은 순서(tests/unit/test_contracts.py가 고정한다)
CRITERION_ERRORS: tuple[str, ...] = (
    "too_many_criteria", "unknown_property", "duplicate_property", "range_not_allowed", "value_too_long",
    "empty_value", "not_a_number", "unit_unconvertible", "unresolved_concept", "min_greater_than_max",
)
# 사유 코드별 고정 문장 틀(4.2절). 라벨은 스냅샷, 원문은 길이 검사를 지난 것만 넣는다(value_too_long에는 원문이 없다)
CRITERION_MESSAGES: dict[str, str] = {
    "too_many_criteria": "조건은 {max}개까지 넣을 수 있습니다",
    "unknown_property": "이 분류에서 찾을 수 없는 속성입니다({prop_key})",
    "duplicate_property": "{label} 조건이 두 번 있습니다",
    "range_not_allowed": "{label}은(는) 범위로 찾을 수 없습니다",
    "value_too_long": "{label}의 값이 너무 깁니다({max}자까지)",
    "empty_value": "{label}의 값을 넣어 주세요",
    "not_a_number": "{label} '{text}'을(를) 숫자로 읽을 수 없습니다(정수부 {digits}자리까지)",
    "unit_unconvertible": "{label}의 단위 '{unit}'을(를) {canonical_unit}로 바꿀 수 없습니다",
    "unresolved_concept": "{label} '{text}'에 해당하는 값을 찾을 수 없습니다",
    "min_greater_than_max": "{label}의 최소값이 최대값보다 큽니다",
}
BLOCKING_NOTE = "블로킹 속성이라 정규형 값이 정확히 같은 품목만 찾습니다"
RANGE_NO_TOLERANCE_NOTE = "범위는 허용오차를 적용하지 않습니다(경계 포함)"
MIXED_TOLERANCE = "분류마다 정한 허용오차"
NO_KEY_PROP: dict[str, Any] = {"tolerance": None, "tolerance_type": None}  # 핵심 속성이 아니면 허용오차 0(PS6)
KINDS_BY_DATATYPE: dict[str, list[str]] = {"decimal": ["equals", "range"]}  # 그 밖은 ["equals"](PS5)
EQUALS_ONLY = ["equals"]

Mode = Literal["all", "similar"]
Kind = Literal["equals", "range"]


@dataclass(frozen=True)
class Criterion:
    """해석된 조건 하나."""

    prop_key: str
    label: str
    datatype: str
    kind: Kind
    values: tuple[Any, ...]  # equals: 정규형(개념은 펼친 코드들, 코드순). range면 ()
    low: float | None
    high: float | None
    unit: str | None
    notes: tuple[str, ...]
    inferred: bool
    blocking_in: frozenset[str]  # 이 속성이 블로킹인 범위 안 클래스 코드(PS20의 정확 일치·PS9의 반드시 일치)


@dataclass(frozen=True)
class SearchResult:
    class_code: str
    mode: Mode
    criteria: list[Criterion]
    items: list[dict[str, Any]]  # 그 쪽의 {part_no, class_code, values, created_at, created_ms, score, hits}
    total: int
    page: int
    size: int
    scanned: int  # 중복을 지운 뒤 읽은 후보 품목 수


class ClassNotFound(Exception):
    def __init__(self, class_code: str) -> None:
        super().__init__(f"분류가 없습니다: {class_code}")
        self.class_code = class_code


class PageTooLarge(Exception):
    def __init__(self, size: int, max_page_size: int) -> None:
        super().__init__(f"쪽 크기 {size}가 상한 {max_page_size}를 넘습니다")
        self.size, self.max_page_size = size, max_page_size


class CriteriaInvalid(Exception):
    """errors는 CriterionError 모양의 dict 목록(요청 순서)."""

    def __init__(self, errors: list[dict[str, Any]]) -> None:
        super().__init__(f"조건 오류 {len(errors)}건")
        self.errors = errors


class SearchTooBroad(Exception):
    """후보가 max_scan을 넘었다(조용히 자르지 않는다, PS11). narrow_by는 좁히는 데 쓸 블로킹 속성 [{prop_key, label}]."""

    def __init__(self, class_code: str, limit: int, narrow_by: list[dict[str, str]]) -> None:
        super().__init__(f"{class_code}의 후보가 {limit}개를 넘습니다")
        self.class_code, self.limit, self.narrow_by = class_code, limit, narrow_by


class CriterionInput(Protocol):
    """계약의 EqualsCriterionIn | RangeCriterionIn(판별자 kind). getattr로 없는 필드는 None으로 읽는다."""

    kind: str
    prop_key: str


# ---------------------------------------------------------------------------- 범위·검색 칸(PS3·PS18)


def scope_classes(snapshot: CompiledOntology, class_code: str) -> list[str]:
    """그 분류와 하위 전부(자신 먼저, 나머지 코드순). 스냅샷에 없으면 ClassNotFound(PS2)."""
    codes = snapshot.descendants(class_code)
    if not codes:
        raise ClassNotFound(class_code)
    return codes


def _leaves(snapshot: CompiledOntology, codes: Sequence[str]) -> list[str]:
    return [c for c in codes if snapshot.is_leaf(c)]


def _specs_by_leaf(snapshot: CompiledOntology, leaves: Sequence[str]) -> dict[str, dict[str, dict[str, Any]]]:
    return {leaf: {s["prop_key"]: s for s in snapshot.property_specs(leaf)} for leaf in leaves}


def _ordered_props(snapshot: CompiledOntology, class_code: str, by_leaf: dict[str, dict[str, dict[str, Any]]]) -> list[str]:
    union = {key for specs in by_leaf.values() for key in specs}
    order = [s["prop_key"] for s in snapshot.property_specs(class_code) if s["prop_key"] in union]
    for specs in by_leaf.values():  # 리프는 코드순(descendants 순서)
        order += [key for key in specs if key not in order]
    return order


def _key_flags(snapshot: CompiledOntology, codes: Iterable[str], prop_key: str) -> tuple[bool, bool]:
    """(key, blocking): 그 클래스들 중 어디서든 핵심 속성 / 블로킹 속성."""
    kps = [kp for code in codes for kp in snapshot.key_properties(code) if kp["prop_key"] == prop_key]
    return bool(kps), any(kp["blocking"] for kp in kps)


def concept_options(snapshot: CompiledOntology, prop_key: str) -> list[dict[str, Any]]:
    """개념 선택지: 아래에 선택 가능한 개념이 있는 상위 개념 그룹 먼저, 이어서 선택 가능한 개념(각각 코드순)."""
    spec = snapshot.properties.get(prop_key)
    if spec is None or spec.scheme is None:
        return []
    concepts = sorted((code, c) for code, c in snapshot.concepts.items() if c.scheme == spec.scheme)
    groups = [{"code": code, "label": c.pref_label, "expands_to": snapshot.selectable_under(code)}
              for code, c in concepts if not c.selectable]
    plain = [{"code": code, "label": c.pref_label, "expands_to": [code]} for code, c in concepts if c.selectable]
    return [g for g in groups if g["expands_to"]] + plain


def search_properties(snapshot: CompiledOntology, class_code: str) -> list[dict[str, Any]]:
    """A-23 검색 칸 정의(SearchPropertyView 모양)."""
    codes = scope_classes(snapshot, class_code)
    leaves = _leaves(snapshot, codes)
    by_leaf = _specs_by_leaf(snapshot, leaves)
    out = []
    for key in _ordered_props(snapshot, class_code, by_leaf):
        having = [leaf for leaf in leaves if key in by_leaf[leaf]]
        spec = by_leaf[having[0]][key]
        is_key, blocking = _key_flags(snapshot, having, key)
        out.append({"prop_key": key, "label": spec["label"], "datatype": spec["datatype"],
                    "canonical_unit": spec["canonical_unit"],
                    "kinds": list(KINDS_BY_DATATYPE.get(spec["datatype"], EQUALS_ONLY)), "key": is_key,
                    "blocking": blocking, "partial": len(having) < len(leaves),
                    "options": concept_options(snapshot, key) if spec["datatype"] == "concept" else []})
    return out


# ---------------------------------------------------------------------------- 해석(PS4·PS5·PS14·PS15·PS19·PS24)


def _error(index: int | None, key: str | None, reason: str, **fields: Any) -> dict[str, Any]:
    return {"index": index, "prop_key": key, "reason": reason,
            "message": CRITERION_MESSAGES[reason].format(**fields)}


class _Invalid(Exception):
    """조건 하나의 첫 오류. interpret이 모아 CriteriaInvalid로 던진다."""

    def __init__(self, reason: str, **fields: Any) -> None:
        super().__init__(reason)
        self.reason, self.fields = reason, fields


@dataclass
class _Parsed:
    values: tuple[Any, ...] = ()
    low: float | None = None
    high: float | None = None
    notes: list[str] = field(default_factory=list)
    inferred: bool = False


def _texts(crit: Any) -> list[str | None]:
    """equals면 [value], range면 [min, max](없는 끝은 None). 원문은 clean_text(NFKC·공백 정리)를 거친다."""
    raw = [getattr(crit, "min", None), getattr(crit, "max", None)] if crit.kind == "range" else [crit.value]
    return [None if t is None else clean_text(t) for t in raw]


def _number(text: str, spec: dict[str, Any], snapshot: CompiledOntology, cfg: NormalizeSettings,
            parsed: _Parsed) -> float:
    """decimal 원문 하나 → 기준 단위 값. unit_unconvertible은 오류, unit_assumed·메모는 notes, 숫자가 아니면 not_a_number."""
    result: Result = normalize_decimal(text, None, spec, snapshot, cfg)
    unconvertible = next((data for code, _, data in result.issues if code == "unit_unconvertible"), None)
    if unconvertible is not None:
        raise _Invalid("unit_unconvertible", unit=unconvertible["unit"], canonical_unit=unconvertible["canonical_unit"])
    if not isinstance(result.value, float):  # 숫자로 못 읽음(정수부 상한 초과 포함, BUG-003)
        raise _Invalid("not_a_number", text=text, digits=MAX_INTEGER_DIGITS)
    parsed.notes += result.notes
    return result.value


def _concept(text: str, spec: dict[str, Any], snapshot: CompiledOntology, cfg: NormalizeSettings,
             parsed: _Parsed) -> None:
    concept = snapshot.concepts.get(text)
    scheme = snapshot.properties[spec["prop_key"]].scheme
    if concept is not None and concept.scheme == scheme:  # 스냅샷 코드 정확 일치가 null 표기 검사보다 먼저(PS24)
        codes = snapshot.selectable_under(text)
        if not codes:
            raise _Invalid("unresolved_concept", text=text)
        if codes != [text]:
            parsed.notes.append(f"'{text}'을(를) {'·'.join(codes)}(으)로 펼쳐 찾습니다")
        parsed.values = tuple(codes)
        return
    if is_null_token(text, cfg):
        raise _Invalid("empty_value")
    result = normalize_concept(text, spec, snapshot)
    if result.value is not None:
        parsed.values = (result.value,)
    elif result.candidates:  # 상위 개념·모호 표기는 아래로 펼친다(PS6)
        parsed.values = tuple(sorted(result.candidates))
        parsed.notes.append(f"'{text}'을(를) {'·'.join(parsed.values)}(으)로 펼쳐 찾습니다")
    else:
        raise _Invalid("unresolved_concept", text=text)


def _string(text: str, spec: dict[str, Any], snapshot: CompiledOntology, parsed: _Parsed) -> None:
    result = normalize_string(text, spec, snapshot)
    value = str(result.value)
    parsed.values = (value,)
    parsed.notes += result.notes
    parsed.inferred = any(code == "inferred" for code, _, _ in result.issues)
    if spec["pattern"] is not None and not re.match(spec["pattern"], value):
        parsed.notes.append(f"'{value}'은(는) 형식에 맞지 않아 입력값 그대로 찾습니다")


def _parse(crit: Any, spec: dict[str, Any], snapshot: CompiledOntology, normalize: NormalizeSettings) -> _Parsed:
    """PS14 ④~⑧. 길이 검사가 정규화보다 먼저다(normalize_decimal은 max_value_length를 넘는 값을 숫자로 읽지 않는다)."""
    texts = _texts(crit)
    given = [t for t in texts if t is not None]
    if any(len(t) > normalize.max_value_length for t in given):  # ④ 자르지 않고 거절한다
        raise _Invalid("value_too_long", max=normalize.max_value_length)
    parsed = _Parsed()
    if spec["datatype"] == "concept":  # ⑤ 코드 정확 일치 → ⑥ 빈 값·null 표기 → ⑦ 표기 해석(_concept)
        if not given[0]:
            raise _Invalid("empty_value")
        _concept(given[0], spec, snapshot, normalize, parsed)
        return parsed
    if any(not t or is_null_token(t, normalize) for t in given):  # ⑥
        raise _Invalid("empty_value")
    if spec["datatype"] != "decimal":  # ⑦ string
        _string(given[0], spec, snapshot, parsed)
        return parsed
    if crit.kind == "equals":  # ⑦ decimal
        parsed.values = (_number(given[0], spec, snapshot, normalize, parsed),)
        return parsed
    low, high = (None if t is None else _number(t, spec, snapshot, normalize, parsed) for t in texts)
    if low is not None and high is not None and low > high:  # ⑧
        raise _Invalid("min_greater_than_max")
    parsed.low, parsed.high = low, high
    return parsed


def _tolerance_text(snapshot: CompiledOntology, codes: Iterable[str], prop_key: str, unit: str | None) -> str | None:
    """핵심 속성 허용오차의 표시. 허용오차가 없으면 None, 분류마다 다르면 MIXED_TOLERANCE."""
    found = {(kp["tolerance"], kp["tolerance_type"]) for code in codes for kp in snapshot.key_properties(code)
             if kp["prop_key"] == prop_key and kp["tolerance"]}
    if not found:
        return None
    if len(found) > 1:
        return MIXED_TOLERANCE
    tolerance, kind = found.pop()
    return f"±{tolerance * 100:g}%" if kind == "relative" else f"±{tolerance:g}{(' ' + unit) if unit else ''}"


def _notes(parsed: _Parsed, crit: Any, spec: dict[str, Any], blocking: bool, tolerance: str | None) -> tuple[str, ...]:
    notes = list(parsed.notes)
    if blocking:
        notes.append(BLOCKING_NOTE)
    if tolerance is not None and spec["datatype"] == "decimal":
        notes.append(RANGE_NO_TOLERANCE_NOTE if crit.kind == "range" else f"핵심 속성이라 허용오차({tolerance})를 적용합니다")
    return tuple(dict.fromkeys(notes))  # 범위 두 끝의 같은 메모는 한 번만


def _criterion(crit: Any, spec: dict[str, Any], snapshot: CompiledOntology, codes: Sequence[str],
               normalize: NormalizeSettings) -> Criterion:
    parsed = _parse(crit, spec, snapshot, normalize)
    key = crit.prop_key
    blocking_in = frozenset(c for c in codes for kp in snapshot.key_properties(c)
                            if kp["prop_key"] == key and kp["blocking"])
    tolerance = _tolerance_text(snapshot, codes, key, spec["canonical_unit"])
    return Criterion(prop_key=key, label=spec["label"], datatype=spec["datatype"], kind=crit.kind,
                     values=parsed.values, low=parsed.low, high=parsed.high,
                     unit=spec["canonical_unit"] if spec["datatype"] == "decimal" else None,
                     notes=_notes(parsed, crit, spec, bool(blocking_in), tolerance), inferred=parsed.inferred,
                     blocking_in=blocking_in)


def interpret(snapshot: CompiledOntology, class_code: str, criteria: Sequence[CriterionInput], *,
              cfg: PartSearchSettings, normalize: NormalizeSettings) -> list[Criterion]:
    """조건 목록 → 해석된 조건(요청 순서). 의미 오류는 모두 모아 CriteriaInvalid. 조건 하나의 검사 순서는 PS14."""
    if len(criteria) > cfg.max_criteria:  # 다른 검사 전(PS19)
        raise CriteriaInvalid([_error(None, None, "too_many_criteria", max=cfg.max_criteria)])
    codes = scope_classes(snapshot, class_code)
    leaves = _leaves(snapshot, codes)
    by_leaf = _specs_by_leaf(snapshot, leaves)
    errors: list[dict[str, Any]] = []
    out: list[Criterion] = []
    seen: set[str] = set()
    for index, crit in enumerate(criteria):
        key = crit.prop_key
        spec = next((specs[key] for specs in by_leaf.values() if key in specs), None)
        if spec is None:  # ① 검색 칸 정의에 없는 속성. Cypher에 속성 이름은 들어가지 않는다
            errors.append(_error(index, key, "unknown_property", prop_key=key))
            continue
        if key in seen:  # ②
            errors.append(_error(index, key, "duplicate_property", label=spec["label"]))
            continue
        seen.add(key)
        if crit.kind == "range" and spec["datatype"] != "decimal":  # ③
            errors.append(_error(index, key, "range_not_allowed", label=spec["label"]))
            continue
        try:
            out.append(_criterion(crit, spec, snapshot, codes, normalize))
        except _Invalid as invalid:
            errors.append(_error(index, key, invalid.reason, label=spec["label"], **invalid.fields))
    if errors:
        raise CriteriaInvalid(errors)
    return out


# ---------------------------------------------------------------------------- 후보 조회 계획(PS10)


def _family_keys(snapshot: CompiledOntology, rep: str, equals: dict[str, Criterion],
                 max_keys: int) -> tuple[str, ...] | None:
    """계열의 블로킹 키들. 블로킹 속성 하나라도 같음 조건이 없거나 키 수가 max_keys를 넘으면 None(범위 전체)."""
    blocking = sorted(kp["prop_key"] for kp in snapshot.key_properties(rep) if kp["blocking"])
    if not blocking or any(p not in equals for p in blocking):
        return None
    choices = [equals[p].values for p in blocking]
    if math.prod(len(c) for c in choices) > max_keys:
        return None
    # 등록과 같은 함수·같은 정규형 값으로 키를 만든다(PS20)
    keys = {snapshot.blocking_key(rep, dict(zip(blocking, combo, strict=True))) for combo in itertools.product(*choices)}
    return tuple(sorted(k for k in keys if k is not None)) or None


def fetch_plan(snapshot: CompiledOntology, class_code: str, criteria: Sequence[Criterion], *,
               cfg: PartSearchSettings) -> list[CandidateScope]:
    """범위 클래스를 계열(family_root)로 묶어 계열마다 scope 하나(계열 뿌리 코드순), 계열이 없는 클래스는 맨 뒤 scope 하나."""
    families: dict[str | None, list[str]] = {}
    for code in scope_classes(snapshot, class_code):
        families.setdefault(snapshot.family_root(code), []).append(code)
    equals = {c.prop_key: c for c in criteria if c.kind == "equals"}
    scopes = [CandidateScope(tuple(families[root]), _family_keys(snapshot, families[root][0], equals,
                                                                 cfg.max_blocking_keys))
              for root in sorted(r for r in families if r is not None)]
    if None in families:
        scopes.append(CandidateScope(tuple(families[None]), None))
    return scopes


def narrow_by(snapshot: CompiledOntology, scopes: Sequence[CandidateScope]) -> list[dict[str, str]]:
    """좁혀지지 않은 계열의 블로킹 속성 [{prop_key, label}](scope 순서, 중복 없음). 없으면 빈 목록."""
    out: dict[str, str] = {}
    for scope in scopes:
        if scope.blocking_keys is not None:
            continue
        for code in scope.class_codes:
            for kp in snapshot.key_properties(code):
                if kp["blocking"] and kp["prop_key"] not in out:
                    spec = snapshot.properties[kp["prop_key"]]
                    out[kp["prop_key"]] = spec.label.get("ko") or kp["prop_key"]
    return [{"prop_key": key, "label": label} for key, label in out.items()]


# ---------------------------------------------------------------------------- 일치·점수·남김(PS5~PS9·PS20)


def is_number(value: Any) -> bool:
    """similarity._number와 같다(bool은 숫자가 아니다). 유한하지 않은 값도 비교하지 않는다."""
    return isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value)


def _key_prop(snapshot: CompiledOntology, part_class: str, prop_key: str) -> dict[str, Any]:
    return next((kp for kp in snapshot.key_properties(part_class) if kp["prop_key"] == prop_key), NO_KEY_PROP)


def _in_range(value: float, low: float | None, high: float | None) -> bool:
    number = Decimal(str(value))
    return (low is None or number >= Decimal(str(low))) and (high is None or number <= Decimal(str(high)))


def _hit(snapshot: CompiledOntology, part_class: str, value: Any, c: Criterion, decimal_places: int) -> bool:
    if part_class in c.blocking_in:  # 정규형 값 정확히 같음(blocking_key와 같은 규칙, PS20)
        return value in c.values
    if c.datatype == "concept":
        return value in c.values
    if c.datatype == "decimal":
        if not is_number(value):
            return False
        if c.kind == "range":  # 경계 포함, 허용오차 없음(PS5)
            return _in_range(value, c.low, c.high)
        return same_value(c.values[0], value, _key_prop(snapshot, part_class, c.prop_key), decimal_places)
    if not isinstance(value, str):
        return False
    folded = clean_text(value).casefold()
    return any(folded == clean_text(str(v)).casefold() for v in c.values)


def match(snapshot: CompiledOntology, part: dict[str, Any], criteria: Sequence[Criterion], *,
          decimal_places: int) -> list[bool | None]:
    """조건마다 일치 여부(criteria 순서). 부품에 값이 없으면 None."""
    values = part["values"]
    return [None if values.get(c.prop_key) is None
            else _hit(snapshot, part["class_code"], values[c.prop_key], c, decimal_places) for c in criteria]


def score(snapshot: CompiledOntology, part_class: str, criteria: Sequence[Criterion], hits: Sequence[bool | None], *,
          cfg: PartSearchSettings) -> float:
    """Σ(가중치 × 일치) / Σ(가중치), 조건 전부. 값 없음(None)은 불일치로 분모에 남는다(PS7). round_digits 자리."""
    weights = {kp["prop_key"]: kp["weight"] for kp in snapshot.key_properties(part_class)}
    each = [weights.get(c.prop_key, cfg.non_key_weight) for c in criteria]
    total = sum(each)
    if total == 0:
        return 1.0 if all(hit is True for hit in hits) else 0.0
    return round(sum(w for w, hit in zip(each, hits, strict=True) if hit is True) / total, cfg.round_digits)


def keep(mode: Mode, part_class: str, criteria: Sequence[Criterion], hits: Sequence[bool | None], value: float, *,
         cfg: PartSearchSettings) -> bool:
    """all: 모든 조건 일치. similar: 그 부품 클래스의 블로킹 조건이 모두 일치하고 점수 ≥ similar_min_score(PS8·PS9)."""
    if mode == "all":
        return all(hit is True for hit in hits)
    blocking_ok = all(hit is True for c, hit in zip(criteria, hits, strict=True) if part_class in c.blocking_in)
    return blocking_ok and value >= cfg.similar_min_score


def sort_key(item: dict[str, Any]) -> tuple[float, bool, int, str]:
    """점수 내림차순 → created_ms 내림차순(없으면 맨 뒤) → 품번 오름차순(PS12)."""
    ms = item.get("created_ms")
    return (-item["score"], ms is None, -(ms or 0), item["part_no"])


# ---------------------------------------------------------------------------- 검색(4.2절 1~5)


def page_size(request: PartSearchIn, cfg: PartSearchSettings) -> int:
    size = cfg.page_size if request.size is None else request.size
    if size > cfg.max_page_size:
        raise PageTooLarge(size, cfg.max_page_size)
    return size


def unique_rows(rows: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """part_no로 중복을 지운다(처음 것). 저장소 구현이 늘어도 불변식을 이 한 곳에서 지킨다."""
    found: dict[str, dict[str, Any]] = {}
    for row in rows:
        found.setdefault(row["part_no"], row)
    return list(found.values())


def _kept_rows(snapshot: CompiledOntology, products: ProductRepo, class_code: str, request_criteria: Sequence[CriterionInput],
               mode: Mode, settings: Settings) -> tuple[list[Criterion], list[dict[str, Any]], int]:
    """해석 → 계획 → 후보 읽기 → 일치·점수·남김(4.2절 1~4). (해석된 조건, 남은 행(정렬 전), 읽은 후보 수).
    후보가 max_scan을 넘으면 SearchTooBroad. search와 value_counts가 같은 판단을 쓰게 한 곳에 둔다."""
    cfg = settings.part_search
    criteria = interpret(snapshot, class_code, request_criteria, cfg=cfg, normalize=settings.normalize)
    scopes = fetch_plan(snapshot, class_code, criteria, cfg=cfg)
    rows = unique_rows(products.search_candidates(scopes, cfg.max_scan + 1))
    if len(rows) > cfg.max_scan:
        raise SearchTooBroad(class_code, cfg.max_scan, narrow_by(snapshot, scopes))
    kept = []
    for row in rows:
        hits = match(snapshot, row, criteria, decimal_places=settings.normalize.decimal_places)
        value = score(snapshot, row["class_code"], criteria, hits, cfg=cfg)
        if keep(mode, row["class_code"], criteria, hits, value, cfg=cfg):
            kept.append({**row, "score": value, "hits": hits})
    return criteria, kept, len(rows)


def search(snapshot: CompiledOntology, products: ProductRepo, request: PartSearchIn, settings: Settings) -> SearchResult:
    """A-22. 스냅샷 하나로 해석·계획·점수를 한다(PS13). 오류는 ClassNotFound·PageTooLarge·CriteriaInvalid·SearchTooBroad,
    후보 읽기 시한 초과는 저장소의 SearchTimedOut(B2-FIX-B)."""
    scope_classes(snapshot, request.class_code)
    size = page_size(request, settings.part_search)
    criteria, kept, scanned = _kept_rows(snapshot, products, request.class_code, request.criteria, request.mode, settings)
    kept.sort(key=sort_key)
    start = (request.page - 1) * size
    return SearchResult(class_code=request.class_code, mode=request.mode, criteria=criteria,
                        items=kept[start:start + size], total=len(kept), page=request.page, size=size,
                        scanned=scanned)


# ---------------------------------------------------------------------------- 속성 값별 개수(챗봇 통계, KAN-130)


@dataclass(frozen=True)
class ValueCounts:
    """속성 하나의 값별 부품 수. counts의 값 None은 그 속성에 값이 없는 부품 묶음이다. total은 counts의 합이다."""

    class_code: str
    prop_key: str
    counts: list[tuple[Any, int]]
    total: int


def value_counts(snapshot: CompiledOntology, products: ProductRepo, class_code: str, prop_key: str,
                 criteria: Sequence[CriterionInput], settings: Settings) -> ValueCounts:
    """범위 클래스(하위 포함)의 부품을 속성 하나의 값으로 묶어 센다. 훑기 상한으로 자르지 않는 정확한 개수다.
    - 조건이 없으면 저장소가 값별 개수를 한 번에 센다(Neo4j GROUP BY). 판단은 필요 없다
    - 조건이 있으면 일치 판단(허용오차·개념 펼침)은 search와 같은 함수(_kept_rows)가 하고 남은 행의 값을 센다.
      후보가 max_scan을 넘으면 search처럼 SearchTooBroad다(조용히 자르지 않는다, PS11)
    오류는 ClassNotFound·CriteriaInvalid(prop_key가 검색 칸에 없으면 unknown_property)·SearchTooBroad·SearchTimedOut."""
    codes = scope_classes(snapshot, class_code)
    if prop_key not in {row["prop_key"] for row in search_properties(snapshot, class_code)}:
        raise CriteriaInvalid([_error(None, prop_key, "unknown_property", prop_key=prop_key)])
    if criteria:
        _, kept, _ = _kept_rows(snapshot, products, class_code, criteria, "all", settings)
        pairs: Iterable[tuple[Any, int]] = ((row["values"].get(prop_key), 1) for row in kept)
    else:
        pairs = products.value_counts(codes, prop_key)
    merged: dict[Any, int] = {}
    for value, n in pairs:
        merged[value] = merged.get(value, 0) + n
    counts = sorted(merged.items(), key=lambda item: (-item[1], item[0] is None, str(item[0])))
    return ValueCounts(class_code, prop_key, counts, sum(merged.values()))
