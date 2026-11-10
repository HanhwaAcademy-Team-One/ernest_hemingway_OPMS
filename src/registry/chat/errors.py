"""챗봇 오류(PRD-chatbot 2·9절). 서비스와 API가 이 종류로 분기한다.

- ChatDisabled: 설정이 꺼졌거나 서비스가 없다 → API 503 CHAT_DISABLED
- ChatBusy: 실행기 대기열 초과 → API 429 CHAT_BUSY
- ChatTimeout: 질문당 제한 시간 초과 → API 200 ChatAskOut(outcome="error")
- ChatSourceError: 저장소 장애. "없음"(None)과 섞지 않는다 → 스킬 결과 outcome="error"
- SkillArgsInvalid: 스킬 id를 모르거나 인자가 스키마에 맞지 않는다 → 계획 재시도(오류 목록을 붙여 다시 묻는다)
"""

from __future__ import annotations


class ChatError(Exception):
    """챗봇 오류의 공통 부모."""


class ChatDisabled(ChatError):
    """챗봇이 꺼져 있다(chat_settings.yaml enabled: false 또는 서비스 미조립)."""


class ChatBusy(ChatError):
    """실행 중 + 대기 수가 한도를 넘었다."""


class ChatTimeout(ChatError):
    """질문 하나가 question_timeout_seconds를 넘었다."""


class ChatSourceError(ChatError):
    """읽기 통로(ChatReadSource)의 저장소 장애. code는 서버가 정한 짧은 식별자, message는 사람이 읽는 문장이다."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message


class SkillArgsInvalid(ChatError):
    """스킬 id가 등록부에 없거나 인자(JSON)가 input_schema를 통과하지 못했다.

    errors는 계획 LLM에게 되돌려 줄 짧은 오류 목록이다. 입력 값 원문은 싣지 않는다(위치와 사유만).
    """

    def __init__(self, skill_id: str, errors: list[str]) -> None:
        super().__init__(f"스킬 인자 오류({skill_id}): {'; '.join(errors)}")
        self.skill_id = skill_id
        self.errors = errors
