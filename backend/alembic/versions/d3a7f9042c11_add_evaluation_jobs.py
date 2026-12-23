"""Add persistent evaluation jobs.

Revision ID: d3a7f9042c11
Revises: c4b0f7e2a901
Create Date: 2026-12-23
"""

from alembic import op
import sqlalchemy as sa


revision = "d3a7f9042c11"
down_revision = "c4b0f7e2a901"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "evaluation_jobs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("team_id", sa.Uuid(), nullable=False),
        sa.Column("api_key_id", sa.Uuid(), nullable=False),
        sa.Column("dataset_id", sa.Uuid(), nullable=False),
        sa.Column("run_ids", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(length=30), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["api_key_id"], ["api_keys.id"]),
        sa.ForeignKeyConstraint(["dataset_id"], ["evaluation_datasets.id"]),
        sa.ForeignKeyConstraint(["team_id"], ["teams.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_evaluation_jobs_team_id",
        "evaluation_jobs",
        ["team_id"],
    )
    op.create_index(
        "ix_evaluation_jobs_api_key_id",
        "evaluation_jobs",
        ["api_key_id"],
    )
    op.create_index(
        "ix_evaluation_jobs_dataset_id",
        "evaluation_jobs",
        ["dataset_id"],
    )
    op.create_index(
        "ix_evaluation_jobs_status",
        "evaluation_jobs",
        ["status"],
    )


def downgrade() -> None:
    op.drop_index("ix_evaluation_jobs_status", table_name="evaluation_jobs")
    op.drop_index("ix_evaluation_jobs_dataset_id", table_name="evaluation_jobs")
    op.drop_index("ix_evaluation_jobs_api_key_id", table_name="evaluation_jobs")
    op.drop_index("ix_evaluation_jobs_team_id", table_name="evaluation_jobs")
    op.drop_table("evaluation_jobs")
