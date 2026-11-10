"""로그인 계정·세션 표 auth_account·auth_session(KAN-124, docs/changes/KAN-124-auth.md).

Revision ID: 0004_auth
Revises: 0003_doc_plan
Create Date: 2026-11-11

모델(stores/ops_repo.py AuthAccountRow·AuthSessionRow)의 create_all과 같은 스키마다. 기존 표는 바꾸지 않는다(새 표 둘, 인덱스 하나).
세션 표는 계정 표에 외래 키를 두지 않는다(데모 백엔드는 계정을 파일에서 읽는다). server_default는 두지 않는다(G40).
계정 파일(AUTH_USERS_FILE)에서 옮기는 일은 개정이 아니라 `registry auth import-file --apply`가 한다.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004_auth"
down_revision: str | Sequence[str] | None = "0003_doc_plan"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table("auth_account",
        sa.Column("username_key", sa.String(length=400), nullable=False),
        sa.Column("username", sa.String(length=200), nullable=False),
        sa.Column("role", sa.String(length=16), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("password_hash", sa.String(length=200), nullable=False),
        sa.Column("created_at", sa.String(), nullable=False),
        sa.Column("updated_at", sa.String(), nullable=False),
        sa.PrimaryKeyConstraint("username_key", name=op.f("pk_auth_account"))
    )
    op.create_table("auth_session",
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("username_key", sa.String(length=400), nullable=False),
        sa.Column("fingerprint", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.String(), nullable=False),
        sa.Column("last_seen_at", sa.String(), nullable=False),
        sa.PrimaryKeyConstraint("token_hash", name=op.f("pk_auth_session"))
    )
    op.create_index("ix_auth_session_username_key", "auth_session", ["username_key"], unique=False)


def downgrade() -> None:
    raise NotImplementedError("운영 DB 개정은 되돌리지 않는다. 백업으로 복원한다(CR-009 G11 ④)")
