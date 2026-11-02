"""Neo4j 드라이버 래퍼. 저장소 구현체(ProductRepo, OntologySource 등)만 쓴다. 노드는 import하지 않는다."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Any, Self, TypeVar

from neo4j import Driver, GraphDatabase, ManagedTransaction, unit_of_work
from neo4j.exceptions import ClientError, ServiceUnavailable, SessionExpired, TransientError

from registry.config import Neo4jConn

T = TypeVar("T")

_WEAK_PASSWORDS = frozenset({"", "neo4j"})
AWAIT_INDEXES = "CALL db.awaitIndexes()"


class Neo4jConfigError(RuntimeError):
    """접속 설정이 잘못됨(빈 비밀번호, 기본 비밀번호 등)."""


# 서버에 닿지 못했거나 일시적인 오류(드라이버가 관리 트랜잭션 안에서 다시 시도한 뒤 올린 것). 웹 읽기 경로가 503으로 바꾼다
# (B2-FIX-B, routes_ontology). 라우트가 드라이버를 직접 import하지 않게 여기 둔다(test_import_boundaries)
UNAVAILABLE_ERRORS: tuple[type[Exception], ...] = (ServiceUnavailable, SessionExpired, TransientError)


class ReadTimedOut(RuntimeError):
    """시한을 건 읽기 트랜잭션(read_timed)을 서버가 시한 초과로 끝냈다(B2-FIX-B). 읽기 전용이라 되돌릴 쓰기가 없다."""

    def __init__(self, timeout_seconds: float) -> None:
        super().__init__(f"읽기 트랜잭션이 시한 {timeout_seconds}초를 넘었다")
        self.timeout_seconds = timeout_seconds


def is_timed_out(exc: ClientError) -> bool:
    """서버의 트랜잭션 시한 초과 오류인가(Neo.ClientError.Transaction.TransactionTimedOut…). 재시도 대상이 아니다."""
    return "TransactionTimedOut" in (exc.code or "")


class Neo4jClient:
    def __init__(self, uri: str, user: str, password: str) -> None:
        self.uri = uri
        self._weak_password = password in _WEAK_PASSWORDS
        # 빈 DB에서 '없는 레이블' 같은 서버 알림이 경고로 쏟아지지 않게 끈다(쿼리 오류는 그대로 예외로 온다)
        self._driver: Driver = GraphDatabase.driver(uri, auth=(user, password), notifications_min_severity="OFF")

    @classmethod
    def from_conn(cls, conn: Neo4jConn) -> Self:
        return cls(conn.uri, conn.user, conn.password.get_secret_value())

    def read(self, fn: Callable[..., T], **kwargs: Any) -> T:
        with self._driver.session() as session:
            return session.execute_read(fn, **kwargs)

    def read_timed(self, fn: Callable[..., T], timeout_seconds: float, **kwargs: Any) -> T:
        """read와 같되 서버 쪽 트랜잭션 시한을 건다(unit_of_work). 시한을 넘으면 ReadTimedOut(B2-FIX-B, 부품 검색)."""
        work = unit_of_work(timeout=timeout_seconds)(fn)
        try:
            with self._driver.session() as session:
                return session.execute_read(work, **kwargs)
        except ClientError as exc:
            if is_timed_out(exc):
                raise ReadTimedOut(timeout_seconds) from exc
            raise

    def write(self, fn: Callable[..., T], **kwargs: Any) -> T:
        with self._driver.session() as session:
            return session.execute_write(fn, **kwargs)

    def schema(self, statements: Iterable[str]) -> None:
        """스키마 문장(고유 제약·인덱스)을 하나씩 자동 커밋으로 실행한다. 데이터 쓰기와 한 트랜잭션에 섞을 수 없다.

        끝나면 인덱스가 모두 ONLINE이 될 때까지 기다린다(만드는 중인 인덱스는 쿼리 계획에 쓰이지 않는다). 대기 시간은 서버 기본값이다.
        """
        with self._driver.session() as session:
            for statement in statements:
                session.run(statement).consume()  # type: ignore[arg-type]  # 고정 문자열(ddl.py)
            session.run(AWAIT_INDEXES).consume()

    def ping(self) -> None:
        """RETURN 1로 연결을 확인한다. 비밀번호가 비어 있거나 기본값이면 접속하지 않고 실패한다."""
        if self._weak_password:
            raise Neo4jConfigError(f"{self.uri}: 비밀번호가 비어 있거나 기본값(neo4j)입니다. .env를 확인하세요")
        if self.read(_return_one) != 1:
            raise RuntimeError(f"{self.uri}: RETURN 1 결과가 1이 아닙니다")

    def close(self) -> None:
        self._driver.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()


def _return_one(tx: ManagedTransaction) -> int:
    return tx.run("RETURN 1 AS ok").single(strict=True)["ok"]
