"""05 validate. 정규화 값을 고정 버전 스냅샷의 규칙으로 검증하고 재추출 대상을 정한다(PRD 7절, Step 6).

- 이슈: CompiledOntology.validate(10.5절 검사표) + class_inconsistent(고른 클래스의 구분 속성이 없고, 그 속성이 필수가 아닐 때)
- 견적 이슈(quote_rules.quote_issues): currency_unknown·price_not_positive·amount_mismatch와 숫자로 못 읽은 견적 값(format). 재추출 대상이 아니다
- 재추출 대상: retry_count < max_retry이고 overrides가 비어 있을 때(사람이 값을 주기 전)만. extract·normalize·validate 이슈 중
  코드가 extract.retryable_codes에 있는 속성. missing_required는 원문에 그 속성의 표기가 있을 때만(retry_missing_only_if_seen)
"""

from __future__ import annotations

from typing import Any

from langgraph.runtime import Runtime

from registry.config import ExtractSettings
from registry.context import RegistryContext, require, resolve_context
from registry.issues import make_issue
from registry.ontology.compiled import CompiledOntology
from registry.quote_rules import quote_issues
from registry.state import Issue, PipelineState, PropValue

MISSING_REQUIRED = "missing_required"


def class_inconsistent(snapshot: CompiledOntology, class_code: str, specs: dict[str, dict[str, Any]],
                       normalized: dict[str, PropValue]) -> list[Issue]:
    """구분 속성이 필수면 missing_required가 같은 사실을 알리므로 낸 이슈를 겹치지 않게 한다."""
    info = snapshot.class_info(class_code) or {}
    issues = []
    for key in info.get("distinguishing", []):
        spec = specs.get(key)
        if spec is None or spec["required"] or (normalized.get(key) or {}).get("value") is not None:
            continue
        issues.append(make_issue("validate", "class_inconsistent", key,
                                 f"{info['label']}의 구분 속성 {spec['label']}이(가) 문서에 없습니다. 클래스가 맞는지 확인해 주세요"))
    return issues


def retry_targets(state: PipelineState, validate_issues: list[Issue], specs: dict[str, dict[str, Any]],
                  snapshot: CompiledOntology, cfg: ExtractSettings) -> list[str]:
    if int(state.get("retry_count") or 0) >= cfg.max_retry or state.get("overrides"):
        return []
    by_stage = state.get("issues_by_stage") or {}
    issues = [*by_stage.get("extract", []), *by_stage.get("normalize", []), *validate_issues]
    wanted = set()
    for issue in issues:
        key = issue["prop_key"]
        if issue["code"] not in cfg.retryable_codes or key not in specs:
            continue
        if issue["code"] == MISSING_REQUIRED and cfg.retry_missing_only_if_seen \
                and not snapshot.property_seen(key, state.get("blocks") or []):
            continue  # 문서에 흔적이 없는 값을 다시 물으면 날조를 부른다
        wanted.add(key)
    return [key for key in specs if key in wanted]


def validate(state: PipelineState, runtime: Runtime[RegistryContext]) -> dict[str, Any]:
    ctx = resolve_context(runtime)
    settings = require(ctx.settings, "settings")
    cfg = settings.extract
    snapshot = require(ctx.ontology, "ontology").load(state["ontology_version"])
    class_code = state.get("class_code") or ""
    specs = {s["prop_key"]: s for s in state.get("property_specs") or []}
    normalized = state.get("normalized") or {}
    issues = snapshot.validate(class_code, normalized) + class_inconsistent(snapshot, class_code, specs, normalized)
    retry = retry_targets(state, issues, specs, snapshot, cfg)  # 견적 이슈는 재추출 대상이 아니라 이슈 목록에만 더한다
    issues += quote_issues(state.get("quote") or {}, snapshot, settings.quote.amount_tolerance_ratio)
    return {"retry_targets": retry, "issues_by_stage": {"validate": issues}}
