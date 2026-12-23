"""Add team-level automatic routing strategy.

Revision ID: c4b0f7e2a901
Revises: 47f208fcdc1f
Create Date: 2026-12-22
"""

from alembic import op
import sqlalchemy as sa


revision = "c4b0f7e2a901"
down_revision = "47f208fcdc1f"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "teams",
        sa.Column(
            "routing_strategy",
            sa.String(length=32),
            server_default="best-quality",
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_column("teams", "routing_strategy")
