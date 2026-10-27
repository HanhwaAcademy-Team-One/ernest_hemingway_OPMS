"""MCP 서버(stdio)의 도구를 LangChain 도구로 감싼다.

langchain-mcp-adapters 0.3.x는 mcp 1.x 전용이고 docling-mcp 3.x는 mcp 2.x를 요구해서
mcp 2.x 클라이언트로 직접 감쌌다. 호출마다 지연·출력 길이를 trace에 남긴다.

[처음 보는 사람을 위한 설명]
흐름: MCP 서버 프로그램을 자식 프로세스로 실행(stdio_client) → 연결 초기화(initialize) →
도구 목록 받기(list_tools) → 각 도구를 LangChain 도구로 포장 → 에이전트가 부르면 call_tool로 서버에 요청.

- StdioServerParameters: 서버를 어떤 명령으로 실행할지(command, args, 환경변수, 작업 폴더).
- async/await: 서버 응답을 기다리는 동안 프로그램이 멈추지 않게 하는 비동기 문법. MCP 라이브러리가
  비동기 전용이라 이 파일의 함수도 비동기다.
- @asynccontextmanager: "async with mcp_tools(...) as (...)"로 쓸 수 있게 해 준다. yield 앞에서 서버를
  띄우고, with 블록이 끝나면 yield 뒤(여기서는 async with들이 닫히며)에서 서버가 정리된다.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import time
from contextlib import asynccontextmanager
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

TOOL_OUTPUT_LIMIT = 8000  # LLM에게 보여 줄 도구 출력 최대 글자 수(토큰 절약)
MCP_LOG = Path(__file__).resolve().parent.parent / ".cache" / "mcp_server.log"


# 현재 가상환경(.venv)에 설치된 실행 파일 경로를 찾는다. 없으면 PATH에서 찾는다. (Windows는 .exe)
def _venv_script(name: str) -> str:
    exe = Path(sys.executable).parent / (name + (".exe" if os.name == "nt" else ""))
    return str(exe) if exe.exists() else (shutil.which(name) or name)


# Docling 공식 MCP 서버 실행 설정. "conversion"(변환)·"manipulation"(조회) 도구 묶음만 켜고,
# 변환은 원격 서비스가 아니라 이 컴퓨터에서(local) 하게 한다.
def docling_mcp_params() -> StdioServerParameters:
    return StdioServerParameters(
        command=_venv_script("docling-mcp-server"),
        args=["--transport", "stdio", "conversion", "manipulation"],
        env={**os.environ, "DOCLING_MCP_CONVERSION_MODE": "local"},
    )


# 자체 MCP 서버(extractor/mcp_server.py) 실행 설정. 같은 파이썬으로 "-m extractor.mcp_server <문서>"를 실행한다.
# PYTHONIOENCODING=utf-8: Windows 콘솔 기본 인코딩 때문에 한글이 깨지지 않게 한다.
def product_mcp_params(path: str | Path, use_cache: bool = True) -> StdioServerParameters:
    from .agent_tools import CACHE_ENV

    root = Path(__file__).resolve().parent.parent
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", CACHE_ENV: "1" if use_cache else "0"}
    return StdioServerParameters(command=sys.executable, args=["-m", "extractor.mcp_server", str(Path(path).resolve())],
                                 env=env, cwd=str(root))


# MCP 도구 결과를 문자열 하나로 바꾼다. 구조화된 결과(JSON)가 있으면 그것을, 없으면 텍스트 조각들을 쓴다.
def _result_text(res) -> str:
    if res.structured_content:
        text = json.dumps(res.structured_content, ensure_ascii=False)
    else:
        text = "\n".join(getattr(c, "text", str(c)) for c in res.content)
    return ("ERROR: " if res.is_error else "") + text


@asynccontextmanager
async def mcp_tools(params: StdioServerParameters, trace: list[dict]):
    from langchain_core.tools import StructuredTool

    t0 = time.perf_counter()
    MCP_LOG.parent.mkdir(parents=True, exist_ok=True)
    errlog = MCP_LOG.open("a", encoding="utf-8")  # 서버 로그가 콘솔을 덮지 않게 파일로 보낸다.
    async with stdio_client(params, errlog=errlog) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            listed = (await session.list_tools()).tools
            startup_ms = int((time.perf_counter() - t0) * 1000)

            # MCP 도구 하나를 LangChain 도구로 포장한다. 이름·설명·인자 스키마는 서버가 준 것을 그대로 쓰고,
            # 실행(coroutine)은 서버에 call_tool을 보내는 함수로 연결한다.
            # make()로 한 번 감싸는 이유: 반복문 안에서 바로 함수를 만들면 모든 함수가 마지막 tool을 가리키게 된다.
            def make(tool):
                async def call(**kwargs):
                    t = time.perf_counter()
                    try:
                        text = _result_text(await session.call_tool(tool.name, kwargs))
                    except Exception as e:
                        text = f"ERROR: {type(e).__name__}: {e}"
                    # output_full은 나중에 근거 검증(agent.validate_agent_result)에서 원문 대신 쓴다.
                    trace.append({"tool": tool.name, "args": kwargs, "output_chars": len(text),
                                  "ms": int((time.perf_counter() - t) * 1000), "output_preview": text[:300],
                                  "output_full": text[:20000], "via": "mcp"})
                    return text[:TOOL_OUTPUT_LIMIT]

                return StructuredTool(name=tool.name, description=tool.description or tool.name,
                                      args_schema=tool.input_schema, coroutine=call)

            yield [make(t) for t in listed], startup_ms
