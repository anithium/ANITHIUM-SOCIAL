from app.db.models import Notification, PostVariant, PublishingJob, SocialAccount


def test_publishing_analytics_join_columns_have_indexes() -> None:
    publishing_job_indexes = {index.name for index in PublishingJob.__table__.indexes}
    post_variant_indexes = {index.name for index in PostVariant.__table__.indexes}

    assert "ix_publishing_jobs_post_variant_id" in publishing_job_indexes
    assert "ix_post_variants_social_account_id" in post_variant_indexes


def test_unread_notifications_have_workspace_scoped_index() -> None:
    notification_indexes = {index.name for index in Notification.__table__.indexes}

    assert "ix_notifications_user_workspace_unread" in notification_indexes
    assert "ix_notifications_user_unread" not in notification_indexes


def test_instagram_accounts_track_insights_sync_cursor() -> None:
    assert "last_insights_synced_at" in SocialAccount.__table__.columns


def test_instagram_accounts_track_token_check_attempts() -> None:
    assert "last_token_check_attempted_at" in SocialAccount.__table__.columns


def test_social_account_worker_cursors_have_matching_indexes() -> None:
    index_names = {index.name for index in SocialAccount.__table__.indexes}

    assert "ix_social_accounts_insights_sync_cursor" in index_names
    assert "ix_social_accounts_token_attempt_cursor" in index_names
