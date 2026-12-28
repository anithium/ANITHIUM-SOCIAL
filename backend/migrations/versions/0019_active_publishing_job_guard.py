"""Prevent multiple active publishing jobs for one post variant."""

from alembic import op
import sqlalchemy as sa


revision = "0019_active_job_guard"
down_revision = "0018_pub_attempt_history"
branch_labels = None
depends_on = None


def upgrade() -> None:
    connection = op.get_bind()
    duplicates = connection.execute(
        sa.text(
            """
            SELECT post_variant_id, COUNT(*) AS active_count
            FROM publishing_jobs
            WHERE status IN ('scheduled', 'processing')
            GROUP BY post_variant_id
            HAVING COUNT(*) > 1
            LIMIT 5
            """
        )
    ).all()
    if duplicates:
        raise RuntimeError(
            "Cannot add active publishing-job uniqueness guard: duplicate active "
            "jobs exist for one or more post variants. Inspect publishing_jobs "
            "and resolve these records before retrying migration 0019."
        )

    op.create_index(
        "uq_publishing_jobs_active_variant",
        "publishing_jobs",
        ["post_variant_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('scheduled', 'processing')"),
    )


def downgrade() -> None:
    op.drop_index(
        "uq_publishing_jobs_active_variant",
        table_name="publishing_jobs",
    )
