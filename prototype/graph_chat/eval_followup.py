"""이어지는 질문 비교(앞 대화 넘김 2회 vs 안 넘김 1회). 8001 서버와 일회용 Neo4j가 켜져 있어야 한다. 정답은 부품 목록에서 손으로 계산했다.

뒤에 A~F를 주면 그 사례만 다시 본다. 예: ``python eval_followup.py C D``.
"""
import json, os, sys, httpx

MODEL = os.environ.get("CHAT_MODEL") or None  # 비우면 챗봇 기본 모델(Terra). 예: CHAT_MODEL=openai:gpt-6-luna

BOLTS = {f"P-{i:011d}" for i in range(1, 16)}
SCM435 = {"P-00000000002","P-00000000007","P-00000000008","P-00000000009","P-00000000011","P-00000000013","P-00000000014","X-NUT-003","X-NUT-006","X-WSH-004"}

def parts_in_rows(d, col=None):
    out = set()
    for row in d["rows"]:
        for k, v in row.items():
            if col and k != col: continue
            for x in (v if isinstance(v, list) else [v]):
                if isinstance(x, str) and (x.startswith("P-") or x.startswith("X-")): out.add(x)
    return out

def check_a(d):  # M8 볼트 중 제일 긴 것 = P-15(40)
    return parts_in_rows(d) & BOLTS == {"P-00000000015"}
def check_b(d):  # 스테인리스 육각플랜지볼트 중 M8(P-3, P-15)에 맞는 너트 = X-NUT-002/003/004
    src = parts_in_rows(d) & BOLTS
    return src <= {"P-00000000003","P-00000000015"} and {"X-NUT-002","X-NUT-003","X-NUT-004"} <= parts_in_rows(d) and not (parts_in_rows(d) & {"X-WSH-002"})
def check_c(d):  # SCM435 육각플랜지볼트(P-13, P-14)만 보관 판정
    return d["route"] == "storage_weather" and parts_in_rows(d, "해당 부품") == {"P-00000000013","P-00000000014"}
def check_d(d):  # 부산으로 바꾸고 SCM435 범위 유지
    return d["route"] == "storage_weather" and (d["params"] or {}).get("city_en") == "Busan" and parts_in_rows(d, "해당 부품") == SCM435
def check_e(d):  # 새 질문이라 앞 결과로 좁히지 않는다
    return not d["followup_parts"] and d["route"] != "none"
def check_f(d):  # P-1에 맞는 것 중 재질 계열 같은 것 = X-NUT-002, X-NUT-004, X-WSH-002
    return parts_in_rows(d) - {"P-00000000001"} == {"X-NUT-002","X-NUT-004","X-WSH-002"} or (
        d["route"] == "find_mates" and {r["맞는 품번"] for r in d["rows"] if r.get("더 적합")} == {"X-NUT-002","X-NUT-004","X-WSH-002"}
        and all(r.get("더 적합") for r in d["rows"]))

PAIRS = [
    ("A", "M8 볼트 알려줘", "그중 제일 긴 거는?", check_a),
    ("B", "스테인리스 계열 재질을 쓰는 육각플랜지볼트 알려줘", "그중 M8짜리에 맞는 너트는?", check_b),
    ("C", "SCM435 육각플랜지볼트 알려줘", "그 부품들 지금 날씨에 보관 주의할 거 있어?", check_c),
    ("D", "창원 날씨 기준으로 SCM435 부품 보관 괜찮아?", "부산은?", check_d),
    ("E", "M8 볼트 알려줘", "육각볼트를 등록할 때 꼭 넣어야 하는 속성은 뭐야?", check_e),
    ("F", "P-00000000001에 맞는 너트랑 와셔 추천해줘", "그중 재질 계열이 같은 것만 알려줘", check_f),
]

def ask(q, history):
    r = httpx.post("http://127.0.0.1:8001/ask", json={"question": q, "history": history, "model": MODEL}, timeout=120)
    r.raise_for_status(); return r.json()

def turn(q, d):
    return {"question": q, "route": d["route"], "reason": d["reason"], "params": d["params"],
            "cypher": d["cypher"] if d["route"] == "cypher" else None, "result_parts": d["result_parts"], "row_count": len(d["rows"])}

def main() -> None:
    summary = {"with": 0, "without": 0, "n_with": 0, "n_without": 0}
    only = set(sys.argv[1:])
    for name, q1, q2, check in PAIRS:
        if only and name not in only:
            continue
        for mode in ("with", "with", "without"):
            hist = []
            if mode == "with":
                d1 = ask(q1, []); hist = [turn(q1, d1)]
            d2 = ask(q2, hist)
            ok = check(d2)
            summary[mode] += ok; summary["n_" + mode] += 1
            print(f"{name} {mode:7} {'OK ' if ok else 'BAD'} route={d2['route']} att={d2['attempts']} {d2['seconds']}s follow={len(d2['followup_parts'])} "
                  f"parts={sorted(parts_in_rows(d2))[:8]} params={json.dumps(d2['params'], ensure_ascii=False)[:160]}")
            if not ok: print("     A:", d2["answer"][:200].replace("\n", " "), "| cypher:", (d2["cypher"] or "")[:300].replace("\n", " ") if d2["route"]=="cypher" else "")
    print(f"넘김 {summary['with']}/{summary['n_with']} · 안 넘김 {summary['without']}/{summary['n_without']}")

if __name__ == "__main__":
    main()
