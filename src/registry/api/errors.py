"""오류 본문은 목업 형식 {"error": {"code", "message", "details"}}를 유지한다(9.2절)."""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from registry.contracts import ApiError, ErrorBody

ERROR_RESPONSES: dict[int | str, dict[str, Any]] = {  # 501(미구현)은 돌려주는 경로가 없어 뺐다(CR-003 U7)
    # 403 WEB_DECISION_DISABLED(CR-010 A-35), 503 ONTOLOGY_BUSY(CR-007)
    status: {"model": ApiError} for status in (400, 403, 404, 409, 413, 415, 422, 429, 503)
}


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
