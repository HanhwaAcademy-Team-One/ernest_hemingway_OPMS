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


def property_specs_table(snapshot: CompiledOntology, specs: list[dict[str, Any]]) -> str:
    """prop_key | 라벨 | 필수/선택 | 자료형 | 기준 단위 | 허용값(힌트) | 원문 표기 예(힌트)"""
    rows = []
    for spec in specs:
        rows.append(" | ".join([spec["prop_key"], spec["label"], "필수" if spec["required"] else "선택", spec["datatype"],
                                spec["canonical_unit"] or "-", allowed_hint(snapshot, spec["allowed"]),
                                cell(term_texts(snapshot, spec["terms"]))]))
    return "\n".join(rows)
