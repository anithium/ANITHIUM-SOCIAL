from app.db.models import PostVariant, PublishingJob


def test_publishing_analytics_join_columns_have_indexes() -> None:
    publishing_job_indexes = {index.name for index in PublishingJob.__table__.indexes}
    post_variant_indexes = {index.name for index in PostVariant.__table__.indexes}

    assert "ix_publishing_jobs_post_variant_id" in publishing_job_indexes
    assert "ix_post_variants_social_account_id" in post_variant_indexes
