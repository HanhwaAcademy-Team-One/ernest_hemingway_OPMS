"""Alembic 실행 환경(CR-009 G11). schema.py가 넘긴 연결(config.attributes["connection"])만 쓴다.

방언에 따른 옵션(SQLite의 render_as_batch)과 비교 제외 목록(모델 밖 인덱스·표지 표)은 schema.alembic_options가 정한다.
이 파일은 방언을 보지 않는다(G17).
"""

from __future__ import annotations

from alembic import context

from registry import schema
from registry.stores.ops_repo import Base

if context.is_offline_mode():
    raise RuntimeError("운영 DB 개정은 offline 모드(SQL 출력)로 돌리지 않는다. `registry migrate schema`를 쓴다")

connection = context.config.attributes.get("connection")
if connection is None:
    raise RuntimeError("운영 DB 개정은 schema.py가 연 연결로만 돈다(alembic CLI를 직접 쓰지 않는다). `registry migrate schema`를 쓴다")

context.configure(connection=connection, target_metadata=Base.metadata, **schema.alembic_options(connection))

with context.begin_transaction():
    context.run_migrations()
