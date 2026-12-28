"""Store a bounded publishing lifecycle history on each job."""

from alembic import op
import sqlalchemy as sa


revision = "0018_pub_attempt_history"
down_revision = "0017_ig_token_attempt_cursor"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "publishing_jobs",
        sa.Column(
            "attempt_history",
            sa.JSON(),
            server_default=sa.text("'[]'::json"),
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_column("publishing_jobs", "attempt_history")
