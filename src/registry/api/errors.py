"""오류 본문은 목업 형식 {"error": {"code", "message", "details"}}를 유지한다(9.2절)."""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from registry.contracts import ApiError, ErrorBody

ERROR_RESPONSES: dict[int | str, dict[str, Any]] = {
    status: {"model": ApiError} for status in (400, 404, 409, 413, 415, 422, 429, 501)
}


class ApiException(Exception):
    def __init__(self, status: int, code: str, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.status = status
        self.body = ApiError(error=ErrorBody(code=code, message=message, details=details))


def not_implemented(api_id: str, step: str = "Step 10") -> ApiException:
    return ApiException(501, "NOT_IMPLEMENTED", f"아직 구현하지 않음({api_id}). {step}에서 실제 그래프에 연결한다", {"api": api_id})


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiException)
    async def _api(_: Request, exc: ApiException) -> JSONResponse:
        return JSONResponse(exc.body.model_dump(mode="json"), status_code=exc.status)

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError) -> JSONResponse:
        body = ApiError(error=ErrorBody(
            code="INVALID_REQUEST", message="요청 형식이 계약과 맞지 않습니다",
            details={"errors": [{"loc": list(e["loc"]), "msg": e["msg"]} for e in exc.errors()]},
        ))
        return JSONResponse(body.model_dump(mode="json"), status_code=422)
