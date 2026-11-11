"""오류 본문은 목업 형식 {"error": {"code", "message", "details"}}를 유지한다(9.2절)."""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from registry.contracts import ApiError, ErrorBody

ERROR_RESPONSES: dict[int | str, dict[str, Any]] = {  # 501(미구현)은 돌려주는 경로가 없어 뺐다(CR-003 U7)
    # 403 WEB_DECISION_DISABLED(CR-010 A-35), 503 ONTOLOGY_BUSY(CR-007), 429 CHAT_BUSY·503 CHAT_DISABLED(KAN-110 A-38)
    # 401 UNAUTHENTICATED·LOGIN_FAILED, 403 FORBIDDEN_ROLE, 429 LOGIN_THROTTLED(KAN-124)
    status: {"model": ApiError} for status in (400, 401, 403, 404, 409, 413, 415, 422, 429, 503)
}


CHAT_DISABLED = "CHAT_DISABLED"  # 503. 챗봇이 꺼졌거나(chat_settings.yaml enabled: false) 조립되지 않았다(KAN-110)
CHAT_BUSY = "CHAT_BUSY"  # 429 + Retry-After. 챗봇 실행기의 대기열이 가득 찼다(KAN-110)


class ApiException(Exception):
    def __init__(self, status: int, code: str, message: str, details: dict[str, Any] | None = None,
                 headers: dict[str, str] | None = None) -> None:
        super().__init__(message)
        self.status = status
        self.headers = headers  # 응답 머리(503의 Retry-After, CR-007)
        self.body = ApiError(error=ErrorBody(code=code, message=message, details=details))


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiException)
    async def _api(_: Request, exc: ApiException) -> JSONResponse:
        return JSONResponse(exc.body.model_dump(mode="json"), status_code=exc.status, headers=exc.headers)

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError) -> JSONResponse:
        body = ApiError(error=ErrorBody(
            code="INVALID_REQUEST", message="요청 형식이 계약과 맞지 않습니다",
            details={"errors": [{"loc": list(e["loc"]), "msg": e["msg"]} for e in exc.errors()]},
        ))
        return JSONResponse(body.model_dump(mode="json"), status_code=422)


def chat_disabled() -> ApiException:
    return ApiException(503, CHAT_DISABLED, "챗봇을 사용할 수 없습니다")


def chat_busy(retry_after_seconds: int) -> ApiException:
    """429 + Retry-After(초). 값은 실행기의 질문 제한 시간(자리가 비는 늦은 때)이다."""
    return ApiException(429, CHAT_BUSY, "질문이 몰려 있습니다. 잠시 뒤 다시 시도해 주세요",
                        {"retry_after_seconds": retry_after_seconds}, headers={"Retry-After": str(retry_after_seconds)})
