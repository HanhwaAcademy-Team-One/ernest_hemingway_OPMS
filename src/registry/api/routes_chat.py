"""A-38 챗봇 질문(KAN-110, PRD-chatbot 9절). 읽기 전용 보조 챗봇의 유일한 경로다.

라우트에는 규칙을 넣지 않는다. ApiServices.chat(ChatService)과 chat_executor(전용 스레드 풀)를 부르고 계약 모델로 응답만 한다.
- 정상: 200 ChatAskOut
- chat이 없거나(꺼짐·미조립) 실행기가 닫혔다: 503 CHAT_DISABLED
- 실행기 대기열이 가득 참: 429 CHAT_BUSY + Retry-After
- 질문당 제한 시간 초과: 200 ChatAskOut(outcome="error"). 본문은 서비스가 만든다(ChatService.timeout_out)
- 입력 검증 실패 422 INVALID_REQUEST, 본문 상한 초과 413 REQUEST_TOO_LARGE는 기존 FastAPI·미들웨어가 한다
async def라 요청 스레드(이벤트 루프)를 붙잡지 않고 기다린다. 질문 처리는 실행기의 스레드에서 돈다(체크포인터를 읽지 않는다).
"""

from __future__ import annotations

from functools import partial
from typing import Annotated

from fastapi import APIRouter, Depends

from registry.api.deps import ApiServices, services
from registry.api.errors import ERROR_RESPONSES, chat_busy, chat_disabled
from registry.chat.errors import ChatBusy, ChatDisabled, ChatTimeout
from registry.contracts import ChatAskIn, ChatAskOut

router = APIRouter(tags=["chat"], responses=ERROR_RESPONSES)
Services = Annotated[ApiServices, Depends(services)]


@router.post("/chat/ask", response_model=ChatAskOut, summary="A-38 챗봇 질문")
async def ask_chat(svc: Services, body: ChatAskIn) -> ChatAskOut:
    chat, executor = svc.chat, svc.chat_executor
    if chat is None or executor is None:
        raise chat_disabled()
    try:
        return await executor.run_async(partial(chat.ask, body))
    except ChatDisabled as exc:
        raise chat_disabled() from exc
    except ChatBusy as exc:
        raise chat_busy(executor.retry_after_seconds) from exc
    except ChatTimeout:
        return chat.timeout_out(body)
