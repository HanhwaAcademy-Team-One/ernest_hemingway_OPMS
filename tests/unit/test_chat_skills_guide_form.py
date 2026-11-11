"""site_guide의 상세 양식 시험(KAN-130 S14). 안내 본문은 사람이 검토한 데이터라 그대로 옮기고, 줄 길이와 섹션 구성만 코드가 정한다."""

from __future__ import annotations

from typing import Any

import pytest

from registry.chat.guide_data import GUIDE_PATH, load_guide
from registry.chat.skills import build_default_registry
from registry.chat.skills.guide import guide_blocks
from tests.chat_fakes import check_result, run_skill, skill_ctx
from tests.form_util import assert_detail_grounded, check_form, form_text


@pytest.fixture(scope="module")
def registry():
    return build_default_registry()


@pytest.fixture(scope="module")
def guide():
    return load_guide(GUIDE_PATH)


def ask(registry, item_ids: list[str], **ctx: Any):
    result = run_skill(registry, "site_guide", {"item_ids": item_ids}, skill_ctx(None, **ctx))
    check_result(result)
    return result


def test_flow_is_one_section_with_the_summary_then_numbered_steps(registry, guide) -> None:
    result = ask(registry, ["flow"])
    check_form(result)
    assert_detail_grounded(result, "부품 등록은 어떻게 해?")
    assert result.headline == "부품 등록 전체 순서 안내예요." and len(result.detail) == 1
    lines = result.detail[0].splitlines()
    assert lines[0] == "■ 부품 등록 전체 순서" and lines[1].startswith("문서를 올리면 사이트가 자동으로")
    assert [ln[:3] for ln in lines[2:]] == ["1. ", "2. ", "3. ", "4. ", "5. ", "6. "]
    assert lines[2:] == guide.items["flow"].text.splitlines()[3:]  # 단계 문장은 사람이 검토한 본문 그대로다
    assert form_text(result).endswith("자세한 내용은 아래 버튼으로 볼 수 있어요.")  # 안내 끝 이동 버튼 안내는 기존 그대로(documents 링크)
    assert [link.target.screen for link in result.links] == ["documents"]


def test_how_and_can_items_keep_their_numbered_and_bulleted_lines(registry, guide) -> None:
    result = ask(registry, ["upload.how", "upload.can"])
    check_form(result)
    assert_detail_grounded(result)
    assert [b.splitlines()[0] for b in result.detail] == ["■ 문서 업로드 방법", "■ 문서 업로드 기능"]
    assert result.detail[0].splitlines()[1].startswith("1. '파일 선택'")
    assert result.detail[1].splitlines()[1].startswith("• 사양서(md·txt)")
    assert result.headline == "사이트 안내를 정리했어요."


def test_faq_items_are_gathered_into_one_last_section_with_question_and_answer_lines(registry, guide) -> None:
    result = ask(registry, ["upload.faq.0", "upload.how", "upload.faq.1"])
    check_form(result)
    assert_detail_grounded(result)
    assert [b.splitlines()[0] for b in result.detail] == ["■ 문서 업로드 방법", "■ 자주 묻는 질문"]
    faq = result.detail[1].splitlines()
    assert faq[1] == "어떤 파일을 올릴 수 있어?" and faq[2] == guide.items["upload.faq.0"].text
    assert faq[3] == "파일 크기 제한이 있어?" and faq[4] == guide.items["upload.faq.1"].text


def test_an_item_with_two_headings_becomes_a_section_per_heading(registry) -> None:
    result = ask(registry, ["chatbot"])
    check_form(result)
    assert_detail_grounded(result)
    assert [b.splitlines()[0] for b in result.detail] == ["■ 이 챗봇으로 할 수 있는 것", "■ 할 수 있는 것", "■ 할 수 없는 것"]
    assert result.links == []  # 버튼이 없는 안내는 버튼 안내 줄도 없다
    assert "자세한 내용은 아래 버튼" not in form_text(result)


def test_long_lines_are_cut_at_the_quote_limit_but_markers_stay(registry) -> None:
    result = ask(registry, ["flow"], )
    cut = run_skill(registry, "site_guide", {"item_ids": ["flow"]}, skill_ctx(None))
    assert cut.detail == result.detail  # 기본 ctx는 자르지 않는다(quote_max_chars=None)
    import dataclasses

    limited = run_skill(registry, "site_guide", {"item_ids": ["flow"]}, dataclasses.replace(skill_ctx(None), quote_max_chars=40))
    check_form(limited)
    lines = limited.detail[0].splitlines()
    assert all(len(ln) <= 44 for ln in lines[1:]) and lines[2].startswith("1. ") and lines[2].endswith("…")


def test_every_real_guide_item_makes_a_valid_form(guide) -> None:
    """실제 안내 파일의 모든 항목이 문법·근거 검사를 통과한다(안내 본문이 바뀌어도 양식이 깨지지 않는다)."""
    from registry.chat.skills.base import SkillResult
    from registry.contracts import ChatCell, ChatFact

    for item_id, item in guide.items.items():
        blocks = guide_blocks([item], None)
        fake = SkillResult(outcome="found", facts=[ChatFact(label=item.title, value=ChatCell(value=item.text, source_ids=["human_guide:x"]))],
                           headline="h", detail=blocks)
        check_form(fake)
        assert_detail_grounded(fake)
        assert blocks, item_id


def test_the_biggest_pick_stays_within_the_budget(registry) -> None:
    """한 번에 고를 수 있는 5개를 모두 고르면 상한(2400자)을 넘는 뒤쪽 섹션은 서비스가 뺀다. 첫 섹션은 항상 남는다."""
    result = ask(registry, ["flow", "chatbot", "review.how", "documents.how", "review.can"])
    check_form(result)
    text = form_text(result)
    assert len(text) <= 2400 + len(result.headline or "") + 80 and "■ 부품 등록 전체 순서" in text
