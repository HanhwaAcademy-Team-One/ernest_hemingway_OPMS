"""기준 개정: CR-009 C9-U1 시점의 운영 DB 스키마 그대로(표 13개, 인덱스·고유 제약·외래 키, 모델 밖 표시 번호 고유 인덱스 둘).

Revision ID: 0001_baseline
Revises:
Create Date: 2026-11-02

모델(stores/ops_repo.py, 이름 규칙 NAMING 적용)의 create_all과 같은 스키마다(G11·G39). autogenerate 초안을 사람이 확인했다.
방언 분기가 없어 SQLite에서도 돈다(어긋남 검사). server_default는 두지 않는다(G40: 기본값은 모두 Python 쪽).
new_part_event.id는 PostgreSQL에서 SERIAL(시퀀스 CACHE 1), SQLite에서 AUTOINCREMENT다(G12, 표 인자 sqlite_autoincrement).
표시 번호 고유 인덱스 둘(uq_review_task_review_no·uq_source_doc_doc_no)은 모델 밖(ops_repo._UNIQUE_INDEXES, CR-008 P20)이라
여기서 함께 만든다. id_sequence 행은 미리 넣지 않는다(G16).
CR-010 C10-0의 ontology_proposal_decision(판단 기록)이 먼저 머지돼 이 개정에 함께 담았다(G41).
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0001_baseline"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table("api_action",
        sa.Column("action_id", sa.String(length=40), nullable=False),
        sa.Column("review_id", sa.String(length=26), nullable=False),
        sa.Column("review_round", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("request", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("result", sa.JSON(), nullable=True),
        sa.Column("error", sa.String(), nullable=True),
        sa.Column("created_at", sa.String(), nullable=False),
        sa.Column("updated_at", sa.String(), nullable=False),
        sa.PrimaryKeyConstraint("action_id", name=op.f("pk_api_action"))
    )
    op.create_index(op.f("ix_api_action_review_id"), "api_action", ["review_id"], unique=False)
    op.create_table("draft_edit",
        sa.Column("review_id", sa.String(length=26), nullable=False),
        sa.Column("prop_key", sa.String(length=64), nullable=False),
        sa.Column("review_round", sa.Integer(), nullable=False),
        sa.Column("value", sa.JSON(), nullable=True),
        sa.Column("saved_by", sa.String(), nullable=False),
        sa.Column("saved_at", sa.String(), nullable=False),
        sa.PrimaryKeyConstraint("review_id", "prop_key", name=op.f("pk_draft_edit"))
    )
    op.create_table("evidence",
        sa.Column("review_id", sa.String(length=26), nullable=False),
        sa.Column("prop_key", sa.String(length=64), nullable=False),
        sa.Column("value", sa.JSON(), nullable=True),
        sa.Column("unit", sa.String(), nullable=True),
        sa.Column("raw_value", sa.String(), nullable=True),
        sa.Column("candidates", sa.JSON(), nullable=True),
        sa.Column("raw_text", sa.String(), nullable=True),
        sa.Column("block_id", sa.String(), nullable=True),
        sa.Column("methods", sa.JSON(), nullable=True),
        sa.Column("confidence", sa.Double(), nullable=True),
        sa.Column("trace_id", sa.String(), nullable=True),
        sa.Column("source", sa.String(), nullable=True),
        sa.Column("final_value", sa.JSON(), nullable=True),
        sa.Column("differs", sa.Boolean(), nullable=True),
        sa.Column("updated_at", sa.String(), nullable=False),
        sa.PrimaryKeyConstraint("review_id", "prop_key", name=op.f("pk_evidence"))
    )
    op.create_table("evidence_event",
        sa.Column("event_key", sa.String(length=160), nullable=False),
        sa.Column("review_id", sa.String(length=26), nullable=False),
        sa.Column("prop_key", sa.String(length=64), nullable=False),
        sa.Column("stage", sa.String(length=16), nullable=False),
        sa.Column("review_round", sa.Integer(), nullable=False),
        sa.Column("retry_count", sa.Integer(), nullable=False),
        sa.Column("actor", sa.String(), nullable=False),
        sa.Column("value", sa.JSON(), nullable=True),
        sa.Column("unit", sa.String(), nullable=True),
        sa.Column("raw_value", sa.String(), nullable=True),
        sa.Column("methods", sa.JSON(), nullable=True),
        sa.Column("confidence", sa.Double(), nullable=True),
        sa.Column("trace_id", sa.String(), nullable=True),
        sa.Column("ontology_version", sa.String(), nullable=True),
        sa.Column("created_at", sa.String(), nullable=False),
        sa.PrimaryKeyConstraint("event_key", name=op.f("pk_evidence_event"))
    )
    op.create_index(op.f("ix_evidence_event_review_id"), "evidence_event", ["review_id"], unique=False)
    op.create_table("id_sequence",
        sa.Column("name", sa.String(length=16), nullable=False),
        sa.Column("next_value", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("name", name=op.f("pk_id_sequence"))
    )
    op.create_table("new_part_event",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("review_id", sa.String(length=26), nullable=False),
        sa.Column("part_no", sa.String(length=32), nullable=False),
        sa.Column("class_code", sa.String(length=64), nullable=False),
        sa.Column("family_root", sa.String(), nullable=False),
        sa.Column("blocking_key", sa.String(), nullable=True),
        sa.Column("ontology_version", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.String(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_new_part_event")),
        sa.UniqueConstraint("review_id", name="uq_new_part_event_review"),
        sqlite_autoincrement=True
    )
    op.create_index("ix_new_part_event_family", "new_part_event", ["family_root", "id"], unique=False)
    op.create_table("review_action",
        sa.Column("action_id", sa.String(length=40), nullable=False),
        sa.Column("review_id", sa.String(length=26), nullable=False),
        sa.Column("review_round", sa.Integer(), nullable=False),
        sa.Column("reviewer", sa.String(), nullable=False),
        sa.Column("action", sa.String(length=16), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.String(), nullable=False),
        sa.PrimaryKeyConstraint("action_id", name=op.f("pk_review_action"))
    )
    op.create_index(op.f("ix_review_action_review_id"), "review_action", ["review_id"], unique=False)
    op.create_table("source_doc",
        sa.Column("doc_id", sa.String(length=26), nullable=False),
        sa.Column("doc_no", sa.String(length=32), nullable=False),
        sa.Column("filename", sa.String(), nullable=False),
        sa.Column("path", sa.String(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("supplier", sa.String(), nullable=True),
        sa.Column("supplier_part_no", sa.String(), nullable=True),
        sa.Column("uploaded_at", sa.String(), nullable=False),
        sa.Column("storage_key", sa.String(length=64), nullable=True),
        sa.Column("batch_id", sa.String(length=26), nullable=True),
        sa.Column("relative_path", sa.String(), nullable=True),
        sa.PrimaryKeyConstraint("doc_id", name=op.f("pk_source_doc"))
    )
    op.create_index(op.f("ix_source_doc_batch_id"), "source_doc", ["batch_id"], unique=False)
    op.create_index("uq_source_doc_storage_key", "source_doc", ["storage_key"], unique=True)
    op.create_table("upload_batch",
        sa.Column("batch_id", sa.String(length=26), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("filename", sa.String(), nullable=False),
        sa.Column("storage_key", sa.String(length=64), nullable=True),
        sa.Column("sha256", sa.String(length=64), nullable=True),
        sa.Column("size_bytes", sa.Integer(), nullable=True),
        sa.Column("supplier", sa.String(), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("member_count", sa.Integer(), nullable=False),
        sa.Column("skipped", sa.JSON(), nullable=False),
        sa.Column("uploaded_at", sa.String(), nullable=False),
        sa.Column("updated_at", sa.String(), nullable=False),
        sa.PrimaryKeyConstraint("batch_id", name=op.f("pk_upload_batch"))
    )
    op.create_index(op.f("ix_upload_batch_status"), "upload_batch", ["status"], unique=False)
    op.create_index("uq_upload_batch_storage_key", "upload_batch", ["storage_key"], unique=True)
    op.create_table("review_task",
        sa.Column("review_id", sa.String(length=26), nullable=False),
        sa.Column("review_no", sa.String(length=32), nullable=False),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("doc_id", sa.String(length=26), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("current_stage", sa.String(), nullable=True),
        sa.Column("class_code", sa.String(), nullable=True),
        sa.Column("ontology_version", sa.String(), nullable=True),
        sa.Column("model", sa.String(), nullable=True),
        sa.Column("prompt_versions", sa.JSON(), nullable=True),
        sa.Column("reserved_part_no", sa.String(), nullable=True),
        sa.Column("part_no", sa.String(), nullable=True),
        sa.Column("review_round", sa.Integer(), nullable=False),
        sa.Column("failed_reason", sa.String(), nullable=True),
        sa.Column("langsmith_thread", sa.String(), nullable=True),
        sa.Column("queue_group", sa.String(length=16), nullable=True),
        sa.Column("dedupe_family", sa.String(), nullable=True),
        sa.Column("dedupe_blocking_key", sa.String(), nullable=True),
        sa.Column("dedupe_watermark", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.String(), nullable=False),
        sa.Column("updated_at", sa.String(), nullable=False),
        sa.ForeignKeyConstraint(["doc_id"], ["source_doc.doc_id"], name=op.f("fk_review_task_doc_id_source_doc")),
        sa.PrimaryKeyConstraint("review_id", name=op.f("pk_review_task"))
    )
    op.create_table("ontology_proposal",
        sa.Column("proposal_id", sa.String(length=26), nullable=False),
        sa.Column("proposal_key", sa.String(length=200), nullable=False),
        sa.Column("review_id", sa.String(length=26), nullable=False),
        sa.Column("doc_id", sa.String(length=26), nullable=False),
        sa.Column("review_round", sa.Integer(), nullable=False),
        sa.Column("base_version", sa.String(length=32), nullable=False),
        sa.Column("prompt_version", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("requested_by", sa.String(length=200), nullable=False),
        sa.Column("requested_at", sa.String(), nullable=False),
        sa.Column("request_count", sa.Integer(), nullable=False),
        sa.Column("last_requested_by", sa.String(length=200), nullable=False),
        sa.Column("last_requested_at", sa.String(), nullable=False),
        sa.Column("llm_output", sa.JSON(), nullable=True),
        sa.Column("draft", sa.JSON(), nullable=True),
        sa.Column("edited", sa.JSON(), nullable=True),
        sa.Column("check_result", sa.JSON(), nullable=True),
        sa.Column("new_codes", sa.JSON(), nullable=False),
        sa.Column("target_class", sa.String(length=64), nullable=True),
        sa.Column("error_code", sa.String(length=32), nullable=True),
        sa.Column("error", sa.String(), nullable=True),
        sa.Column("decided_by", sa.String(length=200), nullable=True),
        sa.Column("decided_at", sa.String(), nullable=True),
        sa.Column("decision_reason", sa.String(), nullable=True),
        sa.Column("target_version", sa.String(length=32), nullable=True),
        sa.Column("applied_version", sa.String(length=32), nullable=True),
        sa.Column("superseded_by", sa.String(length=26), nullable=True),
        sa.Column("trace_id", sa.String(length=64), nullable=True),
        sa.Column("updated_at", sa.String(), nullable=False),
        sa.ForeignKeyConstraint(["review_id"], ["review_task.review_id"],
                                name=op.f("fk_ontology_proposal_review_id_review_task")),
        sa.PrimaryKeyConstraint("proposal_id", name=op.f("pk_ontology_proposal")),
        sa.UniqueConstraint("proposal_key", name="uq_ontology_proposal_key")
    )
    op.create_index(op.f("ix_ontology_proposal_review_id"), "ontology_proposal", ["review_id"], unique=False)
    op.create_index(op.f("ix_ontology_proposal_status"), "ontology_proposal", ["status"], unique=False)
    op.create_table("review_payload",
        sa.Column("review_id", sa.String(length=26), nullable=False),
        sa.Column("review_round", sa.Integer(), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.String(), nullable=False),
        sa.ForeignKeyConstraint(["review_id"], ["review_task.review_id"],
                                name=op.f("fk_review_payload_review_id_review_task")),
        sa.PrimaryKeyConstraint("review_id", "review_round", name=op.f("pk_review_payload"))
    )
    op.create_table("ontology_proposal_decision",
        sa.Column("decision_id", sa.String(length=26), nullable=False),
        sa.Column("proposal_id", sa.String(length=26), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("decision", sa.String(length=16), nullable=False),
        sa.Column("from_status", sa.String(length=16), nullable=False),
        sa.Column("to_status", sa.String(length=16), nullable=False),
        sa.Column("reviewer", sa.String(length=200), nullable=False),
        sa.Column("comment", sa.Text(), nullable=False),
        sa.Column("channel", sa.String(length=8), nullable=False),
        sa.Column("content_digest", sa.String(length=80), nullable=False),
        sa.Column("basis_version", sa.String(length=32), nullable=True),
        sa.Column("decided_at", sa.String(), nullable=False),
        sa.ForeignKeyConstraint(["proposal_id"], ["ontology_proposal.proposal_id"],
                                name=op.f("fk_ontology_proposal_decision_proposal_id_ontology_proposal")),
        sa.PrimaryKeyConstraint("decision_id", name=op.f("pk_ontology_proposal_decision")),
        sa.UniqueConstraint("proposal_id", "seq", name=op.f("uq_ontology_proposal_decision_proposal_id_seq"))
    )

    # 모델 밖 표시 번호 고유 인덱스(BUG-004 방어, CR-008 P20). SQLite 엔진 생성의 _ensure_unique_indexes와 같은 이름·열
    op.create_index("uq_review_task_review_no", "review_task", ["review_no"], unique=True)
    op.create_index("uq_source_doc_doc_no", "source_doc", ["doc_no"], unique=True)


def downgrade() -> None:
    raise NotImplementedError("운영 DB 개정은 되돌리지 않는다. 백업으로 복원한다(CR-009 G11 ④)")
