"""이전 도구(CR-009 C9-U4) 테스트 도우미: 모델의 모든 표에 형에 맞는 행을 채운 SQLite 운영 DB 파일.

표 이름으로 분기하지 않고 Base.metadata.sorted_tables를 돌며 열의 형·길이·외래 키만 보고 값을 만든다. 그래서 새 표(C9-U3의 job 등)도
저절로 채워진다. 값에는 한글, 고정 폭 시각 문자열(초·마이크로초), JSON(SQL NULL·JSON null·중첩·실수)을 섞는다.
"""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from sqlalchemy import JSON, Boolean, Column, Engine, Float, Integer, String, create_engine, insert, null, text

from registry.config import PROJECT_ROOT
from registry.stores.ops_repo import Base, SqlOpsRepo

if TYPE_CHECKING:
    from registry.context import RegistryContext

ROWS_PER_TABLE = 3
TIMESTAMPS = ("2026-11-02T01:02:03+00:00", "2026-11-02T01:02:03.000001+00:00", "2026-11-02T23:59:59.999999+00:00")


def _string(column: Column[Any], table_no: int, i: int) -> str:
    if column.name.endswith("_at"):
        return TIMESTAMPS[i % len(TIMESTAMPS)]
    value = f"{column.name[:3]}{table_no}-{i}한"
    length = column.type.length if isinstance(column.type, String) else None
    return value[-length:] if length is not None else value


def _json(i: int) -> Any:
    """0: 중첩 객체, 1: 다른 객체, 2: JSON null(널 허용 열의 i == 1은 SQL NULL이라 둘이 함께 있다)."""
    return [{"i": i, "s": "한글 값", "f": 1.5, "n": None, "l": [1, "a"]}, {"z": {"y": [True, False]}}, None][i % 3]


def row_values(column: Column[Any], table_no: int, i: int, parents: dict[str, list[dict[str, Any]]]) -> Any:
    """열 하나의 값. 외래 키는 부모 표의 i번째 행이 가리키는 값, 널 허용 열은 i == 1에서 SQL NULL."""
    for fk in column.foreign_keys:
        return parents[fk.column.table.name][i][fk.column.name]
    if column.nullable and not column.primary_key and i == 1:
        return null()
    if isinstance(column.type, JSON):
        return _json(i)
    if isinstance(column.type, Boolean):
        return i % 2 == 0
    if isinstance(column.type, Integer):
        return i + 1
    if isinstance(column.type, Float):
        return i + 0.25
    if isinstance(column.type, String):
        return _string(column, table_no, i)
    raise AssertionError(f"도우미가 모르는 형: {column.table.name}.{column.name} {column.type!r}")


def fill_all_tables(engine: Engine, rows: int = ROWS_PER_TABLE) -> dict[str, list[dict[str, Any]]]:
    """모든 표에 rows행씩 넣는다(부모 먼저). 표 → 넣은 값."""
    filled: dict[str, list[dict[str, Any]]] = {}
    with engine.begin() as conn:
        for table_no, model in enumerate(Base.metadata.sorted_tables):
            values = [{c.name: row_values(c, table_no, i, filled) for c in model.columns} for i in range(rows)]
            for value in values:
                conn.execute(insert(model).values(**value))
            filled[model.name] = values
    return filled


def make_ops_sqlite(path: Path, *, fill: bool = True) -> str:
    """이 코드의 SqlOpsRepo로 만든 SQLite 운영 DB 파일(create_all·고유 인덱스). fill이면 모든 표를 채운다. URL을 돌려준다."""
    url = f"sqlite:///{path.as_posix()}"
    repo = SqlOpsRepo(url)
    repo.engine  # noqa: B018  # 엔진 생성이 스키마를 만든다
    repo.close()
    if fill:
        engine = create_engine(url)
        try:
            fill_all_tables(engine)
        finally:
            engine.dispose()
    return url


def execute(url: str, *statements: str, **params: Any) -> None:
    """테스트 원본을 고치는 고정 문장(테스트 파일에 적은 상수만)."""
    engine = create_engine(url)
    try:
        with engine.begin() as conn:
            for statement in statements:
                conn.execute(text(statement), params)
    finally:
        engine.dispose()


@dataclass(frozen=True)
class FlowSource:
    """그래프를 실제로 돌려 만든 SQLite 운영 DB·체크포인트(등록·반려·검토 대기 각 하나)."""

    ops_url: str
    checkpoints: Path
    registered: str
    rejected: str
    waiting: str
    waiting_ctx: RegistryContext  # 검토 대기 건의 제품 저장소(재개 때 같은 것을 쓴다). ops는 바꿔 쓴다


def make_flow_source(tmp_path: Path, clean_ctx: RegistryContext) -> FlowSource:
    """등록 건(제품 저장소 A)과 반려·검토 대기 건(제품 저장소 B)을 따로 둔다. 가짜 모델의 추출값이 같아, 같은 저장소면 검토 대기 건의
    승인이 등록 건과 중복으로 판정되기 때문이다."""
    from registry import service
    from registry.context import open_graph_at
    from registry.stores.memory_product_repo import InMemoryProductRepo
    from tests.conftest import part_no_format
    from tests.ontology_util import BASE

    spec = tmp_path / "spec.md"
    spec.write_text("BOLT, HEX M8-30 SUS304", encoding="utf-8")
    ops_url = make_ops_sqlite(tmp_path / "ops.sqlite", fill=False)
    ops = SqlOpsRepo(ops_url)
    seed = PROJECT_ROOT / "data" / "seed"
    ctx_a = dataclasses.replace(clean_ctx, ops=ops)
    ctx_b = dataclasses.replace(ctx_a, products=InMemoryProductRepo.from_seed(BASE, seed, fmt=part_no_format()))
    checkpoints = tmp_path / "checkpoints.sqlite"
    try:
        with open_graph_at(checkpoints) as graph:
            registered = service.start_run(graph, ctx_a, spec)
            assert service.resume_run(graph, ctx_a, registered.review_id,
                                      {"action": "approve", "reviewer": "kim"}).status == "registered"
            rejected = service.start_run(graph, ctx_b, spec)
            assert service.resume_run(graph, ctx_b, rejected.review_id,
                                      {"action": "reject", "reviewer": "lee", "reject_reason": "OTHER"}).status == "rejected"
            waiting = service.start_run(graph, ctx_b, spec)
            assert waiting.status == "in_review"
    finally:
        ops.close()
    return FlowSource(ops_url, checkpoints, registered.review_id, rejected.review_id, waiting.review_id, ctx_b)
