"""이동 링크의 화면 조건(ChatLinkTarget.query, 에이전트 L): 계약 검증, 서버 허용 목록, review_queue·documents 스킬의 query 매핑,
웹 쪽 허용 값 표와의 일치, 데모 종단(오류 해결 필요 건 화면에서 보여줘 → navigate에 query)."""

from __future__ import annotations

import copy
import re
from pathlib import Path
from typing import Any, get_args

import pytest
from pydantic import ValidationError

from registry import contracts as c
from registry.chat.answering import ChatAnswerDraft
from registry.chat.planning import ChatPlan
from registry.chat.service import ChatService
from registry.chat.skills import build_default_registry
from registry.chat.skills.labels import DOC_FILTER_LABELS, QUEUE_GROUP_LABELS, QUEUE_TAB_LABELS
from registry.chat.skills.links import CLASS_QUERY_PATTERN, SCREEN_QUERY_RULES, build_query
from registry.config import PROJECT_ROOT
from registry.contract_examples import examples
from tests.chat_fakes import FakeChatReadSource, check_result, demo_source, example, run_skill, skill_ctx
from tests.chat_service_util import NOW, chat_schemas, chat_settings, draft_of, plan_of  # noqa: F401  (chat_schemas는 시험 대역 등록 fixture)
from tests.fakes import FakeLLM
from tests.unit.test_chat_skills_progress import _qdoc  # 검토 대기 행 만들기(시험 보조)

registry = build_default_registry()
WEB = PROJECT_ROOT / "web" / "src"
RV3 = "01JBX3K7Q2M4V8N6R1T5Y9W0ZC"


def run(skill_id: str, args: dict[str, Any], source: FakeChatReadSource | None = None) -> Any:
    result = run_skill(registry, skill_id, args, skill_ctx(source or demo_source()))
    check_result(result)
    return result


def targets(result: Any) -> list[tuple[str, str | None, dict[str, str] | None]]:
    return [(link.target.screen, link.target.id, link.target.query) for link in result.links]


def queue(*docs: Any) -> FakeChatReadSource:
    return demo_source(queue_items=list(docs))


# ---------------------------------------------------------------- 계약: ChatLinkTarget.query


def _target(**fields: Any) -> dict[str, Any]:
    return {"screen": "review_queue", "id": None, **fields}


def test_query_is_optional_and_defaults_to_null() -> None:
    target = c.ChatLinkTarget.model_validate({"screen": "review_queue", "id": None})
    assert target.query is None and target.model_dump()["query"] is None


@pytest.mark.parametrize("query", [
    {"group": "blocked"}, {}, {"a": "", "b": "x", "c": "y", "d": "z"}, {"class": "HexBolt"}, {"k_e_y": "A-b_c.9"}, {"k": "v" * c.CHAT_QUERY_VALUE_MAX},
    {"a" * 16: "x"},
])
def test_query_accepts_valid_maps(query: dict[str, str]) -> None:
    assert c.ChatLinkTarget.model_validate(_target(query=query)).query == query


@pytest.mark.parametrize("query,why", [
    ({"a": "1", "b": "2", "c": "3", "d": "4", "e": "5"}, "키 5개"),
    ({"Group": "x"}, "키에 대문자"), ({"gr-oup": "x"}, "키에 하이픈"), ({"g1": "x"}, "키에 숫자"), ({"": "x"}, "빈 키"),
    ({"a" * 17: "x"}, "키 17자"),
    ({"k": "v" * (c.CHAT_QUERY_VALUE_MAX + 1)}, "값 65자"),
    ({"k": "a b"}, "값에 공백"), ({"k": "a&b=c"}, "값에 &·="), ({"k": "한글"}, "값에 한글"), ({"k": "a/b"}, "값에 /"),
    ({"k": "a#b"}, "값에 #"), ({"k": "a\n"}, "값에 개행"),
    ({"k": 1}, "값이 숫자"), ({"k": None}, "값이 null"), ({"k": ["a"]}, "값이 배열"),
])
def test_query_rejects_invalid_maps(query: dict[str, Any], why: str) -> None:
    with pytest.raises(ValidationError):
        c.ChatLinkTarget.model_validate(_target(query=query))


def test_query_rejects_non_maps() -> None:
    for bad in ("group=blocked", ["group"], 3):
        with pytest.raises(ValidationError):
            c.ChatLinkTarget.model_validate(_target(query=bad))


def test_query_schema_patterns_use_portable_syntax_only() -> None:
    schema = c.ChatLinkTarget.model_json_schema(mode="serialization")
    branch = next(b for b in schema["properties"]["query"]["anyOf"] if b.get("type") == "object")
    assert branch["maxProperties"] == c.CHAT_QUERY_KEYS_MAX == 4
    (key_pattern, value) = next(iter(branch["patternProperties"].items()))
    assert key_pattern == c.CHAT_QUERY_KEY_PATTERN == "^[a-z_]{1,16}$"
    assert (value["maxLength"], value["pattern"]) == (64, c.CHAT_QUERY_VALUE_PATTERN)
    for pattern in (key_pattern, value["pattern"]):
        assert not any(bad in pattern for bad in ("\\s", "(?=", "(?!", "(?<", "\\p{", "\\P{")), pattern
        re.compile(pattern)  # 같은 패턴을 파이썬 re도 읽는다


def test_navigate_must_match_a_link_target_including_the_query() -> None:
    data = copy.deepcopy(examples()["ChatAskOut.navigate_filtered"][1])
    c.ChatAskOut.model_validate(data)
    data["navigate"] = {"screen": "review_queue", "id": None, "query": {"group": "class_pending"}}  # query만 다르다
    with pytest.raises(ValidationError, match="navigate"):
        c.ChatAskOut.model_validate(data)
    data["navigate"] = {"screen": "review_queue", "id": None}  # query가 없으면 다른 target이다
    with pytest.raises(ValidationError, match="navigate"):
        c.ChatAskOut.model_validate(data)
    data["navigate"] = {"screen": "review_queue", "id": None, "query": {"group": "blocked"}}  # 같은 dict
    c.ChatAskOut.model_validate(data)


def test_filtered_example_carries_a_query_and_the_old_examples_still_validate() -> None:
    model, data = examples()["ChatAskOut.navigate_filtered"]
    assert data["navigate"]["query"] == {"group": "blocked"} and model.model_validate(data)
    for name in ("found", "empty", "unsupported", "ambiguous", "error", "navigate"):
        model, old = examples()[f"ChatAskOut.{name}"]
        model.model_validate(old)  # query가 없는 옛 target도 통과한다(하위 호환)


# ---------------------------------------------------------------- 서버 허용 목록


def test_screens_with_query_rules_are_exactly_the_filterable_list_screens() -> None:
    """KAN-130: 화면이 URL 쿼리로 조건을 읽는 화면만 있다(검토 대기·처리 현황·등록 부품·온톨로지 제안, S14: 스키마 버전 상세의 탭). 스키마 버전 목록엔 필터가 없다."""
    assert set(SCREEN_QUERY_RULES) == {"review_queue", "documents", "parts", "ontology_proposals", "ontology_version"}
    assert list(SCREEN_QUERY_RULES["review_queue"]) == ["tab", "group", "class", "order"]
    assert list(SCREEN_QUERY_RULES["documents"]) == ["status"]
    assert list(SCREEN_QUERY_RULES["parts"]) == ["class", "q"]
    assert list(SCREEN_QUERY_RULES["ontology_proposals"]) == ["status"]
    assert list(SCREEN_QUERY_RULES["ontology_version"]) == ["tab"] and SCREEN_QUERY_RULES["ontology_version"]["tab"].values == frozenset({"summary", "schema"})


def test_every_allowed_value_is_valid_in_the_contract() -> None:
    """서버가 만드는 어떤 허용 값도 계약 검증(키·값 패턴)을 통과한다."""
    for screen, rules in SCREEN_QUERY_RULES.items():
        for key, rule in rules.items():
            for value in rule.values or {"HexBolt"}:
                c.ChatLinkTarget.model_validate({"screen": screen, "id": None, "query": {key: value}})


def test_allowed_values_equal_the_contract_literals() -> None:
    rules = SCREEN_QUERY_RULES["review_queue"]
    assert rules["tab"].values == frozenset(get_args(c.QueueTab))
    assert rules["group"].values == frozenset(get_args(c.QueueGroup))
    assert rules["order"].values == frozenset(get_args(c.QueueOrder))
    assert set(QUEUE_GROUP_LABELS) == set(get_args(c.QueueGroup)) and set(QUEUE_TAB_LABELS) == set(get_args(c.QueueTab))
    assert SCREEN_QUERY_RULES["documents"]["status"].values == frozenset(get_args(c.DocStatus)) - {"needs_review"}
    assert set(DOC_FILTER_LABELS) == set(get_args(c.DocStatus)) - {"needs_review"}


def _ts_keys(text: str, name: str) -> list[str]:
    block = re.search(rf"export const {name}[^=]*=\s*\{{(.*?)\}};", text, re.S)
    assert block, name
    return re.findall(r"(\w+):\s*'", block.group(1))  # 키: '문구' 쌍의 키


def test_allowed_values_equal_the_web_screens_tables() -> None:
    """웹 쪽(검토 대기 화면의 표, 처리 현황의 상태 필터)과 어긋나지 않는다."""
    query_ts = (WEB / "pages" / "queue" / "query.ts").read_text(encoding="utf-8")
    rules = SCREEN_QUERY_RULES["review_queue"]
    assert set(_ts_keys(query_ts, "TAB_LABELS")) == rules["tab"].values
    assert set(_ts_keys(query_ts, "GROUP_LABELS")) == rules["group"].values
    assert set(_ts_keys(query_ts, "ORDER_LABELS")) == rules["order"].values
    docs_tsx = (WEB / "pages" / "status" / "DocsView.tsx").read_text(encoding="utf-8")
    start = docs_tsx.index("const FILTERS")
    filters = docs_tsx[start:docs_tsx.index("];", start)]
    assert set(re.findall(r"status:\s*'(\w+)'", filters)) == SCREEN_QUERY_RULES["documents"]["status"].values
    # 화면이 읽는 주소 키: 검토 대기는 parseQueueParams, 처리 현황은 status
    assert set(re.findall(r"params\.get\('(\w+)'\)", query_ts)) == set(rules) | {"page"}  # page는 서버가 싣지 않는다
    assert "params.get('status')" in docs_tsx
    paths_ts = (WEB / "lib" / "paths.ts").read_text(encoding="utf-8")
    assert CLASS_QUERY_PATTERN.pattern == "^[A-Za-z0-9_]{1,64}$" and "/^[A-Za-z0-9_]{1,64}$/" in paths_ts  # 웹의 class 검증과 같은 식


# ---------------------------------------------------------------- build_query


def test_build_query_keeps_declared_key_order_and_skips_none() -> None:
    assert build_query("review_queue", {"class": "HexBolt", "group": "blocked", "tab": None}) == {"group": "blocked", "class": "HexBolt"}
    assert list(build_query("review_queue", {"order": "newest", "tab": "needs_action"}) or {}) == ["tab", "order"]


@pytest.mark.parametrize("screen,pairs", [
    ("review_queue", {}), ("review_queue", {"group": None}),                      # 걸 조건이 없다
    ("review_queue", {"group": "nope"}), ("review_queue", {"tab": "x"}),          # 허용 값 밖
    ("review_queue", {"class": "Hex Bolt"}), ("review_queue", {"class": ""}), ("review_queue", {"class": "x" * 65}),
    ("review_queue", {"group": "blocked", "evil": "x"}),                          # 일부만 싣지 않는다(모르는 키가 있으면 전부 None)
    ("documents", {"status": "needs_review"}), ("documents", {"group": "blocked"}),
    ("ontology_versions", {"status": "draft"}), ("review", {"group": "blocked"}),   # 조건을 읽지 않는 화면
    ("parts", {"class": "Hex Bolt"}), ("parts", {"q": "육각"}), ("parts", {"q": "M 8"}), ("parts", {"q": "x" * 65}), ("parts", {"status": "x"}),
    ("ontology_proposals", {"status": "applied"}), ("ontology_proposals", {"status": "queued"}),  # 상태 칩에 없는 상태
])
def test_build_query_refuses_anything_outside_the_allow_list(screen: Any, pairs: dict[str, str | None]) -> None:
    assert build_query(screen, pairs) is None


# ---------------------------------------------------------------- review_queue 스킬: 필터 -> query


@pytest.mark.parametrize("group", sorted(get_args(c.QueueGroup)))
def test_review_queue_single_group_with_several_matches_carries_group(group: str) -> None:
    result = run("review_queue", {"group": group}, queue(_qdoc(1, group=group), _qdoc(2, group=group)))
    assert targets(result) == [("review_queue", None, {"group": group})]
    assert result.links[0].label == f"{QUEUE_GROUP_LABELS[group]} 건 보기"


def test_review_queue_groups_with_one_value_is_the_same_as_group() -> None:
    result = run("review_queue", {"groups": ["blocked"]}, queue(_qdoc(1, group="blocked"), _qdoc(2, group="blocked")))
    assert targets(result) == [("review_queue", None, {"group": "blocked"})]


def test_review_queue_group_and_class_carry_both() -> None:
    result = run("review_queue", {"group": "class_pending", "class_code": "육각볼트"}, queue(_qdoc(1), _qdoc(2), _qdoc(3)))
    assert targets(result) == [("review_queue", None, {"group": "class_pending", "class": "HexBolt"})]  # 코드로 해석해 싣는다
    assert result.links[0].label == "클래스 지정 필요 · 클래스 'HexBolt' 건 보기"


def test_review_queue_class_only_carries_class() -> None:
    result = run("review_queue", {"class_code": "HexBolt"}, queue(_qdoc(1), _qdoc(2, group="blocked")))
    assert targets(result) == [("review_queue", None, {"class": "HexBolt"})]
    assert result.links[0].label == "클래스 'HexBolt' 건 보기"


def test_review_queue_a_whole_tab_of_groups_carries_the_tab() -> None:
    docs = queue(_qdoc(1, group="class_pending"), _qdoc(2, group="blocked"), _qdoc(3, group="pending_edits"))
    result = run("review_queue", {"groups": ["pending_edits", "class_pending", "blocked"]}, docs)
    assert targets(result) == [("review_queue", None, {"tab": "needs_action"})]
    assert result.links[0].label == "조치 필요 건 보기"
    result = run("review_queue", {"groups": ["agent_approved", "link_required", "approvable"]},
                 queue(_qdoc(1, group="approvable"), _qdoc(2, group="link_required")))
    assert targets(result) == [("review_queue", None, {"tab": "approvable"})]
    assert result.links[0].label == "승인 가능 건 보기"


def test_review_queue_tab_with_class_carries_both() -> None:
    docs = queue(_qdoc(1, group="class_pending"), _qdoc(2, group="blocked"))
    result = run("review_queue", {"groups": ["pending_edits", "class_pending", "blocked"], "class_code": "HexBolt"}, docs)
    assert targets(result) == [("review_queue", None, {"tab": "needs_action", "class": "HexBolt"})]
    assert result.links[0].label == "조치 필요 · 클래스 'HexBolt' 건 보기"


def test_review_queue_without_conditions_links_the_plain_list() -> None:
    result = run("review_queue", {})
    assert targets(result) == [("review_queue", None, None)] and result.links[0].label == "검토 대기 화면 열기"


MIXED_GROUPS = ("blocked", "class_pending")
ALL_GROUPS = tuple(get_args(c.QueueGroup))


@pytest.mark.parametrize("args,fit,groups", [
    ({"proposal_include": ["ready"]}, {"proposal": "ready"}, ("class_pending",)),
    ({"proposal_exclude": ["ready"]}, {}, ("class_pending",)),
    ({"proposal_include": ["none"]}, {}, ("class_pending",)),
    ({"has_duplicate_candidates": True}, {"dup": 1}, ("class_pending",)),
    ({"has_duplicate_candidates": False}, {"dup": 0}, ("class_pending",)),
    ({"has_blocking_errors": True}, {"blockers": 1}, ("class_pending",)),
    ({"has_pending_edits": True}, {"pending": 1}, ("class_pending",)),
    ({"filename_contains": "spec"}, {}, ("class_pending",)),
    ({"groups": ["blocked", "class_pending"]}, {}, MIXED_GROUPS),                    # 묶음 여럿(탭 하나가 아니다)
    ({"groups": list(ALL_GROUPS)}, {}, ALL_GROUPS),                                  # 묶음 전부는 코드가 거른다
    ({"group": "class_pending", "proposal_exclude": ["ready"]}, {}, ("class_pending",)),  # 표현 가능한 조건 + 못 하는 조건
    ({"group": "class_pending", "class_code": "HexBolt", "filename_contains": "spec"}, {}, ("class_pending",)),
])
def test_review_queue_unrepresentable_conditions_get_a_plain_list_link(args: dict[str, Any], fit: dict[str, Any], groups: tuple[str, ...]) -> None:
    """화면이 표현하지 못하는 조건이 하나라도 있으면 query를 싣지 않는다(화면이 답보다 넓은 결과를 보이는 일을 막는다)."""
    docs = queue(*(_qdoc(n, group=groups[(n - 1) % len(groups)], **fit) for n in range(1, 7)))
    result = run("review_queue", args, docs)
    assert result.outcome == "found" and len(result.tables[0].rows) >= 2
    assert targets(result) == [("review_queue", None, None)] and result.links[0].label == "검토 대기 화면 열기"


def test_review_queue_exactly_one_match_with_a_representable_condition_links_the_filtered_list() -> None:
    """정책 변경(M, 사용자 요구 11/10): 화면이 표현할 수 있는 조건이 있으면 맞는 건이 한 건이어도 그 건의 상세가 아니라 조건이 걸린 목록으로 보낸다
    ('오류 해결 필요 건 보여줘'가 조건 검색이 되지 않고 한 건의 상세로 가던 문제)."""
    docs = queue(_qdoc(1, group="blocked"), _qdoc(2, group="class_pending"))
    result = run("review_queue", {"group": "blocked"}, docs)
    assert result.outcome == "found" and len(result.tables[0].rows) == 1
    assert targets(result) == [("review_queue", None, {"group": "blocked"})]
    assert result.links[0].label == "오류 해결 필요 건 보기"
    assert [r.value for r in result.references] == [f"01JQ{1:022d}"]  # 그 건의 참조값은 그대로 있다(링크만 목록이다)
    one_class = run("review_queue", {"class_code": "HexBolt"}, queue(_qdoc(1)))
    assert targets(one_class) == [("review_queue", None, {"class": "HexBolt"})]
    both = run("review_queue", {"group": "class_pending", "class_code": "HexBolt"}, queue(_qdoc(1)))
    assert targets(both) == [("review_queue", None, {"group": "class_pending", "class": "HexBolt"})]
    tab = run("review_queue", {"groups": ["pending_edits", "class_pending", "blocked"]}, queue(_qdoc(1, group="blocked")))
    assert targets(tab) == [("review_queue", None, {"tab": "needs_action"})]


def test_review_queue_exactly_one_match_without_conditions_still_links_that_review() -> None:
    """조건이 없으면(전체) 기존 규칙: 한 건이면 그 검토 화면(ULID)."""
    result = run("review_queue", {}, queue(_qdoc(1)))
    assert [(t[0], t[1], t[2]) for t in targets(result)] == [("review", f"01JQ{1:022d}", None)]


@pytest.mark.parametrize("args", [
    {"proposal_include": ["none"]}, {"has_duplicate_candidates": False}, {"filename_contains": "spec"},
    {"group": "class_pending", "proposal_exclude": ["ready"]}, {"groups": ["class_pending", "blocked"]},
])
def test_review_queue_exactly_one_match_with_an_unrepresentable_condition_still_links_that_review(args: dict[str, Any]) -> None:
    """화면이 표현하지 못하는 조건은 query로 실을 수 없어 기존 규칙을 지킨다: 한 건이면 그 검토 화면."""
    result = run("review_queue", args, queue(_qdoc(1)))
    assert result.outcome == "found" and len(result.tables[0].rows) == 1
    assert [(t[0], t[1], t[2]) for t in targets(result)] == [("review", f"01JQ{1:022d}", None)]


def test_review_queue_empty_links_the_filtered_screen() -> None:
    """비어 있어도 화면 필터로 다 표현되는 조건이면 그 (비어 있는) 필터 화면이 질문의 내용이라 링크를 낸다(KAN-130 S11)."""
    result = run("review_queue", {"group": "blocked"}, queue(_qdoc(2, group="class_pending")))
    assert result.outcome == "empty" and [(l.target.screen, l.target.query) for l in result.links] == [("review_queue", {"group": "blocked"})]
    assert result.exact_link is True
    code_filtered = run("review_queue", {"has_duplicate_candidates": True}, queue(_qdoc(2, group="class_pending")))
    assert code_filtered.outcome == "empty" and code_filtered.exact_link is False  # 코드가 거른 조건은 화면이 못 걸어 이동하지 않는다


def test_review_queue_queries_always_pass_the_contract_validation() -> None:
    for args in ({"group": "blocked"}, {"class_code": "HexBolt"}, {"group": "class_pending", "class_code": "HexBolt"}):
        for link in run("review_queue", args, queue(_qdoc(1, group="blocked"), _qdoc(2, group="blocked"), _qdoc(3, group="class_pending"),
                                                    _qdoc(4, group="class_pending"))).links:
            c.ChatLink.model_validate(link.model_dump())


# ---------------------------------------------------------------- documents 스킬: 상태 -> query


@pytest.mark.parametrize("status", sorted(DOC_FILTER_LABELS))
def test_documents_status_filter_carries_the_status_the_screen_reads(status: str) -> None:
    docs = demo_source()
    for doc in docs.document_views.values():  # 어떤 상태든 두 건이 맞게 맞춘다
        docs.document_views[doc.doc_id] = doc.model_copy(update={"status": status})
    result = run("documents", {"status": status}, docs)
    assert targets(result) == [("documents", None, {"status": status})]
    assert result.links[0].label == f"{DOC_FILTER_LABELS[status]} 문서 보기"


def test_documents_without_status_or_with_plan_state_or_unknown_status_get_a_plain_link() -> None:
    assert targets(run("documents", {})) == [("documents", None, None)]
    assert run("documents", {}).links[0].label == "처리 현황 화면 열기"
    docs = demo_source()
    docs.document_views = {k: v.model_copy(update={"plan_state": "confirmed"}) for k, v in docs.document_views.items()}
    assert targets(run("documents", {"status": "in_review", "plan_state": "confirmed"}, docs)) == [("documents", None, None)]  # 화면에 분할 계획 필터가 없다
    assert targets(run("documents", {"plan_state": "confirmed"}, docs)) == [("documents", None, None)]
    docs = demo_source()
    docs.document_views = {k: v.model_copy(update={"status": "needs_review"}) for k, v in docs.document_views.items()}
    assert targets(run("documents", {"status": "needs_review"}, docs)) == [("documents", None, None)]  # 화면에 보류 필터가 없다


def test_documents_with_name_or_date_conditions_never_carry_a_query() -> None:
    result = run("documents", {"status": "in_review", "filename_contains": "spec"})
    assert result.outcome == "found" and targets(result) == [("documents", None, None)]
    result = run("documents", {"status": "in_review", "period": "today"})
    assert all(t[2] is None for t in targets(result))


# ---------------------------------------------------------------- 응답 예시(문서에 싣는 값)


def test_real_response_shape_of_a_filtered_link() -> None:
    result = run("review_queue", {"group": "class_pending", "class_code": "HexBolt"}, queue(_qdoc(1), _qdoc(2), _qdoc(3)))
    assert result.links[0].model_dump() == {
        "label": "클래스 지정 필요 · 클래스 'HexBolt' 건 보기",
        "target": {"screen": "review_queue", "id": None, "query": {"group": "class_pending", "class": "HexBolt"}}}


# ---------------------------------------------------------------- 서비스 종단: 오류 해결 필요 건 화면에서 보여줘


@pytest.mark.usefixtures("chat_schemas")
def test_service_navigates_to_the_filtered_queue_screen() -> None:
    """계획(review_queue {groups: [blocked]}, wants_navigation true)을 실제 스킬·서비스로 돌리면 navigate에 query가 실린다."""
    source = queue(_qdoc(1, group="blocked", blockers=1), _qdoc(2, group="blocked", blockers=2), _qdoc(3, group="class_pending"))
    plan = plan_of(calls=[("review_queue", '{"groups": ["blocked"]}')], nav=True)
    llm = FakeLLM({ChatPlan: [plan], ChatAnswerDraft: [draft_of("오류 해결 필요 건 2건을 화면으로 보여 드릴게요.")]})
    service = ChatService(registry, chat_settings(), llm, source, clock=lambda: NOW)  # type: ignore[arg-type]
    out = service.ask(c.ChatAskIn(question="오류 해결 필요 건 화면에서 보여줘"))
    assert out.outcome == "found" and out.skill_ids == ["review_queue"]
    assert out.navigate == c.ChatLinkTarget(screen="review_queue", id=None, query={"group": "blocked"})
    assert [(link.label, link.target) for link in out.links] == [("오류 해결 필요 건 보기", out.navigate)]
    dumped = out.model_dump()
    assert dumped["navigate"] == {"screen": "review_queue", "id": None, "query": {"group": "blocked"}}
    c.ChatAskOut.model_validate(dumped)  # 응답 계약을 다시 통과한다


@pytest.mark.usefixtures("chat_schemas")
def test_service_asks_back_when_a_filtered_link_and_a_plain_link_are_both_candidates() -> None:
    """query가 다른 두 목록 링크가 모두 정확하면 서로 다른 target이다: 이동 요청이 있어도 하나로 정할 수 없으면 되묻는다(추측으로 고르지 않는다)."""
    source = queue(_qdoc(1, group="blocked"), _qdoc(2, group="blocked"), _qdoc(3, group="class_pending"))
    plan = plan_of(calls=[("review_queue", '{"group": "blocked"}'), ("review_queue", '{"group": "class_pending"}')], nav=True)
    llm = FakeLLM({ChatPlan: [plan], ChatAnswerDraft: [draft_of("어느 화면으로 갈까요?")]})
    out = ChatService(registry, chat_settings(), llm, source, clock=lambda: NOW).ask(  # type: ignore[arg-type]
        c.ChatAskIn(question="오류 해결 필요 건이랑 클래스 지정 필요 건 보여줘"))
    assert out.navigate is None and out.outcome == "ambiguous"
    assert sorted(str(link.target.query) for link in out.links) == ["{'group': 'blocked'}", "{'group': 'class_pending'}"]
