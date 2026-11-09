"""확인 화면에 보일 이유 문구(서버가 만든다. 화면은 그리기만 한다). 코드별로 이 표 한 곳에만 둔다."""

from __future__ import annotations

from registry.split.model import SplitReason

REASON_MESSAGES: dict[SplitReason, str] = {
    "multiple_candidates": "표의 행이나 제목 구역으로 보아 부품이 여러 개일 수 있습니다. 나눌 후보를 확인해 주세요.",
    "multiple_part_tables": "부품 목록으로 보이는 표가 둘 이상이라 어느 표로 나눌지 정하지 못했습니다.",
    "table_and_sections": "부품 목록 표와 제목 구역이 함께 있어 어느 쪽으로 나눌지 정하지 못했습니다.",
    "hidden_headings": "제목 구조를 믿을 수 없어(문단 중간에 있는 제목 줄, 또는 더 높은 수준의 제목이 다시 나옴) "
                       "제목으로 나누지 못했습니다.",
    "no_shared_property": "제목 구역마다 다루는 속성이 서로 달라(치수 구역·재질 구역처럼) 부품 하나의 사양서일 수 있어 나누지 않았습니다.",
    "class_rows_without_item_column": "품명 칸이 없는 표에 부품 이름이 든 행이 여럿 있어 나누지 않았습니다.",
    "unclassified_table_rows": "표에 데이터 행이 여럿 있지만 부품 이름 칸을 찾지 못해 나누지 않았습니다. 행마다 다른 부품인지 확인해 주세요.",
}
