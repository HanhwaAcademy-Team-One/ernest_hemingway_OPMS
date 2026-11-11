"""제안 대상 찾기(ontology_proposals target)가 실제 읽기 통로(ApiChatReadSource)와 운영 DB 제안 행으로 맞게 도는지(KAN-130 S14).

tests/api_util.ApiFactory(동기 실행기 + 임시 SQLite + 메모리 제품 저장소)와 tests/proposal_util.stage_applied로 제안 행을 둔다.
기본 목록(판단할 것)에는 없는 반영된 제안도 target으로는 모든 상태에서 찾는다. LLM·Neo4j·네트워크가 없다.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from registry.api.chat_source import ApiChatReadSource
from registry.config import PROJECT_ROOT
from registry.ids import new_ulid
from registry.llm.gold_llm import GoldLLM
from registry.proposals.records import proposal_key
from registry.chat.skills.ontology import OntologyProposalsSkill
from registry.chat.skills.registry import SkillRegistry
from registry.stores.proposal_store import SqlProposalStore
from tests.api_util import Api, ApiFactory, api_factory
from tests.chat_fakes import check_result, run_skill, skill_ctx
from tests.form_util import assert_detail_grounded, check_form
from tests.proposal_util import stage_applied

GOLD = PROJECT_ROOT / "data" / "gold"
registry = SkillRegistry()
registry.register(OntologyProposalsSkill())


@pytest.fixture
def make(tmp_path: Path) -> Iterator[ApiFactory]:
    yield from api_factory(tmp_path)


@pytest.fixture
def staged(make: ApiFactory) -> tuple[ApiChatReadSource, str, str]:
    """반영된(applied) 제안과 반영 대기(approved) 제안 하나씩. 둘 다 기본 목록(판단할 것)에 나오지 않는 상태다."""
    api: Api = make()
    store = api.services.proposals.store
    assert isinstance(store, SqlProposalStore)
    applied = stage_applied(store, api.ops, codes=("Class:BlindRivet",), applied_version="0.4.0", status="applied", target_class="BlindRivet")
    approved = stage_applied(store, api.ops, codes=("Class:PopRivet",), applied_version=None, status="approved", target_class="PopRivet")
    return ApiChatReadSource(api.services), applied.review_id, approved.proposal_id


def run(src: ApiChatReadSource, args: dict[str, Any]) -> Any:
    result = run_skill(registry, "ontology_proposals", args, skill_ctx(src))
    check_result(result)
    return result


def test_the_default_listing_hides_applied_proposals_but_target_finds_them(staged: tuple[ApiChatReadSource, str, str]) -> None:
    src, review_id, _ = staged
    assert run(src, {}).outcome == "empty"  # 기본 필터는 판단할 것(draft·invalid·accepted·declined)만이다
    found = run(src, {"target": "blindrivet"})
    assert found.outcome == "found" and {f.label: f.value.value for f in found.facts}["제안 대상 클래스"] == "BlindRivet"
    assert {f.label: f.value.value for f in found.facts}["제안 상태"] == "새 규칙에 반영됨"
    check_form(found)
    assert_detail_grounded(found, "BlindRivet 제안 보여줘")


def test_without_a_readable_review_the_link_falls_back_to_the_proposal_screen(staged: tuple[ApiChatReadSource, str, str]) -> None:
    """검토 payload가 없는 검토 건은 읽지 못한다(존재를 확인하지 못함): 제안 화면 버튼만 두고 바로 이동하지 않는다."""
    src, _, _ = staged
    found = run(src, {"target": "BlindRivet"})
    assert [link.target.screen for link in found.links] == ["ontology_proposal"] and not found.exact_link
    assert run(src, {"target": "BlindRivet", "screen": "proposal"}).links[0].target.screen == "ontology_proposal"
    assert [b.splitlines()[0] for b in found.detail][-1] == "■ 연결된 검토 건"


def test_with_a_real_review_the_link_goes_to_the_review_screen(make: ApiFactory) -> None:
    """실제로 돌린 검토 건(spec_03)이 낸 제안이면 읽기 통로가 검토 건을 읽어 검토 화면으로 연결하고 파일명·상태를 싣는다."""
    api = make(GoldLLM.from_file(GOLD / "spec_03_bom_sts.llm.json"))
    draft = api.start("spec_03_bom_sts.txt")
    review_id = draft["review_id"]
    task = api.ops.get_review_task(review_id)
    assert task is not None
    store = api.services.proposals.store
    assert isinstance(store, SqlProposalStore)
    pid = new_ulid()
    store.request(proposal_id=pid, proposal_key=proposal_key(review_id, 1, "0.3.0", "1"), review_id=review_id, doc_id=task["doc_id"], review_round=1,
                  base_version="0.3.0", prompt_version="1", requested_by="kim")
    assert store.transition(pid, from_={"queued"}, to="running")
    assert store.transition(pid, from_={"running"}, to="draft", draft={}, check_result={}, new_codes=["Class:SquareWasher"], target_class="SquareWasher")
    found = run(ApiChatReadSource(api.services), {"target": "SquareWasher"})
    assert found.outcome == "found" and found.exact_link
    assert [(link.target.screen, link.target.id) for link in found.links] == [("review", review_id)]
    assert found.detail[-1].startswith("■ 연결된 검토 건\n") and "spec_03_bom_sts.txt" in found.detail[-1]
    check_form(found)
    assert_detail_grounded(found, "SquareWasher를 제안한 문서 보여줘")


def test_two_targets_and_no_match(staged: tuple[ApiChatReadSource, str, str]) -> None:
    src, _, _ = staged
    assert run(src, {"target": "Rivet"}).outcome == "ambiguous"
    empty = run(src, {"target": "Nothing"})
    assert empty.outcome == "empty" and "BlindRivet" in (empty.reason or "") and "PopRivet" in (empty.reason or "")
    assert run(src, {"target": "PopRivet", "status": "applied"}).outcome == "empty"  # 상태를 함께 주면 그 상태만이다
