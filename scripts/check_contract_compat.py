"""계약 하위 호환 검사(PRD 9.1절). contract_version이 같으면 기준 커밋의 examples가 현재 모델을 통과해야 한다.

사용: uv run python scripts/check_contract_compat.py [기준 ref, 기본 origin/main]
"""

from __future__ import annotations

import json
import subprocess
import sys

from registry.contract_export import model_by_name
from registry.contracts import CONTRACT_VERSION


def git(*args: str) -> str:
    return subprocess.run(["git", *args], check=True, capture_output=True, text=True, encoding="utf-8").stdout


def main(base: str) -> int:
    try:
        schema = json.loads(git("show", f"{base}:contracts/registry_api.schema.json"))
    except subprocess.CalledProcessError:
        print(f"{base}에 계약 파일이 없다. 검사할 것이 없음")
        return 0
    if schema.get("x-contract-version") != CONTRACT_VERSION:
        print(f"contract_version이 바뀌었다({schema.get('x-contract-version')} → {CONTRACT_VERSION}). 하위 호환 검사 생략")
        return 0

    models = model_by_name()
    failures = []
    paths = [p for p in git("ls-tree", "--name-only", f"{base}:contracts/examples").split() if p.endswith(".json")]
    for name in paths:
        model = models.get(name.split(".", 1)[0])
        if model is None:
            failures.append(f"{name}: 모델이 사라짐")
            continue
        try:
            model.model_validate_json(git("show", f"{base}:contracts/examples/{name}"))
        except ValueError as exc:
            failures.append(f"{name}: {exc}")
    for f in failures:
        print(f"하위 호환 깨짐 {f}")
    print(f"{len(paths)}개 예시 검사, 실패 {len(failures)}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "origin/main"))
