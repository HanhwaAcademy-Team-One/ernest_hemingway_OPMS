"""site_guide 스킬과 안내 데이터 로더(KAN-110, PRD-chatbot 5·11절): 항목 id, '확인 필요' 제외, 화면 링크, 인자 검증."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
import yaml

from registry.chat.errors import SkillArgsInvalid
from registry.chat.guide_data import GUIDE_ITEMS_MAX, GUIDE_PATH, LIST_SCREENS, UNVERIFIED, GuideDataError, load_guide, parse_guide
from registry.chat.skills import build_default_registry
from registry.contracts import ChatSource
from tests.chat_fakes import FakeChatReadSource, check_result, run_skill, skill_ctx

PAGE = {"id": "alpha", "title": "알파 화면", "screen": "documents", "summary": "알파 소개 문장입니다.",
        "can": ["할 수 있는 일 하나", f"{UNVERIFIED}인 일"], "how": ["첫째", "둘째"],
        "sections": [{"id": "extra", "title": "추가 절", "lines": ["절 줄 하나"]}],
        "faq": [{"q": "질문 0", "a": "답 0"}, {"q": f"질문 1 {UNVERIFIED}", "a": "답 1"}, {"q": "질문 2", "a": "답 2"}]}
BASE: dict[str, Any] = {
    "flow": {"title": "전체 순서", "summary": "요약", "steps": ["하나", "둘"], "screen": "documents"},
    "pages": [PAGE],
    "chatbot": {"title": "챗봇", "summary": "읽기 전용", "can": ["조회"], "cannot": ["쓰기", f"저장 {UNVERIFIED}"]},
}


def guide_of(**changes: Any):
    return parse_guide({**BASE, **changes})


def with_page(**changes: Any) -> dict[str, Any]:
    return {"pages": [{**PAGE, **changes}]}


# ---------------------------------------------------------------- 로더


def test_item_ids_follow_the_documented_scheme() -> None:
    guide = guide_of()
    assert guide.ids() == ["flow", "alpha.summary", "alpha.can", "alpha.how", "alpha.extra", "alpha.faq.0", "alpha.faq.2", "chatbot"]


def test_unverified_lines_are_dropped_but_faq_numbers_keep_their_place() -> None:
    guide = guide_of()
    assert "alpha.faq.1" not in guide.items and guide.items["alpha.faq.2"].title == "질문 2"
    assert "할 수 있는 일 하나" in guide.items["alpha.can"].text and UNVERIFIED not in guide.items["alpha.can"].text
    assert "쓰기" in guide.items["chatbot"].text and "저장" not in guide.items["chatbot"].text


def test_unverified_summary_and_empty_sections_make_no_item() -> None:
    guide = guide_of(**with_page(summary=f"소개 {UNVERIFIED}", can=[UNVERIFIED], sections=[{"id": "x", "title": "t", "lines": [UNVERIFIED]}]))
    assert "alpha.summary" not in guide.items and "alpha.can" not in guide.items and "alpha.x" not in guide.items
    assert guide.resolve("alpha") is None  # 별칭도 생기지 않는다


def test_page_id_alone_is_an_alias_for_the_summary() -> None:
    guide = guide_of()
    assert guide.resolve("alpha") == "alpha.summary" and guide.resolve("alpha.how") == "alpha.how"
    assert guide.resolve("nope") is None and guide.resolve("chatbot") == "chatbot"


def test_rendering_uses_bullets_and_numbered_steps() -> None:
    guide = guide_of()
    assert guide.items["alpha.can"].text.splitlines()[1] == "• 할 수 있는 일 하나"
    assert guide.items["alpha.how"].text.splitlines()[1:] == ["1. 첫째", "2. 둘째"]
    assert guide.items["flow"].text.startswith("요약") and "1. 하나" in guide.items["flow"].text


def test_screen_must_be_a_list_screen() -> None:
    for bad in ("review", "part", "ontology_version", "document_split", "upload", "nowhere"):
        with pytest.raises(GuideDataError):
            guide_of(**with_page(screen=bad))
    assert LIST_SCREENS == {"review_queue", "documents", "parts", "ontology_versions", "ontology_proposals"}
    assert guide_of(**with_page(screen=None)).items["alpha.how"].screen is None


@pytest.mark.parametrize("data", [
    {**BASE, "extra": 1},                                              # 모르는 최상위 키
    {**BASE, "pages": [{**PAGE, "surprise": 1}]},                      # 모르는 쪽 키
    {**BASE, "pages": [{**PAGE, "id": "Bad-Id"}]},                     # id 형식
    {**BASE, "pages": [PAGE, PAGE]},                                   # 쪽 id 중복
    {**BASE, "pages": [{**PAGE, "sections": [{"id": "can", "title": "t", "lines": ["x"]}]}]},  # 예약 절 id
    {k: v for k, v in BASE.items() if k != "chatbot"},                 # 필수 키 없음
])
def test_malformed_guide_files_are_rejected(data: dict[str, Any]) -> None:
    with pytest.raises(GuideDataError):
        parse_guide(data)


def test_load_guide_reads_a_file(tmp_path: Path) -> None:
    path = tmp_path / "guide.yaml"
    path.write_text(yaml.safe_dump(BASE, allow_unicode=True), encoding="utf-8")
    assert load_guide(path).ids() == guide_of().ids()


# ---------------------------------------------------------------- 실제 안내 파일


@pytest.fixture(scope="module")
def real():
    return load_guide(GUIDE_PATH)


def test_real_guide_has_the_ids_other_parts_rely_on(real) -> None:
    """평가 문항(data/chat/eval)과 PRD가 가리키는 항목 id."""
    needed = {"flow", "chatbot", "upload.how", "documents.split", "documents.faq.1", "review_queue.summary", "review_queue.faq.1",
              "review.faq.0", "review.faq.2", "review.faq.4", "parts.faq.0", "parts.faq.1"}
    assert needed <= set(real.ids())
    assert real.resolve("review_queue") == "review_queue.summary"


def test_real_guide_never_contains_unverified_text_or_supplier_ui(real) -> None:
    assert all(UNVERIFIED not in f"{i.title}\n{i.text}" for i in real.items.values())
    assert "대화 내용을 서버에 저장" not in real.items["chatbot"].text  # 파일에서 '확인 필요'로 표시된 줄
    assert all("협력사 선택" not in i.text for i in real.items.values())  # KAN-105: 협력사 UI 안내 없음


def test_real_guide_matches_current_screen_wording(real) -> None:
    """프로토타입에서 바뀐 화면 문구(web/src와 대조)."""
    text = {k: v.text for k, v in real.items.items()}
    assert "최근 순" in text["review_queue.can"] and "최신 순" not in text["review_queue.can"]
    assert "에이전트 승인" in text["review_queue.can"] and "에이전트 승인" in text["review_queue.faq.0"]
    assert "csv" in text["upload.faq.0"] and "분할 확인" in text["documents.split"] and "이대로 나누기" in text["documents.split"]
    assert "비슷한 부품도 보기" in text["parts.faq.0"]
    assert "챗봇은 읽기만" in text["chatbot"] and "승인·반려" in text["chatbot"]
    assert "확인 카드" not in text["chatbot"]  # 프로토타입의 쓰기 카드 안내는 없다


def test_real_guide_screens_are_list_screens(real) -> None:
    assert {i.screen for i in real.items.values()} <= LIST_SCREENS | {None}
    assert real.items["upload.how"].screen is None and real.items["chatbot"].screen is None


# ---------------------------------------------------------------- 스킬


@pytest.fixture(scope="module")
def registry():
    return build_default_registry()


def ask(registry, item_ids: list[str], source: Any = None):
    return run_skill(registry, "site_guide", {"item_ids": item_ids}, skill_ctx(source))


def test_found_with_one_fact_and_one_source_per_item(registry) -> None:
    result = ask(registry, ["upload.how", "documents.faq.1"])
    assert result.outcome == "found" and [f.label for f in result.facts] == ["문서 업로드 방법", "처리가 실패하면?"]
    assert [s.source_id for s in result.sources] == ["human_guide:upload.how", "human_guide:documents.faq.1"]
    assert [f.value.source_ids for f in result.facts] == [["human_guide:upload.how"], ["human_guide:documents.faq.1"]]
    assert all(s.kind == "human_guide" and s.verification == "human_reviewed" and s.observed_at is None for s in result.sources)
    check_result(result)


def test_answer_text_is_the_reviewed_sentence(registry) -> None:
    guide = load_guide(GUIDE_PATH)
    result = ask(registry, ["documents.faq.1"])
    assert result.facts[0].value.value == guide.items["documents.faq.1"].text
    assert "다시 처리" in str(result.facts[0].value.value)


def test_links_are_the_item_screens_without_duplicates(registry) -> None:
    result = ask(registry, ["review_queue.faq.0", "review_queue.faq.1", "documents.faq.0"])
    assert [(link.target.screen, link.target.id) for link in result.links] == [("review_queue", None), ("documents", None)]
    assert ask(registry, ["upload.how"]).links == [] and ask(registry, ["chatbot"]).links == []


def test_page_id_alias_and_duplicate_ids_are_accepted(registry) -> None:
    result = ask(registry, ["review_queue", "review_queue.summary", "review_queue"])
    assert [f.label for f in result.facts] == ["검토 대기 소개"]
    assert result.links[0].target.screen == "review_queue"


def test_flow_item_links_to_documents(registry) -> None:
    result = ask(registry, ["flow"])
    assert [link.target.screen for link in result.links] == ["documents"] and "8단계" in str(result.facts[0].value.value)


def test_unknown_id_is_an_args_error_that_lists_valid_ids(registry) -> None:
    with pytest.raises(SkillArgsInvalid) as exc:
        ask(registry, ["upload.how", "no.such.item"])
    assert exc.value.skill_id == "site_guide" and "item_ids" in " ".join(exc.value.errors)
    assert "no.such.item" not in str(exc.value)  # 입력 원문은 오류에 싣지 않는다


@pytest.mark.parametrize("ids", [[], ["flow"] * (GUIDE_ITEMS_MAX + 1)])
def test_item_count_bounds(registry, ids: list[str]) -> None:
    with pytest.raises(SkillArgsInvalid):
        ask(registry, ids)
    assert len(ask(registry, ["flow"] * GUIDE_ITEMS_MAX).facts) == 1  # 같은 id는 한 번만


def test_extra_arguments_are_rejected(registry) -> None:
    with pytest.raises(SkillArgsInvalid):
        run_skill(registry, "site_guide", {"item_ids": ["flow"], "anything": 1}, skill_ctx())


def test_args_schema_enumerates_ids_and_titles_for_the_planner(registry) -> None:
    schema = next(e for e in registry.catalog() if e["skill_id"] == "site_guide")["args_schema"]
    prop = schema["properties"]["item_ids"]
    assert prop["maxItems"] == GUIDE_ITEMS_MAX and prop["minItems"] == 1
    assert "documents.split" in prop["items"]["enum"] and "documents.split: " in prop["description"]
    assert "review_queue" not in prop["items"]["enum"]  # 별칭은 목록에 없다(받기만 한다)
    json.dumps(schema, ensure_ascii=False)


def test_custom_guide_path_and_unverified_items_are_absent_from_the_schema(tmp_path: Path) -> None:
    path = tmp_path / "guide.yaml"
    path.write_text(yaml.safe_dump(BASE, allow_unicode=True), encoding="utf-8")
    registry = build_default_registry(path)
    schema = next(e for e in registry.catalog() if e["skill_id"] == "site_guide")["args_schema"]
    assert schema["properties"]["item_ids"]["items"]["enum"] == guide_of().ids()
    with pytest.raises(SkillArgsInvalid):
        ask(registry, ["alpha.faq.1"])  # '확인 필요'로 빠진 문답은 고를 수 없다
    assert ask(registry, ["alpha.faq.2"]).facts[0].value.value == "답 2"


def test_missing_guide_file_fails_at_build_time(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        build_default_registry(tmp_path / "missing.yaml")


def test_chatbot_item_describes_a_read_only_assistant(registry) -> None:
    text = str(ask(registry, ["chatbot"]).facts[0].value.value)
    assert "읽기만" in text and "DB를 바꾸는 일" in text


def test_environment_is_carried_by_sources(registry) -> None:
    result = run_skill(registry, "site_guide", {"item_ids": ["flow"]}, skill_ctx(FakeChatReadSource(), environment="production"))
    assert [s.environment for s in result.sources] == ["production"] and isinstance(result.sources[0], ChatSource)
