"""같은 확인 카드에 실행 요청을 동시에 여러 번 보내 한 번만 실행되는지 확인한다. 쓰기가 일어나므로 일회용 DB(8002)에서만 쓴다.

사용: python check_double_click.py "<카드를 만드는 질문>" [동시 요청 수, 기본 2]
화면은 버튼을 누르면 끄지만, 서버(card_flow)도 잠금으로 한 번만 실행하는지 본다. 8001 챗봇과 8002 사이트 API가 켜져 있어야 한다.
"""

from __future__ import annotations

import sys
import threading
from typing import Any

import httpx

CHAT = "http://127.0.0.1:8001"
USED = "이미 실행한 카드입니다"


def main() -> int:
    question, count = sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 2
    card = httpx.post(f"{CHAT}/ask", json={"question": question}, timeout=120).json().get("action_card") or {}
    if not card.get("card_id"):
        print("실행할 수 있는 카드가 없다:", card.get("reasons"))
        return 1
    start = threading.Barrier(count)
    results: list[dict[str, Any]] = []

    def click() -> None:
        start.wait()  # 모든 요청을 한꺼번에 보낸다
        response = httpx.post(f"{CHAT}/execute", json={"card_id": card["card_id"], "reviewer": "동시 클릭 확인"}, timeout=120)
        results.append(response.json())

    threads = [threading.Thread(target=click) for _ in range(count)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    ran = [r for r in results if r["ok"]]
    blocked = [r for r in results if not r["ok"] and USED in r["text"]]
    for r in results:
        print("ok" if r["ok"] else "막힘", "|", r["text"].splitlines()[0])
    print(f"동시 {count}회: 실행 {len(ran)}회, '{USED}' {len(blocked)}회")
    return 0 if len(ran) == 1 and len(blocked) == count - 1 else 1


if __name__ == "__main__":
    raise SystemExit(main())
