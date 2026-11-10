"""화면(index.html)이 부르는 챗봇 API를 실제 서버에 하나씩 불러 본다. 가짜 응답을 쓰는 jsdom 확인이 놓친 오류를 잡으려고 둔다.

사용: python check_endpoints.py [--upload]
8001 챗봇과 8002 사이트 API(일회용 DB)가 켜져 있어야 한다. 기능을 붙일 때마다 eval과 함께 돌린다.
- LLM 질문 3개(사이트 안내·사이트 조회·카드 만들기, Terra 약 $0.005). 서버를 막 다시 띄웠으면 약 $0.015.
- 쓰기: 중복 다시 확인 카드 1건 실행(일회용 DB의 검토 회차가 하나 오른다).
- --upload를 주면 업로드도 실제로 실행한다(사이트 파이프라인이 Luna를 불러 약 $0.001, 검토 건이 하나 생긴다).
  주지 않으면 업로드 카드만 만들고 실행하지 않는다(카드는 15분 뒤 사라진다).
"""

from __future__ import annotations

import sys
import time
from typing import Any, Callable
from urllib.parse import urlencode

import httpx

CHAT = "http://127.0.0.1:8001"
SITE = "http://127.0.0.1:8002/api/v1"
RECHECK_QUESTION = "rv-0005 다시 검사해줘"
UPLOAD_NAME = "endpoint_check.md"
UPLOAD_BODY = "# 육각볼트 M8x30\n\n- 나사 지름: M8\n- 길이: 30 mm\n- 재질: SUS304\n- 강도 등급: A2-70\n".encode()
REVIEWER = "API 점검"

results: list[tuple[bool, str, str]] = []


def check(name: str, run: Callable[[], tuple[bool, str]]) -> None:
    try:
        ok, detail = run()
    except Exception as exc:  # 점검 도구라 어떤 실패든 한 줄로 적고 다음으로 간다
        ok, detail = False, f"{type(exc).__name__}: {exc}"
    results.append((ok, name, detail))
    print("OK " if ok else "BAD", name, "|", detail[:160].replace("\n", " "))


def wait_done(c: httpx.Client, out: dict[str, Any]) -> dict[str, Any]:
    for _ in range(60):
        if not out.get("pending"):
            return out
        time.sleep(3)
        out = c.get(out["recheck"]).json()
    return out


def main() -> int:
    upload = "--upload" in sys.argv[1:]
    c = httpx.Client(base_url=CHAT, timeout=240)
    state: dict[str, Any] = {}

    def page() -> tuple[bool, str]:
        r = c.get("/")
        return r.status_code == 200 and "<html" in r.text.lower(), f"HTTP {r.status_code}"

    def status() -> tuple[bool, str]:
        r = c.get("/status")
        body = r.json()
        return r.status_code == 200 and bool(body.get("model")) and bool(body.get("models")), f"HTTP {r.status_code} 모델 {body.get('model')}"

    def ask(question: str, route: str) -> Callable[[], tuple[bool, str]]:
        def run() -> tuple[bool, str]:
            r = c.post("/ask", json={"question": question})
            body = r.json()
            state[route] = body
            ok = r.status_code == 200 and body.get("route") == route and bool(body.get("answer"))
            return ok, f"HTTP {r.status_code} route={body.get('route')} | {body.get('answer', '')}"
        return run

    def unknown_model() -> tuple[bool, str]:
        r = c.post("/ask", json={"question": "M8 볼트", "model": "openai:not-in-list"})
        return r.status_code == 422, f"HTTP {r.status_code}(422여야 함, LLM을 부르지 않는다)"

    def execute_card() -> tuple[bool, str]:
        card = (state.get("site_action") or {}).get("action_card") or {}
        if not card.get("card_id"):
            return False, f"카드에 실행 버튼이 없다: {card.get('reasons')}"
        out = c.post("/execute", json={"card_id": card["card_id"], "reviewer": REVIEWER}).json()
        state["card_id"], state["executed"] = card["card_id"], out
        return out.get("ok") is True, out.get("text", "")

    def execute_again() -> tuple[bool, str]:
        out = c.post("/execute", json={"card_id": state["card_id"], "reviewer": REVIEWER}).json()
        return out.get("ok") is False and "이미 실행한 카드" in out.get("text", ""), out.get("text", "")

    def execute_status() -> tuple[bool, str]:
        view = state["executed"].get("view") or {}
        query = urlencode({"action": state["executed"]["action"], "review_no": state["executed"]["review_no"]})
        r = c.get(f"/execute/{view['action_id']}?{query}")
        return r.status_code == 200 and r.json().get("ok") is True, f"HTTP {r.status_code} | {r.json().get('text', '')}"

    def upload_card() -> tuple[bool, str]:
        r = c.post("/upload-card", files={"file": (UPLOAD_NAME, UPLOAD_BODY)})
        body = r.json()
        state["upload_card"] = (body.get("action_card") or {}).get("card_id")
        return r.status_code == 200 and bool(state["upload_card"]), f"HTTP {r.status_code} | {body.get('answer', '')}"

    def upload_run() -> tuple[bool, str]:
        out = wait_done(c, c.post("/execute", json={"card_id": state["upload_card"], "reviewer": ""}).json())
        state["doc_id"] = (out.get("view") or {}).get("doc_id")
        return out.get("ok") is True and not out.get("pending"), out.get("text", "")

    def upload_status() -> tuple[bool, str]:
        doc_id = state.get("doc_id") or httpx.get(f"{SITE}/documents", timeout=30).json()["items"][0]["doc_id"]
        r = c.get(f"/upload-status/{doc_id}")
        return r.status_code == 200 and bool(r.json().get("text")), f"HTTP {r.status_code} | {r.json().get('text', '')}"

    check("GET / 화면", page)
    check("GET /status", status)
    check("POST /ask 모델 목록 밖 거절", unknown_model)
    check("POST /ask 사이트 안내", ask("파일은 어떻게 올려?", "site_guide"))
    check("POST /ask 사이트 조회", ask("검토 대기 중에 승인할 수 있는 건 몇 개야?", "site"))
    check("POST /ask 확인 카드", ask(RECHECK_QUESTION, "site_action"))
    check("POST /execute 카드 실행", execute_card)
    check("POST /execute 같은 카드 다시(막혀야 함)", execute_again)
    check("GET /execute/{action_id} 결과 다시 확인", execute_status)
    check("POST /upload-card 업로드 카드", upload_card)
    if upload:
        check("POST /execute 업로드 실행", upload_run)
    check("GET /upload-status/{doc_id}", upload_status)
    bad = [name for ok, name, _ in results if not ok]
    print(f"\n{len(results) - len(bad)}/{len(results)} 통과" + (f" — 실패: {', '.join(bad)}" if bad else ""))
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
