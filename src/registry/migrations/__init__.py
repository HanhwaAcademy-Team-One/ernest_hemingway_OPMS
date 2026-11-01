"""운영 DB 스키마 개정(Alembic, CR-009 G11·G41). PostgreSQL 운영 DB의 스키마는 이 개정들로만 바꾼다.

- 실행은 `registry migrate schema --apply`(registry/schema.py)만 한다. alembic.ini는 두지 않고 schema.alembic_config()가 설정을 만든다.
  env.py는 schema.py가 넘긴 연결만 쓴다(offline 모드·alembic CLI 직접 실행 없음)
- 개정은 한 줄(head 하나)이다. 새 표·열은 개정 하나씩 더하고, 나중에 머지하는 쪽이 down_revision과 HEAD를 고친다(G41).
  개정 ID는 순번 접두어 + 짧은 이름(파일 이름과 같다)
- 개정 작성 규칙(G38 규칙 12·13, G40): 방언 분기 없음(SQLite에서도 돈다), 표 변경은 op.batch_alter_table,
  고정 DDL은 op.execute에 상수 문자열(조립 없음), server_default는 행이 있는 표에 NOT NULL 열을 더할 때만,
  downgrade()는 NotImplementedError(되돌리기는 백업 복원). 모델(stores/ops_repo.py)과 SQLite용 _ADD_COLUMNS·_ADD_INDEXES를 함께 고치고
  어긋남 검사(tests/unit/test_migrations.py, alembic check)가 통과해야 한다
- 이 모듈은 alembic을 import하지 않는다(SqlOpsRepo가 HEAD만 읽는다)
"""

from __future__ import annotations

from pathlib import Path

HEAD = "0001_baseline"  # 코드가 기대하는 운영 DB 개정. 개정을 더하면 함께 고친다(단위 테스트가 스크립트 디렉터리의 head와 비교한다)
SCRIPT_DIR = Path(__file__).resolve().parent  # env.py·script.py.mako·versions/
