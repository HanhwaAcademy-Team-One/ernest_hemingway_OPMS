"""${message}

Revision ID: ${up_revision}
Revises: ${down_revision | comma,n}
Create Date: ${create_date}

작성 규칙(registry/migrations/__init__.py): 방언 분기 없음, 표 변경은 op.batch_alter_table, 고정 DDL은 상수 문자열,
server_default는 행이 있는 표에 NOT NULL 열을 더할 때만, downgrade는 NotImplementedError. HEAD를 함께 고친다.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
${imports if imports else ""}

revision: str = ${repr(up_revision)}
down_revision: str | Sequence[str] | None = ${repr(down_revision)}
branch_labels: str | Sequence[str] | None = ${repr(branch_labels)}
depends_on: str | Sequence[str] | None = ${repr(depends_on)}


def upgrade() -> None:
    ${upgrades if upgrades else "pass"}


def downgrade() -> None:
    raise NotImplementedError("운영 DB 개정은 되돌리지 않는다. 백업으로 복원한다(CR-009 G11 ④)")
