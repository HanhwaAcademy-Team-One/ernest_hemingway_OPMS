"""open_screen 스킬(KAN-118, PRD-chatbot 5절): 화면 하나로 이동하는 링크를 정확히 하나 만든다. 읽기 전용이다."""

from __future__ import annotations

from typing import Any, get_args

import pytest

from registry.chat.errors import ChatSourceError, SkillArgsInvalid
from registry.chat.skills import build_default_registry
from registry.chat.skills.labels import SCREEN_TITLES
from registry.chat.skills.navigate import DETAIL_KINDS, LIST_SCREENS, OpenScreenArgs
from registry.contracts import ChatScreen
from tests.chat_fakes import FakeChatReadSource, check_result, demo_source, run_skill, skill_ctx

registry = build_default_registry()
RV3 = "01JBX3K7Q2M4V8N6R1T5Y9W0ZC"  # rv-0003의 review_id
DOC10 = "01JC1A4K5N7Q9S1V3X5Z7B9D1F"  # doc-0010의 doc_id(분할안 있음)
PROPOSAL = "01JBX8W0A2C4E6G8J0M2P4S6VK"


def run(args: dict[str, Any], source: FakeChatReadSource | None = None):
    source = source or demo_source()
    result = run_skill(registry, "open_screen", args, skill_ctx(source))
    check_result(result)
    return result, source


def targets(result: Any) -> list[tuple[str, str | None]]:
    return [(link.target.screen, link.target.id) for link in result.links]


def test_every_contract_screen_is_either_a_list_screen_or_a_detail_screen() -> None:
    """계약의 화면이 늘면 이 스킬이 먼저 알린다(목록 화면 또는 상세 화면 중 하나로 분류돼야 한다)."""
    screens = set(get_args(ChatScreen))
    assert LIST_SCREENS | set(DETAIL_KINDS) == screens and not LIST_SCREENS & set(DETAIL_KINDS)
    assert "upload" in LIST_SCREENS and set(SCREEN_TITLES) == screens


def test_spec_is_registered_read_only_with_a_short_example() -> None:
    spec = registry.get("open_screen").spec
    assert spec.suggestion == "검토 대기 화면 열어줘" and spec.input_schema is OpenScreenArgs
    for word in ("메인", "upload", "화면", "열어"):
        assert word in spec.description


@pytest.mark.parametrize("screen", sorted(LIST_SCREENS))
def test_list_screens_link_directly_without_reading_anything(screen: str) -> None:
    result, source = run({"screen": screen})
    assert result.outcome == "found" and targets(result) == [(screen, None)]
    assert [(f.label, f.value.value) for f in result.facts] == [("이동 대상", SCREEN_TITLES[screen])]  # type: ignore[index]
    assert source.calls == []  # 목록 화면은 존재 확인이 필요 없다
    assert [s.source_id for s in result.sources] == ["system_policy:open_screen"] and result.sources[0].observed_at is None


def test_main_page_is_the_upload_screen() -> None:
    result, _ = run({"screen": "upload"})
    assert targets(result) == [("upload", None)] and result.links[0].label == "메인 화면 열기"


def test_ref_is_ignored_for_list_screens() -> None:
    result, source = run({"screen": "review_queue", "ref": "rv-0003"})
    assert targets(result) == [("review_queue", None)] and source.calls == []


def test_review_by_display_number_links_with_the_ulid_only() -> None:
    result, source = run({"screen": "review", "ref": "rv-0003"})
    assert result.outcome == "found" and targets(result) == [("review", RV3)]
    assert result.links[0].label == "rv-0003 검토 화면 열기"  # 표시 번호는 라벨 글자로만 나간다
    assert [(r.kind, r.value) for r in result.references] == [("review", RV3)]
    assert [name for name, _ in source.calls] == ["resolve_review", "review_detail"]


def test_review_by_ulid_is_confirmed_before_linking() -> None:
    result, _ = run({"screen": "review", "ref": RV3})
    assert targets(result) == [("review", RV3)]
    missing, source = run({"screen": "review", "ref": "01JZZZZZZZZZZZZZZZZZZZZZZZ"})
    assert missing.outcome == "empty" and missing.links == [] and "찾지 못했어요" in (missing.reason or "")
    assert source.called("review_detail") == []  # resolve가 못 찾으면 상세를 읽지 않는다


def test_review_not_found_is_empty_without_a_link() -> None:
    result, _ = run({"screen": "review", "ref": "rv-0099"})
    assert result.outcome == "empty" and result.links == [] and "rv-0099" in (result.reason or "")


def test_review_resolved_but_gone_is_empty() -> None:
    source = demo_source()
    source.review_details = {}
    source.resolve_review = lambda ref: RV3  # type: ignore[method-assign]
    result, _ = run({"screen": "review", "ref": "rv-0003"}, source)
    assert result.outcome == "empty" and result.links == []


def test_ontology_version_without_ref_opens_the_current_version() -> None:
    """버전을 말하지 않은 스키마 상세 화면 요청은 현재 버전(읽기 통로가 알려 주는 서버 값)이다(KAN-130 S11)."""
    schema = demo_source().ontology_schema(None)
    source = demo_source(schemas={"0.4.0": schema.model_copy(update={"version": "0.4.0"})})  # 대역의 현재 버전(0.4.0)과 스키마 버전을 맞춘다
    result, _ = run({"screen": "ontology_version"}, source)
    assert result.outcome == "found" and targets(result) == [("ontology_version", "0.4.0")]
    empty, _ = run({"screen": "ontology_version"}, FakeChatReadSource())
    assert empty.outcome == "empty" and empty.links == []


@pytest.mark.parametrize("screen", sorted(set(DETAIL_KINDS) - {"ontology_version"}))
def test_detail_screen_without_ref_asks_which_one(screen: str) -> None:
    result, source = run({"screen": screen})
    assert result.outcome == "ambiguous" and result.links == [] and source.calls == []
    assert SCREEN_TITLES[screen] in (result.reason or "")  # type: ignore[index]


def test_ambiguous_display_number_asks_again() -> None:
    result, _ = run({"screen": "review", "ref": "rv-0003"}, demo_source(ambiguous_refs=["rv-0003"]))
    assert result.outcome == "ambiguous" and result.links == []


def test_document_split_requires_an_existing_split_proposal() -> None:
    result, _ = run({"screen": "document_split", "ref": "doc-0010"})
    assert result.outcome == "found" and targets(result) == [("document_split", DOC10)]
    assert [(r.kind, r.value) for r in result.references] == [("document", DOC10)]
    no_split, _ = run({"screen": "document_split", "ref": "doc-0003"})  # 분할안이 없는 문서
    assert no_split.outcome == "empty" and no_split.links == []
    gone, _ = run({"screen": "document_split", "ref": "doc-0099"})
    assert gone.outcome == "empty" and gone.links == []


def test_part_requires_an_existing_part() -> None:
    result, source = run({"screen": "part", "ref": "P-00000000001"})
    assert targets(result) == [("part", "P-00000000001")] and source.called("part") == [{"part_no": "P-00000000001"}]
    missing, _ = run({"screen": "part", "ref": "P-99999999999"})
    assert missing.outcome == "empty" and missing.links == []


def test_ontology_version_requires_an_existing_version() -> None:
    result, _ = run({"screen": "ontology_version", "ref": "0.4.0"})
    assert targets(result) == [("ontology_version", "0.4.0")]
    missing, _ = run({"screen": "ontology_version", "ref": "9.9.9"})
    assert missing.outcome == "empty" and missing.links == []


def test_proposal_is_looked_up_across_every_status_and_page() -> None:
    result, source = run({"screen": "ontology_proposal", "ref": PROPOSAL})  # accepted 상태: 기본 목록에도 있지만 모든 상태로 묻는다
    assert targets(result) == [("ontology_proposal", PROPOSAL)]
    asked = source.called("ontology_proposals")[0]["statuses"]
    assert {"queued", "running", "failed", "draft", "invalid", "accepted", "declined", "applied", "rejected"} <= set(asked)
    missing, _ = run({"screen": "ontology_proposal", "ref": "01JNOPE"})
    assert missing.outcome == "empty" and missing.links == []


def test_proposal_lookup_walks_pages_until_found() -> None:
    source = demo_source()
    source.proposal_summaries = [source.proposal_summaries[0].model_copy(update={"proposal_id": f"01JP{i:022d}"}) for i in range(45)]
    source.proposal_summaries.append(source.proposal_summaries[0].model_copy(update={"proposal_id": "01JTHELAST"}))
    source.proposal_summaries = [p.model_copy(update={"status": "applied"}) for p in source.proposal_summaries]
    result, src = run({"screen": "ontology_proposal", "ref": "01JTHELAST"}, source)
    assert result.outcome == "found" and len(src.called("ontology_proposals")) >= 2


def test_source_failure_is_an_error_not_empty() -> None:
    source = demo_source(fail_with=ChatSourceError("SOURCE_UNAVAILABLE", "저장소에 연결하지 못했습니다."))
    result, _ = run({"screen": "part", "ref": "P-00000000001"}, source)
    assert result.outcome == "error" and result.links == []


def test_unknown_screen_or_extra_args_are_rejected() -> None:
    for bad in ({"screen": "settings"}, {"screen": "review", "ref": "rv-0003", "extra": 1}, {}, {"screen": "review", "ref": ""}):
        with pytest.raises(SkillArgsInvalid):
            run_skill(registry, "open_screen", bad, skill_ctx(demo_source()))


def test_skill_never_writes() -> None:
    _, source = run({"screen": "review", "ref": "rv-0003"})
    assert {name for name, _ in source.calls} <= {"resolve_review", "review_detail"}
