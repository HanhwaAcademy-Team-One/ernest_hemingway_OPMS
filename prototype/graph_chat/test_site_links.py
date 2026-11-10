"""웹 화면 링크 단위 테스트. 주소는 코드가 서버 값으로만 만들고, 경로 값은 이스케이프한다."""

import site_links
from site_links import collect, part_link, review_link, tool_links

BASE = site_links.WEB_URL


def test_queue_link_carries_same_filters_as_web_address() -> None:
    [only] = tool_links("review_queue", {"tab": "approvable", "class": "HexBolt"}, "/review-queue")
    assert only == {"label": "검토 대기 화면", "href": f"{BASE}/review?tab=approvable&class=HexBolt"}
    assert tool_links("review_queue", {}, "/review-queue")[0]["href"] == f"{BASE}/review"


def test_item_links_escape_path_values() -> None:
    assert review_link("rv-0003", "01ABC")["href"] == f"{BASE}/review/01ABC"
    assert part_link("P-1/../x")["href"] == f"{BASE}/parts/P-1%2F..%2Fx"
    assert tool_links("ontology_version", {"version": "0.7.0"}, "")[0]["href"] == f"{BASE}/ontology/versions/0.7.0"
    assert tool_links("ontology_proposal", {"proposal_id": "x"}, "/ontology-proposals/01PROP")[0]["href"] == \
        f"{BASE}/ontology/proposals/01PROP"


def test_tools_without_a_page_have_no_link() -> None:
    assert tool_links("suppliers", {}, "/suppliers") == []
    assert tool_links("action_status", {"action_id": "A"}, "/actions/A") == []


def test_collect_dedupes_and_caps() -> None:
    many = [part_link(f"P-{i}") for i in range(10)]
    out = collect([part_link("P-0")], many)
    assert len(out) == site_links.MAX_LINKS and len({x["href"] for x in out}) == len(out)
