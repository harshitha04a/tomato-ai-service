"""Persist shadow traffic comparison outcomes.

Revision ID: a4389b2e71f0
Revises: f07c1d9a3e42
Create Date: 2026-12-23
"""

from alembic import op
import sqlalchemy as sa


revision = "a4389b2e71f0"
down_revision = "f07c1d9a3e42"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "shadow_comparisons",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("team_id", sa.Uuid(), nullable=False),
        sa.Column("request_id", sa.String(length=64), nullable=False),
        sa.Column("primary_provider", sa.String(length=100), nullable=False),
        sa.Column("candidate_provider", sa.String(length=100), nullable=False),
        sa.Column("primary_model", sa.String(length=150), nullable=False),
        sa.Column("candidate_model", sa.String(length=150), nullable=False),
        sa.Column("primary_status", sa.String(length=30), nullable=False),
        sa.Column("candidate_status", sa.String(length=30), nullable=False),
        sa.Column("primary_latency_ms", sa.Integer(), nullable=False),
        sa.Column("candidate_latency_ms", sa.Integer(), nullable=False),
        sa.Column(
            "primary_cost_inr",
            sa.Numeric(precision=12, scale=6),
            server_default="0",
            nullable=False,
        ),
        sa.Column(
            "candidate_cost_inr",
            sa.Numeric(precision=12, scale=6),
            server_default="0",
            nullable=False,
        ),
        sa.Column("output_similarity", sa.Float(), nullable=True),
        sa.Column("routing_variant", sa.String(length=20), nullable=True),
        sa.Column("error_type", sa.String(length=100), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["team_id"], ["teams.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("request_id"),
    )
    op.create_index("ix_shadow_comparisons_team_id", "shadow_comparisons", ["team_id"])
    op.create_index(
        "ix_shadow_comparisons_request_id",
        "shadow_comparisons",
        ["request_id"],
    )
    op.create_index(
        "ix_shadow_comparisons_created_at",
        "shadow_comparisons",
        ["created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_shadow_comparisons_created_at", table_name="shadow_comparisons")
    op.drop_index("ix_shadow_comparisons_request_id", table_name="shadow_comparisons")
    op.drop_index("ix_shadow_comparisons_team_id", table_name="shadow_comparisons")
    op.drop_table("shadow_comparisons")
