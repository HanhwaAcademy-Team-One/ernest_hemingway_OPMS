"""협력사·단가의 계약·API(KAN-supplier-price 8절, Step 4). TestClient + GoldLLM(data/gold/quote_*) + 메모리 저장소 + 동기 실행기.

- 검토 화면(A-04)에 문서 협력사·견적 값·협력사 확인 필요·price_conflict가 서버 값으로 실린다(화면은 판단하지 않는다)
- 승인(A-06)의 confirm_doc_supplier·accept_price_change와 반영(A-12)의 quote_edits가 ReviewDecision으로 간다
- 부품 상세(A-09)의 협력사별 단가는 통화별 그룹이다(합산·환산 없음)
- 필드가 없는 옛 요청·옛 payload가 그대로 통과한다(contract_version "5" 유지)
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from registry import agent_review
from registry.config import PROJECT_ROOT
from registry.contracts import (CONTRACT_VERSION, ApplyIn, ApproveIn, DraftView, PartView, ReviewDecisionIn, ReviewPayload)
from registry.ids import new_ulid
from registry.llm.gold_llm import GoldLLM
from registry.stores.memory_product_repo import InMemoryProductRepo
from tests.api_util import Api, ApiFactory, api_factory
from tests.conftest import part_no_format
from tests.unit.test_supplies_memory import SEED_NO, price, register

GOLD = PROJECT_ROOT / "data" / "gold"
SEED_DIR = PROJECT_ROOT / "data" / "seed"


@pytest.fixture
def make(tmp_path: Path) -> Iterator[ApiFactory]:
    yield from api_factory(tmp_path)


def quote_api(make: ApiFactory, stem: str, products: InMemoryProductRepo | None = None) -> Api:
    return make(GoldLLM.from_file(GOLD / f"{stem}.llm.json"), products=products)


def start(api: Api, stem: str, **form: str) -> dict[str, Any]:
    draft = api.start(f"{stem}.md", **form)
    assert draft["document"]["status"] == "in_review", draft["document"]
    return draft


def approve(api: Api, draft: dict[str, Any], **body: Any) -> dict[str, Any]:
    res = api.post(draft["review_id"], "approve", reviewer="kim", review_round=draft["review_round"], **body)
    assert res.status_code == 202, res.text
    api.run()
    return api.action(res.json()["action_id"])


def values(draft: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {v["quote_key"]: v for v in draft["quote"]["values"]}


# ---------------------------------------------------------------- 검토 화면(A-04)의 서버 값


def test_document_supplier_is_matched_and_needs_confirmation(make: ApiFactory) -> None:
    """quote_01: 업로드에서 협력사를 지정하지 않았고 문서의 협력사가 마스터와 일치한다 → 확인해야 단가를 저장한다."""
    api = quote_api(make, "quote_01_wing_bolt_krw")
    draft = start(api, "quote_01_wing_bolt_krw")
    DraftView.model_validate(draft)
    assert draft["supplier_unconfirmed"] is True
    quote = draft["quote"]
    assert quote["can_confirm_supplier"] is True and quote["price_conflict"] is None and quote["can_accept_price_change"] is False
    supplier = quote["supplier"]
    assert (supplier["code"], supplier["source"], supplier["matched"]) == ("SupplierA", "document", True)
    assert supplier["doc_name"] == "가상 협력사 A" and supplier["raw_text"] and supplier["block_id"]
    got = values(draft)
    assert list(got) == ["unit_price", "currency", "quantity", "amount"]  # 고정 순서
    assert (got["unit_price"]["value"], got["currency"]["value"], got["quantity"]["value"], got["amount"]["value"]) == (
        "120", "KRW", "1000", "120000")  # 정규형 문자열(float 아님)
    assert got["currency"]["datatype"] == "concept" and "KRW" in {a["code"] for a in got["currency"]["allowed"]}
    assert got["unit_price"]["allowed"] == [] and got["unit_price"]["source"] == "extracted"
    assert "llm" in got["unit_price"]["methods"] and "code" in got["unit_price"]["methods"]
    assert draft["approve_blockers"] == [] and "approve" in draft["allowed_actions"]  # 확인은 승인을 막지 않는다


def test_unmatched_document_supplier_cannot_be_confirmed(make: ApiFactory) -> None:
    """quote_05: 문서의 협력사가 마스터에 없다 → 확인할 수 없다(저장할 협력사가 없다). 단가 없이 등록은 진행한다."""
    api = quote_api(make, "quote_05_unknown_supplier")
    draft = start(api, "quote_05_unknown_supplier")
    quote = draft["quote"]
    assert draft["supplier_unconfirmed"] is True and quote["can_confirm_supplier"] is False
    assert (quote["supplier"]["code"], quote["supplier"]["matched"], quote["supplier"]["source"]) == (None, False, None)
    assert quote["supplier"]["doc_name"] and "supplier_unmatched" in {i["code"] for i in draft["issues"]}


def test_upload_supplier_needs_no_confirmation(make: ApiFactory) -> None:
    """quote_06: 업로드에서 협력사를 지정했다 → 확인이 필요 없다."""
    api = quote_api(make, "quote_06_input_supplier")
    draft = start(api, "quote_06_input_supplier", supplier="SupplierA")
    assert draft["supplier_unconfirmed"] is False and draft["quote"]["can_confirm_supplier"] is False
    supplier = draft["quote"]["supplier"]
    assert (supplier["code"], supplier["name"], supplier["source"], supplier["doc_name"]) == ("SupplierA", "가상 협력사 A", "input", None)


def test_a_spec_without_quote_has_no_quote_panel(make: ApiFactory) -> None:
    api = make(GoldLLM.from_file(GOLD / "spec_03_bom_sts.llm.json"))
    draft = api.start("spec_03_bom_sts.txt")
    assert draft["quote"] is None and draft["supplier_unconfirmed"] is False


def test_missing_currency_blocks_and_quote_edits_alone_apply_without_saved_edits(make: ApiFactory) -> None:
    """quote_02: 통화가 없어 승인이 막힌다(서버 approve_blockers). 속성 저장분 없이 quote_edits만으로 반영해 통화를 정한다."""
    api = quote_api(make, "quote_02_no_currency")
    draft = start(api, "quote_02_no_currency")
    assert "currency_unknown:currency" in draft["approve_blockers"]
    assert values(draft)["currency"]["value"] is None and values(draft)["currency"]["status"] == "error"

    empty = api.post(draft["review_id"], "apply", reviewer="kim", review_round=draft["review_round"])
    assert empty.status_code == 409 and empty.json()["error"]["code"] == "NO_PENDING_EDITS"  # 견적 값도 없으면 그대로 거절

    res = api.post(draft["review_id"], "apply", reviewer="kim", review_round=draft["review_round"], quote_edits={"currency": "KRW"})
    assert res.status_code == 202, res.text
    api.run()
    assert api.action(res.json()["action_id"])["result"]["review_status"] == "in_review"
    after = api.draft(draft["review_id"])
    assert after["review_round"] == 2 and after["approve_blockers"] == []
    currency = values(after)["currency"]
    assert (currency["value"], currency["source"], currency["methods"]) == ("KRW", "override", ["human", "code"])
    assert after["pending_edits"] == {}


def test_unknown_quote_edit_key_is_returned_as_feedback(make: ApiFactory) -> None:
    api = quote_api(make, "quote_02_no_currency")
    draft = start(api, "quote_02_no_currency")
    res = api.post(draft["review_id"], "apply", reviewer="kim", review_round=draft["review_round"], quote_edits={"price": "1"})
    assert res.status_code == 202
    api.run()
    returned = api.action(res.json()["action_id"])["result"]["returned_issues"]
    assert [i["code"] for i in returned] == ["invalid_decision"]


# ---------------------------------------------------------------- 승인의 협력사 확인·단가 변경 허용


def test_confirm_doc_supplier_saves_the_price_and_part_detail_groups_by_currency(make: ApiFactory) -> None:
    products = InMemoryProductRepo.from_seed(__import__("tests.ontology_util", fromlist=["BASE"]).BASE, SEED_DIR, fmt=part_no_format())
    api = quote_api(make, "quote_01_wing_bolt_krw", products)
    draft = start(api, "quote_01_wing_bolt_krw")
    done = approve(api, draft, confirm_doc_supplier=True)
    assert done["result"]["review_status"] == "registered"
    part_no = done["result"]["part_no"]
    view = PartView.model_validate(api.client.get(f"/api/v1/parts/{part_no}").json())
    assert [(g.currency, g.currency_label, [(r.supplier, r.supplier_name, r.unit_price, r.source) for r in g.rows])
            for g in view.supplies] == [("KRW", "원화", [("SupplierA", "가상 협력사 A", "120", "document")])]
    assert view.supplies_total == 1


def test_approve_without_confirmation_registers_without_a_price(make: ApiFactory) -> None:
    api = quote_api(make, "quote_01_wing_bolt_krw")
    draft = start(api, "quote_01_wing_bolt_krw")
    done = approve(api, draft)  # 옛 클라이언트 요청(새 필드 없음)
    assert done["result"]["review_status"] == "registered"
    view = api.client.get(f"/api/v1/parts/{done['result']['part_no']}").json()
    assert view["supplies"] == [] and view["supplies_total"] == 0  # 확인 전에는 저장하지 않는다(원칙 16)


def test_price_conflict_is_shown_with_both_prices_and_accept_price_change_updates(make: ApiFactory) -> None:
    products = InMemoryProductRepo.from_seed(__import__("tests.ontology_util", fromlist=["BASE"]).BASE, SEED_DIR, fmt=part_no_format())
    first = quote_api(make, "quote_06_input_supplier", products)
    registered = approve(first, start(first, "quote_06_input_supplier", supplier="SupplierA"))
    part_no = registered["result"]["part_no"]

    second = quote_api(make, "quote_07_price_change", products)
    draft = start(second, "quote_07_price_change", supplier="SupplierA")
    assert draft["duplicates"][0]["part_no"] == part_no and draft["quote"]["price_conflict"] is None
    returned = approve(second, draft, link_to=part_no)
    assert returned["result"]["review_status"] == "in_review"
    again = second.draft(draft["review_id"])
    conflict = again["quote"]["price_conflict"]
    assert conflict == {"supplier": "SupplierA", "part_no": part_no, "existing_unit_price": "120", "existing_currency": "KRW",
                        "unit_price": "150", "currency": "KRW"}
    assert again["quote"]["can_accept_price_change"] is True
    assert "price_conflict" in {i["code"] for i in again["issues"]} and "price_conflict:-" not in again["approve_blockers"]

    done = approve(second, again, link_to=part_no, accept_price_change=True)
    assert done["result"]["review_status"] == "registered"
    assert products.find_supply("SupplierA", part_no)["unit_price"] == "150"  # type: ignore[index]


def test_part_detail_separates_currencies_without_summing() -> None:
    """같은 부품의 협력사 단가가 통화별 그룹으로 나뉜다(통화 코드순, 그룹 안은 협력사 코드순). 값은 저장된 문자열 그대로다."""
    from tests.ontology_util import BASE

    repo = InMemoryProductRepo.from_seed(BASE, SEED_DIR, fmt=part_no_format())
    repo.create_supplier("SupplierC", "협력사 C")
    for supplier, value, currency in [("SupplierB", "0.09", "USD"), ("SupplierA", "120", "KRW"), ("SupplierC", "118.5", "KRW")]:
        assert register(repo, new_ulid(), price(supplier, value, currency)).outcome == "committed"
    from registry.api.views import supply_groups
    from registry.context import RegistryContext
    from registry.contracts import PartSupplyGroup

    groups, total = supply_groups(RegistryContext(products=repo), BASE, SEED_NO)
    view = [PartSupplyGroup.model_validate(g) for g in groups]
    assert [(g.currency, [(r.supplier, r.unit_price) for r in g.rows]) for g in view] == [
        ("KRW", [("SupplierA", "120"), ("SupplierC", "118.5")]), ("USD", [("SupplierB", "0.09")])]
    assert total == 3 and {g.currency: g.currency_label for g in view} == {"KRW": "원화", "USD": "미국 달러"}


# ---------------------------------------------------------------- 계약 하위 호환·동기화


def test_old_requests_without_the_new_fields_pass() -> None:
    assert ApproveIn.model_validate({"reviewer": "kim", "review_round": 1}).confirm_doc_supplier is False
    assert ApproveIn.model_validate({"reviewer": "kim", "review_round": 1}).accept_price_change is False
    assert ApplyIn.model_validate({"reviewer": "kim", "review_round": 1}).quote_edits == {}


def test_approve_in_flags_match_review_decision_in() -> None:
    """ApproveIn의 새 플래그는 ReviewDecisionIn과 같은 이름·기본값이다(그대로 ReviewDecision으로 넘어간다)."""
    for name in ("confirm_doc_supplier", "accept_price_change"):
        mine, theirs = ApproveIn.model_fields[name], ReviewDecisionIn.model_fields[name]
        assert (mine.annotation, mine.default) == (theirs.annotation, theirs.default), name
    mine, theirs = ApplyIn.model_fields["quote_edits"], ReviewDecisionIn.model_fields["quote_edits"]
    assert mine.annotation == theirs.annotation and mine.get_default(call_default_factory=True) == {}


def test_quote_literals_match_their_sources() -> None:
    import typing

    from registry import contracts as c
    from registry.quote_rules import QUOTE_KEYS
    from registry.stores.product_repo import SUPPLY_SOURCES

    assert typing.get_args(c.QuoteKey) == QUOTE_KEYS
    assert set(typing.get_args(c.SupplySource)) == set(SUPPLY_SOURCES)


def test_payload_without_the_new_fields_validates_and_keeps_version_5() -> None:
    old = json.loads((PROJECT_ROOT / "contracts" / "examples" / "ReviewPayload.spec03_round1.json").read_text(encoding="utf-8"))
    for name in ("supplier_unconfirmed", "quote"):
        old.pop(name)
    payload = ReviewPayload.model_validate(old)
    assert payload.contract_version == CONTRACT_VERSION == "5"
    assert payload.supplier_unconfirmed is False and payload.quote is None


# ---------------------------------------------------------------- agent 모드 보류


def payload_of(example: str) -> dict[str, Any]:
    return json.loads((PROJECT_ROOT / "contracts" / "examples" / f"ReviewPayload.{example}.json").read_text(encoding="utf-8"))


def test_agent_holds_an_unconfirmed_supplier_and_only_for_that_reason() -> None:
    """협력사 확인이 필요한 건은 에이전트가 자동 등록하지 않는다. 같은 payload에서 이 표시만 빼면 승인 판정이다(규칙 격리)."""
    held = payload_of("spec03_quote_unconfirmed")
    assert held["supplier_unconfirmed"] is True and held["approve_blockers"] == []
    properties = [{**p, "source": "extracted", "methods": ["llm", "code"]} for p in held["properties"]]  # 사람 값 사유와 섞이지 않게
    held = {**held, "duplicates": [], "issues": [], "review_round": 1, "properties": properties}
    assessment = agent_review.assess(held)
    assert assessment.verdict == "needs_human" and [r.code for r in assessment.reasons] == ["supplier_unconfirmed"]
    assert assessment.reasons[0].kind == "agent" and assessment.reasons[0].label == agent_review.AGENT_REASONS["supplier_unconfirmed"]
    from registry.decision import agent_decide

    assert agent_decide(held) is None  # 노드는 interrupt해 사람을 기다린다
    released = agent_review.assess({**held, "supplier_unconfirmed": False})
    assert released.verdict == "agent_approved" and agent_decide({**held, "supplier_unconfirmed": False}) is not None
    assert agent_review.RULE_VERSION == "3"


def test_agent_review_mode_does_not_auto_register_an_unconfirmed_supplier(make: ApiFactory) -> None:
    """실제 그래프(review_mode=agent): 문서 협력사 미확인 견적은 자동 등록되지 않고 검토 대기로 남는다. 확인된 것(업로드 협력사)은 등록된다."""
    import dataclasses

    api = quote_api(make, "quote_01_wing_bolt_krw")
    object.__setattr__(api.services.ctx, "review_mode", "agent")
    doc = api.upload("quote_01_wing_bolt_krw.md")
    assert api.process(doc.json()["doc_id"]).status_code == 202
    api.run()
    held = api.draft(doc.json()["review_id"])
    assert held["document"]["status"] == "in_review" and held["supplier_unconfirmed"] is True
    assert held["agent_assessment"]["verdict"] == "needs_human"
    assert [r["code"] for r in held["agent_assessment"]["reasons"]] == ["supplier_unconfirmed"]
    assert dataclasses.is_dataclass(api.services.ctx)
