"""데모 계획의 제안 대상 규칙(KAN-130 S14): "각와셔 온톨로지를 제안한 문서 보여줘"가 ontology_proposals target으로 계획된다."""

from __future__ import annotations

import json
from typing import Any

import pytest

from registry.chat.demo_llm import load_demo_plan, plan_for
from registry.chat.skills import build_default_registry

DEMO = load_demo_plan()
IDS = set(build_default_registry().ids())


def plan(question: str) -> tuple[str, dict[str, Any], bool]:
    result = plan_for(question, [], IDS, DEMO, [])
    assert result.intent == "skills" and len(result.calls) == 1, result
    return result.calls[0].skill_id, json.loads(result.calls[0].args_json), result.wants_navigation


@pytest.mark.parametrize(("question", "target"), [
    ("각와셔 온톨로지를 제안한 문서 보여줘", "각와셔"),
    ("SquareWasher 제안 알려줘", "SquareWasher"),
    ("각와셔 제안은 어떤 상태야?", "각와셔"),
    ("슬리브앵커볼트 클래스를 제안한 검토 건 보여줘", "슬리브앵커볼트"),
])
def test_a_target_before_the_word_proposal_is_extracted(question: str, target: str) -> None:
    skill_id, args, _ = plan(question)
    assert skill_id == "ontology_proposals" and args["target"] == target and "screen" not in args


def test_the_navigation_wish_follows_the_question_wording() -> None:
    assert plan("각와셔 온톨로지를 제안한 문서 보여줘")[2] is True
    assert plan("각와셔 제안 알려줘")[2] is False


def test_the_screen_is_chosen_by_the_wording_and_defaults_to_the_review() -> None:
    assert plan("각와셔 제안 화면 보여줘")[1]["screen"] == "proposal"
    assert "screen" not in plan("각와셔 온톨로지를 제안한 문서 보여줘")[1]  # 기본은 review(스킬 인자의 기본값)


@pytest.mark.parametrize("question", ["온톨로지 제안 목록 알려줘", "판단 대기 제안 알려줘", "검사 실패 제안 알려줘", "전체 제안 보여줘", "등록 승인 제안 알려줘"])
def test_generic_and_status_questions_keep_the_list_rule(question: str) -> None:
    skill_id, args, _ = plan(question)
    assert skill_id == "ontology_proposals" and "target" not in args
