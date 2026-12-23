"""Add opt-in team A/B routing settings.

Revision ID: e14b5a6c9702
Revises: d3a7f9042c11
Create Date: 2026-12-23
"""

from alembic import op
import sqlalchemy as sa


revision = "e14b5a6c9702"
down_revision = "d3a7f9042c11"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "teams",
        sa.Column(
            "ab_test_enabled",
            sa.Boolean(),
            server_default=sa.false(),
            nullable=False,
        ),
    )
    op.add_column(
        "teams",
        sa.Column("ab_candidate_provider", sa.String(length=100), nullable=True),
    )
    op.add_column(
        "teams",
        sa.Column(
            "ab_traffic_percent",
            sa.Integer(),
            server_default="10",
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_column("teams", "ab_traffic_percent")
    op.drop_column("teams", "ab_candidate_provider")
    op.drop_column("teams", "ab_test_enabled")
