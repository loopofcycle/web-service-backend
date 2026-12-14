"""Worker activity logs

Revision ID: 0004_worker_logs
Revises: 0003_family_revit_version
Create Date: 2026-09-11
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0004_worker_logs"
down_revision: Union[str, None] = "0003_family_revit_version"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "worker_logs",
        sa.Column("worker_name", sa.String(length=256), nullable=True),
        sa.Column("task_name", sa.String(length=128), nullable=True),
        sa.Column("task_id", sa.String(length=128), nullable=True),
        sa.Column("target_id", sa.String(length=64), nullable=True),
        sa.Column("level", sa.String(length=32), server_default="info", nullable=False),
        sa.Column("event", sa.String(length=64), nullable=True),
        sa.Column("message", sa.String(length=2048), nullable=False),
        sa.Column("details", sa.Text(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("id"),
    )
    op.create_index("ix_worker_logs_created_at", "worker_logs", ["created_at"])
    op.create_index("ix_worker_logs_level", "worker_logs", ["level"])
    op.create_index("ix_worker_logs_target_id", "worker_logs", ["target_id"])


def downgrade() -> None:
    op.drop_index("ix_worker_logs_target_id", table_name="worker_logs")
    op.drop_index("ix_worker_logs_level", table_name="worker_logs")
    op.drop_index("ix_worker_logs_created_at", table_name="worker_logs")
    op.drop_table("worker_logs")
