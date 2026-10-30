"""라우트가 쓰는 의존성 묶음. 앱 수명 주기(api/app.py)가 context.build_backend로 만들고 테스트는 직접 넣는다."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from fastapi import Request

from registry.api.runner import Runner
from registry.config import Settings
from registry.context import RegistryContext


@dataclass(frozen=True)
class ApiServices:
    ctx: RegistryContext
    runner: Runner
    settings: Settings
    upload_dir: Path  # 업로드 파일을 서버가 정한 이름({doc_id}.{확장자})으로 두는 곳


def services(request: Request) -> ApiServices:
    found: ApiServices | None = getattr(request.app.state, "services", None)
    if found is None:
        raise RuntimeError("ApiServices가 없다(create_app(services=...) 또는 앱 시작 수명 주기 확인)")
    return found
