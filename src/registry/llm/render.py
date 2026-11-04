"""프롬프트에 넣는 값의 직렬화(PRD 부록 A 머리말). 문자열 이어 붙이기 대신 JSON과 고정 열 형식을 쓴다.

사양서 블록은 [{"block_id", "text"}] JSON 배열이다. 문서 텍스트는 신뢰할 수 없는 입력이므로 '<'·'>'·'&'도 \\u 이스케이프해
문서 안의 "</document>"가 프롬프트의 구획 태그와 같은 글자가 되지 않게 한다(JSON으로 다시 읽으면 원문 그대로다).
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from typing import Any

from registry.ontology.compiled import CompiledOntology
from registry.ontology.terms import normalize_term
from registry.state import Block

_HTML_SAFE = {"<": "\\u003c", ">": "\\u003e", "&": "\\u0026"}


def blocks_json(blocks: Iterable[Block]) -> str:
    text = json.dumps([{"block_id": b["block_id"], "text": b["text"]} for b in blocks], ensure_ascii=False)
    for char, escaped in _HTML_SAFE.items():
        text = text.replace(char, escaped)
    return text


def term_texts(snapshot: CompiledOntology, terms: Iterable[str]) -> list[str]:
    """정규화한 표기를 사람이 읽는 대표 표기로."""
    return [snapshot.terms[t].text if t in snapshot.terms else t for t in terms]


def cell(values: Iterable[Any]) -> str:
    return ", ".join(str(v) for v in values if v not in (None, "")) or "-"


def candidates_table(snapshot: CompiledOntology, candidates: list[dict[str, Any]]) -> str:
    """class_code | 라벨 | 표기 | 상위 경로 | 정의 | 구분 속성"""
    rows = []
    for cand in candidates:
        info = snapshot.class_info(cand["class_code"]) or {}
        leaf = next(c for c in snapshot.leaf_classes() if c["class_code"] == cand["class_code"])
        path = " > ".join(info.get("path_labels", [])[:-1]) or "-"
        distinguishing = [f"{p}({snapshot.properties[p].label.get('ko') or p})" for p in leaf["distinguishing"]]
        rows.append(" | ".join([cand["class_code"], cand["label"], cell(term_texts(snapshot, leaf["terms"])), path,
                                leaf["definition"] or "-", cell(distinguishing)]))
    return "\n".join(rows)


def allowed_hint(snapshot: CompiledOntology, allowed: list[dict[str, str]]) -> str:
    """선택 가능한 개념마다 라벨과 원문 표기(terms.csv). 예: "아연도금(Zn, Zn plating)". 개념 사이는 " / "."""
    hints = []
    for a in allowed:
        own = {normalize_term(a["code"]), normalize_term(a["label"])}
        spellings = [t for t in term_texts(snapshot, snapshot.concepts[a["code"]].terms) if normalize_term(t) not in own]
        hints.append(f"{a['label']}({', '.join(spellings)})" if spellings else a["label"])
    return " / ".join(hints) or "-"


# [CR-0XX 추가] 아래 format_hint 함수 전체: 온톨로지의 값 형식 규칙을 속성 표 마지막 열로 만든다
def format_hint(snapshot: CompiledOntology, prop_key: str) -> str:
    """온톨로지의 값 형식 규칙(string 속성의 pattern·value_patterns). 코드가 받아들이는 입력 형태를 모델에 알려 준다(CR-0XX).
    예: "정규형 ^M[0-9]+(\\.[0-9]+)?$ ; 변환 입력 ^([0-9]+(\\.[0-9]+)?)\\s*mm$"."""
    prop = snapshot.properties.get(prop_key)
    if prop is None or prop.datatype != "string" or not (prop.pattern or prop.value_patterns):
        return "-"
    parts = ([f"정규형 {prop.pattern}"] if prop.pattern else []) + [f"변환 입력 {vp['match']}" for vp in prop.value_patterns]
    return " ; ".join(parts).replace("|", "\\|")


def property_specs_table(snapshot: CompiledOntology, specs: list[dict[str, Any]]) -> str:
    """prop_key | 라벨 | 필수/선택 | 자료형 | 기준 단위 | 허용값(힌트) | 원문 표기 예(힌트) | 값 형식(온톨로지)"""  # [CR-0XX 변경] 마지막 열 추가
    rows = []
    for spec in specs:
        rows.append(" | ".join([spec["prop_key"], spec["label"], "필수" if spec["required"] else "선택", spec["datatype"],
                                spec["canonical_unit"] or "-", allowed_hint(snapshot, spec["allowed"]),
                                cell(term_texts(snapshot, spec["terms"])),
                                format_hint(snapshot, spec["prop_key"])]))  # [CR-0XX 변경] 마지막 열 값
    return "\n".join(rows)


# ---------------------------------------------------------------- 온톨로지 제안(CR-003)이 보는 기존 온톨로지. 고정 열 형식이다


def class_tree_table(snapshot: CompiledOntology) -> str:
    """class_code | 상위 | 라벨 | 리프 | 계열 루트 | 핵심 속성 | 구분 속성 | 표기 | 정의. 루트부터 경로순.
    핵심 속성은 계열 루트(key_properties를 둔 클래스)에만 적는다."""
    rows = []
    for code, cls in sorted(snapshot.classes.items(), key=lambda item: item[1].path):
        own_keys = cls.key_properties if cls.family_root == code else []
        keys = [f"{kp.prop}(blocking)" if kp.blocking else kp.prop for kp in own_keys]
        rows.append(" | ".join([code, cls.parent or "-", cls.label.get("ko") or code, "리프" if cls.leaf else "-",
                                cls.family_root or "-", cell(keys), cell(cls.own_distinguishing),
                                cell(term_texts(snapshot, cls.terms)), cls.definition or "-"]))
    return "\n".join(rows)


def ontology_properties_table(snapshot: CompiledOntology) -> str:
    """prop_key | 라벨 | 자료형 | 기준 단위 | 체계 | 표기"""
    return "\n".join(" | ".join([key, prop.label.get("ko") or key, prop.datatype, prop.canonical_unit or "-",
                                 prop.scheme or "-", cell(term_texts(snapshot, prop.terms))])
                     for key, prop in sorted(snapshot.properties.items()))


def concepts_table(snapshot: CompiledOntology) -> str:
    """scheme | code | pref_label | 상위 | 선택 가능 | 표기. 체계순, 코드순."""
    return "\n".join(" | ".join([c.scheme, code, c.pref_label, c.broader or "-", "예" if c.selectable else "아니오",
                                 cell(term_texts(snapshot, c.terms))])
                     for code, c in sorted(snapshot.concepts.items(), key=lambda item: (item[1].scheme, item[0])))


def units_table(snapshot: CompiledOntology) -> str:
    """차원 | 단위 | 기준 단위. 차원순, 단위순."""
    return "\n".join(" | ".join([u.dimension, u.unit, u.canonical_unit])
                     for u in sorted(snapshot.units.values(), key=lambda u: (u.dimension, u.unit)))