"""라우트가 쓰는 의존성 묶음. 앱 수명 주기(api/app.py)가 context.build_backend로 만들고 테스트는 직접 넣는다."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from fastapi import Request

from registry.api.runner import Runner
from registry.config import Settings
from registry.context import RegistryContext
from registry.llm.client import load_prompt
from registry.proposals.records import ProposalDeps

# 온톨로지 제안 프롬프트(llm/prompts/ontology_proposal.md, CR-003 U3b). 멱등 키(proposal_key)의 prompt_version을 여기서 읽는다
PROPOSAL_PROMPT = "ontology_proposal"


def proposal_prompt_version() -> str:
    """생성 함수가 조립됐을 때만 부른다(A-17·A-04의 멱등 키). 생성 함수가 None이면 읽지 않는다."""
    return load_prompt(PROPOSAL_PROMPT).version


@dataclass(frozen=True)
class ApiServices:
    ctx: RegistryContext
    runner: Runner
    settings: Settings
    upload_dir: Path  # 업로드 파일을 서버가 정한 이름({doc_id}.{확장자})으로 두는 곳
    # 온톨로지 제안 묶음(CR-003). Backend.proposals와 같은 것을 실행기에도 넘긴다. None이면 제안 기능이 조립되지 않은 것이다
    # (generate가 None인 것과 같다: A-17은 501, 화면 값은 '제안 없음'·요청 불가)
    proposals: ProposalDeps | None = None
    proposal_prompt_version: Callable[[], str] = proposal_prompt_version


def services(request: Request) -> ApiServices:
    found: ApiServices | None = getattr(request.app.state, "services", None)
    if found is None:
        raise RuntimeError("ApiServices가 없다(create_app(services=...) 또는 앱 시작 수명 주기 확인)")
    return found
