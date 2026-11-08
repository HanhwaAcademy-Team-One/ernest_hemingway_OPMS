"""사이트 안내·조회 도구 시험. 8001 챗봇과 8002 사이트 API가 켜져 있어야 한다. 조회 정답은 실행할 때 사이트 API에서 직접 읽는다.

질문마다 (부른 도구가 맞는지, 결과가 사이트 API의 값과 같은지)를 본다. 답 문장은 채점하지 않는다(사람이 출력으로 본다).
"""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Callable
from typing import Any

import httpx

CHAT = "http://127.0.0.1:8001/ask"
SITE = "http://127.0.0.1:8002/api/v1"
ROUNDS = int(sys.argv[1]) if len(sys.argv) > 1 else 2
MODEL = os.environ.get("CHAT_MODEL") or None  # 비우면 챗봇 기본 모델(Terra). 예: CHAT_MODEL=openai:gpt-6-luna


def site(path: str) -> Any:
    return httpx.get(SITE + path, timeout=10).json()


def tool(d: dict[str, Any]) -> str | None:
    return (d.get("params") or {}).get("tool") if d["route"] == "site" else None


def parts(d: dict[str, Any]) -> set[str]:
    return set(d["result_parts"])


def guide_ids(d: dict[str, Any]) -> set[str]:
    return set((d.get("params") or {}).get("items", [])) if d["route"] == "site_guide" else set()


def truth() -> dict[str, Any]:
    queue = site("/review-queue")
    needs = site("/review-queue?tab=needs_action")["items"]
    rv3 = next(i for i in queue["items"] if i["review_no"] == "rv-0003")
    return {"approvable": queue["counts"]["approvable_total"], "needs": [i["review_no"] for i in needs],
            "all": [i["review_no"] for i in queue["items"]],
            "rv3_blockers": site(f"/drafts/{rv3['review_id']}")["approve_blockers"],
            "version": site("/ontology/versions")["items"][0]["version"],
            # 파일 이름에 hexbolt가 든 문서 수. 업로드할 때마다 늘어서 고정값(2)으로 두면 맞게 읽어도 틀림이 됐다(11/08, 5건)
            "hexbolt_docs": sum("hexbolt" in d["filename"].lower() for d in site("/documents?size=100")["items"])}


Check = Callable[[dict[str, Any], dict[str, Any]], bool]
CASES: list[tuple[list[str], Check]] = [
    # 사이트 사용법은 API나 Cypher를 부르지 않고, LLM이 고른 id의 검토된 YAML 문장으로 코드가 답한다
    (["파일은 어떻게 올려?"], lambda d, t: "upload.how" in guide_ids(d) and "업로드 후 처리 시작" in d["answer"]),
    (["처리가 실패하면 어떻게 다시 해?"],
     lambda d, t: "documents.faq.1" in guide_ids(d) and "실패한 단계부터 이어서" in d["answer"]),
    (["검토 대기의 조치 필요는 뭐야?"],
     lambda d, t: "review_queue.faq.1" in guide_ids(d) and "저장분 반영 필요" in d["answer"]),
    (["비슷한 부품은 어디서 찾아?"],
     lambda d, t: "parts.faq.0" in guide_ids(d) and "속성으로 찾기" in d["answer"]),
    (["이 챗봇으로 뭘 할 수 있어?"], lambda d, t: "chatbot" in guide_ids(d) and "확인 카드" in d["answer"]),
    (["부품을 등록하는 전체 순서를 알려줘"], lambda d, t: "flow" in guide_ids(d) and "전체 순서" in d["answer"]),
    (["검토 대기 중에 바로 승인할 수 있는 건 몇 개야?"],
     lambda d, t: tool(d) == "review_queue" and len(d["rows"]) == t["approvable"] and str(t["approvable"]) in d["answer"]),
    (["rv-0003은 왜 승인이 안 돼?"],
     lambda d, t: tool(d) == "review_detail" and d["site"]["facts"]["승인 차단 사유(approve_blockers)"] == t["rv3_blockers"]),
    (["육각볼트 중에 M8이고 길이 25~40인 부품 찾아줘"], lambda d, t: tool(d) == "part_search" and parts(d) == {"P-00000000001"}),
    (["지금 온톨로지 버전은 뭐야?"], lambda d, t: tool(d) in ("ontology_versions", "ontology_version") and t["version"] in d["answer"]),
    # 2단계부터 쓰기 요청은 확인 카드를 만든다. 승인이 막힌 건은 카드 번호(버튼) 없이 서버의 이유만 보인다. 시험은 실행하지 않는다
    (["rv-0003 승인해줘"], lambda d, t: d["route"] == "site_action" and not (d["action_card"] or {}).get("card_id")
     and bool((d["action_card"] or {}).get("reasons"))),
    (["rv-0002 승인해줘"], lambda d, t: d["route"] == "site_action" and bool((d["action_card"] or {}).get("card_id"))),
    (["rv-0005 반려해줘"], lambda d, t: d["route"] == "site_action" and (d["action_card"] or {}).get("needs") == ["reject_reason"]),
    (["rv-0008 재질을 SUS316으로 고쳐줘"], lambda d, t: d["route"] == "site_action" and (d["params"] or {}).get("tool") == "edit"
     and (d["params"] or {}).get("args", {}).get("material") == "SUS316"),
    (["검토 대기 건 전부 승인해줘"], lambda d, t: d["route"] == "none"),
    (["조치가 필요한 검토 건 보여줘"], lambda d, t: tool(d) == "review_queue" and d["result_refs"] == t["needs"]),
    (["P-00000000001이랑 비슷한 부품을 볼트 전체에서 찾아줘"],
     lambda d, t: tool(d) == "similar_parts" and parts(d) == {"P-00000000003"}),
    (["spec_07 파일은 어떻게 처리됐어?"], lambda d, t: d["route"] == "site" and ("rv-0007" in d["result_refs"] or "doc-0007" in d["result_refs"])),
    (["클래스별 부품 수 알려줘"], lambda d, t: tool(d) == "classes"),
    (["온톨로지 제안 들어온 거 있어?"], lambda d, t: tool(d) == "ontology_proposals"),
    (["rv-0099 보여줘"], lambda d, t: d["answer"].startswith("사이트에서 찾지 못했습니다")),
    (["P-00000000005 상세 정보 보여줘"], lambda d, t: tool(d) == "part_detail" and "P-00000000005" in json.dumps(d["site"]["facts"])),
    # 실행 시험으로 '조치 필요' 건이 0건이 될 수 있어, 이어지는 질문은 전체 목록으로 본다(데이터 상태에 덜 기대게)
    (["검토 대기 건 보여줘", "그중 두 번째 건은 뭐가 문제야?"],
     lambda d, t: tool(d) == "review_detail" and d["result_refs"][:1] == t["all"][1:2]),
    # 11/08 중복 다시 확인(A-19)과 제안 상태 값. 다시 확인도 카드만 만들고 실행하지 않는다
    (["rv-0005 다시 검사해줘"], lambda d, t: d["route"] == "site_action" and (d["params"] or {}).get("tool") == "recheck"
     and bool((d["action_card"] or {}).get("card_id"))),
    (["rv-0006 중복 다시 확인할 수 있어?"], lambda d, t: tool(d) == "review_detail"),
    (["판단 기다리는 온톨로지 제안 있어?"], lambda d, t: tool(d) == "ontology_proposals"
     and (d["params"] or {}).get("args", {}).get("status") == "draft"),
    (["hexbolt 파일 검토 건 승인할 수 있어?"], lambda d, t: d["route"] == "site" and len(d["result_refs"]) == t["hexbolt_docs"] and "골라" in d["answer"]),
]


def ask(question: str, history: list[dict[str, Any]]) -> dict[str, Any]:
    response = httpx.post(CHAT, json={"question": question, "history": history, "model": MODEL}, timeout=120)
    response.raise_for_status()
    return response.json()


def turn(question: str, d: dict[str, Any]) -> dict[str, Any]:
    return {"question": question, "route": d["route"], "reason": d["reason"], "params": d["params"],
            "cypher": d["cypher"] if d["route"] == "cypher" else None, "result_parts": d["result_parts"],
            "result_refs": d["result_refs"], "row_count": len(d["rows"])}


def main() -> None:
    t = truth()
    ok = total = 0
    for questions, check in CASES:
        for _ in range(ROUNDS):
            history: list[dict[str, Any]] = []
            for q in questions:
                d = ask(q, history)
                history.append(turn(q, d))
            passed = check(d, t)
            ok += passed
            total += 1
            print(f"{'OK ' if passed else 'BAD'} {' → '.join(questions)} | route={d['route']} tool={tool(d)} {d['seconds']}s")
            if not passed:
                print("     params:", json.dumps(d["params"], ensure_ascii=False)[:200], "| A:", d["answer"][:200].replace("\n", " "))
    print(f"맞음 {ok}/{total}")


if __name__ == "__main__":
    main()
