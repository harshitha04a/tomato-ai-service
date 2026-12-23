
"""complete platform foundation schema

Revision ID: 47f208fcdc1f
Revises: 57c081b44046
Create Date: 2026-12-22 10:52:37.161807
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "47f208fcdc1f"
down_revision: Union[str, Sequence[str], None] = "57c081b44046"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""

    # Provider configuration fields.
    # Temporary server defaults safely backfill existing rows.
    op.add_column(
        "provider_configs",
        sa.Column(
            "quality_score",
            sa.Float(),
            nullable=False,
            server_default=sa.text("0.8"),
        ),
    )
    op.add_column(
        "provider_configs",
        sa.Column(
            "input_cost_per_1k_tokens_inr",
            sa.Numeric(precision=12, scale=6),
            nullable=False,
            server_default=sa.text("0"),
        ),
    )
    op.add_column(
        "provider_configs",
        sa.Column(
            "output_cost_per_1k_tokens_inr",
            sa.Numeric(precision=12, scale=6),
            nullable=False,
            server_default=sa.text("0"),
        ),
    )
    op.add_column(
        "provider_configs",
        sa.Column(
            "priority",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("100"),
        ),
    )

    # Routing policy.
    op.add_column(
        "routing_policies",
        sa.Column(
            "fallback_enabled",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("true"),
        ),
    )

    # Team token budget.
    op.add_column(
        "teams",
        sa.Column(
            "token_budget",
            sa.Integer(),
            nullable=False,
            server_default="1000000",
        ),
    )

    # Trace metadata and API key relationship.
    op.add_column(
        "traces",
        sa.Column("request_id", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "traces",
        sa.Column("api_key_id", sa.Uuid(), nullable=True),
    )
    op.add_column(
        "traces",
        sa.Column("error_type", sa.String(length=100), nullable=True),
    )

    op.create_index(
        "ix_traces_api_key_id",
        "traces",
        ["api_key_id"],
        unique=False,
    )
    op.create_index(
        "ix_traces_request_id",
        "traces",
        ["request_id"],
        unique=False,
    )
    op.create_foreign_key(
        "fk_traces_api_key_id_api_keys",
        "traces",
        "api_keys",
        ["api_key_id"],
        ["id"],
    )

    # Usage record metadata and API key relationship.
    op.add_column(
        "usage_records",
        sa.Column("api_key_id", sa.Uuid(), nullable=True),
    )
    op.add_column(
        "usage_records",
        sa.Column("request_id", sa.String(length=64), nullable=True),
    )

    op.create_index(
        "ix_usage_records_api_key_id",
        "usage_records",
        ["api_key_id"],
        unique=False,
    )
    op.create_index(
        "ix_usage_records_request_id",
        "usage_records",
        ["request_id"],
        unique=False,
    )
    op.create_foreign_key(
        "fk_usage_records_api_key_id_api_keys",
        "usage_records",
        "api_keys",
        ["api_key_id"],
        ["id"],
    )

    # Remove temporary defaults. New ORM-created records use model defaults.
    op.alter_column("provider_configs", "quality_score", server_default=None)
    op.alter_column(
        "provider_configs",
        "input_cost_per_1k_tokens_inr",
        server_default=None,
    )
    op.alter_column(
        "provider_configs",
        "output_cost_per_1k_tokens_inr",
        server_default=None,
    )
    op.alter_column("provider_configs", "priority", server_default=None)
    op.alter_column("routing_policies", "fallback_enabled", server_default=None)


def downgrade() -> None:
    """Revert platform foundation schema."""

    # Usage records.
    op.drop_constraint(
        "fk_usage_records_api_key_id_api_keys",
        "usage_records",
        type_="foreignkey",
    )
    op.drop_index("ix_usage_records_request_id", table_name="usage_records")
    op.drop_index("ix_usage_records_api_key_id", table_name="usage_records")
    op.drop_column("usage_records", "request_id")
    op.drop_column("usage_records", "api_key_id")

    # Traces.
    op.drop_constraint(
        "fk_traces_api_key_id_api_keys",
        "traces",
        type_="foreignkey",
    )
    op.drop_index("ix_traces_request_id", table_name="traces")
    op.drop_index("ix_traces_api_key_id", table_name="traces")
    op.drop_column("traces", "error_type")
    op.drop_column("traces", "api_key_id")
    op.drop_column("traces", "request_id")

    # Team and routing fields.
    op.drop_column("teams", "token_budget")
    op.drop_column("routing_policies", "fallback_enabled")

    # Provider configuration fields.
    op.drop_column("provider_configs", "priority")
    op.drop_column("provider_configs", "output_cost_per_1k_tokens_inr")
    op.drop_column("provider_configs", "input_cost_per_1k_tokens_inr")
    op.drop_column("provider_configs", "quality_score")
