from pathlib import Path

import yaml

from graph_chat_server import PRICE_DEMO_NOTICE, price_compare_rows, price_history_answer, purchase_compare_answer
from load_demo_prices import rows as demo_price_rows


def history() -> list[dict]:
    return [
        {"품번": "P-00000000001", "협력사 코드": "SupplierA", "협력사": "그린패스너", "협력사 품번": "GF-0830-DEMO",
         "기준일": date, "단가(원)": price, "최소 주문 수량": 100, "납기(일)": 7, "가격 관측": f"a-{date}"}
        for date, price in [("2026-08-01", 980), ("2026-09-01", 930), ("2026-10-01", 890)]
    ] + [
        {"품번": "P-00000000001", "협력사 코드": "SupplierB", "협력사": "한빛볼트", "협력사 품번": "HB-0830",
         "기준일": date, "단가(원)": price, "최소 주문 수량": 50, "납기(일)": 3, "가격 관측": f"b-{date}"}
        for date, price in [("2026-08-01", 860), ("2026-09-01", 880), ("2026-10-01", 910)]
    ] + [
        {"품번": "P-00000000001", "협력사 코드": "SupplierC", "협력사": "세림정공", "협력사 품번": "SR-0830-DEMO",
         "기준일": date, "단가(원)": price, "최소 주문 수량": 200, "납기(일)": 5, "가격 관측": f"c-{date}"}
        for date, price in [("2026-08-01", 920), ("2026-09-01", 900), ("2026-10-01", 885)]
    ]


def test_demo_price_yaml_has_27_unique_observations():
    data = yaml.safe_load(Path(__file__).with_name("demo_prices.yaml").read_text(encoding="utf-8"))
    loaded = demo_price_rows(data)
    assert len(loaded) == 27
    assert len({row["id"] for row in loaded}) == 27
    assert {row["part_no"] for row in loaded} == {"P-00000000001", "P-00000000002", "P-00000000007"}


def test_price_compare_uses_latest_and_previous_observation():
    compared = {row["협력사 코드"]: row for row in price_compare_rows(history())}
    assert compared["SupplierA"]["최신 단가(원)"] == 890
    assert compared["SupplierA"]["최근 변동률(%)"] == -4.3
    assert compared["SupplierB"]["최근 변동률(%)"] == 3.4
    assert compared["SupplierC"]["최근 변동률(%)"] == -1.7


def test_price_answer_keeps_virtual_notice_out_of_chat_and_criteria_separate():
    compared = price_compare_rows(history())
    answer = purchase_compare_answer(compared, None)
    assert PRICE_DEMO_NOTICE not in answer
    assert "가격 우선: 세림정공(SupplierC) 885원" in answer
    assert "최근 가격 하락 우선: 그린패스너(SupplierA) 직전 대비 -4.3%" in answer
    assert "납기 우선: 한빛볼트(SupplierB) 3일" in answer
    assert "소량 주문 우선: 한빛볼트(SupplierB) 최소 50개" in answer
    assert "점수" not in answer


def test_price_preference_leads_with_only_requested_criterion():
    answer = purchase_compare_answer(price_compare_rows(history()), "fastest")
    assert PRICE_DEMO_NOTICE not in answer
    assert "납기 우선: 한빛볼트(SupplierB) 3일" in answer
    assert "가격 우선:" not in answer
    assert "다른 기준의 결과는 아래 표" in answer


def test_price_history_answer_is_code_generated_summary():
    answer = price_history_answer(history())
    assert PRICE_DEMO_NOTICE not in answer
    assert "가격 관측 9건을 협력사 3곳" in answer
    assert "그린패스너(SupplierA): 890원, 직전 대비 -4.3%" in answer


def test_demo_prices_stay_off_site_supplier_parts():
    """가상 가격은 사이트 부품 상세가 읽는 (:SupplierPart)-[:REFERS_TO]->(:Part)에 쓰지도 읽지도 않는다.
    11/08판은 거기에 사이트 어휘에 없는 출처 값을 넣어 가격이 붙은 부품의 사이트 상세가 500을 냈다."""
    from graph_chat_server import PRICE_HISTORY
    from load_demo_prices import UPSERT
    for query in (UPSERT, PRICE_HISTORY):
        assert "SupplierPart" not in query.replace("DemoSupplierOffer", "") and "REFERS_TO" not in query
        assert "DemoSupplierOffer" in query
