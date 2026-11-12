"""A-42·A-43 적합성 판정(fit_check). 읽기 전용 참고 판정이다(승인 가능 여부·허용 조치에 쓰지 않는다).
판정·정규화는 fit_service가 하고, 여기서는 현재 스냅샷을 읽어 부르고 예외를 오류 본문으로 바꾸기만 한다(CLAUDE.md '라우트에 규칙을 넣지 않는다')."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends

from registry import fit_service
from registry.api.deps import ApiServices, services
from registry.api.errors import ERROR_RESPONSES, ApiException
from registry.context import require
from registry.contracts import FitJudgeBatchIn, FitJudgeBatchOut, FitJudgeIn, FitJudgementView
from registry.ontology.compiled import CompiledOntology
from registry.ontology.rules import fit_check

router = APIRouter(tags=["fit"], responses=ERROR_RESPONSES)
Services = Annotated[ApiServices, Depends(services)]


def _snapshot(svc: ApiServices) -> CompiledOntology:
    ontology = require(svc.ctx.ontology, "ontology")
    return ontology.load(ontology.current_version())


def _error(cause: Exception, index: int | None) -> ApiException:
    """판정할 수 없는 항목 -> 404 CLASS_NOT_FOUND·FIT_RULE_NOT_FOUND / 422 FIT_RULE_NOT_APPLICABLE. 배치면 details.index가 항목 위치다."""
    where = {} if index is None else {"index": index}
    if isinstance(cause, fit_check.UnknownClass):
        return ApiException(404, "CLASS_NOT_FOUND", "분류를 찾을 수 없습니다", {"class_code": cause.class_code, **where})
    if isinstance(cause, fit_check.RuleNotFound):
        return ApiException(404, "FIT_RULE_NOT_FOUND", "적합성 규칙을 찾을 수 없습니다", {"rule_id": cause.rule_id, **where})
    assert isinstance(cause, fit_check.RuleNotApplicable)
    return ApiException(422, "FIT_RULE_NOT_APPLICABLE", "이 규칙은 이 부품 분류에 적용되지 않습니다",
                        {"rule_id": cause.rule_id, "class_code": cause.class_code, **where})


@router.post("/fit/judge", response_model=FitJudgementView, summary="A-42 적합성 판정(참고용, 읽기 전용)")
def judge_fit(svc: Services, body: FitJudgeIn) -> FitJudgementView:
    try:
        return fit_service.judge_item(_snapshot(svc), body, svc.settings)
    except (fit_check.UnknownClass, fit_check.RuleNotFound, fit_check.RuleNotApplicable) as exc:
        raise _error(exc, None) from exc


@router.post("/fit/judge-batch", response_model=FitJudgeBatchOut, summary="A-43 적합성 판정 배치(참고용, 읽기 전용)")
def judge_fit_batch(svc: Services, body: FitJudgeBatchIn) -> FitJudgeBatchOut:
    try:
        return fit_service.judge_batch(_snapshot(svc), body, svc.settings)
    except fit_service.BatchTooLarge as exc:
        raise ApiException(422, "FIT_BATCH_TOO_LARGE", f"한 번에 {exc.limit}개까지 판정할 수 있습니다",
                           {"size": exc.size, "max_items": exc.limit}) from exc
    except fit_service.ItemError as exc:
        raise _error(exc.cause, exc.index) from exc
