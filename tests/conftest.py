from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml

from registry.api import auth_guard, guards
from registry.auth import AuthUser
from registry.config import PROJECT_ROOT, Settings, load_settings
from registry.context import RegistryContext
from registry.llm.client import CallBudget
from registry.parsing.base import build_parsers
from registry.part_no import PartNoFormat
from registry.stores.neo4j_client import Neo4jClient
from registry.stores.ops_repo import SqlOpsRepo

SAMPLE_SPEC = PROJECT_ROOT / "data" / "specs" / "spec_03_bom_sts.txt"  # 그래프를 끝까지 돌리는 테스트가 넣는 사양서

TEST_ENV = {
    "APP_ENV": "test",
    "NEO4J_URI": "bolt://localhost:7687",
    "NEO4J_PASSWORD": "main-secret-pw",
    "NEO4J_EVAL_URI": "bolt://localhost:7688",
    "NEO4J_EVAL_PASSWORD": "eval-secret-pw",
}


def with_auto_confirm(settings: Settings, enabled: bool, **changes: Any) -> Settings:
    """settings.split.auto_confirm만 바꾼 사본(11/09 분할 자동 확정). 테스트가 쓰는 설정의 기본은 enabled=False다: 다중 후보 문서가
    분할 확인 대기로 끝나는 수동 확인 경로(M17)를 기본으로 검증하고, 자동 확정을 보는 테스트만 enabled=True로 켠다.
    resolve_ambiguous도 기본은 끈다: 애매한 분할을 규칙의 추천대로 넘기는 경로(11/09 확장)는 그것을 보는 테스트만 켠다
    (켜려면 resolve_ambiguous=True). 그래서 enabled만 켠 테스트는 '애매함 없는 분할만 자동 확정'(이전 단계)을 그대로 본다.
    운영 기본값(settings.yaml은 둘 다 true)은 test_config와 자동 확정 테스트가 따로 본다."""
    auto = settings.split.auto_confirm.model_copy(update={"enabled": enabled, "resolve_ambiguous": False, **changes})
    return settings.model_copy(update={"split": settings.split.model_copy(update={"auto_confirm": auto})})


@lru_cache(maxsize=1)
def part_no_format() -> PartNoFormat:
    """테스트가 저장소(InMemoryProductRepo·Neo4jProductRepo)와 seed load에 넘기는 품번 형식. 테스트의 형식은 여기 한 곳에서 얻는다.
    settings.yaml의 part_no 절(TEST_ENV로 읽은 settings 픽스처와 같은 값)이다. 저장소에는 형식의 기본값이 없다."""
    return load_settings(environ=TEST_ENV, dotenv_path=None).part_no.to_format()


TEST_CLIENT_HOST = "testserver"  # Starlette TestClient의 기본 Host(base_url http://testserver)
DEPLOYED_GUARD_CONFIG = guards.guard_config  # 픽스처가 바꾸기 전의 함수. 배포 허용 목록 그대로 보려는 테스트가 되돌려 쓴다


def _with_test_host(scope: guards.Scope) -> guards.RequestGuardConfig:
    cfg = DEPLOYED_GUARD_CONFIG(scope)
    return SimpleNamespace(allowed_hosts=(*cfg.allowed_hosts, TEST_CLIENT_HOST),  # type: ignore[return-value]
                           allowed_origins=tuple(cfg.allowed_origins))


@pytest.fixture(scope="session", autouse=True)
def _test_client_host() -> Iterator[None]:
    """BUG-006 D1: 배포 settings.yaml의 allowed_hosts에는 testserver가 없다. 테스트에서만 요청 검사의 허용 Host에 더한다.
    설정을 어디서 읽었든(서비스의 settings, 서비스가 없을 때의 배포 settings.yaml) 미들웨어가 쓰는 guard_config 한 곳을 감싸므로
    테스트마다 TestClient의 base_url을 바꿀 필요가 없다. 나머지 값(allowed_origins)은 그대로다.

    세션 범위다: pytest는 범위가 넓은 픽스처를 먼저 만들므로, 함수 범위였을 때는 module·session 범위 픽스처(tests/load의
    reference처럼 픽스처 안에서 요청을 보내는 것)가 이 패치보다 먼저 돌아 INVALID_HOST가 났다. 세션 범위 autouse는 어느
    범위의 픽스처보다도 먼저 서고 세션 끝에 되돌린다. 배포 목록 그대로 보려는 테스트는 함수 범위 monkeypatch로
    DEPLOYED_GUARD_CONFIG를 덮고, 그 테스트가 끝나면 이 패치로 돌아온다."""
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(guards, "guard_config", _with_test_host)
        yield


TEST_USER = AuthUser(username="tester", role="admin")  # 로그인 확인을 바꿔 끼운 테스트의 요청자(관리자: A-35도 통과)
REAL_RESOLVE_USER = auth_guard.resolve_user  # 픽스처가 바꾸기 전의 함수. 로그인 자체를 보는 테스트가 되돌려 쓴다
REAL_BIND_REVIEWER = auth_guard.bind_reviewer


def _test_user(_request: Any) -> AuthUser:
    return TEST_USER


def _keep_reviewer(body: Any, _user: AuthUser) -> Any:
    return body


@pytest.fixture(scope="session", autouse=True)
def _logged_in() -> Iterator[None]:
    """KAN-124: /api/v1 전체가 로그인을 요구한다. 기존 API 테스트는 로그인을 다루지 않으므로 테스트에서만
    로그인 확인(resolve_user)을 늘 TEST_USER로, 검토자 이름 고정(bind_reviewer)을 '본문 그대로'로 바꿔 끼운다
    (기존 테스트는 본문에 넣은 검토자 이름이 기록되는지 본다). 운영 코드에 테스트 분기는 없다(BUG-006 _test_client_host와 같은 방식).
    로그인·이름 고정 자체를 보는 테스트(test_auth_api.py)는 함수 범위 monkeypatch로 REAL_*를 되돌린다."""
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(auth_guard, "resolve_user", _test_user)
        mp.setattr(auth_guard, "bind_reviewer", _keep_reviewer)
        yield


@pytest.fixture(autouse=True)
def _no_tracing(monkeypatch: pytest.MonkeyPatch) -> None:
    """테스트는 LangSmith로 trace를 보내지 않는다(사용자 환경 변수에 키가 있어도)."""
    monkeypatch.setenv("LANGSMITH_TRACING", "false")
    monkeypatch.setenv("LANGCHAIN_TRACING_V2", "false")


@pytest.fixture
def settings() -> Settings:
    return with_auto_confirm(load_settings(environ=TEST_ENV, dotenv_path=None), enabled=False)


@pytest.fixture
def ctx(settings: Settings, tmp_path: Path) -> RegistryContext:
    """LLM·Neo4j 없는 context: 기준 스냅샷(테스트가 버전을 바꿀 수 있음) + 시드를 읽은 메모리 제품 저장소
    + 메모리 SQLite 운영 DB + 운영 파서 + SAMPLE_SPEC(spec_03)의 gold LLM 출력을 되풀이하는 가짜 모델
    + 임시 폴더의 원본 보관소(reconcile 검사 10이 읽는다. 생성자는 폴더를 만들지 않는다, CR-006)."""
    from registry.sources.local import LocalSourceStore
    from registry.stores.memory_product_repo import InMemoryProductRepo
    from tests.fakes import FakeLLM
    from tests.ontology_util import BASE, FakeOntologySource

    return RegistryContext(settings=settings, ontology=FakeOntologySource(),
                           products=InMemoryProductRepo.from_seed(BASE, PROJECT_ROOT / "data" / "seed",
                                                                  fmt=part_no_format()),
                           ops=SqlOpsRepo("sqlite://"),
                           parsers=build_parsers(settings.upload, settings.split), llm=FakeLLM.from_gold(SAMPLE_SPEC.stem),
                           llm_budget=CallBudget(settings.llm.max_calls_per_invocation),
                           sources=LocalSourceStore(tmp_path / "ctx-sources"))


@pytest.fixture
def clean_ctx(ctx: RegistryContext) -> RegistryContext:
    """ctx와 같되 가짜 모델이 오류 없는 추출값을 준다(FakeLLM.clean_sample). 승인·등록까지 가는 경로 테스트용."""
    import dataclasses

    from tests.fakes import FakeLLM

    return dataclasses.replace(ctx, llm=FakeLLM.clean_sample())


def compose_services() -> dict[str, dict[str, Any]]:
    """docker-compose.yml의 services(YAML 병합 키 <<를 푼 값)."""
    compose = yaml.safe_load((PROJECT_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    return compose["services"]


def compose_neo4j_image() -> str:
    """Neo4j 이미지 태그는 docker-compose.yml 한 곳에서만 관리한다."""
    return compose_services()["neo4j"]["image"]


def compose_postgres_image() -> str:
    """PostgreSQL 이미지 태그도 docker-compose.yml 한 곳에서만 관리한다(CR-009 G34)."""
    return compose_services()["postgres"]["image"]


def compose_postgres_initdb_args() -> str:
    """테스트 컨테이너도 compose와 같은 initdb 인자(builtin C.UTF-8 로캘)로 만든다(CR-009 G14·G34)."""
    return compose_services()["postgres"]["environment"]["POSTGRES_INITDB_ARGS"]


@dataclass(frozen=True)
class Neo4jTestDB:
    uri: str
    user: str
    password: str

    def client(self) -> Neo4jClient:
        return Neo4jClient(self.uri, self.user, self.password)


@pytest.fixture(scope="session")
def neo4j() -> Iterator[Neo4jTestDB]:
    """testcontainers Neo4j를 세션 단위로 띄운다. @pytest.mark.neo4j 테스트만 쓴다."""
    from testcontainers.community.neo4j import Neo4jContainer

    with Neo4jContainer(image=compose_neo4j_image()) as container:
        yield Neo4jTestDB(uri=container.get_connection_url(), user=container.username, password=container.password)


@pytest.fixture
def clean_neo4j(neo4j: Neo4jTestDB) -> Iterator[Neo4jClient]:
    """테스트마다 컨테이너 안의 노드를 모두 지운다. 컨테이너 URI인지 확인한 뒤에만 지운다."""
    with neo4j.client() as client:
        if client.uri != neo4j.uri:
            raise RuntimeError(f"테스트 컨테이너가 아닌 DB는 지우지 않는다: {client.uri}")
        client.write(lambda tx: tx.run("MATCH (n) DETACH DELETE n").consume())
        yield client
