"""영속 작업 큐의 작업 행 표 job(CR-009 C9-U3, G20~G28).

Revision ID: 0002_job
Revises: 0001_baseline
Create Date: 2026-11-02

모델(stores/ops_repo.py JobRow)의 create_all과 같은 스키마다. 기존 표는 바꾸지 않는다(새 표 하나, 인덱스 넷).
부분 고유 인덱스 둘(uq_job_running_review·uq_job_action)의 조건은 모델의 상수(ops_repo.JOB_RUNNING_WHERE·JOB_ACTION_WHERE)와
같은 문장을 여기 고정해 둔다(개정은 모델이 나중에 바뀌어도 그대로여야 한다. 같음은 tests/unit/test_job_store.py가 본다).
sqlite_where·postgresql_where 둘 다 주는 것은 방언 분기가 아니라 인덱스 정의다(같은 문장, 둘 다 부분 인덱스).
server_default는 두지 않는다(G40).
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

JOB_RUNNING_WHERE = "status = 'running'"
JOB_ACTION_WHERE = "action_id IS NOT NULL"

revision: str = "0002_job"
down_revision: str | Sequence[str] | None = "0001_baseline"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table("job",
        sa.Column("job_id", sa.String(length=26), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("review_id", sa.String(length=26), nullable=False),
        sa.Column("action_id", sa.String(length=40), nullable=True),
        sa.Column("proposal_id", sa.String(length=26), nullable=True),
        sa.Column("decision", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("claimed_by", sa.String(length=120), nullable=True),
        sa.Column("claimed_at", sa.String(), nullable=True),
        sa.Column("heartbeat_at", sa.String(), nullable=True),
        sa.Column("error", sa.String(), nullable=True),
        sa.Column("created_at", sa.String(), nullable=False),
        sa.Column("updated_at", sa.String(), nullable=False),
        sa.PrimaryKeyConstraint("job_id", name=op.f("pk_job"))
    )
    op.create_index("ix_job_queued", "job", ["status", "created_at", "job_id"], unique=False)
    op.create_index("ix_job_review", "job", ["review_id", "status"], unique=False)
    op.create_index("uq_job_running_review", "job", ["review_id"], unique=True,
                    sqlite_where=sa.text(JOB_RUNNING_WHERE), postgresql_where=sa.text(JOB_RUNNING_WHERE))
    op.create_index("uq_job_action", "job", ["action_id"], unique=True,
                    sqlite_where=sa.text(JOB_ACTION_WHERE), postgresql_where=sa.text(JOB_ACTION_WHERE))


def downgrade() -> None:
    raise NotImplementedError("운영 DB 개정은 되돌리지 않는다. 백업으로 복원한다(CR-009 G11 ④)")
