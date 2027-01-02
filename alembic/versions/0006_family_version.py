"""Add family_files.family_version

Revision ID: 0006_family_version
Revises: 0005_user_sessions
Create Date: 2027-01-01
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0006_family_version"
down_revision: Union[str, None] = "0005_user_sessions"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "family_files",
        sa.Column(
            "family_version",
            sa.String(length=32),
            nullable=False,
            server_default="1.0.0",
        ),
    )
    op.execute(sa.text("UPDATE family_files SET family_version = '1.0.0'"))


def downgrade() -> None:
    op.drop_column("family_files", "family_version")
