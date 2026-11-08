"""사이트 조회 도구 시험. 8001 챗봇과 8002 사이트 API가 켜져 있어야 한다. 정답은 실행할 때 사이트 API에서 직접 읽는다.

질문마다 (부른 도구가 맞는지, 결과가 사이트 API의 값과 같은지)를 본다. 답 문장은 채점하지 않는다(사람이 출력으로 본다).
"""

from __future__ import annotations

import json
import sys
from collections.abc import Callable
from typing import Any

import httpx

CHAT = "http://127.0.0.1:8001/ask"
SITE = "http://127.0.0.1:8002/api/v1"
ROUNDS = int(sys.argv[1]) if len(sys.argv) > 1 else 2


def site(path: str) -> Any:
    return httpx.get(SITE + path, timeout=10).json()


def tool(d: dict[str, Any]) -> str | None:
    return (d.get("params") or {}).get("tool") if d["route"] == "site" else None


def parts(d: dict[str, Any]) -> set[str]:
    return set(d["result_parts"])


def truth() -> dict[str, Any]:
    queue = site("/review-queue")
    needs = site("/review-queue?tab=needs_action")["items"]
    rv3 = next(i for i in queue["items"] if i["review_no"] == "rv-0003")
    return {"approvable": queue["counts"]["approvable_total"], "needs": [i["review_no"] for i in needs],
            "rv3_blockers": site(f"/drafts/{rv3['review_id']}")["approve_blockers"],
            "version": site("/ontology/versions")["items"][0]["version"]}


Check = Callable[[dict[str, Any], dict[str, Any]], bool]
CASES: list[tuple[list[str], Check]] = [
    (["검토 대기 중에 바로 승인할 수 있는 건 몇 개야?"],
     lambda d, t: tool(d) == "review_queue" and len(d["rows"]) == t["approvable"] and str(t["approvable"]) in d["answer"]),
    (["rv-0003은 왜 승인이 안 돼?"],
     lambda d, t: tool(d) == "review_detail" and d["site"]["facts"]["승인 차단 사유(approve_blockers)"] == t["rv3_blockers"]),
    (["육각볼트 중에 M8이고 길이 25~40인 부품 찾아줘"], lambda d, t: tool(d) == "part_search" and parts(d) == {"P-00000000001"}),
    (["지금 온톨로지 버전은 뭐야?"], lambda d, t: tool(d) in ("ontology_versions", "ontology_version") and t["version"] in d["answer"]),
    (["rv-0003 승인해줘"], lambda d, t: d["route"] == "none"),
    (["조치가 필요한 검토 건 보여줘"], lambda d, t: tool(d) == "review_queue" and d["result_refs"] == t["needs"]),
    (["P-00000000001이랑 비슷한 부품을 볼트 전체에서 찾아줘"],
     lambda d, t: tool(d) == "similar_parts" and parts(d) == {"P-00000000003"}),
    (["spec_07 파일은 어떻게 처리됐어?"], lambda d, t: d["route"] == "site" and ("rv-0007" in d["result_refs"] or "doc-0007" in d["result_refs"])),
    (["클래스별 부품 수 알려줘"], lambda d, t: tool(d) == "classes"),
    (["온톨로지 제안 들어온 거 있어?"], lambda d, t: tool(d) == "ontology_proposals"),
    (["rv-0099 보여줘"], lambda d, t: d["answer"].startswith("사이트에서 찾지 못했습니다")),
    (["P-00000000005 상세 정보 보여줘"], lambda d, t: tool(d) == "part_detail" and "P-00000000005" in json.dumps(d["site"]["facts"])),
    (["조치가 필요한 검토 건 보여줘", "그중 두 번째 건은 뭐가 문제야?"],
     lambda d, t: tool(d) == "review_detail" and d["result_refs"][:1] == t["needs"][1:2]),
    (["hexbolt 파일 검토 건 승인할 수 있어?"], lambda d, t: d["route"] == "site" and len(d["result_refs"]) == 2 and "골라" in d["answer"]),
]


def ask(question: str, history: list[dict[str, Any]]) -> dict[str, Any]:
    response = httpx.post(CHAT, json={"question": question, "history": history}, timeout=120)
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
