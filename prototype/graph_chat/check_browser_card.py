"""실제 Chrome(헤드리스)에서 확인 카드를 만들고 실행 버튼을 눌러 결과를 확인한다. 쓰기가 일어나므로 일회용 DB(8002)에서만 쓴다.

사용: python check_browser_card.py "<카드를 만드는 질문>" <스크린샷 경로> [<Chrome 프로필 폴더>]
8001 챗봇과 8002 사이트 API가 켜져 있어야 한다. Chrome 개발자 도구 프로토콜(websockets)로 조작하고, 결과 문장과 카드 상태를 출력한다.
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
from typing import Any

import websockets

CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
PORT = int(os.environ.get("CDP_PORT", "9334"))
BASE = "http://127.0.0.1:8001/"
REVIEWER = "브라우저 확인"
CARD_READY = "document.querySelector('.action-card .action-row button.btn')?.textContent ?? ''"
RESULT = "document.querySelector('.action-card .action-result')?.textContent ?? ''"


def page_socket() -> str:
    for _ in range(50):
        try:
            pages = json.load(urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json"))
            return next(p["webSocketDebuggerUrl"] for p in pages if p["type"] == "page")
        except Exception:
            time.sleep(0.2)
    raise SystemExit("Chrome 개발자 도구에 연결하지 못했다")


async def run(question: str, shot: str) -> int:
    async with websockets.connect(page_socket(), max_size=50_000_000) as ws:
        seq = 0

        async def call(method: str, **params: Any) -> dict[str, Any]:
            nonlocal seq
            seq += 1
            await ws.send(json.dumps({"id": seq, "method": method, "params": params}))
            while True:
                msg = json.loads(await ws.recv())
                if msg.get("id") == seq:
                    return msg.get("result", {})

        async def js(expr: str) -> Any:
            return (await call("Runtime.evaluate", expression=expr, returnByValue=True, awaitPromise=True)).get("result", {}).get("value")

        async def wait(expr: str, seconds: float) -> Any:
            for _ in range(int(seconds * 2)):
                value = await js(expr)
                if value:
                    return value
                await asyncio.sleep(0.5)
            return None

        await call("Emulation.setDeviceMetricsOverride", width=1280, height=1400, deviceScaleFactor=1, mobile=False)
        await call("Page.navigate", url=BASE + "?q=" + urllib.parse.quote(question))
        label = await wait(CARD_READY, 120)
        if not label or "실행" not in label:
            print("카드 버튼이 없다:", await js("document.querySelector('.bot-head ~ *')?.textContent ?? document.body.innerText.slice(-400)"))
            return 1
        print("카드 버튼:", label)
        # 검토자 칸은 사람이 입력하듯 값을 넣고 input 이벤트를 보낸다
        await js(f"(() => {{ const i = document.querySelector('#reviewer'); i.value = {json.dumps(REVIEWER)};"
                 " i.dispatchEvent(new Event('input', {bubbles: true})); i.dispatchEvent(new Event('change', {bubbles: true})); })()")
        await js("document.querySelector('.action-card .action-row button.btn').click()")
        text = await wait(f"(() => {{ const t = {RESULT}; return t && t !== '실행 중…' ? t : ''; }})()", 120)
        state = await js("document.querySelector('.action-card').className")
        disabled = await js("document.querySelector('.action-card .action-row button.btn').disabled")
        await asyncio.sleep(0.5)
        data = await call("Page.captureScreenshot", format="png", captureBeyondViewport=True)
        with open(shot, "wb") as f:
            f.write(base64.b64decode(data["data"]))
        print("결과:", text)
        print("카드 상태:", state, "| 실행 버튼 꺼짐:", disabled, "| 스크린샷:", shot)
        return 0 if text and "done" in (state or "") and disabled else 1


def main() -> int:
    question, shot = sys.argv[1], sys.argv[2]
    profile = sys.argv[3] if len(sys.argv) > 3 else tempfile.mkdtemp(prefix="graphchat-chrome-")
    chrome = subprocess.Popen([CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars", f"--remote-debugging-port={PORT}",
                               f"--user-data-dir={profile}", "about:blank"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        return asyncio.run(run(question, shot))
    finally:
        chrome.terminate()


if __name__ == "__main__":
    raise SystemExit(main())
