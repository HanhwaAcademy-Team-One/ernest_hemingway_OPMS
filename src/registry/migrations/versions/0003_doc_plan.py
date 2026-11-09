"""문서 계획 열(CR-012 4.6절): source_doc 계획 아홉 열, review_task 후보 넷, 후보 번호 고유 인덱스.

Revision ID: 0003_doc_plan
Revises: 0002_job
Create Date: 2026-11-06

모델(stores/ops_repo.py SourceDocRow·ReviewTaskRow)의 create_all과 같은 스키마다. 새 열은 모두 널 허용(기존 행은 NULL)이고,
supplier_part_no_withheld만 NOT NULL + server_default false다(행이 있는 표에 NOT NULL 열을 더하므로 G40의 예외, 기존 행은 false).
uq_review_task_doc_candidate는 (doc_id, candidate_no) 고유 인덱스이고 candidate_no가 NULL인 행(계획 전)은 여러 개 허용한다
(SQLite·PostgreSQL 공통, 부분 인덱스 조건이 필요 없다). 이전 명령은 필요 없다.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003_doc_plan"
down_revision: str | Sequence[str] | None = "0002_job"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("source_doc", schema=None) as batch_op:
        batch_op.add_column(sa.Column("plan_method", sa.String(length=16), nullable=True))
        batch_op.add_column(sa.Column("plan_version", sa.String(length=32), nullable=True))
        batch_op.add_column(sa.Column("candidate_count", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("plan_signals", sa.JSON(none_as_null=True), nullable=True))
        batch_op.add_column(sa.Column("supplier_part_no_withheld", sa.Boolean(), server_default=sa.false(), nullable=False))
        batch_op.add_column(sa.Column("plan_status", sa.String(length=16), nullable=True))
        batch_op.add_column(sa.Column("plan_proposal", sa.JSON(none_as_null=True), nullable=True))
        batch_op.add_column(sa.Column("plan_decided_by", sa.String(length=200), nullable=True))
        batch_op.add_column(sa.Column("plan_decided_at", sa.String(), nullable=True))
    with op.batch_alter_table("review_task", schema=None) as batch_op:
        batch_op.add_column(sa.Column("candidate_no", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("candidate_block_ids", sa.JSON(none_as_null=True), nullable=True))
        batch_op.add_column(sa.Column("common_block_ids", sa.JSON(none_as_null=True), nullable=True))
        batch_op.add_column(sa.Column("candidate_label", sa.String(length=200), nullable=True))
    op.create_index("uq_review_task_doc_candidate", "review_task", ["doc_id", "candidate_no"], unique=True)


def downgrade() -> None:
    raise NotImplementedError("운영 DB 개정은 되돌리지 않는다. 백업으로 복원한다(CR-009 G11 ④)")
