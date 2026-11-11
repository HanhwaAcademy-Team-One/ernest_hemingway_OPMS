"""라우트가 쓰는 의존성 묶음. 앱 수명 주기(api/app.py)가 context.build_backend로 만들고 테스트는 직접 넣는다."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from fastapi import Request

from registry.api.gates import ConcurrencyGate
from registry.api.runner import Runner
from registry.chat.executor import ChatExecutor
from registry.config import Settings
from registry.context import RegistryContext
from registry.llm.client import load_prompt
from registry.ontology.compare import OntologyVersionDeps
from registry.proposals.graph_types import ProposalGraphBuilder
from registry.proposals.records import ProposalDeps

if TYPE_CHECKING:
    from registry.auth import AuthService, AuthUser
    from registry.chat.service import ChatService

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
    # 온톨로지 제안 묶음(CR-003). Backend.proposals와 같은 것을 실행기에도 넘긴다(테스트는 가짜 생성 함수를 넣는다)
    proposals: ProposalDeps
    # 원본 내려받기·원문 보기(A-24·A-25·A-28)의 동시 수 게이트(CR-006 H45). 수명 주기가 settings.api.max_concurrent_downloads로 만든다.
    # 업로드 원본은 ctx.sources에 있다(upload_dir는 없앴다)
    download_gate: ConcurrencyGate
    # 묶음 업로드(A-26)의 동시 처리 수 게이트(CR-006 H36). 수명 주기가 settings.upload.batch.max_concurrent로 만든다
    batch_gate: ConcurrencyGate
    # 온톨로지 버전 열람 묶음(CR-007 V2). Backend.ontology_versions와 같은 것(카탈로그·비교 서비스, 캐시·세마포어를 갖는다)
    ontology_versions: OntologyVersionDeps
    # 부품 속성 검색(A-22)의 동시 수 게이트(B2-FIX-B). 수명 주기가 settings.part_search.max_concurrent로 만든다
    search_gate: ConcurrencyGate
    # 온톨로지 제안 관계 그래프(CR-010 A-34, A-35 accept 판정). Backend.proposal_graphs와 같은 것(LRU·계산 슬롯을 갖는다)
    proposal_graphs: ProposalGraphBuilder
    proposal_prompt_version: Callable[[], str] = proposal_prompt_version
    # 챗봇(KAN-110, PRD-chatbot 9절). 기본값 None이라 기존 생성부는 그대로다. chat이 None이면 A-38은 503 CHAT_DISABLED다.
    # 수명 주기(app.py)가 chat_settings.enabled일 때만 만들고, chat_executor는 챗봇 전용 스레드 풀이다(파이프라인 Runner와 따로)
    chat: ChatService | None = None
    chat_executor: ChatExecutor | None = None
    # 로그인(KAN-124). 수명 주기(app.py)가 만든다. None이면 /api/v1과 me는 모두 401이다(닫힌 쪽으로 실패).
    # 테스트는 conftest 픽스처가 로그인 확인을 바꿔 끼우고, 로그인 자체를 보는 테스트만 이 값을 넣는다
    auth: AuthService | None = None
    # 로그인 동시 계산 게이트(settings.auth.max_concurrent_logins). auth와 함께 만든다
    login_gate: ConcurrencyGate | None = None
    # 개발 PC 전용 로그인 끄기(KAN-124, 환경 변수 AUTH_DISABLED). 있으면 이 PC에서 온 요청이 이 사용자다(auth_guard.resolve_user).
    # 수명 주기만 넣는다
    auth_bypass: AuthUser | None = None


def services(request: Request) -> ApiServices:
    found: ApiServices | None = getattr(request.app.state, "services", None)
    if found is None:
        raise RuntimeError("ApiServices가 없다(create_app(services=...) 또는 앱 시작 수명 주기 확인)")
    return found
