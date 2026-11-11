"""ontology_proposals의 target 모드 시험(KAN-130 S14): 대상 클래스(코드·이름)로 제안 한 건을 찾아 제안을 낸 검토 건 화면으로 연결하고 상세를 정리한다.

사례: SquareWasher(속성 washerShape, 개념 Square, draft, rv-0090, 기준 0.13.0)와 같은 DB의 BellevilleSpringWasher(rv-0091, invalid)·SleeveAnchorBolt(rv-0015, draft).
"""

from __future__ import annotations

import ast
from pathlib import Path
from typing import Any

import pytest

from registry.chat.errors import ChatSourceError, SkillArgsInvalid
from registry.chat.skills import build_default_registry
from registry.contracts import DraftView, OntologyProposalSummary
from tests.chat_fakes import FakeChatReadSource, all_values, check_result, demo_source, example, run_skill, skill_ctx
from tests.form_util import assert_detail_grounded, check_form, form_text

registry = build_default_registry()
SKILLS_DIR = Path(__file__).resolve().parents[2] / "src" / "registry" / "chat" / "skills"
SQUARE_ID, BELLEVILLE_ID, SLEEVE_ID = "01M73XTA0PY2NC1H534NJTM1E1", "01M73XTA0PY2NC1H534NJTM1E2", "01M73XTA0PY2NC1H534NJTM1E3"
REVIEW_IDS = {"rv-0090": "01JBX3K7Q2M4V8N6R1T5Y9W0Z1", "rv-0091": "01JBX3K7Q2M4V8N6R1T5Y9W0Z2", "rv-0015": "01JBX3K7Q2M4V8N6R1T5Y9W0Z3"}


def proposal(pid: str, code: str, label: str, status: str, review_no: str, **extra: Any) -> OntologyProposalSummary:
    base: OntologyProposalSummary = example("OntologyProposalPage.default").items[0]
    counts = base.counts.model_copy(update={"classes": 1, "properties": 1, "concepts": 1, "terms": 3, "check_errors": 0, "check_warnings": 1})
    return base.model_copy(update={"proposal_id": pid, "review_id": REVIEW_IDS[review_no], "review_no": review_no, "status": status, "target_class": code,
                                   "target_label": label, "base_version": "0.13.0", "requested_by": "lee", "last_decision": None, "counts": counts, **extra})


def review(review_no: str, filename: str) -> DraftView:
    base: DraftView = example("DraftView.spec03_pending")
    doc = base.document.model_copy(update={"review_id": REVIEW_IDS[review_no], "review_no": review_no, "filename": filename, "status": "in_review"})
    return base.model_copy(update={"review_id": REVIEW_IDS[review_no], "review_no": review_no, "document": doc})


PROPOSALS = [proposal(SQUARE_ID, "SquareWasher", "각와셔", "draft", "rv-0090"),
             proposal(BELLEVILLE_ID, "BellevilleSpringWasher", "접시스프링와셔", "invalid", "rv-0091"),
             proposal(SLEEVE_ID, "SleeveAnchorBolt", "슬리브앵커볼트", "draft", "rv-0015")]
REVIEWS = {REVIEW_IDS["rv-0090"]: review("rv-0090", "각와셔 규격서.md"), REVIEW_IDS["rv-0091"]: review("rv-0091", "접시와셔.md"),
           REVIEW_IDS["rv-0015"]: review("rv-0015", "슬리브앵커.md")}


def source(**overrides: Any) -> FakeChatReadSource:
    return demo_source(**{"proposals": PROPOSALS, "review_details": REVIEWS, **overrides})


def run(args: dict[str, Any], src: FakeChatReadSource | None = None, **ctx_args: Any) -> Any:
    result = run_skill(registry, "ontology_proposals", args, skill_ctx(src or source(), **ctx_args))
    check_result(result)
    return result


def facts(result: Any) -> dict[str, Any]:
    return {f.label: f.value.value for f in result.facts}


# ---------------------------------------------------------------- 찾기


@pytest.mark.parametrize("target", ["SquareWasher", "squarewasher", "각와셔", " 각 와셔 ", "Square", "각와"])
def test_target_finds_one_proposal_by_code_or_label_ignoring_case_and_spaces(target: str) -> None:
    result = run({"target": target})
    assert result.outcome == "found" and facts(result)["제안 대상 클래스"] == "SquareWasher" and facts(result)["검토 번호"] == "rv-0090"


def test_target_searches_every_status_not_just_the_default_filter() -> None:
    """target이 있으면 판단할 것만 보는 기본 필터를 풀어 invalid도 찾는다. 상태 목록을 None이 아닌 전부로 읽는다."""
    src = source()
    result = run({"target": "Belleville"}, src)
    assert result.outcome == "found" and facts(result)["제안 상태"] == "검사 실패" and facts(result)["조회 범위"] == "모든 상태"
    statuses = src.called("ontology_proposals")[0]["statuses"]
    assert statuses is not None and {"draft", "invalid", "applied", "superseded"} <= set(statuses)


def test_status_with_target_narrows_to_that_status() -> None:
    assert run({"target": "Belleville", "status": "draft"}).outcome == "empty"
    assert run({"target": "Belleville", "status": "invalid"}).outcome == "found"


def test_code_match_wins_over_partial_label_matches() -> None:
    twin = [*PROPOSALS, proposal("01M73XTA0PY2NC1H534NJTM1E4", "Square", "정사각", "declined", "rv-0015")]
    assert facts(run({"target": "square"}, source(proposals=twin)))["제안 대상 클래스"] == "Square"


# ---------------------------------------------------------------- 이동

def test_one_match_links_to_the_review_that_proposed_it_by_default() -> None:
    result = run({"target": "각와셔"})
    assert [(link.target.screen, link.target.id) for link in result.links] == [("review", REVIEW_IDS["rv-0090"])]
    assert result.exact_link and ("review", REVIEW_IDS["rv-0090"]) == (result.links[0].target.screen, result.links[0].target.id)
    assert {(r.kind, r.value) for r in result.references} == {("proposal", SQUARE_ID), ("review", REVIEW_IDS["rv-0090"])}


def test_screen_proposal_links_to_the_proposal_screen() -> None:
    result = run({"target": "각와셔", "screen": "proposal"})
    assert [(link.target.screen, link.target.id) for link in result.links] == [("ontology_proposal", SQUARE_ID)] and result.exact_link


def test_review_link_needs_the_review_to_exist() -> None:
    """검토 건을 읽지 못하면(없음) 존재를 확인하지 못했으니 검토 건 링크를 만들지 않는다. 제안 화면 버튼은 두되 바로 이동하지 않는다."""
    result = run({"target": "각와셔"}, source(review_details={}))
    assert [(link.target.screen, link.target.id) for link in result.links] == [("ontology_proposal", SQUARE_ID)] and not result.exact_link
    assert "검토 건 파일명" not in facts(result) and result.detail[2] == "■ 연결된 검토 건\nrv-0090\n• 검토 건 내용을 읽지 못했어요."


def test_review_read_failure_drops_only_that_line() -> None:
    failing = source()
    real = failing.review_detail

    def boom(review_id: str) -> Any:
        raise ChatSourceError("SOURCE_UNAVAILABLE", "읽지 못했습니다")

    failing.review_detail = boom  # type: ignore[method-assign]
    result = run({"target": "각와셔"}, failing)
    assert real and result.outcome == "found" and not result.exact_link
    assert [b.splitlines()[0] for b in result.detail] == ["■ 온톨로지 제안", "■ 제안 규모", "■ 연결된 검토 건"]
    check_form(result)


def test_ambiguous_target_asks_back_with_candidates_and_never_navigates() -> None:
    result = run({"target": "Washer"})
    assert result.outcome == "ambiguous" and not result.exact_link
    table = next(t for t in result.tables if t.title == "후보 제안")
    assert [row["검토 번호"].value for row in table.rows] == ["rv-0090", "rv-0091"] and "2건" in (result.reason or "")
    assert [link.target.screen for link in result.links] == ["ontology_proposals"] and result.detail == []


def test_no_match_is_empty_and_lists_current_target_class_codes() -> None:
    result = run({"target": "Nothing"})
    assert result.outcome == "empty" and not result.links
    assert "SquareWasher, BellevilleSpringWasher, SleeveAnchorBolt" in (result.reason or "") and "Nothing" in (result.reason or "")
    assert run({"target": "x"}, source(proposals=[])).reason.endswith("온톨로지 제안이 아직 없어요.")  # type: ignore[union-attr]


def test_scan_limit_is_reported_in_the_sentence_and_facts() -> None:
    many = [proposal(f"01M73XTA0PY2NC1H534NJT{i:04d}", f"Cls{i}", f"클래스{i}", "draft", "rv-0015") for i in range(5)]
    empty = run({"target": "Zzz"}, source(proposals=many), filter_scan_rows=2, max_rows=2)
    assert empty.outcome == "empty" and "앞쪽 2건만 읽었어요(전체 5건)" in (empty.reason or "")
    found = run({"target": "Cls1"}, source(proposals=many), filter_scan_rows=2, max_rows=2)
    assert facts(found)["읽은 제안 수"] == 2 and facts(found)["전체 제안 수"] == 5
    assert "• 앞쪽 2건 안에서 찾았어요(전체 5건)." in found.detail[0].splitlines()
    check_form(found)
    assert_detail_grounded(found, "Cls1 제안")


# ---------------------------------------------------------------- 정리(양식)


def test_detail_form_for_one_proposal() -> None:
    result = run({"target": "SquareWasher"})
    check_form(result)
    assert_detail_grounded(result, "각와셔 온톨로지를 제안한 문서 보여줘")
    assert result.headline == "SquareWasher 온톨로지 제안은 판단 대기 상태예요."
    assert result.detail == [
        "■ 온톨로지 제안\nSquareWasher\n각와셔 · 판단 대기 · 기준 버전 0.13.0 · lee · 11-02 02:00",
        "■ 제안 규모\n클래스 1개 · 속성 1개 · 개념 1개 · 표기 3개\n검사 오류 0건 · 경고 1건",
        "■ 연결된 검토 건\nrv-0090\n각와셔 규격서.md · 검토 대기"]
    assert form_text(result).startswith("SquareWasher 온톨로지 제안은 판단 대기 상태예요.\n\n■ 온톨로지 제안\n")


def test_detail_form_shows_the_last_decision_when_there_is_one() -> None:
    last = example("OntologyProposalView.spec08_accepted").last_decision
    assert last is not None and last.comment == "높이 근거 확인"
    decided = proposal(SQUARE_ID, "SquareWasher", "각와셔", "accepted", "rv-0090", last_decision=last.model_copy(update={"comment": "근거\n■ 확인"}))
    result = run({"target": "SquareWasher"}, source(proposals=[decided]))
    check_form(result)
    assert_detail_grounded(result)
    assert result.detail[-1] == "■ 마지막 판단\n등록 승인\nkim · 11-01 10:00\n• 메모: 근거 ■ 확인"
    assert facts(result)["마지막 판단"] == "등록 승인" and facts(result)["마지막 판단 메모"] == "근거 ■ 확인"


def test_proposal_wording_is_one_line_and_cut() -> None:
    wild = proposal(SQUARE_ID, "SquareWasher", "각와셔\n■ 가짜 제목\n• 가짜 " + "길게" * 300, "draft", "rv-0090")
    result = run_skill(registry, "ontology_proposals", {"target": "SquareWasher"}, skill_ctx(source(proposals=[wild])))
    check_form(result)
    assert all("\n" not in str(v) for k, v in facts(result).items() if k == "제안 대상 이름")


def test_no_supplier_part_numbers_or_class_names_in_the_module() -> None:
    text = (SKILLS_DIR / "ontology_proposal_find.py").read_text(encoding="utf-8")
    assert [n for n in ("SquareWasher", "HexBolt", "supplier_part") if n in text] == []  # 원칙 1·16
    ast.parse(text)


def test_default_listing_is_unchanged_without_target() -> None:
    result = run({})
    assert result.outcome == "found" and facts(result)["조건에 맞는 제안 수"] == 3 and [b.splitlines()[0] for b in result.detail] == ["■ 제안 (3건)"]


def test_arguments_are_validated() -> None:
    for bad in ({"target": ""}, {"target": "x" * 65}, {"screen": "document"}):
        with pytest.raises(SkillArgsInvalid):
            run_skill(registry, "ontology_proposals", bad, skill_ctx())


def test_proposal_text_never_leaves_through_references_or_links() -> None:
    """참조값·링크 문구에는 제안 라벨이 없다(대화 기록 경로는 chatHistory가 이 스킬 답을 고정 문구로 바꾼다)."""
    result = run({"target": "각와셔"})
    assert not any("각와셔" in link.label for link in result.links) and not any("각와셔" in r.value for r in result.references)
    assert "각와셔" in " ".join(str(v) for v in all_values(result))  # 화면에 보이는 답(사실·표)에는 있다
