"""협력사 단가 스킬 supplier_prices의 시험(KAN-supplier-price Step 5). 읽기 전용이고 단가는 저장 문자열 그대로, 통화가 다르면 합산·환산 없이 따로 나간다.

- 인자 검증, 결과 모양(사실·표·상세 양식·링크), 통화가 섞인 단가의 통화별 분리, 같은 통화 안 최저·최고(동률 포함), 없는 협력사·부품
- 페이지 상한(표 행·읽기 쪽 크기·비교 훑기 상한), 읽기 통로 장애, 협력사 품번·문서 출처가 새지 않음
- 값 대조(KAN-110): LLM 문장이 facts에 없는 단가를 쓰면 막힌다(verify_answer와 answer_found의 코드 문장 대체)
"""

from __future__ import annotations

import json
import re
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from registry.chat.answering import ChatAnswerDraft, answer_found
from registry.chat.errors import ChatSourceError, SkillArgsInvalid
from registry.chat.skills import build_default_registry
from registry.chat.skills.base import SkillResult
from registry.chat.source import SupplierPartCount, SupplyRow
from tests.chat_fakes import FakeChatReadSource, all_values, check_result, demo_source, run_skill, skill_ctx
from tests.chat_service_util import chat_schemas, chat_settings, draft_of  # noqa: F401
from tests.fakes import FakeLLM
from tests.form_util import assert_detail_grounded, check_form, form_text, grounded_allowed

pytestmark = pytest.mark.usefixtures("chat_schemas")  # answer_found(LLM 문장 경로)가 챗봇 구조화 출력 스키마를 쓴다

registry = build_default_registry()
SKILLS_DIR = Path(__file__).resolve().parents[2] / "src" / "registry" / "chat" / "skills"
PART = "P-00000000001"


def row(supplier: str, price: str, currency: str, part_no: str = PART) -> SupplyRow:
    return SupplyRow(supplier=supplier, part_no=part_no, unit_price=price, currency=currency)


COUNTS = [SupplierPartCount(supplier="ACME", name="에이스볼트", supplier_part_count=1, part_count=1),
          SupplierPartCount(supplier="NOVA", name="노바파스너", supplier_part_count=1, part_count=1),
          SupplierPartCount(supplier="MIDI", name="미디", supplier_part_count=0, part_count=0)]
MIXED = [row("ACME", "1200", "KRW"), row("NOVA", "0.9", "USD"), row("MIDI", "950", "KRW"), row("ZETA", "0.85", "USD")]


def source(rows: list[SupplyRow] | None = None, **kw: Any) -> FakeChatReadSource:
    return demo_source(supply_rows=MIXED if rows is None else rows, supplier_counts=COUNTS, **kw)


def run(args: dict[str, Any], rows: list[SupplyRow] | None = None, src: FakeChatReadSource | None = None, **ctx: Any) -> SkillResult:
    src = src or source(rows)
    result = run_skill(registry, "supplier_prices", args, skill_ctx(src, **ctx))
    check_result(result)
    assert {name for name, _ in src.calls} <= {"supplies", "part", "supplier_part_counts"}  # 읽기 통로의 단가·부품 존재·협력사 이름만
    return result


def facts(result: SkillResult) -> dict[str, Any]:
    return {f.label: f.value.value for f in result.facts}


def tables(result: SkillResult) -> dict[str, list[list[Any]]]:
    return {t.title: [[row[c].value for c in t.columns] for row in t.rows] for t in result.tables}


# ---------------------------------------------------------------- 명세·인자 검증


def test_spec_is_valid_and_registered() -> None:
    spec = registry.get("supplier_prices").spec
    assert 1 <= len(spec.suggestion) <= 28 and spec.data_kinds == ("part_master",)
    assert spec.input_schema.model_config.get("extra") == "forbid"
    assert "환산·합산 없이" in spec.description


@pytest.mark.parametrize("bad", [
    {},  # 대상이 없다
    {"compare": True},  # 비교는 품번이 있어야 한다
    {"supplier": "ACME", "compare": True},  # 협력사와 비교는 함께 쓰지 않는다
    {"part_no": PART, "supplier": "ACME", "compare": True},
    {"part_no": ""}, {"part_no": "   "}, {"part_no": "x" * 65}, {"supplier": ""}, {"supplier": "x" * 65},
    {"part_no": 3}, {"part_no": PART, "compare": "maybe"}, {"part_no": PART, "currency": "KRW"}, {"part_no": PART, "price": "1"},
])
def test_rejects_bad_arguments(bad: dict[str, Any]) -> None:
    with pytest.raises(SkillArgsInvalid):
        run_skill(registry, "supplier_prices", bad, skill_ctx())


def test_part_no_is_stripped_and_extra_keys_cannot_ask_for_conversion() -> None:
    assert run({"part_no": f"  {PART} "}).outcome == "found"
    with pytest.raises(SkillArgsInvalid):
        run_skill(registry, "supplier_prices", {"part_no": PART, "convert_to": "KRW"}, skill_ctx())  # 환산을 요청하는 인자는 없다


# ---------------------------------------------------------------- 한 부품의 협력사별 단가 · 통화별 분리


def test_part_prices_are_split_by_currency_in_stored_strings() -> None:
    result = run({"part_no": PART})
    f = facts(result)
    assert result.outcome == "found" and result.headline == f"{PART}의 단가가 등록된 협력사는 4곳이에요."
    assert (f["품번"], f["단가가 등록된 협력사 수"], f["통화 종류"]) == (PART, 4, "KRW · USD")
    assert (f["KRW 단가 수"], f["USD 단가 수"]) == (2, 2)
    # 통화 안에서 단가 오름차순, 단가는 문자열 그대로(0.85를 0.9 앞에, 950을 1200 앞에: 문자열이 아니라 수로 견준다)
    assert tables(result) == {
        "KRW 단가": [["MIDI", "미디", "950", "KRW"], ["ACME", "에이스볼트", "1200", "KRW"]],
        "USD 단가": [["ZETA", "", "0.85", "USD"], ["NOVA", "노바파스너", "0.9", "USD"]],
    }
    assert all(isinstance(v, str) for t in result.tables for r in t.rows for c, v in ((c, r[c].value) for c in ("단가",)))
    assert [(link.target.screen, link.target.id) for link in result.links] == [("part", PART)] and result.exact_link is False


def test_mixed_currencies_are_never_added_converted_or_averaged() -> None:
    """합계·평균·환산 값이 사실·표·양식 어디에도 없다. 통화 안의 건수만 있다."""
    result = run({"part_no": PART})
    numbers = {Decimal(str(v)) for v in all_values(result) if isinstance(v, int | float) and not isinstance(v, bool)}
    text = " ".join(str(v) for v in all_values(result)) + "\n".join(result.detail)
    for forbidden in (Decimal("2150"), Decimal("1.75"), Decimal("1075"), Decimal("0.875"), Decimal("1200.9"), Decimal("950.85")):
        assert forbidden not in numbers and str(forbidden) not in text, forbidden
    assert not any(word in text for word in ("합계", "평균", "환율"))
    assert "합산·환산하지 않고 통화별로 따로" in "\n".join(result.detail)
    priced = [line for block in result.detail[:-1] for line in block.splitlines() if "단가 " in line and not line.startswith("■")]
    assert priced and all(re.search(r"단가 [0-9.]+ [A-Z]{3}$", line) for line in priced)  # 단가 줄은 통화가 값 바로 뒤에 붙는다(값만 떼어 쓰이지 않는다)


def test_single_currency_has_no_conversion_note_and_one_section() -> None:
    result = run({"part_no": PART}, [row("ACME", "1200", "KRW"), row("MIDI", "950", "KRW")])
    assert facts(result)["통화 종류"] == "KRW" and len(result.tables) == 1
    assert "합산·환산" not in "\n".join(result.detail)
    check_form(result)
    assert_detail_grounded(result, "단가")


def test_detail_form_is_grounded_and_composed_without_llm() -> None:
    result = run({"part_no": PART})
    check_form(result, supplier_part_nos=["HB-0830"])
    assert_detail_grounded(result, "P-00000000001 협력사별 단가 알려줘")
    text = form_text(result)
    assert text.startswith(result.headline or "") and "■ KRW 단가\nMIDI\n미디 · 단가 950 KRW\nACME\n에이스볼트 · 단가 1200 KRW" in text
    assert "■ USD 단가\nZETA\n단가 0.85 USD\nNOVA\n노바파스너 · 단가 0.9 USD" in text


def test_supplier_names_follow_the_setting_and_stay_codes_when_off() -> None:
    off = run({"part_no": PART}, supplier_names=False)
    assert tables(off)["KRW 단가"] == [["MIDI", "950", "KRW"], ["ACME", "1200", "KRW"]]
    dumped = " ".join(str(v) for v in all_values(off)) + "\n".join(off.detail)
    assert not any(c.name in dumped for c in COUNTS)


# ---------------------------------------------------------------- 한 협력사가 파는 부품 · 한 쌍


def test_supplier_lists_its_parts_with_prices() -> None:
    rows = [row("ACME", "1200", "KRW", "P-00000000001"), row("ACME", "3.5", "USD", "P-00000000002"), row("ACME", "800", "KRW", "P-00000000003"),
            row("NOVA", "0.9", "USD", "P-00000000001")]
    for text in ("ACME", "acme", "에이스볼트"):
        result = run({"supplier": text}, rows)
        assert result.outcome == "found" and result.headline == "에이스볼트(ACME)에 단가가 등록된 부품은 3개예요."
        assert tables(result) == {"KRW 단가": [["P-00000000003", "800", "KRW"], ["P-00000000001", "1200", "KRW"]],
                                  "USD 단가": [["P-00000000002", "3.5", "USD"]]}
        assert facts(result)["단가가 등록된 부품 수"] == 3 and result.links == []  # 부품 하나를 가리키지 않으니 링크가 없다
        check_form(result)
        assert_detail_grounded(result)


def test_supplier_name_does_not_match_when_names_are_hidden() -> None:
    result = run({"supplier": "에이스볼트"}, supplier_names=False)
    assert result.outcome == "empty" and "코드로" in (result.reason or "")


def test_pair_gives_one_price_with_its_currency() -> None:
    result = run({"supplier": "NOVA", "part_no": PART})
    assert result.outcome == "found" and result.headline == f"노바파스너(NOVA)의 {PART} 단가는 0.9 USD예요."
    assert facts(result)["단가"] == "0.9 USD" and tables(result) == {"USD 단가": [["NOVA", "노바파스너", "0.9", "USD"]]}
    assert_detail_grounded(result)


# ---------------------------------------------------------------- 통화별 최저·최고 비교


def test_compare_is_within_each_currency_only() -> None:
    result = run({"part_no": PART, "compare": True})
    f = facts(result)
    assert result.outcome == "found" and result.headline == f"{PART}의 통화별 최저·최고 단가를 같은 통화끼리만 견줬어요."
    assert (f["KRW 최저 단가"], f["KRW 최저 단가 협력사"], f["KRW 최고 단가"], f["KRW 최고 단가 협력사"]) == ("950", "미디", "1200", "에이스볼트")
    assert (f["USD 최저 단가"], f["USD 최저 단가 협력사"], f["USD 최고 단가"], f["USD 최고 단가 협력사"]) == ("0.85", "ZETA", "0.9", "노바파스너")
    assert tables(result)["통화별 최저·최고 단가"] == [["KRW", "최저", "950", "미디"], ["KRW", "최고", "1200", "에이스볼트"],
                                              ["USD", "최저", "0.85", "ZETA"], ["USD", "최고", "0.9", "노바파스너"]]
    # 통화를 가로지른 최저·최고(0.85 USD가 950 KRW보다 '작다' 같은 비교)는 어디에도 없다
    assert not any("전체" in label for label in f)
    check_form(result)
    assert_detail_grounded(result, "통화별 최저가 최고가 비교해줘")
    assert "같은 통화끼리만 견줬고, 통화가 다른 단가는 환산하지 않아요." in result.detail[-1]


def test_compare_lists_every_supplier_tied_at_an_edge_and_notes_a_lone_currency() -> None:
    rows = [row("A1", "10", "KRW"), row("A2", "10", "KRW"), row("A3", "30", "KRW"), row("B1", "2", "USD")]
    result = run({"part_no": PART, "compare": True}, rows, supplier_names=False)
    f = facts(result)
    assert f["KRW 최저 단가"] == "10" and f["KRW 최저 단가 협력사"] == "A1 · A2" and f["KRW 최고 단가 협력사"] == "A3"
    assert f["USD 최저 단가"] == f["USD 최고 단가"] == "2" and "협력사가 한 곳뿐인 통화(USD)는 최저와 최고가 같아요." in result.detail[-1]


def test_compare_does_not_invent_differences_or_ratios() -> None:
    text = " ".join(str(v) for v in all_values(run({"part_no": PART, "compare": True})))
    for forbidden in ("250", "차이", "%", "배"):  # 1200-950=250 같은 파생 값
        assert forbidden not in text, forbidden


def test_compare_pages_through_every_supplier_up_to_the_scan_limit() -> None:
    rows = [row(f"S{i:03d}", str(1000 + i), "KRW") for i in range(1, 46)]  # 45곳, 쪽 크기 20(max_rows)
    src = source(rows)
    result = run({"part_no": PART, "compare": True}, src=src, max_rows=20, filter_scan_rows=400)
    assert facts(result)["KRW 최저 단가"] == "1001" and facts(result)["KRW 최고 단가"] == "1045"
    assert [c["page"] for c in src.called("supplies")] == [1, 2, 3] and {c["size"] for c in src.called("supplies")} == {20}


def test_compare_refuses_to_guess_when_the_scan_limit_cuts_the_suppliers() -> None:
    rows = [row(f"S{i:03d}", str(1000 + i), "KRW") for i in range(1, 46)]
    result = run({"part_no": PART, "compare": True}, rows, max_rows=20, filter_scan_rows=30)
    assert result.outcome == "error" and "최저·최고를 가릴 수 없어요" in (result.reason or "") and not result.facts and not result.detail


# ---------------------------------------------------------------- 없는 대상·빈 결과·장애


def test_unknown_part_is_empty_without_calling_supplies() -> None:
    src = source()
    result = run({"part_no": "P-00000000099"}, src=src)
    assert result.outcome == "empty" and "P-00000000099" in (result.reason or "") and src.called("supplies") == []


def test_part_without_prices_is_empty_not_zero() -> None:
    result = run({"part_no": PART}, [])
    assert result.outcome == "empty" and not result.facts and not result.detail
    assert "아직 없어요" in (result.reason or "") and "0원" not in (result.reason or "")


def test_compare_with_no_prices_is_empty() -> None:
    assert run({"part_no": PART, "compare": True}, []).outcome == "empty"


def test_unknown_supplier_is_empty_and_lists_the_known_codes() -> None:
    result = run({"supplier": "없는곳"})
    assert result.outcome == "empty" and "없는곳" in (result.reason or "")
    assert [r[0] for r in tables(result)["협력사"]] == ["ACME", "MIDI", "NOVA"] and not result.facts


def test_same_name_for_two_suppliers_is_ambiguous() -> None:
    twin = [SupplierPartCount(supplier="A1", name="같은이름", supplier_part_count=1, part_count=1),
            SupplierPartCount(supplier="A2", name="같은이름", supplier_part_count=1, part_count=1)]
    result = run({"supplier": "같은이름"}, src=demo_source(supply_rows=MIXED, supplier_counts=twin))
    assert result.outcome == "ambiguous" and [r[0] for r in tables(result)["협력사"]] == ["A1", "A2"]


def test_supplier_with_no_prices_and_pair_without_a_price_are_empty() -> None:
    assert run({"supplier": "MIDI"}, [row("ACME", "1", "KRW")]).reason == "미디(MIDI)에는 단가가 등록된 부품이 아직 없어요."
    pair = run({"supplier": "MIDI", "part_no": PART}, [row("ACME", "1", "KRW")])
    assert pair.outcome == "empty" and pair.reason == f"미디(MIDI)는 {PART}에 단가를 등록하지 않았어요."


def test_store_failure_is_error_not_empty() -> None:
    src = FakeChatReadSource(supplier_counts=COUNTS, fail_with=ChatSourceError("SOURCE_UNAVAILABLE", "조회 대상을 읽지 못했습니다"))
    result = run_skill(registry, "supplier_prices", {"supplier": "ACME"}, skill_ctx(src))
    assert result.outcome == "error" and "SOURCE_UNAVAILABLE" in (result.reason or "") and not result.facts
    src2 = demo_source(supply_rows=MIXED, supplier_counts=COUNTS, fail_with=ChatSourceError("SOURCE_UNAVAILABLE", "조회 대상을 읽지 못했습니다"), fail_on={"supplies"})
    assert run_skill(registry, "supplier_prices", {"part_no": PART}, skill_ctx(src2)).outcome == "error"


def test_an_unreadable_stored_price_is_an_error_not_a_guess() -> None:
    result = run({"part_no": PART}, [row("ACME", "1,200원", "KRW"), row("NOVA", "0.9", "USD")])
    assert result.outcome == "error" and "SUPPLY_PRICE_UNREADABLE" in (result.reason or "")


# ---------------------------------------------------------------- 상한


def test_detail_form_cuts_to_ten_items_and_says_how_many_remain() -> None:
    rows = [row(f"S{i:02d}", str(100 + i), "KRW") for i in range(1, 16)]  # 15곳을 모두 읽었다(쪽 크기 20)
    result = run({"part_no": PART}, rows, max_rows=20)
    assert len(result.tables[0].rows) == 15 and not result.tables[0].truncated and result.warnings == []
    assert result.detail[0].splitlines()[-1] == "외 5건" and facts(result)["KRW 단가 수"] == 15 and facts(result)["보인 KRW 단가 수"] == 10
    assert_detail_grounded(result)


def test_list_reads_one_page_and_does_not_present_partial_counts_as_total() -> None:
    rows = [row(f"S{i:02d}", str(100 + i), "KRW") for i in range(1, 8)]
    result = run({"part_no": PART}, rows, max_rows=3)  # 7건 중 앞쪽 3건만 읽었다
    f = facts(result)
    assert f["단가가 등록된 협력사 수"] == 7 and f["조회한 단가 수"] == 3 and f["조회한 KRW 단가 수"] == 3
    assert "KRW 단가 수" not in f  # 일부만 읽은 통화별 건수를 전체처럼 말하지 않는다
    assert len(result.tables[0].rows) == 3 and result.tables[0].truncated and [w.code for w in result.warnings] == ["TRUNCATED_RESULT"]
    assert_detail_grounded(result)
    assert "단가 7건 중 앞쪽 3건만 조회했어요." in result.detail[-1]


def test_page_size_never_exceeds_the_source_page_limit() -> None:
    src = source([row("ACME", "1", "KRW")])
    run({"part_no": PART}, src=src, max_rows=500)
    assert {c["size"] for c in src.called("supplies")} == {200}  # SOURCE_PAGE_SIZE_MAX


# ---------------------------------------------------------------- 새지 말아야 할 것

def test_no_supplier_part_numbers_or_document_origin_in_results() -> None:
    result = run({"part_no": PART})
    text = " ".join(str(v) for v in all_values(result)) + json.dumps([s.model_dump() for s in result.sources], ensure_ascii=False) + "\n".join(result.detail)
    assert "HB-" not in text and "supplier_part_no" not in text and "review_id" not in text
    assert {s.kind for s in result.sources} == {"part_master"} and all(s.verification == "server_authoritative" for s in result.sources)


def test_skill_module_never_names_suppliers_currencies_or_classes_and_reads_no_supplier_part_values() -> None:
    text = (SKILLS_DIR / "supplier_prices.py").read_text(encoding="utf-8")
    assert [n for n in ("SupplierA", "SupplierB", "KRW", "USD", "EUR", "JPY", "CNY", "HexBolt", "HB-0830") if n in text] == []  # 원칙 1
    assert [n for n in ("supplier_parts", "parts_batch", "supplier_part_no", "float(") if n in text] == []  # 협력사 품번 값·float 변환은 없다
    for forbidden in ("sum(", "mean(", "statistics", "exchange", "rate"):
        assert forbidden not in text, forbidden  # 합산·평균·환산 코드가 없다


# ---------------------------------------------------------------- 값 대조(원칙 3)


def test_a_price_not_in_the_facts_is_flagged_by_the_value_check() -> None:
    from registry.chat.verify import verify_answer

    result = run({"part_no": PART})
    allowed = grounded_allowed(result, "P-00000000001 협력사별 단가 알려줘")
    assert verify_answer("에이스볼트는 1200 KRW, 노바파스너는 0.9 USD예요.", allowed) == []
    assert verify_answer("에이스볼트는 1300 KRW예요.", allowed) == ["1300"]  # facts에 없는 단가
    assert verify_answer("두 단가를 합치면 2100이에요.", allowed) == ["2100"]  # 합산 값도 막힌다
    assert result.detail  # 이 스킬은 상세 양식(코드 문장)으로 답해 LLM 문장 경로를 타지 않는다


def test_llm_sentence_with_an_invented_price_is_replaced_by_the_code_sentence() -> None:
    """상세 양식이 없는 경로(answer_found)로 보내도 facts에 없는 단가를 쓴 LLM 문장은 버려지고 코드 문장이 나간다."""
    result = run({"part_no": PART})
    settings = chat_settings()
    invented = FakeLLM({ChatAnswerDraft: [draft_of("노바파스너가 가장 싸고 단가는 0.5 USD예요.")]})
    answer = answer_found(invented, settings, "협력사별 단가 알려줘", result.facts, result.tables, result.links, headline=result.headline)
    assert "0.5" not in answer.text and answer.policy_reference == "answer_fallback"
    assert "1200" in answer.text or "에이스볼트" in answer.text
    honest = FakeLLM({ChatAnswerDraft: [draft_of("에이스볼트는 1200 KRW, 노바파스너는 0.9 USD예요.")]})
    kept = answer_found(honest, settings, "협력사별 단가 알려줘", result.facts, result.tables, result.links, headline=result.headline)
    assert kept.policy_reference is None and kept.text.startswith("에이스볼트는 1200 KRW")
