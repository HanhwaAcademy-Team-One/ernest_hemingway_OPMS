"""사이트 도움말은 검토한 YAML 문장만 쓰고, LLM은 id만 고른다."""

import pytest

import site_guide
import site_links
from graph_chat_server import Plan, guide_web_links, run_site_guide


def test_catalog_has_short_ids_but_not_answer_bodies() -> None:
    text = site_guide.catalog()
    assert "upload.faq.1: 파일 크기 제한이 있어?" in text
    assert "문서 하나는 5MB" not in text
    assert "확인 필요" not in text


def test_faq_answer_and_page_come_from_yaml() -> None:
    answer, ids, pages = site_guide.select(["upload.faq.1"])
    assert answer == "문서 하나는 5MB, 압축은 20MB까지입니다(사이트 설정 settings.upload)."
    assert ids == ["upload.faq.1"]
    assert pages == ["upload"]


def test_multiple_items_dedupe_and_review_uses_queue_entry() -> None:
    answer, ids, pages = site_guide.select(["review.how", "review.how", "parts.faq.0"])
    assert "먼저 검토자 이름을 넣습니다" in answer
    assert "비슷한 부품은 어떻게 찾아" not in answer
    assert "등록 부품 목록의 '속성으로 찾기'" in answer
    assert ids == ["review.how", "parts.faq.0"]
    assert pages == ["review_queue", "parts"]


def test_server_returns_code_answer_and_web_link_without_site_api() -> None:
    plan = Plan(route="site_guide", guide_ids=["documents.faq.1"], site_tool=None, site_args=[], part_no=None,
                part_nos=[], source_class=None, source_filters=[], target_class=None, preferred_only=False,
                city_en=None, cypher=None, reason="실패한 문서를 다시 처리하는 방법")
    result = run_site_guide(plan)
    assert result["guide_answer"].endswith("'다시 처리'를 누르면 실패한 단계부터 이어서 처리합니다.")
    assert result["params"] == {"items": ["documents.faq.1"]}
    assert guide_web_links(result["guide"]["pages"]) == [
        {"label": "처리 현황 화면", "href": f"{site_links.WEB_URL}/documents"}
    ]


@pytest.mark.parametrize("ids", [[], ["없는.id"], ["flow", "upload.summary", "upload.can", "upload.how", "upload.faq.0", "upload.faq.1"]])
def test_invalid_selection_is_rejected(ids: list[str]) -> None:
    with pytest.raises(site_guide.GuideRejected):
        site_guide.select(ids)
