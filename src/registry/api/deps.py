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
from registry.ontology.compare import OntologyVersionDeps
from registry.proposals.records import ProposalDeps

# 온톨로지 제안 프롬프트(llm/prompts/ontology_proposal.md, CR-003 U3b). 멱등 키(proposal_key)의 prompt_version을 여기서 읽는다
PROPOSAL_PROMPT = "ontology_proposal"


def proposal_prompt_version() -> str:
    """A-17·A-04의 멱등 키(proposal_key)에 넣는 프롬프트 version."""
    return load_prompt(PROPOSAL_PROMPT).version


@dataclass(frozen=True)
class ApiServices:
    ctx: RegistryContext
    runner: Runner
    settings: Settings
    upload_dir: Path  # 업로드 파일을 서버가 정한 이름({doc_id}.{확장자})으로 두는 곳
    # 온톨로지 제안 묶음(CR-003). Backend.proposals와 같은 것을 실행기에도 넘긴다(테스트는 가짜 생성 함수를 넣는다)
    proposals: ProposalDeps
    # 온톨로지 버전 열람 묶음(CR-007 V2). Backend.ontology_versions와 같은 것(카탈로그·비교 서비스, 캐시·세마포어를 갖는다)
    ontology_versions: OntologyVersionDeps
    proposal_prompt_version: Callable[[], str] = proposal_prompt_version


def services(request: Request) -> ApiServices:
    found: ApiServices | None = getattr(request.app.state, "services", None)
    if found is None:
        raise RuntimeError("ApiServices가 없다(create_app(services=...) 또는 앱 시작 수명 주기 확인)")
    return found
