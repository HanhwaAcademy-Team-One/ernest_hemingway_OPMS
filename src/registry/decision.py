"""검토의 판단(PRD 7절 review). State dict와 스냅샷만 받는 순수 함수다. review 노드는 interrupt와 쓰기만 한다."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import Any

from pydantic import ValidationError

from registry import agent_review, lifecycle
from registry.contracts import (
    COMMENT_MAX_LEN, ClassCandidate, ClassInfo, ClassSignals, DuplicateView, IssueView, KeyValuePair, PriceConflictView, PropertyView,
    QuoteSupplierView, QuoteValueView, QuoteView, ReviewDecisionIn, ReviewPayload,
)
from registry.issues import ACTION_LABELS, feedback_message, make_issue
from registry.ontology.compiled import CompiledOntology
from registry.ontology.source import OntologySnapshot
from registry.ontology.terms import supplier_part_no_or_none
from registry.part_no import VOID_REJECTED
from registry.quote_rules import (
    CURRENCY, CURRENCY_PROP, QUOTE_KEYS, QUOTE_LABELS, UNIT_PRICE, has_price, match_supplier,
)
from registry.state import Issue, PropValue, ReviewDecision

State = Mapping[str, Any]
AUTO_REVIEWER = "auto"
AGENT_REVIEWER = "agent"  # review_mode="agent"의 자동 등록(CR-013 8단계). 결정 이력에 승인자로 보인다
_LEVEL_RANK = {"ok": 0, "warning": 1, "error": 2}
_EMPTY_SIGNALS = {"direct_term": False, "distinguishing_ok": False, "competing": [], "sibling_evidence": []}
HUMAN_BLANK_NOTE = "검토자가 비움"


def current_round(state: State) -> int:
    """이번 검토 라운드. 노드가 중간에 죽어 다시 실행돼도 State의 review_round는 그대로이므로 같은 값이 나온다."""
    return int(state.get("review_round") or 0) + 1


# ---------------------------------------------------------------- payload


def _display(pv: Mapping[str, Any] | None) -> Any:
    """화면·비교표의 표시값. value가 None이면 raw_value(5절 개념값 불변식)."""
    if pv is None:
        return None
    return pv["value"] if pv.get("value") is not None else pv.get("raw_value")


def _class_view(state: State, snapshot: OntologySnapshot) -> ClassInfo:
    code = state.get("class_code")
    info = snapshot.class_info(code) if code else None

    def label_of(c: str) -> str:
        found = snapshot.class_info(c)
        return found["label"] if found else c  # 스냅샷에 없는 클래스(class_removed)는 코드로 대신한다

    path = list(info["path"]) if info else ([code] if code else [])
    candidates = [ClassCandidate(code=c["class_code"], label=c.get("label") or label_of(c["class_code"]),
                                 rank_score=c.get("rank_score", 0.0))
                  for c in state.get("class_candidates") or [] if c["class_code"] != code]
    return ClassInfo(
        code=code, label=label_of(code) if code else None, confidence=state.get("class_confidence", 0.0) if code else 0.0,
        signals=ClassSignals(**{**_EMPTY_SIGNALS, **(state.get("class_signals") or {})}),
        reason=state.get("class_reason", ""), path=path, path_labels=[label_of(c) for c in path], candidates=candidates,
    )


def _datatype_of(value: Any) -> str:
    return "decimal" if isinstance(value, int | float) and not isinstance(value, bool) else "string"


def _property_views(state: State, issues: list[Issue]) -> list[PropertyView]:
    specs = {s["prop_key"]: s for s in state.get("property_specs") or []}
    extracted = state.get("extracted") or {}
    overrides = state.get("overrides") or {}
    normalized = state.get("normalized") or {}
    keys = list(specs) + [k for k in {**extracted, **overrides, **normalized} if k not in specs]

    views = []
    for key in keys:
        pv = normalized.get(key) or overrides.get(key) or extracted.get(key)
        spec = specs.get(key, {})
        evidence = (pv or {}).get("evidence") or {}
        status = "ok"
        for issue in issues:
            if issue["prop_key"] == key and _LEVEL_RANK[issue["level"]] > _LEVEL_RANK[status]:
                status = issue["level"]
        views.append(PropertyView(
            prop_key=key, label=spec.get("label") or key,
            value=pv["value"] if pv else None, unit=pv.get("unit") if pv else None,
            raw_value=pv.get("raw_value") if pv else None, candidates=pv.get("candidates") if pv else None,
            raw_text=evidence.get("raw_text"), block_id=evidence.get("block_id"),
            presence=pv["presence"] if pv else "not_found", methods=list(evidence.get("methods") or []),
            confidence=evidence.get("confidence", 0.0), required=spec.get("required", False),
            datatype=spec.get("datatype") or _datatype_of(_display(pv)), canonical_unit=spec.get("canonical_unit"),
            allowed=list(spec.get("allowed") or []), source="override" if key in overrides else "extracted",
            status=status,
        ))
    return views


def _duplicate_views(state: State, snapshot: OntologySnapshot) -> list[DuplicateView]:
    """label과 비교표(key_values)는 후보의 part_values(기존 품번의 핵심 속성값)로 만든다."""
    normalized = state.get("normalized") or {}
    views = []
    for dup in state.get("duplicates") or []:
        part_values = dup["part_values"]
        views.append(DuplicateView(
            part_no=dup["part_no"], label=snapshot.part_label(dup["class_code"], dict(part_values)),
            class_code=dup["class_code"], score=dup["score"], verdict=dup["verdict"], capped=dup["capped"],
            class_capped=dup.get("class_capped", False),  # KAN-115 전 체크포인트에는 없다
            via=dup["via"], supplier_part_source=dup["supplier_part_source"],
            key_values={k: KeyValuePair(doc=_display(normalized.get(k)), part=v) for k, v in part_values.items()},
            matched=dup["matched"],
            conflicts={k: KeyValuePair(doc=v.get("doc"), part=v.get("part")) for k, v in dup["conflicts"].items()},
        ))
    return views


def _quote_value_views(state: State, snapshot: CompiledOntology, issues: list[Issue]) -> list[QuoteValueView]:
    """견적 값 보기. PropertyView와 같은 규칙으로 만든다(사람 값 > 정규화 값 > 문서 값). 문서에 없는 값도 QUOTE_KEYS 순서로
    빈 칸(presence=not_found)을 싣는다: 통화처럼 문서에 없는 값을 검토자가 채워야 하기 때문이다."""
    quote, overrides, doc_quote = state.get("quote") or {}, state.get("quote_overrides") or {}, state.get("doc_quote") or {}
    views = []
    for key in QUOTE_KEYS:
        pv = quote.get(key) or overrides.get(key) or doc_quote.get(key)
        evidence = (pv or {}).get("evidence") or {}
        pv = pv or {"value": None, "raw_value": None, "candidates": None, "presence": "not_found"}
        status = "ok"
        for issue in issues:
            if issue["prop_key"] == key and _LEVEL_RANK[issue["level"]] > _LEVEL_RANK[status]:
                status = issue["level"]
        views.append(QuoteValueView(
            quote_key=key, label=QUOTE_LABELS[key], datatype="concept" if key == CURRENCY else "decimal",
            value=None if pv.get("value") is None else str(pv["value"]), raw_value=pv.get("raw_value"),
            candidates=pv.get("candidates"), raw_text=evidence.get("raw_text"), block_id=evidence.get("block_id"),
            presence=pv["presence"], methods=list(evidence.get("methods") or []), confidence=evidence.get("confidence", 0.0),
            source="override" if key in overrides else "extracted", status=status,
            allowed=snapshot.allowed(CURRENCY_PROP) if key == CURRENCY else [],
        ))
    return views


def _price_conflict_view(issues: list[Issue]) -> PriceConflictView | None:
    """직전 register가 되돌려 보낸 price_conflict의 값. 이슈의 data를 그대로 옮긴다(화면이 이슈 data를 읽지 않게)."""
    for issue in issues:
        if issue["code"] == "price_conflict":
            data = issue.get("data") or {}
            try:
                return PriceConflictView(**{k: str(data[k]) for k in PriceConflictView.model_fields})
            except KeyError:
                return None  # 모양이 어긋난 옛 이슈는 패널 없이 이슈 문장만 보인다
    return None


def quote_view(state: State, snapshot: CompiledOntology, suppliers: Sequence[Mapping[str, Any]], issues: list[Issue]) -> QuoteView | None:
    """검토 화면의 협력사·단가 패널. 문서에서 협력사도 견적 값도 읽지 못했으면 None.
    suppliers는 협력사 마스터([{code, name}]). 문서에서 읽은 협력사 이름을 코드로 찾을 때만 쓴다(match_supplier, register와 같은 규칙)."""
    doc = state.get("doc_supplier") or {}
    doc_name = doc.get("value")
    if not (state.get("quote") or state.get("doc_quote") or state.get("quote_overrides") or doc_name):
        return None  # 견적도 문서의 협력사도 없으면 패널이 없다(업로드에서 협력사만 지정한 일반 사양서)
    values = _quote_value_views(state, snapshot, issues)
    given = state.get("supplier")
    matched = None if given or not doc_name else match_supplier(doc_name, suppliers)
    code = given or matched
    names = {str(s["code"]): s.get("name") for s in suppliers}
    supplier = QuoteSupplierView(
        code=code, name=names.get(code) if code else None, source="input" if given else "document" if matched else None,
        doc_name=doc_name, raw_text=doc.get("raw_text"), block_id=doc.get("block_id"), confidence=doc.get("confidence", 0.0),
        matched=matched is not None,
    )
    conflict = _price_conflict_view(issues)
    return QuoteView(
        supplier=supplier, values=values, can_confirm_supplier=supplier_unconfirmed(state) and matched is not None,
        price_conflict=conflict, can_accept_price_change=conflict is not None,
    )


def build_payload(state: State, snapshot: OntologySnapshot, *, review_no: str, doc_no: str,
                  suppliers: Sequence[Mapping[str, Any]] = ()) -> ReviewPayload:
    """interrupt 앞에서 부른다. 직전 reserve·register 이슈도 이 시점에는 남아 있어 issues에 보인다.
    suppliers(협력사 마스터)는 문서에서 읽은 협력사가 있을 때만 필요하다(review 노드가 읽어 넘긴다. 기본은 빈 목록)."""
    issues = lifecycle.active_issues(state)
    return ReviewPayload(
        review_id=state["review_id"], review_no=review_no, doc_id=state["doc_id"], doc_no=doc_no,
        ontology_version=state["ontology_version"], review_round=current_round(state),
        class_info=_class_view(state, snapshot), blocks=list(state.get("blocks") or []),
        properties=_property_views(state, issues), issues=[IssueView(**i) for i in issues],
        duplicates=_duplicate_views(state, snapshot),
        allowed_actions=lifecycle.allowed_actions(state), approve_blockers=lifecycle.approve_blockers(state),
        supplier_unconfirmed=supplier_unconfirmed(state),
        # 통화 선택지(allowed)는 Protocol 밖의 CompiledOntology 메서드다. 노드가 load로 받는 값은 항상 CompiledOntology다(normalize와 같다)
        quote=quote_view(state, snapshot, suppliers, issues),  # type: ignore[arg-type]
    )


# ---------------------------------------------------------------- 재개 값 적용


def _invalid(delta: dict[str, Any], message: str, data: dict[str, Any]) -> dict[str, Any]:
    delta["issues_by_stage"]["review"] = [make_issue("review", "invalid_decision", None, message, data=data)]
    return delta


def _prop_label(snapshot: OntologySnapshot, key: str) -> str:
    """속성 라벨. 고정 버전의 어느 리프 클래스에도 없으면 키를 그대로 쓴다."""
    for leaf in snapshot.leaf_classes():
        for spec in snapshot.property_specs(leaf["class_code"]):
            if spec["prop_key"] == key:
                return spec.get("label") or key
    return key


def _contract_error(state: State, decision: dict[str, Any], pinned: OntologySnapshot,
                    current: OntologySnapshot) -> tuple[str, dict] | None:
    """② 계약 검증. 맞으면 None, 아니면 (담당자용 메시지, data).

    set_class는 현재 버전으로 다시 고정하므로 현재 스냅샷(current)으로 리프인지 본다. 화면의 클래스 목록(A-15)과 같은
    버전이다. edit의 속성 검사 등 나머지는 고정 버전(pinned)으로 본다.
    """
    try:
        ReviewDecisionIn.model_validate(decision)
    except ValidationError as exc:
        return feedback_message("invalid_decision", "contract"), {"errors": [e["msg"] for e in exc.errors()]}
    action = decision["action"]
    allowed = lifecycle.resume_actions(state)  # 재개 값 검증 기준(recheck 포함, CR-004 D7)
    if action not in allowed:
        message = feedback_message("invalid_decision", "action", action=ACTION_LABELS.get(action, action),
                                   allowed=", ".join(ACTION_LABELS[a] for a in allowed))
        return message, {"action": action, "allowed_actions": allowed}
    if action == "edit":
        known = {s["prop_key"] for s in state.get("property_specs") or []}
        unknown = sorted(set(decision.get("edits") or {}) - known)
        if unknown:
            props = ", ".join(_prop_label(pinned, k) for k in unknown)
            return feedback_message("invalid_decision", "unknown_edit", props=props), {"unknown": unknown}
        unknown_quote = sorted(set(decision.get("quote_edits") or {}) - set(QUOTE_KEYS))
        if unknown_quote:
            return (feedback_message("invalid_decision", "unknown_edit", props=", ".join(unknown_quote)),
                    {"unknown": unknown_quote})
    if action == "set_class" and not current.is_leaf(decision["class_code"]):
        code = decision["class_code"]
        info = current.class_info(code)
        message = (feedback_message("invalid_decision", "not_leaf", class_label=info["label"], class_code=code) if info
                   else feedback_message("invalid_decision", "unknown_class", class_code=code))
        return message, {"class_code": code}
    rnd = decision.get("review_round")
    if rnd is not None and rnd != current_round(state):
        data = {"review_round": rnd, "current_round": current_round(state)}
        return feedback_message("invalid_decision", "stale_round", **data), data
    return None


def _human_value(key: str, value: Any, base: Mapping[str, Any] | None) -> PropValue:
    """사람 값. null(비운 칸)은 not_found라 원문 인용(raw_text)을 남기지 않는다(Evidence 불변식, D24).
    block_id는 검토자가 무엇을 보고 비웠는지 원문에서 찾게 남기고, note로 표시한다. 비운 이유는 승인·반려 메모가 맡는다."""
    evidence = (base or {}).get("evidence") or {}
    blank = value is None
    return {
        "prop_key": key, "value": value, "unit": None, "raw_value": None if blank else str(value),
        "raw_unit": None, "candidates": None, "presence": "not_found" if blank else "stated",
        "evidence": {"raw_text": None if blank else evidence.get("raw_text"), "block_id": evidence.get("block_id"),
                     "methods": ["human"], "confidence": 1.0, "trace_id": None,
                     "note": HUMAN_BLANK_NOTE if blank else None},
    }


def _ontology_changed(state: State, current_version: str) -> Issue:
    """고정 버전에서 현재 버전으로 다시 고정했다는 review 단계 이슈(⑤ 승인, ④ set_class 공통)."""
    before = state["ontology_version"]
    return make_issue("review", "ontology_changed", None,
                      feedback_message("ontology_changed", "review", before=before, after=current_version),
                      data={"from": before, "to": current_version})


def _repin(state: State, delta: dict[str, Any], current_version: str, snapshot: OntologySnapshot) -> None:
    """⑤ 승인 시 규칙 버전이 바뀌었으면 새 버전으로 다시 고정한다."""
    code = state.get("class_code")
    delta["ontology_version"] = current_version
    review = [_ontology_changed(state, current_version)]
    if code and snapshot.is_leaf(code):
        delta["repinned"] = True
        delta["property_specs"] = snapshot.property_specs(code)
    else:
        review.append(make_issue("review", "class_removed", None, f"새 규칙 버전({current_version})에 {code} 분류가 없거나 하위 분류가 생겨, 클래스를 다시 골라야 합니다",
                                 data={"class_code": code}))
        delta["property_specs"] = []
    delta["issues_by_stage"]["review"] = review


def apply_decision(state: State, decision: Mapping[str, Any], current_version: str,
                   load_snapshot: Callable[[str], OntologySnapshot]) -> dict[str, Any]:
    """재개 값을 State 변경분으로 바꾼다. 순서는 PRD 7절 ①~⑥ 그대로다."""
    decision = dict(decision)
    # ① 재개 때마다(action 무관) reserve·register 이슈를 비운다. review 단계는 이번 결과로 교체한다
    delta: dict[str, Any] = {"issues_by_stage": {**lifecycle.invalidate("resume"), "review": []},
                             "repinned": False, "decision": decision}
    # ② auto_hold는 auto 모드의 내부 결정이라 계약 검증을 거치지 않는다
    if decision.get("action") == "auto_hold":
        delta["status"] = "needs_review"
        return delta
    pinned = load_snapshot(state["ontology_version"])
    current = pinned if current_version == state["ontology_version"] else load_snapshot(current_version)
    error = _contract_error(state, decision, pinned, current)
    if error is not None:
        return _invalid(delta, *error)

    action = decision["action"]
    if action == "edit":  # ③
        extracted = state.get("extracted") or {}
        overrides = dict(state.get("overrides") or {})
        edits = decision.get("edits") or {}
        for key, value in edits.items():
            overrides[key] = _human_value(key, value, extracted.get(key) or overrides.get(key))
        if edits:
            delta["overrides"] = overrides
        if quote_edits := decision.get("quote_edits"):  # 견적 값(unit_price·currency 등)은 속성이 아니라 quote_overrides로(원칙 5의 예외)
            doc_quote = state.get("doc_quote") or {}
            quote_overrides = dict(state.get("quote_overrides") or {})
            for key, value in quote_edits.items():
                quote_overrides[key] = _human_value(key, value, doc_quote.get(key) or quote_overrides.get(key))
            delta["quote_overrides"] = quote_overrides
    elif action == "set_class":  # ④ 현재 버전으로 다시 고정한다. 비우는 값이 같아 잃는 것이 없다
        delta["issues_by_stage"].update(lifecycle.invalidate("set_class"))
        delta.update(class_code=decision["class_code"], retry_count=0, retry_targets=[], extracted={},
                     extraction_attempts=[], overrides={}, quote_overrides={}, property_specs=[],
                     ontology_version=current_version)
        if current_version != state["ontology_version"]:
            delta["issues_by_stage"]["review"] = [_ontology_changed(state, current_version)]
    elif action == "approve" and current_version != state["ontology_version"]:  # ⑤
        _repin(state, delta, current_version, current)
    elif action == "reject":
        delta["status"] = "rejected"
    # recheck는 ①만 한다(값·명세·사람 수정값을 그대로 두고 라우터가 dedupe로 보낸다, CR-004 D6)
    # ⑥ approve가 아니거나 버전이 같으면 repinned=False(위 기본값)
    return delta


def reservation_void_reason(delta: Mapping[str, Any]) -> str | None:
    """apply_decision의 결과로 이 검토 건의 active 예약을 폐기할 사유(CR-001 T6). 폐기하지 않으면 None.

    반려로 끝날 때(status=rejected)만 폐기한다. 계약에 맞지 않아 반영하지 않은 반려(invalid_decision)는 status가 없어
    폐기하지 않는다. needs_review(auto 보류)는 종료가 아니라서 폐기하지 않고, 다음 승인 때 같은 번호를 다시 쓴다(4절).
    """
    return VOID_REJECTED if delta.get("status") == "rejected" else None


# ---------------------------------------------------------------- auto 모드와 협력사 품번


def auto_decide(state: State) -> ReviewDecision:
    """PRD 8절 review_mode="auto". ①을 무효화보다 먼저 판단하므로 되돌아온 건이 반복되지 않는다."""
    base: ReviewDecision = {"reviewer": AUTO_REVIEWER, "review_round": current_round(state)}
    if (lifecycle.returned_issues(state) or "approve" not in lifecycle.allowed_actions(state)
            or lifecycle.approve_blockers(state) or supplier_unconfirmed(state)):
        return {**base, "action": "auto_hold"}
    confirmed = [d for d in state.get("duplicates") or [] if d["verdict"] == "confirmed"]
    if confirmed:
        top = confirmed[0]
        if top["via"] == "supplier_part_no" and top["supplier_part_source"] == "document":
            return {**base, "action": "auto_hold"}  # 문서에서 읽은 협력사 품번은 사람 확인 없이 연결하지 않는다
        return {**base, "action": "approve", "link_to": top["part_no"]}
    return {**base, "action": "approve", "link_to": None}


def agent_decide(payload: Mapping[str, Any]) -> ReviewDecision | None:
    """review_mode="agent"(CR-013 8단계). 이 라운드 payload의 에이전트 판정이 '에이전트 승인'이면 승인 결정(신규면 link_to null,
    기존 품번 연결이면 판정의 link_to), 아니면 None(노드는 지금처럼 interrupt해 사람을 기다린다). 연결도 reserve가 품번·충돌·
    협력사 품번 점유를 다시 검사하고, 어긋나면 라운드 2로 사람에게 간다. 판정 근거는 메모(comment)로 남겨 결정 이력에서 보인다."""
    assessment = agent_review.assess(payload)
    if assessment.verdict != "agent_approved":
        return None
    note = f"에이전트 자동 등록(규칙 {assessment.rule_version}): " + " / ".join(assessment.basis)
    return {"action": "approve", "link_to": assessment.link_to, "reviewer": AGENT_REVIEWER,
            "review_round": int(payload["review_round"]), "comment": note[:COMMENT_MAX_LEN]}


def supplier_part_to_write(state: State) -> dict[str, str] | None:
    """이번 등록에서 저장할 협력사 품번(reserve 3·register 4가 함께 쓴다). 저장하지 않으면 None.

    supplier가 있고, 입력값이거나 confirm_doc_supplier_part_no로 확인된 문서값일 때만 저장한다.
    """
    supplier = state.get("supplier")
    if not supplier:
        return None
    if given := supplier_part_no_or_none(state.get("supplier_part_no")):
        return {"supplier": supplier, "supplier_part_no": given, "source": "input"}
    doc = supplier_part_no_or_none((state.get("doc_supplier_part_no") or {}).get("value"))
    if doc and (state.get("decision") or {}).get("confirm_doc_supplier_part_no"):
        return {"supplier": supplier, "supplier_part_no": doc, "source": "document"}
    return None


def supplier_unconfirmed(state: State) -> bool:
    """단가를 저장할 협력사가 문서에서 읽은 것뿐이라 사람 확인(confirm_doc_supplier)이 필요한가. auto 모드는 확인할 수 없어 보류한다.
    업로드에서 협력사를 지정했거나 저장할 단가가 없으면 확인할 것이 없다."""
    return not state.get("supplier") and bool((state.get("doc_supplier") or {}).get("value")) and has_price(state.get("quote"))


def supplies_to_write(state: State, suppliers: Sequence[Mapping[str, Any]]) -> dict[str, Any] | None:
    """이번 등록에서 저장할 (협력사, 부품) 단가(register가 RegisterRequest.supplies로 넘긴다). 저장하지 않으면 None(등록은 진행한다).

    - 단가(unit_price)와 통화(currency 개념 코드)가 모두 정해졌을 때만
    - 협력사 코드는 업로드에서 지정한 supplier, 없으면 문서에서 읽은 협력사 중 confirm_doc_supplier로 사람이 확인했고
      마스터(suppliers: [{code, name}])에서 하나로 찾아진 것만(원칙 16: 확인 전에는 저장하지 않는다)
    - source는 사람이 단가·통화를 고쳤으면 "input", 문서 값 그대로면 "document"
    - accept_change는 accept_price_change(같은 쌍의 다른 단가를 바꿔도 된다고 확인함)
    """
    quote = state.get("quote") or {}
    price, currency = (quote.get(UNIT_PRICE) or {}).get("value"), (quote.get(CURRENCY) or {}).get("value")
    if price is None or currency is None:
        return None
    decision = state.get("decision") or {}
    supplier = state.get("supplier")
    if not supplier and (name := (state.get("doc_supplier") or {}).get("value")) and decision.get("confirm_doc_supplier"):
        supplier = match_supplier(name, suppliers)
    if not supplier:
        return None
    overrides = state.get("quote_overrides") or {}
    return {"supplier": supplier, "unit_price": str(price), "currency": str(currency),
            "accept_change": bool(decision.get("accept_price_change")),
            "source": "input" if UNIT_PRICE in overrides or CURRENCY in overrides else "document"}
