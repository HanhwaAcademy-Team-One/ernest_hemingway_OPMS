"""contracts/examples/*.json의 원본. 9절 payload·resume 예시와 9.2절 응답 예시.

웹의 가짜 API(web/src/api/fixtures.ts, pnpm build:fixtures 생성물)는 이 예시의 검토 payload를 그대로 import한다.
값은 PRD 10.1절 온톨로지(볼트 계열)와 시드(P-00000000001, P-00000000002, P-00000000003)를 따른다.
온톨로지 제안 예시(CR-003, spec_08 너트)는 화면 설명용이다. 볼트 계열에 너트가 없다는 사례만 보이고, 제안 내용은 실제 검사 결과가 아니다.
2차 묶음(계약 v4) 예시: 검토 사유·재확인·이력(CR-004), 원본 보관·묶음 업로드(CR-006), 온톨로지 버전 열람(CR-007)도 화면 설명용이다.
계약 v5(CR-010) 예시: 제안 관계 그래프·웹 판단·제안 목록도 화면 설명용이다. 노드·간선·배치 칸·내용 지문은 그래프 빌더(C10-1)·
지문 함수가 실제로 계산한 값이 아니다(웹 테스트 대역이 응답으로 쓴다).
부품 속성 검색(CR-005)은 예외로 시드·ontology/에서 A-22·A-23이 실제로 내는 응답과 같다(테스트가 고정한다).
사유의 짧은 이름(ReasonItem.label)·버전 개수 같은 값은 실제 등록부·스냅샷에서 계산한 값이 아니다(각 구현 단위가 실제 값을 낸다).
"""

from __future__ import annotations

from typing import Any

from registry.contracts import (
    ContractModel, DocumentView, DraftView, OntologyProposalView, ProposalRequestIn, ReviewDecisionIn, ReviewPayload,
)
from registry import part_search  # CR-005 해석 메모 문장
from registry.agent_review import assess  # CR-013 예시의 판정은 판정 함수가 낸 값 그대로
from registry.issues import feedback_message
from registry.proposals.records import ERROR_MESSAGES

ONTOLOGY_VERSION = "0.3.0"
BOLT_PATH = ["MechanicalPart", "Fastener", "Bolt"]
BOLT_PATH_LABELS = ["기계 부품", "체결 부품", "볼트"]
CLASS_LABELS = {"HexBolt": "육각볼트", "HexFlangeBolt": "육각플랜지볼트"}
MATERIALS = [{"code": "SUS304", "label": "SUS304"}, {"code": "SUS316", "label": "SUS316"}, {"code": "SCM435", "label": "SCM435"}]
SURFACES = [
    {"code": "ZincPlated", "label": "아연도금"},
    {"code": "ZincChromate", "label": "아연도금+크로메이트"},
    {"code": "Plain", "label": "무처리"},
]

# (prop_key, label, required, datatype, canonical_unit, allowed)
HEX_BOLT_SPECS: list[tuple[str, str, bool, str, str | None, list[dict[str, str]]]] = [
    ("threadSize", "나사 규격", True, "string", None, []),
    ("length", "길이", True, "decimal", "mm", []),
    ("material", "재질", True, "concept", None, MATERIALS),
    ("surfaceTreatment", "표면처리", True, "concept", None, SURFACES),
    ("pitch", "피치", False, "decimal", "mm", []),
    ("strengthGrade", "강도 등급", True, "string", None, []),
    ("widthAcrossFlats", "이면폭", False, "decimal", "mm", []),
]
HEX_FLANGE_BOLT_SPECS = HEX_BOLT_SPECS[:6] + [("flangeDiameter", "플랜지 지름", True, "decimal", "mm", [])]

SPEC03 = {"review_id": "01JBX3K7Q2M4V8N6R1T5Y9W0ZC", "review_no": "rv-0003", "doc_id": "01JBX3K7PZ8D2F4H6J8K0M2N4Q", "doc_no": "doc-0003"}
SPEC03B = {"review_id": "01JBX9R2D4F6H8K0M2P4S6V8XA", "review_no": "rv-0009", "doc_id": "01JBX9R2C3E5G7J9N1Q3T5W7YB", "doc_no": "doc-0009"}
SPEC05 = {"review_id": "01JBX5M3N5P7R9T1V3X5Z7B9DC", "review_no": "rv-0005", "doc_id": "01JBX5M3K4M6P8S0V2Y4A6C8EF", "doc_no": "doc-0005"}
SPEC06 = {"review_id": "01JBX6P8R0T2W4Y6A8C0E2G4JD", "review_no": "rv-0006", "doc_id": "01JBX6P8N9Q1S3V5X7Z9B1D3FG", "doc_no": "doc-0006"}
SPEC07 = {"review_id": "01JBX7S1V3X5Z7B9D1F3H5K7ME", "review_no": "rv-0007", "doc_id": "01JBX7S0T2W4Y6A8C0E2G4J6NH", "doc_no": "doc-0007"}

KEY_PROPS = ["threadSize", "length", "material", "surfaceTreatment"]


def _block(block_id: str, text: str, kind: str = "text", sheet: str | None = None) -> dict[str, Any]:
    cell = block_id.split("!", 1)[1] if sheet else None
    return {"block_id": block_id, "kind": kind, "text": text, "page": None, "sheet": sheet, "cell": cell}


def _class(code: str | None, confidence: float, *, direct: bool = True, reason: str = "") -> dict[str, Any]:
    others = [c for c in CLASS_LABELS if c != code]
    return {
        "code": code,
        "label": CLASS_LABELS.get(code) if code else None,
        "confidence": confidence,
        "signals": {"direct_term": direct, "distinguishing_ok": code is not None, "competing": [], "sibling_evidence": []},
        "reason": reason,
        "path": [*BOLT_PATH, code] if code else [],
        "path_labels": [*BOLT_PATH_LABELS, CLASS_LABELS[code]] if code else [],
        "candidates": [{"code": c, "label": CLASS_LABELS[c], "rank_score": 0.0} for c in others],
    }


def _props(specs: list[tuple[str, str, bool, str, str | None, list[dict[str, str]]]], values: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """values에 없는 속성은 not_found로 채운다."""
    out = []
    for key, label, required, datatype, unit, allowed in specs:
        v = values.get(key)
        base = {
            "prop_key": key, "label": label, "required": required, "datatype": datatype,
            "canonical_unit": unit, "allowed": allowed,
        }
        if v is None:
            out.append({
                **base, "value": None, "unit": None, "raw_value": None, "candidates": None, "raw_text": None,
                "block_id": None, "presence": "not_found", "methods": ["llm", "code"], "confidence": 0.0,
                "source": "extracted", "status": "error" if required else "ok",
            })
            continue
        human = v.get("source") == "override"
        out.append({
            **base, "value": v.get("value"), "unit": unit if v.get("value") is not None and datatype == "decimal" else None,
            "raw_value": v.get("raw_value"), "candidates": v.get("candidates"), "raw_text": v.get("raw_text"),
            "block_id": v.get("block_id"), "presence": v.get("presence", "stated"),
            "methods": ["human", "code"] if human else ["llm", "code"], "confidence": 1.0 if human else v.get("confidence", 0.9),
            "source": "override" if human else "extracted", "status": v.get("status", "ok"),
        })
    return out


def _dup(part_no: str, label: str, class_code: str, score: float, verdict: str, *, doc: dict[str, Any], part: dict[str, Any],
         capped: bool = False, class_capped: bool = False, via: str = "key_props", source: str | None = None,
         candidates: dict[str, list[str]] | None = None) -> dict[str, Any]:
    """candidates: 모호한 문서 값의 후보 코드. 후보 중 하나가 기존 값과 같으면 일치(7절 유사도 3)."""
    candidates = candidates or {}

    def match(k: str) -> bool | None:
        if k in candidates:
            return part[k] in candidates[k]
        return None if doc.get(k) is None else doc[k] == part[k]

    matched = {k: match(k) for k in KEY_PROPS}
    return {
        "part_no": part_no, "label": label, "class_code": class_code, "score": score, "verdict": verdict,
        "capped": capped, "class_capped": class_capped, "via": via, "supplier_part_source": source,
        "key_values": {k: {"doc": doc.get(k), "part": part[k]} for k in KEY_PROPS},
        "matched": matched,
        "conflicts": {k: {"doc": doc[k], "part": part[k]} for k in KEY_PROPS if matched[k] is False},
    }


B10234 = {"threadSize": "M8", "length": 30, "material": "SUS304", "surfaceTreatment": "ZincPlated"}
F2001 = {"threadSize": "M8", "length": 25, "material": "SUS304", "surfaceTreatment": "ZincPlated"}
B10234_LABEL = "육각볼트 M8 30mm SUS304 아연도금"
F2001_LABEL = "육각플랜지볼트 M8 25mm SUS304 아연도금"
FULL_ACTIONS = ["approve", "edit", "set_class", "reject"]
CLASS_ONLY_ACTIONS = ["set_class", "reject"]

STS = {"material": ["SUS304", "SUS316"]}
SPEC03_LINE = "BOLT, HEX M8-30 STS Zn"
SPEC03_BLOCKS = [_block("b1", "설계팀 BOM 발췌"), _block("b2", SPEC03_LINE)]


def _spec03_values(**overrides: dict[str, Any]) -> dict[str, dict[str, Any]]:
    line = {"raw_text": SPEC03_LINE, "block_id": "b2"}
    values = {
        "threadSize": {"value": "M8", "raw_value": "M8", "confidence": 0.75, **line},
        "length": {"value": 30.0, "raw_value": "30", "confidence": 0.75, **line},
        "material": {"value": None, "raw_value": "STS", "candidates": ["SUS304", "SUS316"], "confidence": 0.5, "status": "error", **line},
        "surfaceTreatment": {"value": "ZincPlated", "raw_value": "Zn", "confidence": 0.9, **line},
    }
    return {**values, **overrides}


def spec03_round1() -> dict[str, Any]:
    return {
        **SPEC03, "ontology_version": ONTOLOGY_VERSION, "review_round": 1,
        "class": _class("HexBolt", 0.9, reason="'BOLT, HEX' 표기와 M8-30 규격이 육각볼트를 가리킨다."),
        "blocks": SPEC03_BLOCKS,
        "properties": _props(HEX_BOLT_SPECS, _spec03_values()),
        "issues": [
            {"stage": "normalize", "level": "warning", "prop_key": "material", "code": "ambiguous",
             "message": "STS는 SUS304·SUS316 중 하나", "data": {"candidates": ["SUS304", "SUS316"]}},
            {"stage": "validate", "level": "error", "prop_key": "material", "code": "unresolved_concept",
             "message": "재질을 개념 코드로 정하지 못했다(원문 STS)", "data": None},
            {"stage": "validate", "level": "error", "prop_key": "strengthGrade", "code": "missing_required",
             "message": "필수 속성 강도 등급의 값이 없다", "data": None},
        ],
        "duplicates": [
            _dup("P-00000000001", B10234_LABEL, "HexBolt", 1.0, "suspected", capped=True,
                 doc={**B10234, "material": "STS"}, part=B10234, candidates=STS),
            _dup("P-00000000003", F2001_LABEL, "HexFlangeBolt", 0.75, "suspected", capped=True, class_capped=True,
                 doc={**B10234, "material": "STS"}, part=F2001, candidates=STS),
        ],
        "allowed_actions": FULL_ACTIONS,
        "approve_blockers": ["unresolved_concept:material", "missing_required:strengthGrade"],
    }


def spec03_round2() -> dict[str, Any]:
    """edit(material SUS304, strengthGrade A2-70) 뒤. 오류 0건, P-00000000001 confirmed."""
    human = {"source": "override", "raw_text": SPEC03_LINE, "block_id": "b2"}
    values = _spec03_values(
        material={"value": "SUS304", "raw_value": "SUS304", **human},
        strengthGrade={"value": "A2-70", "raw_value": "A2-70", **human},
    )
    return {
        **spec03_round1(), "review_round": 2,
        "properties": _props(HEX_BOLT_SPECS, values),
        "issues": [
            {"stage": "dedupe", "level": "warning", "prop_key": None, "code": "duplicate_confirmed",
             "message": "P-00000000001과 같은 부품으로 판정됐다. 승인하려면 P-00000000001에 연결해야 한다", "data": {"part_no": "P-00000000001"}},
        ],
        "duplicates": [
            _dup("P-00000000001", B10234_LABEL, "HexBolt", 1.0, "confirmed", doc=B10234, part=B10234),
            _dup("P-00000000003", F2001_LABEL, "HexFlangeBolt", 0.75, "suspected", class_capped=True, doc=B10234,
                 part=F2001),
        ],
        "approve_blockers": [],
    }


def spec03_stale() -> dict[str, Any]:
    """같은 부품 문서 B를 신규로 승인했는데 그 사이 A가 P-00000000004로 먼저 등록됨(register → stale → dedupe → review)."""
    p1 = {"threadSize": "M8", "length": 30, "material": "SUS316", "surfaceTreatment": "ZincPlated"}
    human = {"source": "override", "raw_text": SPEC03_LINE, "block_id": "b2"}
    values = _spec03_values(
        material={"value": "SUS316", "raw_value": "SUS316", **human},
        strengthGrade={"value": "A4-80", "raw_value": "A4-80", **human},
    )
    return {
        **spec03_round1(), **SPEC03B, "review_round": 3,
        "properties": _props(HEX_BOLT_SPECS, values),
        "issues": [
            {"stage": "dedupe", "level": "warning", "prop_key": None, "code": "duplicate_confirmed",
             "message": "P-00000000004와 같은 부품으로 판정됐다. 승인하려면 P-00000000004에 연결해야 한다", "data": {"part_no": "P-00000000004"}},
            {"stage": "register", "level": "error", "prop_key": None, "code": "duplicate_appeared",
             "message": "검토 중 같은 부품이 P-00000000004로 먼저 등록돼 신규 등록을 되돌렸다", "data": {"part_no": "P-00000000004"}},
        ],
        "duplicates": [
            _dup("P-00000000004", "육각볼트 M8 30mm SUS316 아연도금", "HexBolt", 1.0, "confirmed", doc=p1, part=p1),
            _dup("P-00000000001", B10234_LABEL, "HexBolt", 0.75, "suspected", doc=p1, part=B10234),
        ],
        # reserve·register 단계 이슈는 재개 때 비워지므로 승인을 막지 않는다(6절 무효화 표)
        "approve_blockers": [],
    }


SPEC05_BLOCKS = [
    _block("Sheet1!A1", "품명: HEX BOLT", "kv", "Sheet1"),
    _block("Sheet1!A2", "Supplier P/N: HB-0830", "kv", "Sheet1"),
    _block("Sheet1!A3", "규격: M8 x 30", "kv", "Sheet1"),
    _block("Sheet1!A4", "재질: SUS304", "kv", "Sheet1"),
    _block("Sheet1!A5", "표면처리: Zn", "kv", "Sheet1"),
    _block("Sheet1!A6", "강도: A2-70", "kv", "Sheet1"),
]


def spec05_doc_supplier_part() -> dict[str, Any]:
    def at(row: int, value: Any, raw: str) -> dict[str, Any]:
        b = SPEC05_BLOCKS[row]
        return {"value": value, "raw_value": raw, "raw_text": b["text"], "block_id": b["block_id"], "confidence": 0.95}

    return {
        **SPEC05, "ontology_version": ONTOLOGY_VERSION, "review_round": 1,
        "class": _class("HexBolt", 0.9, reason="'HEX BOLT' 품명이 육각볼트를 가리킨다."),
        "blocks": SPEC05_BLOCKS,
        "properties": _props(HEX_BOLT_SPECS, {
            "threadSize": at(2, "M8", "M8"), "length": at(2, 30.0, "30"), "material": at(3, "SUS304", "SUS304"),
            "surfaceTreatment": at(4, "ZincPlated", "Zn"), "strengthGrade": at(5, "A2-70", "A2-70"),
        }),
        "issues": [
            {"stage": "dedupe", "level": "warning", "prop_key": None, "code": "duplicate_confirmed",
             "message": "문서의 협력사 품번 HB-0830이 P-00000000001에 연결돼 있다. 승인하려면 P-00000000001에 연결해야 한다",
             "data": {"part_no": "P-00000000001"}},
        ],
        "duplicates": [
            _dup("P-00000000001", B10234_LABEL, "HexBolt", 1.0, "confirmed", doc=B10234, part=B10234,
                 via="supplier_part_no", source="document"),
        ],
        "allowed_actions": FULL_ACTIONS,
        "approve_blockers": [],
    }


# ---- 협력사·단가(KAN-supplier-price 8절). 화면 설명용 예시다: 값은 gold 견적서(quote_01·quote_07)와 같은 모양이다
CURRENCIES = [{"code": "KRW", "label": "원화"}, {"code": "USD", "label": "미국 달러"}, {"code": "EUR", "label": "유로"},
              {"code": "JPY", "label": "일본 엔"}, {"code": "CNY", "label": "중국 위안"}]
QUOTE_SUPPLIER_BLOCK = _block("q1", "공급자: 가상 협력사 A")
QUOTE_ROW_BLOCK = _block("q2", "품명=볼트 | 규격=M8 X 30 | 수량=1,000 | 단가=120 | 금액=120,000", "table_row")
QUOTE_CURRENCY_BLOCK = _block("q3", "* 통화: KRW")


def _quote_value(key: str, label: str, datatype: str, value: str | None, raw: str | None, block: dict[str, Any],
                 **changes: Any) -> dict[str, Any]:
    return {
        "quote_key": key, "label": label, "datatype": datatype, "value": value, "raw_value": raw, "candidates": None,
        "raw_text": raw, "block_id": None if raw is None else block["block_id"], "presence": "stated" if raw else "not_found",
        "methods": ["llm", "code"], "confidence": 0.9, "source": "extracted", "status": "ok",
        "allowed": CURRENCIES if key == "currency" else [], **changes,
    }


def _quote_view(supplier: dict[str, Any] | None, values: list[dict[str, Any]], **changes: Any) -> dict[str, Any]:
    return {"supplier": supplier, "values": values, "can_confirm_supplier": False, "price_conflict": None,
            "can_accept_price_change": False, **changes}


QUOTE_VALUES = [
    _quote_value("unit_price", "단가", "decimal", "120", "120", QUOTE_ROW_BLOCK),
    _quote_value("currency", "통화", "concept", "KRW", "KRW", QUOTE_CURRENCY_BLOCK),
    _quote_value("quantity", "수량", "decimal", "1000", "1,000", QUOTE_ROW_BLOCK),
    _quote_value("amount", "금액", "decimal", "120000", "120,000", QUOTE_ROW_BLOCK),
]
DOC_SUPPLIER_A = {"code": "SupplierA", "name": "가상 협력사 A", "source": "document", "doc_name": "가상 협력사 A",
                  "raw_text": "공급자: 가상 협력사 A", "block_id": "q1", "confidence": 0.9, "matched": True}


def spec03_quote_unconfirmed() -> dict[str, Any]:
    """문서에서 읽은 협력사가 마스터와 일치하지만 사람이 확인해야 단가를 저장한다(supplier_unconfirmed). 단가는 정규형 문자열이다."""
    base = spec03_round2()
    return {**base, "blocks": [*SPEC03_BLOCKS, QUOTE_SUPPLIER_BLOCK, QUOTE_ROW_BLOCK, QUOTE_CURRENCY_BLOCK],
            "supplier_unconfirmed": True, "quote": _quote_view(DOC_SUPPLIER_A, QUOTE_VALUES, can_confirm_supplier=True)}


def spec03_quote_currency_missing() -> dict[str, Any]:
    """통화가 문서에 없다: currency_unknown(오류)이 승인을 막고, 검토자가 quote_edits로 통화를 정한다."""
    values = [QUOTE_VALUES[0], _quote_value("currency", "통화", "concept", None, None, QUOTE_CURRENCY_BLOCK, status="error"),
              *QUOTE_VALUES[2:]]
    issue = {"stage": "validate", "level": "error", "prop_key": "currency", "code": "currency_unknown",
             "message": "단가가 있으나 통화를 정할 수 없습니다(문서에 통화가 없음). 통화를 지정해 주세요",
             "data": {"raw_value": None, "candidates": None}}
    base = spec03_round2()
    return {**base, "blocks": [*SPEC03_BLOCKS, QUOTE_SUPPLIER_BLOCK, QUOTE_ROW_BLOCK],
            "issues": [issue, *base["issues"]], "approve_blockers": ["currency_unknown:currency"],
            "supplier_unconfirmed": True, "quote": _quote_view(DOC_SUPPLIER_A, values, can_confirm_supplier=True)}


def spec03_quote_price_conflict() -> dict[str, Any]:
    """업로드에서 협력사를 지정했고(source=input) 같은 (협력사, 부품)에 다른 단가가 있어 등록이 되돌아왔다(price_conflict).
    기존 단가와 새 단가는 각자 통화로 따로 보인다."""
    data = {"supplier": "SupplierA", "part_no": "P-00000000001", "existing_unit_price": "120", "existing_currency": "KRW",
            "unit_price": "150", "currency": "KRW"}
    issue = {"stage": "register", "level": "error", "prop_key": None, "code": "price_conflict",
             "message": feedback_message("price_conflict", **data), "data": data}
    supplier = {**DOC_SUPPLIER_A, "source": "input", "doc_name": None, "raw_text": None, "block_id": None, "confidence": 0.0,
                "matched": False}
    values = [_quote_value("unit_price", "단가", "decimal", "150", "150", QUOTE_ROW_BLOCK), *QUOTE_VALUES[1:]]
    base = spec03_round2()
    return {**base, "review_round": 3, "blocks": [*SPEC03_BLOCKS, QUOTE_ROW_BLOCK, QUOTE_CURRENCY_BLOCK],
            "issues": [*base["issues"], issue],
            "quote": _quote_view(supplier, values, price_conflict=data, can_accept_price_change=True)}


SPEC06_LINE = "볼트 M8×20, SUS304, 생지, 강도 구분 A2-70"
SPEC06_BLOCKS = [_block("b1", "협력사 A 견적 사양"), _block("b2", SPEC06_LINE)]


def spec06_low_confidence() -> dict[str, Any]:
    return {
        **SPEC06, "ontology_version": ONTOLOGY_VERSION, "review_round": 1,
        "class": _class("HexBolt", 0.6, direct=False, reason="품명이 '볼트'뿐이라 육각 머리 여부를 원문에서 확인할 수 없다."),
        "blocks": SPEC06_BLOCKS,
        "properties": [],
        "issues": [
            {"stage": "map_class", "level": "warning", "prop_key": None, "code": "low_confidence",
             "message": "매핑 점수 0.6이 임계값 0.70보다 낮다", "data": {"score": 0.6, "threshold": 0.7}},
        ],
        "duplicates": [],
        "allowed_actions": CLASS_ONLY_ACTIONS,
        "approve_blockers": [],
    }


def spec06_after_set_class() -> dict[str, Any]:
    line = {"raw_text": SPEC06_LINE, "block_id": "b2", "confidence": 0.75}
    return {
        **spec06_low_confidence(), "review_round": 2,
        "properties": _props(HEX_BOLT_SPECS, {
            "threadSize": {"value": "M8", "raw_value": "M8", **line},
            "length": {"value": 20.0, "raw_value": "20", **line},
            "material": {"value": "SUS304", "raw_value": "SUS304", **line},
            "surfaceTreatment": {"value": "Plain", "raw_value": "생지", "presence": "stated_none", **line},
            "strengthGrade": {"value": "A2-70", "raw_value": "A2-70", **line},
        }),
        "issues": [],
        "allowed_actions": FULL_ACTIONS,
    }


def spec07_no_class() -> dict[str, Any]:
    return {
        **SPEC07, "ontology_version": ONTOLOGY_VERSION, "review_round": 1,
        "class": _class(None, 0.0, direct=False, reason="부품 사양이 아니라 납기 일정과 견적 요청 안내문이다."),
        "blocks": [
            _block("b1", "협력사 B 납기 일정 안내"),
            _block("b2", "11월 발주분은 2주 뒤 출하 예정입니다. 견적 요청은 영업 담당에게 보내 주세요."),
        ],
        "properties": [],
        "issues": [
            {"stage": "map_class", "level": "warning", "prop_key": None, "code": "low_confidence",
             "message": "맞는 클래스가 없다(매핑 점수 0)", "data": {"score": 0.0, "threshold": 0.7}},
        ],
        "duplicates": [],
        "allowed_actions": CLASS_ONLY_ACTIONS,
        "approve_blockers": [],
    }


SPEC08 = {"review_id": "01JBX8V4Y6A8C0E2G4J6M8P0RF", "review_no": "rv-0008", "doc_id": "01JBX8V3W5Z7B9D1F3H5K7N9QJ", "doc_no": "doc-0008"}
SPEC08_BLOCKS = [_block("b1", "협력사 A 견적 사양"), _block("b2", "육각너트 M8, SUS304, 높이 6.5mm")]
NUT_PROPOSAL_ID = "01JBX8W0A2C4E6G8J0M2P4S6VK"


def spec08_nut_low_confidence() -> dict[str, Any]:
    """온톨로지에 없는 종류(너트). 가장 가까운 클래스로 저신뢰 매핑돼 추출 전에 멈췄다."""
    return {
        **SPEC08, "ontology_version": ONTOLOGY_VERSION, "review_round": 1,
        "class": _class("HexBolt", 0.35, direct=False, reason="품명이 '육각너트'인데 너트 클래스가 없다. 가장 가까운 클래스는 육각볼트다."),
        "blocks": SPEC08_BLOCKS,
        "properties": [],
        "issues": [
            {"stage": "map_class", "level": "warning", "prop_key": None, "code": "low_confidence",
             "message": "매핑 점수 0.35가 임계값 0.70보다 낮다", "data": {"score": 0.35, "threshold": 0.7}},
        ],
        "duplicates": [],
        "allowed_actions": CLASS_ONLY_ACTIONS,
        "approve_blockers": [],
    }


def _quote(text: str) -> dict[str, str]:
    return {"block_id": "b2", "quote": text}


def nut_proposal(status: str = "draft", **changes: Any) -> dict[str, Any]:
    """OntologyProposalView 예시. 새 계열 루트(Nut)와 리프(HexNut), 새 속성 하나."""
    base: dict[str, Any] = {
        "proposal_id": NUT_PROPOSAL_ID, "review_id": SPEC08["review_id"], "review_round": 1, "status": status,
        "base_version": ONTOLOGY_VERSION, "requested_by": "kim", "requested_at": "2026-11-01T10:00:00+09:00",
        "request_count": 1, "target_class": "HexNut",
        "classes": [
            {"code": "Nut", "parent": "Fastener", "label_ko": "너트", "label_en": "Nut", "definition": "볼트와 짝을 이루는 암나사 체결 부품",
             "terms": [], "key_properties": [
                 {"prop": "threadSize", "blocking": True, "weight": None, "tolerance": None, "tolerance_type": None},
                 {"prop": "material", "blocking": False, "weight": None, "tolerance": None, "tolerance_type": None},
             ], "distinguishing": [], "quote": _quote("육각너트 M8")},
            {"code": "HexNut", "parent": "Nut", "label_ko": "육각너트", "label_en": "Hex nut", "definition": "머리가 육각인 너트",
             "terms": ["육각 너트"], "key_properties": [], "distinguishing": ["nutHeight"], "quote": _quote("육각너트 M8")},
        ],
        "properties": [
            {"key": "nutHeight", "label_ko": "너트 높이", "label_en": "Nut height", "datatype": "decimal", "canonical_unit": "mm",
             "scheme": None, "quote": _quote("높이 6.5mm")},
        ],
        "constraints": [
            {"class_code": "Nut", "prop": "threadSize", "required": True, "suggested_required": True, "reused": True},
            {"class_code": "Nut", "prop": "material", "required": False, "suggested_required": True, "reused": True},
            {"class_code": "HexNut", "prop": "nutHeight", "required": True, "suggested_required": False, "reused": False},
        ],
        "concepts": [],
        "reason": "문서의 품명이 육각너트이고 기존 온톨로지에는 너트 계열이 없다.",
        "check": {"errors": [], "warnings": [
            {"code": "tolerance_missing", "target": "Class:Nut", "message": "decimal 핵심 속성에 tolerance가 없다"},
        ], "impacts": []},
        "decided_by": None, "decision_reason": None, "applied_version": None, "superseded_by": None,
        "error_code": None, "error": None,
    }
    return {**base, **changes}


def nut_proposal_failed() -> dict[str, Any]:
    empty = {"target_class": None, "classes": [], "properties": [], "constraints": [], "concepts": [], "reason": None, "check": None}
    return nut_proposal("failed", **empty, error_code="llm_error", error=ERROR_MESSAGES["llm_error"])


def spec08_document() -> dict[str, Any]:
    return {**spec03_document(), **SPEC08, "filename": "spec_08_hex_nut.txt", "supplier": "SupplierA"}


def spec08_draft(proposal: dict[str, Any] | None, *, proposal_state: str | None, can_request: bool = False,
                 suggestion: dict[str, Any] | None = None) -> dict[str, Any]:
    return {
        **spec08_nut_low_confidence(), "document": {**spec08_document(), "proposal_state": proposal_state},
        "pending_edits": {}, "pending_edits_stale": False,
        "ontology_proposal": proposal, "class_suggestion": suggestion, "can_request_proposal": can_request,
        "class_assignment": None,
        "resume_actions": CLASS_ONLY_ACTIONS,  # 추출 전이라 recheck가 없다(CR-004 D7)
        "agent_assessment": _agent(spec08_nut_low_confidence()),  # 클래스 미정·분류 불확실이라 사람 검토
    }


NUT_APPLIED = "0.4.0"
NUT_SUGGESTION = {"class_code": "HexNut", "label": "육각너트", "ontology_version": NUT_APPLIED, "proposal_id": NUT_PROPOSAL_ID}


RESUME_EXAMPLES: dict[str, dict[str, Any]] = {
    "edit": {"action": "edit", "reviewer": "kim", "review_round": 1, "edits": {"material": "SUS304", "strengthGrade": "A2-70"}},
    "approve_link": {"action": "approve", "reviewer": "kim", "review_round": 2, "link_to": "P-00000000001"},
    "approve_link_conflicts": {"action": "approve", "reviewer": "kim", "review_round": 1, "link_to": "P-00000000003",
                               "accept_conflicts": True, "comment": "길이 표기 오류 확인"},
    "approve_confirm_doc_supplier_part": {"action": "approve", "reviewer": "kim", "review_round": 1, "link_to": "P-00000000001",
                                          "confirm_doc_supplier_part_no": True},
    "set_class": {"action": "set_class", "reviewer": "kim", "review_round": 1, "class_code": "HexFlangeBolt"},
    "set_class_same": {"action": "set_class", "reviewer": "kim", "review_round": 1, "class_code": "HexBolt",
                       "comment": "저신뢰 매핑이지만 클래스 맞음, 추출 진행"},
    "reject": {"action": "reject", "reviewer": "kim", "review_round": 1, "reject_reason": "NOT_PART", "comment": "볼트 아님"},
    "recheck": {"action": "recheck", "reviewer": "kim", "review_round": 1},  # CR-004 D6: 값은 그대로, 중복만 다시
    # 협력사·단가: 문서에서 읽은 협력사 확인, 단가 변경 허용, 견적 값 수정(quote_edits는 속성 edits와 따로 온다)
    "approve_confirm_supplier": {"action": "approve", "reviewer": "kim", "review_round": 2, "link_to": "P-00000000001",
                                 "confirm_doc_supplier": True},
    "approve_accept_price_change": {"action": "approve", "reviewer": "kim", "review_round": 3, "link_to": "P-00000000001",
                                    "accept_price_change": True, "comment": "협력사 단가 인상 통보 확인"},
    "edit_quote": {"action": "edit", "reviewer": "kim", "review_round": 1, "quote_edits": {"currency": "KRW"}},
}

STAGE_NAMES = ["upload", "parse", "map_class", "extract", "validate", "dedupe", "review", "register"]


def spec03_document(status: str = "in_review", round_no: int = 1) -> dict[str, Any]:
    review_at = STAGE_NAMES.index("review")
    stages = [{"name": n, "state": "done" if i < review_at else ("running" if i == review_at else "waiting")}
              for i, n in enumerate(STAGE_NAMES)]
    return {
        **SPEC03, "filename": "spec_03_bom_sts.txt", "supplier": None, "supplier_part_no": None,
        "status": status, "current_stage": "review", "stages": stages, "review_round": round_no,
        "part_no": None, "failed_reason": None, "last_action": None, "duplicate_of": None, "proposal_state": None,
        "uploaded_at": "2026-10-30T10:00:00+09:00", "updated_at": "2026-10-30T10:00:12+09:00",
        # CR-004(사유·재확인은 queue_document가 채운다), CR-006(단건 업로드: 텍스트 원본 보관, 묶음 아님)
        "review_reasons": None, "recheck": None, "source_kind": "text", "batch": None, "relative_path": None,
    }


def approve_action_done() -> dict[str, Any]:
    return {
        "action_id": f"{SPEC03['review_id']}-r2", "review_id": SPEC03["review_id"], "kind": "approve", "status": "done",
        "result": {"review_status": "registered", "review_round": 2, "part_no": "P-00000000001", "returned_issues": []},
        "error": None,
    }


def approve_action_returned() -> dict[str, Any]:
    return {
        "action_id": f"{SPEC03['review_id']}-r2", "review_id": SPEC03["review_id"], "kind": "approve", "status": "done",
        "result": {"review_status": "in_review", "review_round": 3, "part_no": None, "returned_issues": [
            {"stage": "reserve", "level": "error", "prop_key": None, "code": "duplicate_unresolved",
             "message": "confirmed 후보 P-00000000001이 있어 신규 등록할 수 없다. P-00000000001에 연결하거나 반려한다", "data": None},
        ]},
        "error": None,
    }


def _value(key: str, label: str, datatype: str, value: Any, unit: str | None, display: str) -> dict[str, Any]:
    return {"prop_key": key, "label": label, "datatype": datatype, "value": value, "unit": unit, "display": display}


def b10234_part() -> dict[str, Any]:
    return {
        "part_no": "P-00000000001", "label": B10234_LABEL, "class_code": "HexBolt", "class_label": "육각볼트",
        "path": [*BOLT_PATH, "HexBolt"], "path_labels": [*BOLT_PATH_LABELS, "육각볼트"],
        "values": [
            _value("threadSize", "나사 규격", "string", "M8", None, "M8"),
            _value("length", "길이", "decimal", 30.0, "mm", "30 mm"),
            _value("material", "재질", "concept", "SUS304", None, "SUS304"),
            _value("surfaceTreatment", "표면처리", "concept", "ZincPlated", None, "아연도금"),
            _value("strengthGrade", "강도 등급", "string", "A2-70", None, "A2-70"),
        ],
        "supplier_parts": [{"supplier": "SupplierB", "supplier_name": "가상 협력사 B", "supplier_part_no": "HB-0830", "source": "seed"}],
        "documents": [{"doc_id": SPEC03["doc_id"], "doc_no": SPEC03["doc_no"], "filename": "spec_03_bom_sts.txt",
                       "review_id": SPEC03["review_id"], "review_no": SPEC03["review_no"], "linked_at": "2026-10-30T10:05:00+09:00"}],
        "created_at": "2026-10-01T09:00:00+09:00", "created_by_review": None, "origin": "seed",
        "supplies": [], "supplies_total": 0,
    }


def b10234_part_supplies() -> dict[str, Any]:
    """협력사 단가가 있는 부품 상세. 통화가 다르면 그룹을 나눈다(합산·환산 없음)."""
    row = {"source": "document", "review_id": SPEC03["review_id"]}
    return {**b10234_part(), "supplies": [
        {"currency": "KRW", "currency_label": "원화", "rows": [
            {"supplier": "SupplierA", "supplier_name": "가상 협력사 A", "unit_price": "120", **row},
            {"supplier": "SupplierB", "supplier_name": "가상 협력사 B", "unit_price": "118.5", "source": "input", "review_id": None}]},
        {"currency": "USD", "currency_label": "미국 달러", "rows": [
            {"supplier": "SupplierC", "supplier_name": "협력사 C", "unit_price": "0.09", **row}]},
    ], "supplies_total": 3}


def class_tree() -> dict[str, Any]:
    def leaf(code: str, count: int) -> dict[str, Any]:
        return {"code": code, "label": CLASS_LABELS[code], "leaf": True, "part_count": count, "children": []}

    bolt = {"code": "Bolt", "label": "볼트", "leaf": False, "part_count": 3, "children": [leaf("HexBolt", 2), leaf("HexFlangeBolt", 1)]}
    fastener = {"code": "Fastener", "label": "체결 부품", "leaf": False, "part_count": 3, "children": [bolt]}
    return {"code": "MechanicalPart", "label": "기계 부품", "leaf": False, "part_count": 3, "children": [fastener]}


# ---------------------------------------------------------------- CR-004 검토 사유·재확인·결정 이력

RECHECK_PART_NO = "P-00000000004"  # spec03을 검토하는 사이 같은 블로킹 키로 다른 검토 건이 신규 등록한 품번
# 사유 칩의 짧은 이름. 실제 값은 issues.py 등록부 IssueCode.label(CR-004 U1)이 정한다. 예시는 화면 설명용이다
REASON_LABELS = {"unresolved_concept": "개념 미확정", "missing_required": "필수 값 없음", "ambiguous": "모호한 값",
                 "duplicate_confirmed": "같은 부품 확정"}


def _reason(code: str, level: str, kind: str = "state", count: int = 1) -> dict[str, Any]:
    return {"code": code, "label": REASON_LABELS[code], "level": level, "kind": kind, "count": count}


def _top_duplicate(payload: dict[str, Any]) -> dict[str, Any]:
    top = payload["duplicates"][0]
    return {k: top[k] for k in ("part_no", "label", "score", "verdict", "via")}


def spec03_reasons() -> dict[str, Any]:
    """spec03 라운드 1: 승인 차단 오류 둘 → blocked. 순서는 차단(error·state) → feedback → 그 밖의 error → warning(D14)."""
    payload = spec03_round1()
    return {
        "group": "blocked", "approvable": False, "blocker_count": len(payload["approve_blockers"]), "pending_edit_count": 0,
        "reasons": [_reason("unresolved_concept", "error"), _reason("missing_required", "error"), _reason("ambiguous", "warning")],
        "returned": False, "duplicate_count": len(payload["duplicates"]), "top_duplicate": _top_duplicate(payload),
        "agent_assessment": _agent(payload),
    }


def _agent(payload: dict[str, Any]) -> dict[str, Any]:
    """CR-013 에이전트 판정. 손으로 쓰지 않고 agent_review.assess로 만든다(판정 규칙과 예시가 어긋나지 않게)."""
    return assess(payload).model_dump(mode="json")


def spec05_reasons() -> dict[str, Any]:
    """spec05: 문서의 협력사 품번이 기존 품번에 연결돼 있다(confirmed) → link_required(연결로만 승인)."""
    payload = spec05_doc_supplier_part()
    return {
        "group": "link_required", "approvable": True, "blocker_count": 0, "pending_edit_count": 0,
        "reasons": [_reason("duplicate_confirmed", "warning")],
        "returned": False, "duplicate_count": len(payload["duplicates"]), "top_duplicate": _top_duplicate(payload),
        "agent_assessment": _agent(payload),  # 협력사 품번 근거라 사람 검토(via_supplier_part)
    }


def spec03_queue_document() -> dict[str, Any]:
    """검토 대기 목록(A-21)에 보이는 spec03: 사유와 재확인 표시를 채운 DocumentView."""
    return {**spec03_document(), "review_reasons": spec03_reasons(),
            "recheck": {"part_nos": [RECHECK_PART_NO], "total": 1}}


def spec05_queue_document() -> dict[str, Any]:
    return {
        **spec03_document(), **SPEC05, "filename": "spec_05_supplier_known.xlsx", "supplier": "SupplierB",
        "uploaded_at": "2026-10-30T11:00:00+09:00", "updated_at": "2026-10-30T11:00:09+09:00",
        "source_kind": "spreadsheet", "review_reasons": spec05_reasons(),
    }


def review_queue_page() -> dict[str, Any]:
    """A-21 '전체' 탭 첫 쪽(오래된 순). 개수는 탭·묶음 필터 전이다(D13)."""
    return {
        "items": [spec03_queue_document(), spec05_queue_document()], "total": 2, "page": 1, "size": 50,
        "counts": {"total": 2, "approvable_total": 1, "needs_action_total": 1, "class_pending": 0, "blocked": 1,
                   "pending_edits": 0, "link_required": 1, "approvable": 0, "unsummarized": 0, "recheck": 1},
    }


def recheck_action_done() -> dict[str, Any]:
    """A-19 중복 다시 확인이 끝났다. 값은 그대로, 다음 라운드로 멈춘다(보통 in_review)."""
    return {
        "action_id": f"{SPEC03['review_id']}-r1", "review_id": SPEC03["review_id"], "kind": "recheck", "status": "done",
        "result": {"review_status": "in_review", "review_round": 2, "part_no": None, "returned_issues": []},
        "error": None,
    }


def _history_entry(round_no: int, action: str, decided_at: str, outcome: str, **fields: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "action_id": f"{SPEC03['review_id']}-r{round_no}", "review_round": round_no, "action": action, "reviewer": "kim",
        "decided_at": decided_at, "comment": "", "comment_truncated": False, "reject_reason": None, "class_code": None,
        "link_to": None, "accept_conflicts": False, "confirm_doc_supplier_part_no": False, "edits": {},
        "discarded_edits": {}, "outcome": outcome, "returned_issues": [],
    }
    return {**base, **fields}


def review_history_registered() -> dict[str, Any]:
    """A-20. 수정 반영 → 신규 승인이 예약에서 되돌아옴 → 계약에 맞지 않는 수정(반영 안 됨) → 연결 승인으로 등록(D17)."""
    unresolved = {"stage": "reserve", "level": "error", "prop_key": None, "code": "duplicate_unresolved",
                  "message": feedback_message("duplicate_unresolved", part_no="P-00000000001"), "data": {"part_no": "P-00000000001"}}
    invalid = {"stage": "review", "level": "error", "prop_key": None, "code": "invalid_decision",
               "message": feedback_message("invalid_decision", "unknown_edit", props="headType"), "data": {"reason": "unknown_edit"}}
    return {
        **{k: SPEC03[k] for k in ("review_id", "review_no")}, "status": "registered", "part_no": "P-00000000001",
        "entries": [
            _history_entry(1, "edit", "2026-10-30T10:03:00+09:00", "applied",
                           edits={"material": "SUS304", "strengthGrade": "A2-70"}),
            _history_entry(2, "approve", "2026-10-30T10:04:00+09:00", "returned", comment="신규 품번으로 등록 요청",
                           returned_issues=[unresolved]),
            _history_entry(3, "edit", "2026-10-30T10:05:00+09:00", "not_applied", edits={"headType": "hex"},
                           returned_issues=[invalid]),
            _history_entry(4, "approve", "2026-10-30T10:06:00+09:00", "applied", link_to="P-00000000001",
                           comment="P-00000000001과 같은 부품이라 연결"),
        ],
        "omitted": 0,
    }


def invalid_reviewer_error() -> dict[str, Any]:
    """422 INVALID_REQUEST(검토자 이름이 공백만). details에 입력 원문을 싣지 않는다(CR-004 6.5절)."""
    return {"error": {
        "code": "INVALID_REQUEST", "message": "요청 형식이 계약과 맞지 않습니다",
        "details": {"errors": [{"loc": ["body", "reviewer"], "msg": "Value error, 공백만으로 된 이름은 쓸 수 없습니다"}]},
    }}


# ---------------------------------------------------------------- CR-005 부품 속성 검색(A-22·A-23)
# 시드(P-00000000001·P-00000000003)와 ontology/로 A-22·A-23이 실제로 내는 응답이다. created_at만 표시용 고정 시각
# (tests/unit/test_part_search_api.py가 실제 응답과 같은지 고정한다)

SEARCH_CREATED_AT = "2026-10-01T09:00:00+09:00"
SEARCH_PARTS = {  # 품번 → (제목, 클래스)
    "P-00000000001": ("육각볼트 M8 30mm SUS304 아연도금 1.25mm", "HexBolt"),
    "P-00000000003": ("육각플랜지볼트 M8 25mm SUS304 아연도금 1.25mm", "HexFlangeBolt"),
}
UNIT_ASSUMED_NOTE = "단위 없음, 기준 단위(mm)로 간주"


def _equals(key: str, value: str) -> dict[str, str]:
    return {"kind": "equals", "prop_key": key, "value": value}


SEARCH_BOLT_M8_STAINLESS = {"class_code": "Bolt", "mode": "all", "criteria": [
    _equals("threadSize", "M8"), _equals("material", "Stainless"),
    {"kind": "range", "prop_key": "length", "min": "25", "max": "35"}]}
SEARCH_RANGE_MIN_ONLY = {"class_code": "HexBolt", "criteria": [{"kind": "range", "prop_key": "length", "min": "2.5 cm"}]}
SEARCH_SIMILAR = {"class_code": "Bolt", "mode": "similar", "criteria": [
    _equals("threadSize", "m8"), _equals("length", "3 cm"), _equals("surfaceTreatment", "ZincPlated")]}
SEARCH_INVALID = {"class_code": "Bolt", "criteria": [
    _equals("headStyle", "M8"), {"kind": "range", "prop_key": "length", "min": "40", "max": "3 cm"}]}
SEARCH_TOO_BROAD = {"class_code": "Bolt", "criteria": [{"kind": "range", "prop_key": "length", "min": "20"}]}


def _criterion_view(key: str, label: str, datatype: str, kind: str, display: str, *, values: list[Any] | None = None,
                    low: float | None = None, high: float | None = None, unit: str | None = None,
                    notes: list[str] | None = None, blocking: bool = False) -> dict[str, Any]:
    return {"prop_key": key, "label": label, "datatype": datatype, "kind": kind, "values": values or [], "min": low,
            "max": high, "unit": unit, "display": display, "notes": notes or [], "inferred": False, "blocking": blocking}


THREAD_M8_VIEW = _criterion_view("threadSize", "나사 규격", "string", "equals", "나사 규격 = M8", values=["M8"],
                                 notes=[part_search.BLOCKING_NOTE], blocking=True)


def _search_hit(part_no: str, score: float, matched: list[tuple[str, bool | None, str | None]]) -> dict[str, Any]:
    label, class_code = SEARCH_PARTS[part_no]
    return {"part_no": part_no, "label": label, "class_code": class_code, "class_label": CLASS_LABELS[class_code],
            "path_labels": [*BOLT_PATH_LABELS, CLASS_LABELS[class_code]], "created_at": SEARCH_CREATED_AT,
            "score": score, "matched": [{"prop_key": k, "hit": hit, "display": d} for k, hit, d in matched]}


def _search_page(mode: str, criteria: list[dict[str, Any]], items: list[dict[str, Any]]) -> dict[str, Any]:
    return {"items": items, "total": len(items), "page": 1, "size": 20, "class_code": "Bolt", "mode": mode,
            "criteria": criteria, "scanned": 2}


def search_page_bolt_m8_stainless() -> dict[str, Any]:
    """SEARCH_BOLT_M8_STAINLESS의 응답. P-00000000002는 M10이라 블로킹 키로 읽지도 않는다(scanned 2)."""
    criteria = [THREAD_M8_VIEW,
                _criterion_view("material", "재질", "concept", "equals", "재질 = SUS304·SUS316",
                                values=["SUS304", "SUS316"], notes=["'Stainless'을(를) SUS304·SUS316(으)로 펼쳐 찾습니다"]),
                _criterion_view("length", "길이", "decimal", "range", "길이 25~35 mm", low=25.0, high=35.0, unit="mm",
                                notes=[UNIT_ASSUMED_NOTE, part_search.RANGE_NO_TOLERANCE_NOTE])]
    items = [_search_hit(p, 1.0, [("threadSize", True, "M8"), ("material", True, "SUS304"), ("length", True, length)])
             for p, length in (("P-00000000001", "30 mm"), ("P-00000000003", "25 mm"))]
    return _search_page("all", criteria, items)


def search_page_similar() -> dict[str, Any]:
    """SEARCH_SIMILAR의 응답. 블로킹(나사 규격)은 반드시 일치, 길이는 핵심 속성 허용오차로 같음, 25 mm는 순위만 뒤."""
    criteria = [THREAD_M8_VIEW,
                _criterion_view("length", "길이", "decimal", "equals", "길이 = 30 mm", values=[30.0], unit="mm",
                                notes=["핵심 속성이라 허용오차(±0.2 mm)를 적용합니다"]),
                _criterion_view("surfaceTreatment", "표면처리", "concept", "equals", "표면처리 = 아연도금",
                                values=["ZincPlated"])]
    items = [_search_hit("P-00000000001", 1.0, [("threadSize", True, "M8"), ("length", True, "30 mm"),
                                                 ("surfaceTreatment", True, "아연도금")]),
             _search_hit("P-00000000003", 0.6667, [("threadSize", True, "M8"), ("length", False, "25 mm"),
                                                    ("surfaceTreatment", True, "아연도금")])]
    return _search_page("similar", criteria, items)


def search_property_material() -> dict[str, Any]:
    """A-23 Bolt 범위의 재질 칸. 상위 개념 그룹(Stainless) 먼저, 이어서 선택 가능한 개념(코드순)."""
    carbon = [{"code": "SS400", "label": "SS400"}, {"code": "SWCH10A", "label": "SWCH10A"}]  # 탄소강 강종(KAN-121)
    plain = [{"code": m["code"], "label": m["label"], "expands_to": [m["code"]]}
             for m in sorted([*MATERIALS, *carbon], key=lambda m: m["code"])]
    return {"prop_key": "material", "label": "재질", "datatype": "concept", "canonical_unit": None, "kinds": ["equals"],
            "key": True, "blocking": False, "partial": False,
            "options": [{"code": "CarbonSteel", "label": "탄소강(강종 미상)", "expands_to": ["SS400", "SWCH10A"]},
                        {"code": "Stainless", "label": "스테인리스(강종 미상)", "expands_to": ["SUS304", "SUS316"]}, *plain]}


def invalid_criteria_error() -> dict[str, Any]:
    """SEARCH_INVALID의 422. 조건마다 오류를 모아 한 번에(PS14)."""
    return {"error": {"code": "INVALID_CRITERIA", "message": "검색 조건을 해석할 수 없습니다", "details": {"errors": [
        {"index": 0, "prop_key": "headStyle", "reason": "unknown_property",
         "message": "이 분류에서 찾을 수 없는 속성입니다(headStyle)"},
        {"index": 1, "prop_key": "length", "reason": "min_greater_than_max", "message": "길이의 최소값이 최대값보다 큽니다"},
    ]}}}


def search_too_broad_error(limit: int = 5000) -> dict[str, Any]:
    """SEARCH_TOO_BROAD의 422(후보가 part_search.max_scan을 넘음). narrow_by는 좁히는 데 쓸 블로킹 속성."""
    return {"error": {"code": "SEARCH_TOO_BROAD",
                      "message": f"후보가 {limit}개를 넘습니다. 나사 규격 값을 넣어 좁히거나 하위 분류를 고르세요",
                      "details": {"class_code": "Bolt", "limit": limit,
                                  "narrow_by": [{"prop_key": "threadSize", "label": "나사 규격"}]}}}

# ---------------------------------------------------------------- CR-006 원본 보관·묶음 업로드

BATCH_ID = "01JBXB0A1C3E5G7J9M1P3S5V7X"


def spec03_source_text() -> dict[str, Any]:
    """A-25. spec03 텍스트 원본 두 줄과 블록 → 줄 범위."""
    return {
        "doc_id": SPEC03["doc_id"], "filename": "spec_03_bom_sts.txt", "encoding": "utf-8-sig",
        "lines": [block["text"] for block in SPEC03_BLOCKS],
        "locations": {"b1": {"line_start": 1, "line_end": 1}, "b2": {"line_start": 2, "line_end": 2}},
    }


def _batch_document(ids: dict[str, str], filename: str, path: str, source_kind: str) -> dict[str, Any]:
    stages = [{"name": n, "state": "done" if n == "upload" else "waiting"} for n in STAGE_NAMES]
    return {
        **spec03_document(), **ids, "filename": filename, "supplier": "SupplierA", "status": "uploaded",
        "current_stage": "upload", "stages": stages, "review_round": 0,
        "uploaded_at": "2026-11-01T09:00:00+09:00", "updated_at": "2026-11-01T09:00:00+09:00",
        "source_kind": source_kind, "batch": {"batch_id": BATCH_ID, "kind": "archive", "filename": "supplier_a_2611.zip"},
        "relative_path": path,
    }


def upload_batch_archive() -> dict[str, Any]:
    """A-26. 압축 묶음 하나: 문서 2건 등록, 시스템 파일·지원하지 않는 형식 각 1건 건너뜀."""
    docs = [
        _batch_document({"review_id": "01JBXB1A2C4E6G8J0M2P4S6V8Y", "review_no": "rv-0012",
                         "doc_id": "01JBXB1A1B3D5F7H9K1N3Q5T7W", "doc_no": "doc-0012"},
                        "hexbolt_m8.md", "bolts/hexbolt_m8.md", "text"),
        _batch_document({"review_id": "01JBXB2A3C5E7G9J1M3P5S7V9Z", "review_no": "rv-0013",
                         "doc_id": "01JBXB2A2B4D6F8H0K2N4Q6T8X", "doc_no": "doc-0013"},
                        "flange_bolts.xlsx", "bolts/flange_bolts.xlsx", "spreadsheet"),
    ]
    return {
        "batch_id": BATCH_ID, "kind": "archive", "filename": "supplier_a_2611.zip", "supplier": "SupplierA",
        "status": "complete", "archive_stored": True, "documents": docs,
        "skipped": [{"path": "__MACOSX/bolts/._hexbolt_m8.md", "reason": "system_file"},
                    {"path": "bolts/drawing.pdf", "reason": "unsupported_type"}],
        "uploaded_at": "2026-11-01T09:00:00+09:00",
    }


# ---------------------------------------------------------------- CR-007 온톨로지 버전 열람

ONTOLOGY_HASH_030 = "sha256:" + "3" * 64
ONTOLOGY_HASH_040 = "sha256:" + "4" * 64


def version_summary(version: str, *, current: bool, previous: str | None, hash_: str,
                    compiler_version: str = "1") -> dict[str, Any]:
    return {
        "version": version, "hash": hash_, "current": current, "applied_at": "2026-11-01T01:00:00+00:00",
        "applied_by": "admin", "git_commit": "4418d2e", "git_dirty": False, "compiler_version": compiler_version,
        "previous_version": previous,
    }


V040 = {"version": NUT_APPLIED, "current": True, "previous": ONTOLOGY_VERSION, "hash_": ONTOLOGY_HASH_040}
V030 = {"version": ONTOLOGY_VERSION, "current": False, "previous": None, "hash_": ONTOLOGY_HASH_030}


def nut_version_proposal(applied_version: str = NUT_APPLIED, introduced: bool | None = True) -> dict[str, Any]:
    return {
        "proposal_id": NUT_PROPOSAL_ID, "review_id": SPEC08["review_id"], "review_no": SPEC08["review_no"],
        "target_class": "HexNut", "new_codes": ["Class:HexNut", "Class:Nut"], "decided_by": "admin",
        "applied_version": applied_version, "introduced": introduced,
    }


def ontology_version_page() -> dict[str, Any]:
    return {"items": [version_summary(**V040), version_summary(**V030)], "total": 2, "page": 1, "size": 20}


ONTOLOGY_COUNTS_040 = {"classes": 7, "leaf_classes": 3, "properties": 9, "concepts": 8, "schemes": 2, "units": 4,
                       "rules": 2, "terms": 18}


def ontology_version_view(**changes: Any) -> dict[str, Any]:
    base = {"summary": version_summary(**V040), "counts": ONTOLOGY_COUNTS_040, "snapshot_problem": None,
            "current_compiler_version": "1", "proposals": [nut_version_proposal()]}
    return {**base, **changes}


def ontology_version_unreadable() -> dict[str, Any]:
    """스냅샷을 읽을 수 없다(V7): 개수 없음, 제안의 introduced는 null."""
    return ontology_version_view(summary=version_summary(**V040, compiler_version="0"), counts=None,
                                 snapshot_problem="parse_failed", proposals=[nut_version_proposal(introduced=None)])


def ontology_schema_small() -> dict[str, Any]:
    """손으로 쓴 작은 트리(MechanicalPart → Bolt → HexBolt). 실제 스냅샷과 같지 않다."""
    def cls(code: str, label: str, parent: str | None, depth: int, leaf: bool, **fields: Any) -> dict[str, Any]:
        base = {"code": code, "label": label, "label_en": None, "parent": parent, "depth": depth, "leaf": leaf,
                "family_root": "Bolt" if depth >= 1 else None, "definition": "", "properties": [], "key_properties": [],
                "distinguishing": [], "own_distinguishing": [], "sibling_markers": [], "rules": [], "terms": [],
                "declared_json": "{}"}
        return {**base, **fields}

    length = {"prop_key": "length", "required": True, "min": 1.0, "max": 300.0, "severity": {"out_of_range": "error"}}
    thread = {"prop_key": "threadSize", "required": True, "min": None, "max": None, "severity": {}}
    keys = [{"prop": "threadSize", "blocking": True, "weight": 1.0, "tolerance": None, "tolerance_type": None},
            {"prop": "length", "blocking": False, "weight": 1.0, "tolerance": 0.5, "tolerance_type": "absolute"}]
    return {
        "version": ONTOLOGY_VERSION, "hash": ONTOLOGY_HASH_030, "severity_defaults": {"missing_required": "error"},
        "classes": [
            cls("MechanicalPart", "기계 부품", None, 0, False, label_en="Mechanical part"),
            cls("Bolt", "볼트", "MechanicalPart", 1, False, label_en="Bolt", definition="수나사 체결 부품",
                properties=[length, thread], key_properties=keys, terms=["볼트"],
                declared_json='{"length":{"max":300,"min":1,"required":true},"threadSize":{"required":true}}'),
            cls("HexBolt", "육각볼트", "Bolt", 2, True, label_en="Hex bolt", definition="머리가 육각인 볼트",
                properties=[length, thread], key_properties=keys, distinguishing=["headShape"],
                own_distinguishing=["headShape"], rules=["R-001"], terms=["육각볼트"]),
        ],
        "properties": [
            {"key": "length", "label": "길이", "label_en": "Length", "datatype": "decimal", "canonical_unit": "mm",
             "assume_unit": True, "scheme": None, "pattern": None, "value_patterns_json": "[]", "terms": ["길이"]},
            {"key": "threadSize", "label": "나사 규격", "label_en": "Thread size", "datatype": "string",
             "canonical_unit": None, "assume_unit": False, "scheme": None, "pattern": "^M[0-9]+$",
             "value_patterns_json": "[]", "terms": []},
        ],
        "concepts": [{"code": "SUS304", "scheme": "Material", "pref_label": "SUS304", "broader": None,
                      "selectable": True, "is_none": False, "terms": ["sus304"]}],
        "rules": [{"rule_id": "R-001", "type": "range", "applies_to": "HexBolt", "severity": "error",
                   "message": "길이는 1~300 mm", "spec_json": '{"max":300,"min":1,"prop":"length"}'}],
        "units": [{"key": "mm", "unit": "mm", "dimension": "length", "canonical_unit": "mm", "factor": 1.0}],
        "terms": [
            {"norm": "볼트", "text": "볼트", "targets": [{"type": "class", "code": "Bolt"}]},
            {"norm": "육각볼트", "text": "육각볼트", "targets": [{"type": "class", "code": "HexBolt"}]},
        ],
        "relations": [{
            "code": "SUPPLIES", "label": "공급", "label_en": "Supplies", "kind": "stored", "symmetric": False,
            "definition": "협력사가 그 부품을 공급한다. 협력사·부품 쌍마다 단가 하나와 통화를 갖는다",
            "terms": ["supplies", "공급"],
            "pairs": [{"from_class": "Supplier", "to_class": "MechanicalPart", "match": [], "prefer": []}],
            "attributes": [{"prop": "currency", "required": True, "min": None, "min_exclusive": None, "max": None},
                           {"prop": "unitPrice", "required": True, "min": None, "min_exclusive": 0.0, "max": None}],
        }],
        "entities": [{"code": "Supplier", "label": "협력사", "label_en": "Supplier", "definition": "부품을 납품하는 회사"}],
    }


def _change(section: str, code: str | None, field: str | None, kind: str, level: str, target: str,
            before: str | None, after: str | None) -> dict[str, Any]:
    return {"section": section, "code": code, "field": field, "kind": kind, "level": level, "target": target,
            "before_json": before, "after_json": after}


def _diff(changes: list[dict[str, Any]], **fields: Any) -> dict[str, Any]:
    base = {
        "base": version_summary(**V030), "target": version_summary(**V040), "content_equal": False,
        "required_bump": "minor", "actual_bump": "minor", "bump_sufficient": True, "compiler_mismatch": False,
        "total_changes": len(changes), "truncated": False, "sections": [], "changes": changes, "proposals": [],
    }
    return {**base, **fields}


def ontology_diff_nut() -> dict[str, Any]:
    """0.3.0 → 0.4.0: 너트 계열(Nut·HexNut) 추가, 육각볼트의 형제 표지 변경, 표기 하나 추가."""
    changes = [
        _change("class", "Nut", None, "added", "minor", "Class:Nut", None, '{"label":"너트","parent":"Fastener"}'),
        _change("class", "HexNut", None, "added", "minor", "Class:HexNut", None, '{"label":"육각너트","parent":"Nut"}'),
        _change("class", "HexBolt", "sibling_markers", "changed", "patch", "Class:HexBolt.sibling_markers", "[]",
                '["nutHeight"]'),
        _change("term", "육각너트", None, "added", "minor", "Term:육각너트", None, '[{"code":"HexNut","type":"class"}]'),
    ]
    sections = [{"section": "class", "added": 2, "removed": 0, "changed": 1},
                {"section": "term", "added": 1, "removed": 0, "changed": 0}]
    return _diff(changes, sections=sections, proposals=[nut_version_proposal()])


def ontology_diff_hidden() -> dict[str, Any]:
    """비교로 드러나지 않는 차이: 변경 0건인데 해시가 다르고 컴파일러 형식이 다르다."""
    return _diff([], target=version_summary(**V040, compiler_version="2"), required_bump="none",
                 bump_sufficient=True, compiler_mismatch=True)


def ontology_diff_truncated() -> dict[str, Any]:
    """변경 3건 중 상한(max_diff_changes)까지 2건만 싣는다."""
    changes = ontology_diff_nut()["changes"][:2]
    return _diff(changes, total_changes=3, truncated=True,
                 sections=[{"section": "class", "added": 2, "removed": 0, "changed": 1}])


# ---------------------------------------------------------------- CR-010 제안 그래프·웹 판단(계약 v5)

NUT_DIGEST = "v1:" + "3f9a1c2e" * 8  # 내용 지문 꼴(v1: + 64자). 실제 계산값이 아니다
NUT_DECIDED_AT = "2026-11-02T01:20:00+00:00"
PIN_PROPOSAL_ID = "01JBX9F2H4K6M8P0R2T4W6Y8B1"


def decision_view(seq: int, decision: str, from_status: str, to_status: str, *, current: bool, comment: str = "",
                  reviewer: str = "kim", decided_at: str = NUT_DECIDED_AT, basis_version: str | None = ONTOLOGY_VERSION,
                  digest: str = NUT_DIGEST) -> dict[str, Any]:
    return {"decision_id": f"01JBX9D{seq:019d}", "seq": seq, "decision": decision, "from_status": from_status,
            "to_status": to_status, "reviewer": reviewer, "comment": comment, "content_digest": digest,
            "basis_version": basis_version, "decided_at": decided_at, "current": current}


# 판단 이력: 반려했다가(seq 1) 다시 등록 승인(seq 2). 지금 상태 accepted라 seq 1은 '이전 판단'(J15)
NUT_DECLINED = decision_view(1, "decline", "draft", "declined", current=False, comment="근거 문장이 짧아 보류",
                             decided_at="2026-11-02T01:10:00+00:00")
NUT_ACCEPTED = decision_view(2, "accept", "declined", "accepted", current=True, comment="높이 근거 확인")


def _node(id_: str, kind: str, label: str, status: str, lane: str, order: int, *, layer: int | None = None,
          slot: float | None = None, flags: tuple[str, ...] = (), **fields: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "id": id_, "kind": kind, "code": id_.split(":", 1)[1], "label": label, "status": status, "lane": lane,
        "layer": layer, "slot": slot, "order": order, "flags": list(flags), "definition": None, "datatype": None,
        "canonical_unit": None, "scheme": None, "quote": None, "hidden_count": None, "effective": None,
        "effective_partial": False, "findings": [],
    }
    return {**base, **fields}


def _edge(kind: str, source: str, target: str, status: str, *, required: bool | None = None,
          blocking: bool | None = None) -> dict[str, Any]:
    return {"id": f"{kind}:{source}->{target}", "kind": kind, "source": source, "target": target, "status": status,
            "required": required, "blocking": blocking}


def _effective(prop: str, label: str, declared_at: str, *, required: bool, key: bool = False, blocking: bool = False,
               distinguishing: bool = False, status: str = "new") -> dict[str, Any]:
    return {"prop": prop, "label": label, "required": required, "min": None, "max": None, "declared_at": declared_at,
            "key": key, "blocking": blocking, "distinguishing": distinguishing, "status": status}


def _finding(source: str, severity: str, code: str, target: str | None, message: str) -> dict[str, Any]:
    return {"source": source, "severity": severity, "code": code, "target": target, "message": message}


NUT_EFFECTIVE = [
    _effective("threadSize", "나사 규격", "Nut", required=True, key=True, blocking=True),
    _effective("material", "재질", "Nut", required=False, key=True),
]
HEX_NUT_EFFECTIVE = [*NUT_EFFECTIVE, _effective("nutHeight", "너트 높이", "HexNut", required=True, distinguishing=True)]
TOLERANCE_WARNING = _finding("check_base", "warning", "tolerance_missing", "Class:Nut", "decimal 핵심 속성에 tolerance가 없다")


def _nut_class_nodes(*, partial: bool = False, bolt_status: str = "existing") -> list[dict[str, Any]]:
    """클래스 차선: 루트까지의 상위 경로, 부모(Fastener)의 기존 자식(Bolt), 새 클래스(Nut → HexNut). 칸은 4.3절 알고리즘 결과."""
    nut = nut_proposal()["classes"]
    return [
        _node("Class:MechanicalPart", "class", "기계 부품", "existing", "class", 0, layer=0, slot=0.5, flags=("ancestor",)),
        _node("Class:Fastener", "class", "체결 부품", "existing", "class", 1, layer=1, slot=0.5, flags=("ancestor",)),
        _node("Class:Bolt", "class", "볼트", bolt_status, "class", 2, layer=2, slot=0.0, flags=("family_root", "sibling")),
        _node("Class:Nut", "class", "너트", "new", "class", 3, layer=2, slot=1.0, flags=("family_root", "ancestor"),
              definition=nut[0]["definition"], quote=nut[0]["quote"], effective=NUT_EFFECTIVE, effective_partial=partial,
              findings=[TOLERANCE_WARNING]),
        _node("Class:HexNut", "class", "육각너트", "new", "class", 4, layer=3, slot=1.0, flags=("target", "leaf"),
              definition=nut[1]["definition"], quote=nut[1]["quote"], effective=HEX_NUT_EFFECTIVE,
              effective_partial=partial),
    ]


def _nut_side_nodes(*, height_status: str = "new", height_flags: tuple[str, ...] = ("distinguishing", "required"),
                    height_findings: list[dict[str, Any]] | None = None,
                    concepts: tuple[str, ...] = ("SCM435", "SUS304", "SUS316"), more: int = 0) -> list[dict[str, Any]]:
    """옆 차선: 속성(목표 계열 핵심 속성 → 나머지 유효 속성), 개념(체계 → 개념 → more), 표기."""
    height = nut_proposal()["properties"][0]
    nodes = [
        _node("Property:threadSize", "property", "나사 규격", "existing", "property", 0,
              flags=("key", "blocking", "required", "reused"), datatype="string"),
        _node("Property:material", "property", "재질", "existing", "property", 1, flags=("key", "reused"),
              datatype="concept", scheme="Material"),
        _node("Property:nutHeight", "property", "너트 높이", height_status, "property", 2, flags=height_flags,
              datatype="decimal", canonical_unit="mm", quote=height["quote"] if height_status == "new" else None,
              findings=height_findings or []),
        _node("Scheme:Material", "scheme", "재질", "existing", "concept", 0),
    ]
    nodes += [_node(f"Concept:{code}", "concept", code, "existing", "concept", n + 1, flags=("selectable",),
                    scheme="Material") for n, code in enumerate(concepts)]
    if more:
        nodes.append(_node("More:Scheme:Material:concept", "more", f"외 {more}개", "existing", "concept",
                           len(concepts) + 1, hidden_count=more))
    nodes.append(_node("Term:육각너트", "term", "육각 너트", "new", "term", 0))
    return nodes


def _nut_edges(concepts: tuple[str, ...] = ("SCM435", "SUS304", "SUS316"), *,
               height_status: str = "new") -> list[dict[str, Any]]:
    edges = [
        _edge("subclass_of", "Class:Fastener", "Class:MechanicalPart", "existing"),
        _edge("subclass_of", "Class:Bolt", "Class:Fastener", "existing"),
        _edge("subclass_of", "Class:Nut", "Class:Fastener", "new"),
        _edge("subclass_of", "Class:HexNut", "Class:Nut", "new"),
        _edge("declares", "Class:Nut", "Property:threadSize", "new", required=True),
        _edge("declares", "Class:Nut", "Property:material", "new", required=False),
        _edge("declares", "Class:HexNut", "Property:nutHeight", "new", required=True),
        _edge("key_property", "Class:Nut", "Property:threadSize", "new", blocking=True),
        _edge("key_property", "Class:Nut", "Property:material", "new", blocking=False),
        _edge("distinguished_by", "Class:HexNut", "Property:nutHeight", height_status),
        _edge("uses_scheme", "Property:material", "Scheme:Material", "existing"),
        _edge("labels", "Term:육각너트", "Class:HexNut", "new"),
    ]
    edges += [_edge("in_scheme", f"Concept:{code}", "Scheme:Material", "existing") for code in concepts]
    return sorted(edges, key=lambda e: e["id"])


NUT_GRAPH_CHANGES = [
    _change("class", "Nut", None, "added", "minor", "Class:Nut", None, '{"label":"너트","parent":"Fastener"}'),
    _change("class", "HexNut", None, "added", "minor", "Class:HexNut", None, '{"label":"육각너트","parent":"Nut"}'),
    _change("property", "nutHeight", None, "added", "minor", "Property:nutHeight", None,
            '{"canonical_unit":"mm","datatype":"decimal","label":"너트 높이"}'),
    _change("term", "육각너트", None, "added", "minor", "Term:육각너트", None, '[{"code":"HexNut","type":"class"}]'),
]


def _decision_state(allowed: list[str], blockers: list[str], history: list[dict[str, Any]] | None = None,
                    **fields: Any) -> dict[str, Any]:
    return {"enabled": True, "demo": False, "allowed": allowed, "blockers": blockers, "history": history or [],
            **fields}


def _graph(proposal: dict[str, Any], nodes: list[dict[str, Any]], edges: list[dict[str, Any]],
           decision: dict[str, Any], **fields: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "proposal": proposal, "review_no": SPEC08["review_no"], "content_digest": NUT_DIGEST,
        "basis": {"base_version": ONTOLOGY_VERSION, "basis_version": ONTOLOGY_VERSION, "stale": False,
                  "virtual_compiled": True, "check_ok": True, "required_bump": "minor"},
        "nodes": nodes, "edges": edges, "truncated": False, "findings": [], "changes": NUT_GRAPH_CHANGES,
        "total_changes": len(NUT_GRAPH_CHANGES), "changes_truncated": False, "decision": decision,
    }
    return {**base, **fields}


def nut_graph_draft() -> dict[str, Any]:
    """A-34: 너트 제안(draft). 새 계열 루트 Nut과 목표 리프 HexNut, 새 속성 nutHeight. 등록 승인·반려 둘 다 할 수 있다."""
    return _graph(nut_proposal(), _nut_class_nodes() + _nut_side_nodes(), _nut_edges(),
                  _decision_state(["accept", "decline"], []))


def nut_graph_accepted() -> dict[str, Any]:
    """A-34: 반려(seq 1) 뒤 다시 등록 승인(seq 2)된 제안. 관리자 반영 대기. 반려로만 바꿀 수 있다."""
    proposal = nut_proposal("accepted", last_decision=NUT_ACCEPTED)
    return _graph(proposal, _nut_class_nodes() + _nut_side_nodes(), _nut_edges(),
                  _decision_state(["decline"], ["status_not_decidable"], [NUT_ACCEPTED, NUT_DECLINED]))


def nut_graph_invalid() -> dict[str, Any]:
    """A-34 덮어 그리기 모드(G10): 가상 적용 컴파일이 실패해 새 클래스의 유효 속성은 부분이고 변경 목록이 없다."""
    error = {"code": "compile", "target": "Class:HexNut", "message": "부모 클래스의 핵심 속성을 다시 정의할 수 없다"}
    proposal = nut_proposal("invalid", check={"errors": [error], "warnings": [], "impacts": []})
    nodes = _nut_class_nodes(partial=True) + _nut_side_nodes()
    nodes[4] = {**nodes[4], "findings": [_finding("check_basis", "error", **error)]}
    return _graph(proposal, nodes, _nut_edges(), _decision_state([], ["invalid_proposal"]),
                  basis={"base_version": ONTOLOGY_VERSION, "basis_version": ONTOLOGY_VERSION, "stale": False,
                         "virtual_compiled": False, "check_ok": False, "required_bump": None},
                  findings=[_finding("check_basis", "error", "compile", None, "가상 적용 컴파일 실패(1건)")],
                  changes=[], total_changes=0)


def nut_graph_stale() -> dict[str, Any]:
    """A-34: 제안 뒤 규칙이 0.4.0으로 바뀌었고 그 사이 nutHeight가 이미 생겼다(already_present + not_additive).
    현재 기준 검사에 오류가 있어 등록 승인은 막히고 반려만 된다. 체계의 기존 개념은 상한으로 접혔다(more)."""
    not_additive = _finding("check_basis", "error", "not_additive", "Property:nutHeight",
                            "이미 있는 속성을 다시 정의한다(추가만 허용)")
    concepts = ("SUS304", "SUS316")
    nodes = (_nut_class_nodes(bolt_status="changed")
             + _nut_side_nodes(height_status="existing",
                               height_flags=("distinguishing", "required", "already_present"),
                               height_findings=[not_additive], concepts=concepts, more=1))
    changes = [c for c in NUT_GRAPH_CHANGES if c["section"] != "property"] + [
        _change("class", "Bolt", "sibling_markers", "changed", "patch", "Class:Bolt.sibling_markers", "[]",
                '["nutHeight"]')]
    return _graph(nut_proposal(), nodes, _nut_edges(concepts, height_status="existing"),
                  _decision_state(["decline"], ["basis_check_failed"]),
                  basis={"base_version": ONTOLOGY_VERSION, "basis_version": NUT_APPLIED, "stale": True,
                         "virtual_compiled": True, "check_ok": False, "required_bump": "minor"},
                  changes=changes, total_changes=len(changes))


def nut_decision_result() -> dict[str, Any]:
    """A-35 응답: draft에서 등록 승인. 그래프는 싣지 않는다(X2)."""
    view = decision_view(1, "accept", "draft", "accepted", current=True, comment="높이 근거 확인")
    return {"proposal": nut_proposal("accepted", last_decision=view), "decision": view, "replayed": False,
            "content_digest": NUT_DIGEST}


def _summary_counts(classes: int, properties: int, concepts: int, terms: int, errors: int,
                    warnings: int) -> dict[str, int]:
    return {"classes": classes, "properties": properties, "concepts": concepts, "terms": terms, "check_errors": errors,
            "check_warnings": warnings}


def ontology_proposal_page() -> dict[str, Any]:
    """A-33 첫 쪽(기본 상태 draft·invalid·accepted·declined). 정렬은 요청 시각 최신 먼저."""
    pin = {
        "proposal_id": PIN_PROPOSAL_ID, "review_id": "01JBX9F0A2C4E6G8J0M2P4S6V8", "review_no": "rv-0012",
        "status": "draft", "base_version": ONTOLOGY_VERSION, "target_class": "SpringPin", "target_label": "스프링핀",
        "requested_by": "lee", "requested_at": "2026-11-02T02:00:00+09:00", "updated_at": "2026-11-02T02:00:40+09:00",
        "counts": _summary_counts(2, 1, 0, 1, 0, 0), "last_decision": None,
    }
    nut = {
        "proposal_id": NUT_PROPOSAL_ID, "review_id": SPEC08["review_id"], "review_no": SPEC08["review_no"],
        "status": "accepted", "base_version": ONTOLOGY_VERSION, "target_class": "HexNut", "target_label": "육각너트",
        "requested_by": "kim", "requested_at": "2026-11-01T10:00:00+09:00", "updated_at": NUT_DECIDED_AT,
        "counts": _summary_counts(2, 1, 0, 1, 0, 1), "last_decision": NUT_ACCEPTED,
    }
    return {"items": [pin, nut], "total": 2, "page": 1, "size": 20}


# ---------------------------------------------------------------- CR-012 다중 후보(화면 설명용. 분할안·문구는 실제 규칙이 낸 값이 아니다)

SPEC09 = {"review_id": "01JC1A4M6P8R0T2W4Y6A8C0E2G", "review_no": "rv-0010", "doc_id": "01JC1A4K5N7Q9S1V3X5Z7B9D1F", "doc_no": "doc-0010"}
SPEC10 = {"doc_id": "01JC1B7R9T1W3Y5A7C9E1G3J5M", "doc_no": "doc-0011"}
SINGLE_SECTIONS = {"doc_id": "01JC1C2V4X6Z8B0D2F4H6K8N0Q", "doc_no": "doc-0012"}
UNCLASSIFIED_TABLE = {"doc_id": "01JC1D5X7Z9B1D3F5H7K9N1Q3S", "doc_no": "doc-0013"}
SPLIT_DECIDED_AT = "2026-11-05T02:10:00+00:00"

SPEC09_BLOCKS = [
    _block("r1", "협력사: 한빛정밀", "kv"),
    _block("r2", "견적번호 | Q-1105 | 견적일 | 2026-11-05"),
    _block("r4", "품명=육각볼트 | 규격=M10x50 | 재질=SUS304 | 수량=100 | 단가=120", "table_row"),
    _block("r5", "품명=육각볼트 | 규격=M8x30 | 재질=SUS304 | 수량=200 | 단가=90", "table_row"),
    _block("r6", "품명=스프링와셔 | 규격=M8 | 수량=200 | 단가=20", "table_row"),
    _block("r7", "품명=합계 | 수량=500 | 단가=40000", "table_row"),
]
SPEC09_COMMON = ["r1", "r2"]


def _split_candidate(no: int, label: str | None, *block_ids: str) -> dict[str, Any]:
    return {"candidate_no": no, "label": label, "block_ids": list(block_ids)}


def split_view_table_rows() -> dict[str, Any]:
    """spec_09 csv: 품명 칸 표 → 후보 4개(합계 행도 후보, 담당자가 뺀다). 아직 확인 전."""
    option = {
        "method": "table_rows", "common_block_ids": SPEC09_COMMON,
        "candidates": [_split_candidate(1, "품명=육각볼트 | 규격=M10x50", "r4"), _split_candidate(2, "품명=육각볼트 | 규격=M8x30", "r5"),
                       _split_candidate(3, "품명=스프링와셔 | 규격=M8", "r6"), _split_candidate(4, "품명=합계 | 수량=500", "r7")],
    }
    return {
        "doc_id": SPEC09["doc_id"], "doc_no": SPEC09["doc_no"], "filename": "spec_09_mixed_table.csv", "plan_state": "proposed",
        "recommended": "table_rows", "proposal": option, "alternative": None,
        "reasons": [{"code": "multiple_candidates", "message": "품명 칸이 있는 표에서 부품 후보 4개를 찾았습니다. 나눌 부품을 확인해 주세요"}],
        "blocks": SPEC09_BLOCKS, "allowed": ["split_proposal", "no_split"], "decision": None,
    }


SPEC10_BLOCKS = [
    _block("b1", "협력사: 한빛정밀", "kv"),
    _block("b2", "육각볼트·육각플랜지볼트 견적 사양. 전 품목 재질 SUS304"),
    _block("b3", "## 육각볼트\n나사 규격 M10, 길이 50mm"),
    _block("b4", "## 육각플랜지볼트\n나사 규격 M8, 길이 30mm, 플랜지 지름 17mm"),
]


def split_view_sections_confirmed() -> dict[str, Any]:
    """spec_10 md: 제목 섹션 후보 2개를 이대로 나누기로 확인한 뒤."""
    option = {
        "method": "sections", "common_block_ids": ["b1", "b2"],
        "candidates": [_split_candidate(1, "## 육각볼트", "b3"), _split_candidate(2, "## 육각플랜지볼트", "b4")],
    }
    return {
        "doc_id": SPEC10["doc_id"], "doc_no": SPEC10["doc_no"], "filename": "spec_10_mixed_sections.md", "plan_state": "confirmed",
        "recommended": "sections", "proposal": option, "alternative": None,
        "reasons": [{"code": "multiple_candidates", "message": "같은 수준의 제목 섹션에서 부품 후보 2개를 찾았습니다. 나눌 부품을 확인해 주세요"}],
        "blocks": SPEC10_BLOCKS, "allowed": [],
        "decision": {"action": "split", "use": "proposal", "exclude": [], "reviewer": "kim", "decided_at": SPLIT_DECIDED_AT},
    }


def split_view_ambiguous_single() -> dict[str, Any]:
    """부품 하나짜리 사양서일 수 있는 문서: 규칙은 나누지 않았고(single), 물러난 분할을 alternative로 남겼다."""
    blocks = [
        _block("b1", "# 육각볼트 M10 사양서"),
        _block("b2", "## 볼트 치수\n나사 규격 M10, 길이 50mm"),
        _block("b3", "## 볼트 재질 및 표면처리\n재질 SUS304, 표면처리 아연도금"),
    ]
    alternative = {
        "method": "sections", "common_block_ids": ["b1"],
        "candidates": [_split_candidate(1, "## 볼트 치수", "b2"), _split_candidate(2, "## 볼트 재질 및 표면처리", "b3")],
    }
    return {
        "doc_id": SINGLE_SECTIONS["doc_id"], "doc_no": SINGLE_SECTIONS["doc_no"], "filename": "bolt_m10_spec.md", "plan_state": "proposed",
        "recommended": "single", "proposal": None, "alternative": alternative,
        "reasons": [{"code": "no_shared_property", "message": "섹션들이 같은 속성을 함께 말하지 않아 부품 하나의 사양서일 수 있습니다"}],
        "blocks": blocks, "allowed": ["split_alternative", "no_split"], "decision": None,
    }


def split_view_unclassified_table() -> dict[str, Any]:
    """부품 이름 칸을 찾지 못한 표(머리글 '내역'): 규칙은 나누지 않았고(single), 데이터 행마다 후보인 안을 alternative로 남겼다."""
    blocks = [
        _block("t1", "협력사: 한빛정밀", "kv"),
        _block("t3", "내역=육각볼트 M10x50 SUS304 | 수량=100 | 단가=120", "table_row"),
        _block("t4", "내역=스프링와셔 M8 | 수량=200 | 단가=20", "table_row"),
        _block("t5", "내역=육각너트 M10 | 수량=100 | 단가=35", "table_row"),
    ]
    alternative = {
        "method": "table_rows", "common_block_ids": ["t1"],
        "candidates": [_split_candidate(1, "내역=육각볼트 M10x50 SUS304", "t3"), _split_candidate(2, "내역=스프링와셔 M8", "t4"),
                       _split_candidate(3, "내역=육각너트 M10", "t5")],
    }
    return {
        "doc_id": UNCLASSIFIED_TABLE["doc_id"], "doc_no": UNCLASSIFIED_TABLE["doc_no"], "filename": "quote_unnamed_columns.md",
        "plan_state": "proposed", "recommended": "single", "proposal": None, "alternative": alternative,
        "reasons": [{"code": "unclassified_table_rows",
                     "message": "표에 데이터 행이 여럿 있지만 부품 이름 칸을 찾지 못해 나누지 않았습니다. 행마다 다른 부품인지 확인해 주세요."}],
        "blocks": blocks, "allowed": ["split_alternative", "no_split"], "decision": None,
    }


def multi_candidate_document() -> dict[str, Any]:
    """spec_09 후보 1의 문서 뷰(A-03). 후보 1은 검토 중이고 후보 2는 대기다."""
    candidates = [
        {"review_id": SPEC09["review_id"], "review_no": SPEC09["review_no"], "candidate_no": 1, "label": "품명=육각볼트 | 규격=M10x50",
         "status": "in_review", "current_stage": "review", "class_code": "HexBolt", "part_no": None},
        {"review_id": "01JC1A4M7Q9S1V3X5Z7B9D1F3H", "review_no": "rv-0011", "candidate_no": 2, "label": "품명=육각볼트 | 규격=M8x30",
         "status": "uploaded", "current_stage": None, "class_code": None, "part_no": None},
    ]
    return {
        **spec03_document(), **SPEC09, "filename": "spec_09_mixed_table.csv", "supplier": "SupplierB", "source_kind": "text",
        "candidate": {"candidate_no": 1, "candidate_count": 2, "label": candidates[0]["label"], "split_method": "table_rows",
                      "common_block_ids": SPEC09_COMMON, "supplier_part_no_withheld": True},
        "candidates": candidates, "plan_state": "confirmed",
    }


SPLIT_DECISIONS: dict[str, dict[str, Any]] = {
    "split": {"action": "split", "reviewer": "kim"},
    "split_exclude_total": {"action": "split", "use": "proposal", "exclude": [4], "reviewer": "kim"},
    "split_alternative": {"action": "split", "use": "alternative", "reviewer": "kim"},
    "no_split": {"action": "no_split", "reviewer": "kim"},
}


# ---------------------------------------------------------------- 챗봇(KAN-110, D33) 예시
# 화면 설명용이다. 값은 실제 조회 결과가 아니라 응답 모양을 보이는 예다. 출처 id는 "{kind}:{reference}" 규칙을 따른다.
CHAT_OBSERVED_AT = "2026-11-10T09:00:00+09:00"


def _chat_source(kind: str, reference: str, label: str, verification: str = "server_authoritative",
                 observed_at: str | None = CHAT_OBSERVED_AT) -> dict[str, Any]:
    return {"source_id": f"{kind}:{reference}", "kind": kind, "environment": "development", "verification": verification,
            "label": label, "observed_at": observed_at, "reference": reference}


def _chat_policy_source(reference: str) -> dict[str, Any]:
    return _chat_source("system_policy", reference, "시스템 안내", observed_at=None)


def _chat_out(**fields: Any) -> dict[str, Any]:
    """응답 공통 틀. 개발 환경 경고(NON_PRODUCTION_DATA)는 더 이상 달지 않는다(11/10)."""
    base: dict[str, Any] = {"skill_ids": [], "facts": [], "tables": [], "references": [], "links": [], "navigate": None,
                            "warnings": [], "environment": "development"}
    return {**base, **fields}


def chat_ask_first() -> dict[str, Any]:
    return {"question": "검토 대기 중인 건이 몇 건이야?"}


def chat_ask_follow_up() -> dict[str, Any]:
    return {"question": "그중에 승인할 수 있는 건 몇 건이야?", "history": [{
        "question": "검토 대기 중인 건이 몇 건이야?", "skill_ids": ["review_queue"],
        "references": [{"kind": "review", "value": SPEC03["review_id"]}]}]}


def chat_ask_with_context() -> dict[str, Any]:
    """검토 화면을 보면서 묻는다(KAN-130): context는 웹이 현재 경로에서 뽑은 화면 종류와 id다."""
    return {"question": "지금 보는 건이 왜 반려야?", "context": {"screen": "review", "id": SPEC03["review_id"]}}


def chat_out_found() -> dict[str, Any]:
    src = "registry_state:review_queue"
    return _chat_out(
        answer="검토 대기는 2건이에요.\n\n• 승인 가능 1건\n• 목록: rv-0003, rv-0009\n\n자세한 내용은 아래 버튼으로 볼 수 있어요.",
        answer_source_ids=[src], outcome="found", skill_ids=["review_queue"],
        facts=[{"label": "검토 대기 건수", "value": {"value": 2, "source_ids": [src]}}],
        tables=[{"title": "검토 대기 목록", "columns": ["검토 번호", "클래스", "상태"], "truncated": False, "rows": [
            {"검토 번호": {"value": "rv-0003", "source_ids": [src]}, "클래스": {"value": "HexBolt", "source_ids": [src]},
             "상태": {"value": "승인 가능", "source_ids": [src]}},
            {"검토 번호": {"value": "rv-0009", "source_ids": [src]}, "클래스": {"value": "HexBolt", "source_ids": [src]},
             "상태": {"value": "오류 확인 필요", "source_ids": [src]}},
        ]}],
        references=[{"kind": "review", "value": SPEC03["review_id"]}, {"kind": "review", "value": SPEC03B["review_id"]}],
        links=[{"label": "검토 대기 열기", "target": {"screen": "review_queue", "id": None}}],
        sources=[_chat_source("registry_state", "review_queue", "검토 대기(운영 DB)")])


def chat_out_empty() -> dict[str, Any]:
    src = "system_policy:empty_result"
    return _chat_out(
        answer="조건에 맞는 결과가 없어요.\n클래스 'Washer'로 등록된 부품이 없어요.\n\n조건을 바꿔서 다시 물어봐 주세요.",
        answer_source_ids=[src], outcome="empty", skill_ids=["parts_list"],
        sources=[_chat_policy_source("empty_result")])


def chat_out_unsupported() -> dict[str, Any]:
    src = "system_policy:unsupported"
    return _chat_out(
        answer="그건 도와드리기 어려워요.\n조회와 안내만 할 수 있어요. 등록·승인 같은 작업은 화면에서 직접 해 주세요.\n이렇게 물어보세요: ‘검토 대기 알려줘’ · ‘클래스 계층 알려줘’",
        answer_source_ids=[src], outcome="unsupported",
        sources=[_chat_policy_source("unsupported")])


def chat_out_ambiguous() -> dict[str, Any]:
    src = "part_master:parts_list"
    return _chat_out(
        answer="'볼트'에 맞는 부품이 여러 개예요.\n\n• 후보 부품: P-00000000001, P-00000000002\n\n어느 것인지 알려 주세요.",
        answer_source_ids=[src], outcome="ambiguous", skill_ids=["parts_list"],
        facts=[{"label": "후보 수", "value": {"value": 2, "source_ids": [src]}}],
        tables=[{"title": "후보 부품", "columns": ["품번", "클래스"], "truncated": False, "rows": [
            {"품번": {"value": "P-00000000001", "source_ids": [src]}, "클래스": {"value": "HexBolt", "source_ids": [src]}},
            {"품번": {"value": "P-00000000002", "source_ids": [src]}, "클래스": {"value": "HexFlangeBolt", "source_ids": [src]}},
        ]}],
        references=[{"kind": "part", "value": "P-00000000001"}, {"kind": "part", "value": "P-00000000002"}],
        links=[{"label": "부품 P-00000000001", "target": {"screen": "part", "id": "P-00000000001"}},
               {"label": "부품 P-00000000002", "target": {"screen": "part", "id": "P-00000000002"}}],
        sources=[_chat_source("part_master", "parts_list", "등록 부품(Neo4j)")])


def chat_out_error() -> dict[str, Any]:
    src = "system_policy:source_error"
    return _chat_out(
        answer="조회하지 못했어요.\n잠시 후 다시 시도해 주세요.",
        answer_source_ids=[src], outcome="error", skill_ids=["review_queue"],
        sources=[_chat_policy_source("source_error")])


def chat_out_navigate() -> dict[str, Any]:
    src = "registry_state:review_detail"
    target = {"screen": "review", "id": SPEC03["review_id"]}
    return _chat_out(
        answer="검토 건 rv-0003을 찾았어요.\n\n해당 화면으로 이동할게요.",
        answer_source_ids=[src], outcome="found", skill_ids=["review_detail"],
        facts=[{"label": "검토 번호", "value": {"value": "rv-0003", "source_ids": [src]}}],
        references=[{"kind": "review", "value": SPEC03["review_id"]}],
        links=[{"label": "검토 화면 열기", "target": target}], navigate=target,
        sources=[_chat_source("registry_state", "review_detail", "검토 건(운영 DB)")])


def chat_out_navigate_filtered() -> dict[str, Any]:
    """필터가 실린 이동: 검토 대기 화면을 '오류 해결 필요' 묶음으로 연다(target.query). navigate는 links의 target과 query까지 같다."""
    src = "registry_state:review_queue"
    target = {"screen": "review_queue", "id": None, "query": {"group": "blocked"}}
    return _chat_out(
        answer="오류 해결 필요 건이 3건이에요.\n\n해당 목록 화면으로 이동할게요.",
        answer_source_ids=[src], outcome="found", skill_ids=["review_queue"],
        facts=[{"label": "조건에 맞는 검토 건 수", "value": {"value": 3, "source_ids": [src]}}],
        references=[{"kind": "review", "value": SPEC03["review_id"]}],
        links=[{"label": "오류 해결 필요 건 보기", "target": target}], navigate=target,
        sources=[_chat_source("registry_state", "review_queue", "검토 대기(운영 DB)")])


CHAT_EXAMPLES: dict[str, Any] = {
    "ChatAskIn.first": chat_ask_first,
    "ChatAskIn.follow_up": chat_ask_follow_up,
    "ChatAskIn.with_context": chat_ask_with_context,
    "ChatAskOut.found": chat_out_found,
    "ChatAskOut.empty": chat_out_empty,
    "ChatAskOut.unsupported": chat_out_unsupported,
    "ChatAskOut.ambiguous": chat_out_ambiguous,
    "ChatAskOut.error": chat_out_error,
    "ChatAskOut.navigate": chat_out_navigate,
    "ChatAskOut.navigate_filtered": chat_out_navigate_filtered,
}


def examples() -> dict[str, tuple[type[ContractModel], dict[str, Any]]]:
    """파일 이름("<모델>.<이름>") → (모델, 데이터)."""
    from registry import contracts as c

    out: dict[str, tuple[type[ContractModel], dict[str, Any]]] = {
        "ReviewPayload.spec03_round1": (ReviewPayload, spec03_round1()),
        "ReviewPayload.spec03_round2": (ReviewPayload, spec03_round2()),
        "ReviewPayload.spec03_stale": (ReviewPayload, spec03_stale()),
        "ReviewPayload.spec05_doc_supplier_part": (ReviewPayload, spec05_doc_supplier_part()),
        "ReviewPayload.spec06_low_confidence": (ReviewPayload, spec06_low_confidence()),
        "ReviewPayload.spec06_after_set_class": (ReviewPayload, spec06_after_set_class()),
        "ReviewPayload.spec07_no_class": (ReviewPayload, spec07_no_class()),
        "DocumentView.spec03_in_review": (DocumentView, spec03_queue_document()),
        "DraftView.spec03_pending": (DraftView, {
            **spec03_round1(), "document": spec03_document(),
            "pending_edits": {"material": "SUS304"}, "pending_edits_stale": False,
            "ontology_proposal": None, "class_suggestion": None, "can_request_proposal": False, "class_assignment": None,
            "resume_actions": [*FULL_ACTIONS, "recheck"],  # 추출 뒤라 중복 다시 확인을 받는다(CR-004 D7)
            "agent_assessment": _agent(spec03_round1()),  # 오류·의심 중복이라 사람 검토(CR-013)
        }),
        "ReviewPayload.spec08_nut_low_confidence": (ReviewPayload, spec08_nut_low_confidence()),
        "ReviewPayload.spec03_quote_unconfirmed": (ReviewPayload, spec03_quote_unconfirmed()),
        "ReviewPayload.spec03_quote_currency_missing": (ReviewPayload, spec03_quote_currency_missing()),
        "ReviewPayload.spec03_quote_price_conflict": (ReviewPayload, spec03_quote_price_conflict()),
        "DraftView.spec03_quote_unconfirmed": (DraftView, {
            **spec03_quote_unconfirmed(), "document": spec03_document(round_no=2),
            "pending_edits": {}, "pending_edits_stale": False,
            "ontology_proposal": None, "class_suggestion": None, "can_request_proposal": False, "class_assignment": None,
            "resume_actions": [*FULL_ACTIONS, "recheck"],
            "agent_assessment": _agent(spec03_quote_unconfirmed()),  # 협력사 확인이 필요해 사람 검토(supplier_unconfirmed)
        }),
        "DraftView.spec08_can_request": (DraftView, spec08_draft(None, proposal_state=None, can_request=True)),
        "DraftView.spec08_proposal_draft": (DraftView, spec08_draft(nut_proposal(), proposal_state="ready")),
        "DraftView.spec08_class_suggestion": (DraftView, spec08_draft(
            nut_proposal("applied", decided_by="admin", applied_version=NUT_APPLIED), proposal_state="applied",
            suggestion=NUT_SUGGESTION)),
        "OntologyProposalView.spec08_draft": (OntologyProposalView, nut_proposal()),
        "OntologyProposalView.spec08_queued": (OntologyProposalView, nut_proposal(
            "queued", target_class=None, classes=[], properties=[], constraints=[], concepts=[], reason=None, check=None)),
        "OntologyProposalView.spec08_failed": (OntologyProposalView, nut_proposal_failed()),
        "ProposalRequestIn.spec08": (ProposalRequestIn, {"reviewer": "kim", "review_round": 1}),
        "ActionView.approve_registered": (c.ActionView, approve_action_done()),
        "ActionView.approve_returned": (c.ActionView, approve_action_returned()),
        "PartView.p00000000001": (c.PartView, b10234_part()),
        "PartView.p00000000001_supplies": (c.PartView, b10234_part_supplies()),
        "PartExport.p00000000001": (c.PartExport, {
            "part_no": "P-00000000001", "class_code": "HexBolt",
            "values": {"threadSize": "M8", "length": 30.0, "material": "SUS304", "surfaceTreatment": "ZincPlated", "strengthGrade": "A2-70"},
            "supplier_parts": [{"supplier": "SupplierB", "supplier_part_no": "HB-0830"}], "doc_ids": [SPEC03["doc_id"]],
        }),
        "ClassNode.tree": (c.ClassNode, class_tree()),
        "ApiError.stale_round": (c.ApiError, {"error": {
            "code": "STALE_ROUND", "message": "화면이 본 라운드(1)가 현재 라운드(2)와 다릅니다. 새로 고쳐 주세요",
            "details": {"review_round": 1, "current_round": 2},
        }}),
        # CR-004
        "RecheckIn.spec03": (c.RecheckIn, {"reviewer": "kim", "review_round": 1,
                                           "comment": f"{RECHECK_PART_NO} 등록 뒤 중복 다시 확인"}),
        "ActionView.recheck_done": (c.ActionView, recheck_action_done()),
        "ReviewQueuePage.example": (c.ReviewQueuePage, review_queue_page()),
        "ReviewHistoryView.registered": (c.ReviewHistoryView, review_history_registered()),
        "ApiError.invalid_reviewer": (c.ApiError, invalid_reviewer_error()),
        # CR-005
        "PartSearchIn.bolt_m8_stainless": (c.PartSearchIn, SEARCH_BOLT_M8_STAINLESS),
        "PartSearchIn.range_min_only": (c.PartSearchIn, SEARCH_RANGE_MIN_ONLY),
        "PartSearchPage.bolt_m8_stainless": (c.PartSearchPage, search_page_bolt_m8_stainless()),
        "PartSearchPage.similar": (c.PartSearchPage, search_page_similar()),
        "SearchPropertyView.bolt": (c.SearchPropertyView, search_property_material()),
        "ApiError.invalid_criteria": (c.ApiError, invalid_criteria_error()),
        "ApiError.search_too_broad": (c.ApiError, search_too_broad_error()),
        # CR-006
        "SourceTextView.spec03": (c.SourceTextView, spec03_source_text()),
        "UploadBatchView.archive": (c.UploadBatchView, upload_batch_archive()),
        # CR-007
        "OntologyVersionPage.two_versions": (c.OntologyVersionPage, ontology_version_page()),
        "OntologyVersionView.v0_4_0": (c.OntologyVersionView, ontology_version_view()),
        "OntologyVersionView.late_mark": (c.OntologyVersionView, ontology_version_view(
            proposals=[nut_version_proposal(applied_version="0.5.0", introduced=True)])),
        "OntologyVersionView.unreadable": (c.OntologyVersionView, ontology_version_unreadable()),
        "OntologySchemaView.small": (c.OntologySchemaView, ontology_schema_small()),
        "OntologyDiffView.v0_3_0_to_v0_4_0": (c.OntologyDiffView, ontology_diff_nut()),
        "OntologyDiffView.hidden_difference": (c.OntologyDiffView, ontology_diff_hidden()),
        "OntologyDiffView.truncated": (c.OntologyDiffView, ontology_diff_truncated()),
        # CR-010
        "ProposalGraphView.nut_draft": (c.ProposalGraphView, nut_graph_draft()),
        "ProposalGraphView.nut_accepted_history": (c.ProposalGraphView, nut_graph_accepted()),
        "ProposalGraphView.nut_invalid_overlay": (c.ProposalGraphView, nut_graph_invalid()),
        "ProposalGraphView.nut_stale_already_present": (c.ProposalGraphView, nut_graph_stale()),
        "ProposalDecisionIn.accept": (c.ProposalDecisionIn, {
            "reviewer": "kim", "decision": "accept", "expected_status": "draft", "expected_digest": NUT_DIGEST,
            "comment": "높이 근거 확인"}),
        "ProposalDecisionIn.decline": (c.ProposalDecisionIn, {
            "reviewer": "kim", "decision": "decline", "expected_status": "accepted", "expected_digest": NUT_DIGEST,
            "comment": "너트는 다음 분기에 반영"}),
        "ProposalDecisionResult.accepted": (c.ProposalDecisionResult, nut_decision_result()),
        "OntologyProposalView.spec08_accepted": (OntologyProposalView, nut_proposal("accepted", last_decision=NUT_ACCEPTED)),
        "OntologyProposalPage.default": (c.OntologyProposalPage, ontology_proposal_page()),
        "ApiError.proposal_state_changed": (c.ApiError, {"error": {
            "code": "PROPOSAL_STATE_CHANGED", "message": "다른 곳에서 제안의 상태나 내용이 바뀌었습니다. 다시 불러오세요",
            "details": {"status": "accepted", "content_digest": NUT_DIGEST},
        }}),
        "ApiError.decision_not_allowed": (c.ApiError, {"error": {
            "code": "DECISION_NOT_ALLOWED", "message": "이 제안은 지금 이 판단을 받을 수 없습니다",
            "details": {"blockers": ["basis_check_failed"]},
        }}),
    }
    # CR-012
    out["DocumentView.multi_candidate"] = (DocumentView, multi_candidate_document())
    out["SplitProposalView.spec09_table_rows"] = (c.SplitProposalView, split_view_table_rows())
    out["SplitProposalView.spec10_sections_confirmed"] = (c.SplitProposalView, split_view_sections_confirmed())
    out["SplitProposalView.ambiguous_single"] = (c.SplitProposalView, split_view_ambiguous_single())
    out["SplitProposalView.unclassified_table"] = (c.SplitProposalView, split_view_unclassified_table())
    for name, data in SPLIT_DECISIONS.items():
        out[f"SplitDecisionIn.{name}"] = (c.SplitDecisionIn, data)
    for name, data in RESUME_EXAMPLES.items():
        out[f"ReviewDecisionIn.{name}"] = (ReviewDecisionIn, data)
    # KAN-110 챗봇
    for name, build in CHAT_EXAMPLES.items():
        out[name] = (c.ChatAskIn if name.startswith("ChatAskIn.") else c.ChatAskOut, build())
    # KAN-128 대시보드
    out["StatusCountsView.default"] = (c.StatusCountsView, status_counts_view())
    out["RejectReasonStatsView.all"] = (c.RejectReasonStatsView, reject_reason_stats())
    out["AgentStatsView.default"] = (c.AgentStatsView, agent_stats_view())
    return out


def reject_reason_stats() -> dict[str, Any]:
    """A-40. 사유 순서는 계약 Literal 순서이고 0건도 있다. total = items의 합 + unknown."""
    counts = {"KEY_PROPERTY_GAP": 4, "LOW_QUALITY": 2, "NOT_PART": 1, "DUPLICATE_DOC": 2, "OTHER": 0}
    return {"period": "all", "recent_days": 30, "total": sum(counts.values()),
            "items": [{"reason": r, "count": n} for r, n in counts.items()], "unknown": 0,
            "counted_at": "2026-11-10T05:20:00+00:00"}


def agent_stats_view() -> dict[str, Any]:
    """A-41. 비율은 서버가 계산한다. 판정이 0건인 기간은 비율이 null이다."""
    def point(start: str, judged: int, ok: int) -> dict[str, Any]:
        return {"period_start": start, "judged": judged, "agent_approved": ok, "auto_approval_rate": ok / judged if judged else None}

    return {
        "rule_version": "1",
        "current": {"judged_total": 36, "judged_new": 9, "judged_link": 5, "judged_human": 22, "auto_approval_rate": 14 / 36,
                    "match": 11, "serious_mismatch": 1, "note": 1, "auto_registered": 0, "approved_pending": 1,
                    "match_rate": 11 / 12, "human_ok": 19, "missed": 2, "human_pending": 1},
        "weekly": [point("2026-10-20", 5, 2), point("2026-10-27", 0, 0), point("2026-11-03", 5, 4)],
        "monthly": [point("2026-09-01", 10, 3), point("2026-10-01", 15, 6), point("2026-11-01", 5, 4)],
        "counted_at": "2026-11-10T05:20:00+00:00",
    }


def status_counts_view() -> dict[str, Any]:
    """A-39. 상태 순서는 계약 Literal 순서이고 0건인 상태도 있다. total = items의 합."""
    docs = {"uploaded": 3, "processing": 2, "in_review": 7, "needs_review": 1, "registered": 31, "rejected": 9, "failed": 4}
    proposals = {"queued": 0, "running": 0, "failed": 0, "draft": 3, "invalid": 1, "accepted": 2, "declined": 1,
                 "approved": 1, "applied": 6, "rejected": 1, "superseded": 0}
    return {
        "documents": {"total": sum(docs.values()), "items": [{"status": s, "count": n} for s, n in docs.items()]},
        "proposals": {"total": sum(proposals.values()), "items": [{"status": s, "count": n} for s, n in proposals.items()]},
        "counted_at": "2026-11-10T05:20:00+00:00",
    }
