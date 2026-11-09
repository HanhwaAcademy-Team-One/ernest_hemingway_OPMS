"""질문 한 건의 흐름을 LangGraph StateGraph로 둔다. 동작은 옮기기 전 ask()의 반복문과 같다.

    START → choose_area → plan ─(none)→ refuse → END
                            └→ execute ─(계획 거절, 횟수 남음)→ plan
                                       ├(계획 거절, 횟수 끝)→ give_up → END
                                       ├(사이트 모호·없음·충돌, 바깥 호출 실패)→ END
                                       ├(site_guide)→ guide_reply → END
                                       ├(site_action)→ card_reply → END
                                       ├(보관 주의·가격)→ code_answer → finish → END
                                       └(맞는 부품·사이트 조회·cypher)→ llm_answer → finish → END

LLM은 choose_area(영역), plan(세부 계획), llm_answer(답 문장)에서만 부른다. plan에는 선택한 영역의 상세 도구만 보낸다.
실행·판정·코드 문장은 graph_chat_server의 함수를 그대로 쓴다.
graph_chat_server가 이 모듈을 늦게 가져오므로(ask 안에서), 여기서는 모듈을 통째로 읽고 함수는 부를 때 찾는다.
테스트가 graph_chat_server의 함수를 바꿔 끼우면 그래프에도 그대로 적용된다.
"""

from __future__ import annotations

import logging
import time
from functools import lru_cache
from typing import Any, TypedDict

import httpx
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from neo4j.exceptions import ClientError, CypherSyntaxError

import graph_chat_server as srv
import site_guide
import site_links
import site_tools

log = logging.getLogger("graph_chat")

# 계획을 고쳐 다시 내게 하는 오류. 이 밖의 실행 오류는 다시 묻지 않고 바로 답한다
RETRYABLE = (srv.CypherRejected, srv.ToolRejected, site_guide.GuideRejected, site_tools.SiteToolRejected,
             CypherSyntaxError, ClientError)
TERMINAL = (site_tools.SiteConflict, site_tools.SiteNotFound, site_tools.SiteAmbiguous, httpx.HTTPError)
# route → 실행 뒤 노드. 여기 없는 route(find_mates·site·cypher)는 llm_answer로 간다
AFTER_EXECUTE = {"site_guide": "guide_reply", "site_action": "card_reply",
                 "storage_weather": "code_answer", "price_history": "code_answer", "purchase_compare": "code_answer"}


class ChatState(TypedDict, total=False):
    """한 질문 동안만 쓰는 상태. 체크포인터 없이 돌고 질문이 끝나면 버린다(앞 대화는 화면이 history로 보낸다)."""
    question: str
    history: list[srv.Turn]
    model: str
    started: float  # time.monotonic() 기준. 답의 seconds를 잰다
    area: srv.PlanArea | None  # 질문 영역. 재계획해도 다시 고르지 않는다
    attempt: int  # 지금까지 쓴 계획 수
    previous: str | None  # 거절된 계획(JSON). 다음 계획에 오류와 함께 보낸다
    error: str | None
    plan: srv.Plan | None
    result: dict[str, Any] | None  # execute 결과. 계획이 거절되면 None
    answer: str | None  # code_answer·llm_answer가 만든 답 문장
    out: srv.AskOut | None  # 화면에 돌려줄 최종 응답. 채워지면 끝
    card: Any  # site_action에서 만든 확인 카드(site_actions.Card). 응답에는 넣지 않고, 그래프가 끝난 뒤 카드 흐름을 시작한다


def make_out(state: ChatState, answer: str, plan: srv.Plan | None, **result: Any) -> srv.AskOut:
    """응답 조립. 옮기기 전 ask() 안의 out()과 같다."""
    defaults: dict[str, Any] = {"cypher": None, "params": None, "graph": None, "weather": None, "site": None,
                                "guide": None, "action_card": None, "rows": [],
                                "truncated": False, "virtual_terms": [], "virtual_scope": "none", "virtual_notice": None,
                                "result_parts": [], "result_refs": [],
                                "followup_parts": plan.part_nos if plan and plan.route != "none" else []}
    return srv.AskOut(answer=answer, model=state["model"], answerable=plan is not None and plan.route != "none",
                      route=plan.route if plan else "failed", reason=plan.reason if plan else (state.get("error") or ""),
                      attempts=state["attempt"], seconds=round(time.monotonic() - state["started"], 1),
                      **{**defaults, **result})


def tool_params(plan: srv.Plan) -> dict[str, Any]:
    return {"tool": plan.site_tool, "args": {a.key: a.value for a in plan.site_args}}


def site_failure_text(exc: Exception) -> str:
    """사이트 호출 실패 문장. 연결 실패와 사이트가 돌려준 오류(4xx·5xx)를 나눠 말한다."""
    if isinstance(exc, httpx.HTTPStatusError):
        return srv.SITE_ERROR_ANSWER.format(status=exc.response.status_code)
    return srv.SITE_DOWN_ANSWER.format(url=site_tools.SITE_API_URL)


def failure_out(state: ChatState, plan: srv.Plan, exc: Exception) -> srv.AskOut:
    """다시 계획해도 나아지지 않는 실행 오류의 답. 짐작해서 채우지 않고 사이트·바깥 호출이 말한 그대로 알린다."""
    if isinstance(exc, site_tools.SiteConflict):
        return make_out(state, f"사이트가 지금 상태로는 할 수 없다고 했습니다: {exc}", plan)
    if isinstance(exc, site_tools.SiteNotFound):
        return make_out(state, srv.SITE_NOT_FOUND_ANSWER.format(detail=exc), plan, params=tool_params(plan))
    if isinstance(exc, site_tools.SiteAmbiguous):
        # 여러 개가 걸리면 LLM이 하나를 고르게 두지 않고 사람에게 묻는다. 후보는 다음 질문의 앞 대화로 넘긴다
        refs = [d.get("review_no") or d["doc_no"] for d in exc.candidates]
        return make_out(state, str(exc), plan, params=tool_params(plan),
                        rows=[{"문서 번호": d["doc_no"], "검토 번호": d.get("review_no"), "파일": d["filename"], "상태": d["status"]}
                              for d in exc.candidates], result_refs=refs,
                        links=site_links.collect([site_links.review_link(d["review_no"], d["review_id"])
                                                  for d in exc.candidates if d.get("review_no") and d.get("review_id")]))
    # 날씨·사이트를 못 불렀으면 짐작해서 답하지 않는다
    log.warning("바깥 호출 실패(route=%s): %s", plan.route, exc)
    if plan.route == "site":
        return make_out(state, site_failure_text(exc), plan)
    return make_out(state, f"날씨 정보를 가져오지 못해 답하지 못했습니다({srv.weather_api.SOURCE} 연결 실패). "
                           "잠시 뒤 다시 물어봐 주세요.", plan)


# ── 노드: 바꾼 State 키만 돌려준다 ──

def choose_area_node(state: ChatState) -> dict[str, Any]:
    """상세 도구 설명을 보여 주기 전에 질문 영역만 고른다."""
    choice = srv.choose_area(state["question"], state["history"], state["model"])
    return {"area": choice.area}


def plan_node(state: ChatState) -> dict[str, Any]:
    """LLM이 계획을 쓴다. 앞 계획이 거절됐으면 그 계획과 오류를 함께 보낸다."""
    area = state["area"]
    if area is None:  # 그래프 모양이 바뀌어 choose_area를 지나지 않으면 조용히 전체 계획으로 가지 않는다
        raise RuntimeError("질문 영역이 정해지지 않았다")
    plan = srv.write_plan(area, state["question"], state["history"], state.get("previous"),
                          state.get("error"), state["model"])
    return {"attempt": state.get("attempt", 0) + 1, "plan": plan, "result": None}


def refuse_node(state: ChatState) -> dict[str, Any]:
    # 거절 문장에도 가상 클래스 이름이 나올 수 있어 가상 클래스 이름·코드는 늘 보낸다
    plan = state["plan"]
    return {"out": make_out(state, plan.reason, plan, virtual_terms=srv.virtual_terms(srv.get_driver(), []))}


def execute_node(state: ChatState) -> dict[str, Any]:
    """계획을 코드로 실행한다. 거절은 다음 계획의 재료로 남기고, 다시 해도 안 되는 오류는 바로 답을 만든다."""
    plan = state["plan"]
    try:
        return {"result": srv.execute(plan)}
    except RETRYABLE as exc:
        log.warning("계획 실패(%s회째, route=%s, cypher=%r, site=%s %s): %s", state["attempt"], plan.route, plan.cypher,
                    plan.site_tool, plan.site_args, exc)
        return {"previous": plan.model_dump_json(), "error": str(exc)}
    except TERMINAL as exc:
        return {"out": failure_out(state, plan, exc)}


def give_up_node(state: ChatState) -> dict[str, Any]:
    return {"out": make_out(state, "조회 계획을 만들지 못해 답하지 못했습니다. 질문을 바꿔 다시 물어봐 주세요.", None)}


def guide_reply_node(state: ChatState) -> dict[str, Any]:
    result = dict(state["result"])
    answer = result.pop("guide_answer")
    return {"out": make_out(state, answer, state["plan"], links=srv.guide_web_links(result["guide"]["pages"]), **result)}


def card_reply_node(state: ChatState) -> dict[str, Any]:
    """확인 카드 문장은 코드가 만든다(실행 가능 여부를 LLM이 말하지 않게). 실행은 사람이 버튼을 눌러 /execute로 한다."""
    plan, result = state["plan"], dict(state["result"])
    card = result.pop("card", None)
    view = result["action_card"]
    return {"card": card, "out": make_out(state, srv.action_card_answer(view), plan, result_refs=[view["review_no"]],
                                          links=srv.web_links(plan.route, None, None, [view["review_no"]], []), **result)}


def code_answer_node(state: ChatState) -> dict[str, Any]:
    """판정을 코드가 한 도구는 문장도 코드가 만든다. LLM 요약은 보관 주의 규칙을 빠뜨리곤 했다."""
    plan, result = state["plan"], dict(state["result"])
    rows = result["rows"]
    if plan.route == "storage_weather":
        # 보관 규칙 도구는 고정 쿼리라 0행이면 해당 규칙이 없는 것이다
        scope_parts = result.pop("scope_parts")
        answer = srv.storage_answer(result["weather"], rows) if rows else (
            srv.NO_STORAGE_RULE_ANSWER if scope_parts else srv.NO_SCOPE_PART_ANSWER)
    elif plan.route == "price_history":
        answer = srv.price_history_answer(rows)
    else:
        answer = srv.purchase_compare_answer(rows, plan.price_preference)
    return {"answer": answer, "result": result}


def llm_answer_node(state: ChatState) -> dict[str, Any]:
    """조회 결과를 LLM이 문장으로 푼다. 결과가 없으면 LLM에게 묻지 않는다. 없는 것을 설명하게 두면 지어낼 수 있다.
    0행은 '정말 없음'일 수도, '쿼리가 틀림'일 수도 있어 단정하지 않는다(X-NUT-003 질문에서 틀린 쿼리가 0행을 냈다)."""
    plan, result, question, model = state["plan"], state["result"], state["question"], state["model"]
    rows = result["rows"]
    if plan.route == "site":
        # 사이트 응답은 행이 없어도 요약(건수·상태)이 답이 될 수 있다
        facts = result["site"]["facts"]
        answer = srv.write_answer(question, plan.reason, rows, result["truncated"], model, facts) if rows or facts else \
            "사이트 API가 빈 결과를 돌려줬습니다."
    else:
        answer = srv.write_answer(question, plan.reason, rows, result["truncated"], model) if rows else srv.EMPTY_RESULT_ANSWER
    return {"answer": answer}


def finish_node(state: ChatState) -> dict[str, Any]:
    """결과 품번·검토 번호·가상 표시·화면 링크를 붙여 응답을 만든다."""
    plan, result = state["plan"], state["result"]
    rows = result["rows"]
    facts = (result.get("site") or {}).get("facts")
    driver = srv.get_driver()
    parts, refs = srv.result_parts(driver, plan.route, rows), srv.result_refs(rows, facts)
    terms = srv.virtual_terms(driver, rows)
    # 가상 부품(X-)은 사이트 온톨로지에 클래스가 없어 웹 상세 화면이 500으로 깨진다. 링크는 실제 부품에만 붙인다
    real_parts = [p for p in parts if p not in terms]
    return {"out": make_out(state, state["answer"], plan, virtual_terms=terms, result_parts=parts, result_refs=refs,
                            links=srv.web_links(plan.route, result.get("params"), result.get("site"), refs, real_parts),
                            **result)}


# ── 분기: State만 읽는 순수 함수 ──

def after_plan(state: ChatState) -> str:
    return "refuse" if state["plan"].route == "none" else "execute"


def after_execute(state: ChatState) -> str:
    if state.get("out") is not None:
        return END
    if state.get("result") is None:
        return "plan" if state["attempt"] < srv.MAX_CYPHER_ATTEMPTS else "give_up"
    return AFTER_EXECUTE.get(state["plan"].route, "llm_answer")


def build_graph() -> CompiledStateGraph:
    graph = StateGraph(ChatState)
    for name, node in (("choose_area", choose_area_node), ("plan", plan_node), ("refuse", refuse_node),
                       ("execute", execute_node), ("give_up", give_up_node),
                       ("guide_reply", guide_reply_node), ("card_reply", card_reply_node),
                       ("code_answer", code_answer_node), ("llm_answer", llm_answer_node), ("finish", finish_node)):
        graph.add_node(name, node)
    graph.add_edge(START, "choose_area")
    graph.add_edge("choose_area", "plan")
    graph.add_conditional_edges("plan", after_plan, ["refuse", "execute"])
    graph.add_conditional_edges("execute", after_execute,
                                ["plan", "give_up", "guide_reply", "card_reply", "code_answer", "llm_answer", END])
    for name in ("refuse", "give_up", "guide_reply", "card_reply", "finish"):
        graph.add_edge(name, END)
    graph.add_edge("code_answer", "finish")
    graph.add_edge("llm_answer", "finish")
    return graph.compile()


@lru_cache(maxsize=1)
def compiled() -> CompiledStateGraph:
    return build_graph()


def ask(question: str, history: list[srv.Turn], model: str) -> srv.AskOut:
    state: ChatState = {"question": question, "history": history, "model": model, "started": time.monotonic(),
                        "area": None, "attempt": 0, "previous": None, "error": None, "plan": None,
                        "result": None, "answer": None,
                        "out": None, "card": None}
    # LangSmith에서 질문 한 건이 graph_chat 아래 노드별로 묶여 보인다. LLM 호출의 stage 표시(trace_config)는 그대로다
    final = compiled().invoke(state, config={"run_name": "graph_chat", "tags": ["graph-chat", f"mode:{srv.MODE}"]})
    if final.get("card") is not None:
        # 버튼을 기다리는 카드 thread. 이 그래프의 노드 밖에서 시작해야 /execute가 이어 갈 수 있다(card_flow 설명)
        srv.card_flow().start(final["card"])
    return final["out"]
