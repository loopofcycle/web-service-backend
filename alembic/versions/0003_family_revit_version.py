"""Add family_files.revit_version

Revision ID: 0003_family_revit_version
Revises: 0002_projects_files_users
Create Date: 2026-09-10
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0003_family_revit_version"
down_revision: Union[str, None] = "0002_projects_files_users"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "family_files",
        sa.Column(
            "revit_version",
            sa.String(length=32),
            nullable=False,
            server_default="2022",
        ),
    )
    op.execute(sa.text("UPDATE family_files SET revit_version = '2022'"))


def downgrade() -> None:
    op.drop_column("family_files", "revit_version")
