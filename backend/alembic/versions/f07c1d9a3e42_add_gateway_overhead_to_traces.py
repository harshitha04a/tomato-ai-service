"""Add measured gateway-only overhead to traces.

Revision ID: f07c1d9a3e42
Revises: e14b5a6c9702
Create Date: 2026-12-23
"""

from alembic import op
import sqlalchemy as sa


revision = "f07c1d9a3e42"
down_revision = "e14b5a6c9702"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "traces",
        sa.Column(
            "gateway_overhead_ms",
            sa.Integer(),
            server_default="0",
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_column("traces", "gateway_overhead_ms")
