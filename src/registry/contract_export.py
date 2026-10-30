"""contracts/registry_api.schema.json과 contracts/examples/*.json을 만든다(`registry contracts export`)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from pydantic.json_schema import GenerateJsonSchema, models_json_schema

from registry.config import PROJECT_ROOT
from registry.contract_examples import examples
from registry.contracts import CONTRACT_VERSION, REQUEST_MODELS, RESPONSE_MODELS, ContractModel

CONTRACTS_DIR = PROJECT_ROOT / "contracts"
SCHEMA_FILE = "registry_api.schema.json"


class _NoFieldTitles(GenerateJsonSchema):
    """필드마다 title이 붙으면 json-schema-to-typescript가 필드마다 타입 별칭을 만든다. 모델 title만 남긴다."""

    def field_title_should_be_set(self, schema: Any) -> bool:
        return False


def build_schema() -> dict[str, Any]:
    keys = [(m, "validation") for m in REQUEST_MODELS] + [(m, "serialization") for m in RESPONSE_MODELS]
    refs, top = models_json_schema(keys, ref_template="#/$defs/{model}", schema_generator=_NoFieldTitles)  # type: ignore[arg-type]
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": "RegistryApi",
        "x-contract-version": CONTRACT_VERSION,
        "type": "object",
        "properties": {model.__name__: refs[(model, mode)] for model, mode in keys},
        "additionalProperties": False,
        "$defs": _drop_null_defaults(top["$defs"]),
    }


def _drop_null_defaults(node: Any) -> Any:
    """SkipJsonSchema[None]로 null을 뺀 필드에 남는 `default: null`을 지운다(타입과 기본값이 어긋나지 않게)."""
    if isinstance(node, list):
        return [_drop_null_defaults(x) for x in node]
    if not isinstance(node, dict):
        return node
    out = {k: _drop_null_defaults(v) for k, v in node.items()}
    if "default" in out and out["default"] is None and not _allows_null(out):
        del out["default"]
    return out


def _allows_null(schema: dict[str, Any]) -> bool:
    return schema.get("type") == "null" or any(s.get("type") == "null" for s in schema.get("anyOf", []))


def model_by_name() -> dict[str, type[ContractModel]]:
    return {m.__name__: m for m in (*REQUEST_MODELS, *RESPONSE_MODELS)}


def render() -> dict[str, str]:
    """상대 경로 → 파일 내용. 예시는 모델로 검증한 뒤 쓴다."""
    files = {SCHEMA_FILE: _dump(build_schema())}
    for name, (model, data) in sorted(examples().items()):
        # 요청 예시는 보낸 필드만 쓴다(생략 가능한 필드의 기본값 null이 스키마의 '생략'과 어긋나지 않게)
        request = model in REQUEST_MODELS
        files[f"examples/{name}.json"] = _dump(model.model_validate(data).model_dump(mode="json", exclude_unset=request))
    return files


def export(out_dir: Path = CONTRACTS_DIR) -> list[Path]:
    files = render()
    examples_dir = out_dir / "examples"
    examples_dir.mkdir(parents=True, exist_ok=True)
    for stale in examples_dir.glob("*.json"):
        if f"examples/{stale.name}" not in files:
            stale.unlink()
    written = []
    for rel, text in files.items():
        path = out_dir / rel
        path.write_text(text, encoding="utf-8", newline="\n")
        written.append(path)
    return written


def _dump(data: Any) -> str:
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"
