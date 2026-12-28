import asyncio
import logging
from datetime import datetime, timedelta, timezone
from typing import Any

from arq import cron
from arq.connections import RedisSettings
from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.api.routes.posts import publish_post_now
from app.core.config import settings
from app.db.models import InstagramInsightSnapshot, Notification, Post, PostVariant, PublishingJob, SocialAccount, User, Workspace
from app.services.instagram_insights import (
    fetch_account_insights_range,
    fetch_account_profile,
    insight_snapshot_rows,
    profile_snapshot_rows,
)
from app.db.session import SessionFactory
from app.services.instagram_token_health import inspect_instagram_token, refresh_expiring_system_user_token, token_requires_reauthorization

logger = logging.getLogger(__name__)


async def startup(_: dict[str, Any]) -> None:
    """Initialize worker resources."""
    return None


async def shutdown(_: dict[str, Any]) -> None:
    """Close worker resources."""
    return None


async def worker_health_check(_: dict[str, Any]) -> dict[str, str]:
    return {"status": "ok"}


async def process_scheduled_posts(ctx: dict[str, Any]) -> dict[str, int]:
    """Claim due jobs quickly, then publish with isolated sessions and bounded concurrency."""
    now = datetime.now(timezone.utc)
    async with SessionFactory() as db:
        result = await db.execute(
            select(PublishingJob)
            .join(PostVariant, PostVariant.id == PublishingJob.post_variant_id)
            .join(Post, Post.id == PostVariant.post_id)
            .where(
                PublishingJob.status == "scheduled",
                PublishingJob.scheduled_at <= now,
                Post.status == "scheduled",
            )
            .order_by(PublishingJob.scheduled_at.asc())
            .limit(10)
            .with_for_update(skip_locked=True, of=PublishingJob)
        )
        due_jobs = result.scalars().all()
        job_ids = [job.id for job in due_jobs]
        for job in due_jobs:
            job.status = "processing"
            job.attempts += 1
            job.started_at = now
        await db.commit()

    if not job_ids:
        return {"processed": 0, "claimed": 0}

    # Keep this deliberately small: video processing can take minutes and Meta
    # may rate-limit publishing. Each task owns its own AsyncSession.
    semaphore = asyncio.Semaphore(2)

    async def publish_claimed_job(job_id: Any) -> bool:
        async with semaphore:
            async with SessionFactory() as db:
                result = await db.execute(
                    select(PublishingJob, PostVariant, Post, User)
                    .join(PostVariant, PostVariant.id == PublishingJob.post_variant_id)
                    .join(Post, Post.id == PostVariant.post_id)
                    .join(User, User.id == Post.created_by)
                    .where(PublishingJob.id == job_id)
                )
                row = result.one_or_none()
                if row is None:
                    return False

                job, variant, post, user = row
                post_id = post.id
                workspace_id = post.workspace_id
                user_id = post.created_by

                try:
                    publish_result = await publish_post_now(
                        workspace_id, post_id, user, db
                    )
                    current_job = await db.get(PublishingJob, job_id)
                    if current_job is None:
                        return False
                    current_job.provider_post_id = (
                        str(publish_result.get("provider_post_id", "")) or None
                    )
                    current_job.status = "published"
                    current_job.finished_at = datetime.now(timezone.utc)
                    current_job.last_error = None
                    db.add(
                        Notification(
                            user_id=user_id,
                            workspace_id=workspace_id,
                            post_id=post_id,
                            event_type="published",
                            title="Post published",
                            message="Your Instagram post was published successfully.",
                        )
                    )
                    await db.commit()
                    return True
                except HTTPException as exc:
                    await db.rollback()
                    current_job = await db.get(PublishingJob, job_id)
                    if current_job is not None:
                        current_job.status = (
                            "failed" if exc.status_code < 500 else "unknown"
                        )
                        current_job.last_error = str(exc.detail)[:2000]
                        current_job.finished_at = datetime.now(timezone.utc)
                        db.add(
                            Notification(
                                user_id=user_id,
                                workspace_id=workspace_id,
                                post_id=post_id,
                                event_type=current_job.status,
                                title=(
                                    "Publishing needs attention"
                                    if current_job.status == "unknown"
                                    else "Post publishing failed"
                                ),
                                message=str(exc.detail)[:500],
                            )
                        )
                        await db.commit()
                    return False
                except Exception:
                    await db.rollback()
                    logger.exception("Unexpected publishing worker error for job %s", job_id)
                    current_job = await db.get(PublishingJob, job_id)
                    if current_job is not None:
                        current_job.status = "unknown"
                        current_job.last_error = (
                            "Unexpected worker error; verify Instagram before retrying."
                        )
                        current_job.finished_at = datetime.now(timezone.utc)
                        db.add(
                            Notification(
                                user_id=user_id,
                                workspace_id=workspace_id,
                                post_id=post_id,
                                event_type="unknown",
                                title="Publishing needs attention",
                                message=(
                                    "An unexpected worker error occurred. "
                                    "Check Instagram before retrying."
                                ),
                            )
                        )
                        await db.commit()
                    return False

    results = await asyncio.gather(
        *(publish_claimed_job(job_id) for job_id in job_ids)
    )
    return {"processed": sum(results), "claimed": len(job_ids)}


def stale_job_cutoff(now: datetime | None = None) -> datetime:
    """Return the UTC threshold after which an in-flight job is considered abandoned."""
    reference = now or datetime.now(timezone.utc)
    if reference.tzinfo is None or reference.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    return reference.astimezone(timezone.utc) - timedelta(minutes=20)


async def recover_stale_publishing_jobs(ctx: dict[str, Any]) -> dict[str, int]:
    """Mark abandoned in-flight publishes as unknown; never retry uncertain provider outcomes."""
    cutoff = stale_job_cutoff()
    recovered = 0
    async with SessionFactory() as db:
        result = await db.execute(
            select(PublishingJob, PostVariant, Post)
            .join(PostVariant, PostVariant.id == PublishingJob.post_variant_id)
            .join(Post, Post.id == PostVariant.post_id)
            .where(
                PublishingJob.status == "processing",
                PublishingJob.started_at.is_not(None),
                PublishingJob.started_at <= cutoff,
            )
            .order_by(PublishingJob.started_at.asc())
            .limit(100)
            .with_for_update(skip_locked=True, of=PublishingJob)
        )
        stale_jobs = result.all()
        now = datetime.now(timezone.utc)
        for job, variant, post in stale_jobs:
            job.status = "unknown"
            job.last_error = (
                "Worker did not confirm the publishing result before its recovery timeout. "
                "Check Instagram before attempting another publish."
            )
            job.finished_at = now
            variant.status = "unknown"
            post.status = "unknown"
            db.add(Notification(user_id=post.created_by, workspace_id=post.workspace_id, post_id=post.id, event_type="unknown", title="Publishing result needs checking", message="The worker stopped before confirming this post. Check Instagram before retrying."))
            recovered += 1
        if recovered:
            await db.commit()
    return {"recovered": recovered}



async def sync_instagram_token_health(ctx: dict[str, Any]) -> dict[str, int]:
    """Inspect active Instagram credentials and flag revoked/expired accounts for reconnection."""
    checked = 0
    reconnect_required = 0
    failed = 0
    async with SessionFactory() as db:
        result = await db.execute(
            select(SocialAccount)
            .where(SocialAccount.platform == "instagram", SocialAccount.status == "active")
            .order_by(SocialAccount.last_token_check_attempted_at.asc().nullsfirst(), SocialAccount.id.asc())
            .limit(100)
        )
        accounts = result.scalars().all()
        for account in accounts:
            account_id = account.id
            try:
                now = datetime.now(timezone.utc)
                refreshed = await refresh_expiring_system_user_token(account, now=now)
                if refreshed is not None:
                    encrypted_token, refresh_metadata = refreshed
                    account.access_token_encrypted = encrypted_token
                    metadata = refresh_metadata
                    logger.info("Refreshed Instagram system-user token for account %s", account_id)
                else:
                    metadata = await inspect_instagram_token(account)
                account.token_expires_at = metadata.get("expires_at")
                account.token_data_access_expires_at = metadata.get("data_access_expires_at")
                account.token_type = metadata.get("token_type") or account.token_type
                account.last_token_checked_at = now
                if metadata.get("scopes") is not None:
                    account.scopes = metadata["scopes"]
                if token_requires_reauthorization(metadata, now):
                    account.status = "reauth_required"
                    workspace = await db.get(Workspace, account.workspace_id)
                    if workspace is not None:
                        db.add(Notification(
                            user_id=workspace.owner_id,
                            workspace_id=account.workspace_id,
                            event_type="account_reauthorization_required",
                            title="Reconnect your Instagram account",
                            message=f"{account.account_name} authorization is expired or no longer valid. Reconnect it before publishing.",
                        ))
                    reconnect_required += 1
                    pending = await db.execute(
                        select(PublishingJob, PostVariant, Post)
                        .join(PostVariant, PostVariant.id == PublishingJob.post_variant_id)
                        .join(Post, Post.id == PostVariant.post_id)
                        .where(
                            PostVariant.social_account_id == account_id,
                            PublishingJob.status == "scheduled",
                            Post.status == "scheduled",
                        )
                        .with_for_update(of=PublishingJob, skip_locked=True)
                    )
                    for job, variant, post in pending.all():
                        job.status = "failed"
                        job.finished_at = now
                        job.last_error = "Instagram account authorization is invalid. Reconnect the account, then schedule the post again."
                        post.status = "failed"
                        variant.status = "failed"
                        db.add(Notification(
                            user_id=post.created_by,
                            workspace_id=post.workspace_id,
                            post_id=post.id,
                            event_type="failed",
                            title="Scheduled post needs attention",
                            message="Instagram authorization is no longer valid. Reconnect the account and schedule this post again.",
                        ))
                checked += 1
                await db.commit()
            except HTTPException as exc:
                await db.rollback()
                failed += 1
                logger.warning("Instagram token inspection failed for account %s (HTTP %s)", account_id, exc.status_code)
                if exc.status_code == 409:
                    async with SessionFactory() as recovery_db:
                        account_row = await recovery_db.get(SocialAccount, account_id)
                        if account_row is not None and account_row.status == "active":
                            account_row.status = "reauth_required"
                            account_row.last_token_checked_at = datetime.now(timezone.utc)
                            workspace = await recovery_db.get(Workspace, account_row.workspace_id)
                            if workspace is not None:
                                recovery_db.add(Notification(
                                    user_id=workspace.owner_id,
                                    workspace_id=account_row.workspace_id,
                                    event_type="account_reauthorization_required",
                                    title="Reconnect your Instagram account",
                                    message=f"{account_row.account_name} authorization needs to be renewed. Reconnect it before publishing.",
                                ))
                            pending = await recovery_db.execute(
                                select(PublishingJob, PostVariant, Post)
                                .join(PostVariant, PostVariant.id == PublishingJob.post_variant_id)
                                .join(Post, Post.id == PostVariant.post_id)
                                .where(
                                    PostVariant.social_account_id == account_id,
                                    PublishingJob.status == "scheduled",
                                    Post.status == "scheduled",
                                )
                                .with_for_update(of=PublishingJob, skip_locked=True)
                            )
                            now = datetime.now(timezone.utc)
                            for job, variant, post in pending.all():
                                job.status = "failed"
                                job.finished_at = now
                                job.last_error = "Instagram authorization needs renewal. Reconnect the account, then schedule the post again."
                                post.status = "failed"
                                variant.status = "failed"
                                recovery_db.add(Notification(
                                    user_id=post.created_by,
                                    workspace_id=post.workspace_id,
                                    post_id=post.id,
                                    event_type="failed",
                                    title="Scheduled post needs attention",
                                    message="Instagram authorization needs renewal. Reconnect the account and schedule this post again.",
                                ))
                            await recovery_db.commit()
            except Exception:
                await db.rollback()
                failed += 1
                logger.exception("Instagram token inspection failed for account %s", account_id)

            # Track every attempt separately from the last successful inspection.
            # Transient provider errors therefore cannot starve later accounts.
            async with SessionFactory() as checkpoint_db:
                checkpoint = await checkpoint_db.get(SocialAccount, account_id)
                if checkpoint is not None:
                    checkpoint.last_token_check_attempted_at = datetime.now(timezone.utc)
                    await checkpoint_db.commit()
    return {"checked": checked, "reconnect_required": reconnect_required, "failed": failed}




async def sync_instagram_insights(ctx: dict[str, Any]) -> dict[str, int]:
    """Collect daily profile counters and eligible Instagram insight snapshots."""
    today = datetime.now(timezone.utc).date()
    accounts_processed = 0
    snapshots_saved = 0
    accounts_failed = 0

    async with SessionFactory() as db:
        result = await db.execute(
            select(SocialAccount)
            .where(
                SocialAccount.platform == "instagram",
                SocialAccount.status == "active",
            )
            .order_by(SocialAccount.last_insights_synced_at.asc().nullsfirst(), SocialAccount.id.asc())
            .limit(100)
        )
        accounts = result.scalars().all()

        for account in accounts:
            account_id = account.id
            has_insights_scope = "instagram_manage_insights" in (account.scopes or [])
            account_succeeded = False

            # Profile counters are available independently of the Insights permission
            # and remain useful for small accounts that cannot receive follower insights.
            try:
                profile = await fetch_account_profile(account)
                profile_rows = profile_snapshot_rows(account_id, profile)
                if profile_rows:
                    statement = pg_insert(InstagramInsightSnapshot).values(profile_rows)
                    statement = statement.on_conflict_do_update(
                        constraint="uq_instagram_insight_snapshot",
                        set_={
                            "value": statement.excluded.value,
                            "captured_at": statement.excluded.captured_at,
                            "updated_at": statement.excluded.updated_at,
                        },
                    )
                    await db.execute(statement)
                    snapshots_saved += len(profile_rows)
                await db.commit()
                account_succeeded = True
            except HTTPException as exc:
                await db.rollback()
                logger.warning(
                    "Instagram profile snapshot skipped for account %s (HTTP %s)",
                    account_id,
                    exc.status_code,
                )
            except Exception:
                await db.rollback()
                logger.exception("Instagram profile snapshot failed for account %s", account_id)

            if has_insights_scope:
                try:
                    # Re-load after a possible rollback so no expired ORM attributes are accessed.
                    refreshed = await db.scalar(
                        select(SocialAccount).where(SocialAccount.id == account_id)
                    )
                    if refreshed is None or refreshed.status != "active":
                        raise HTTPException(status_code=409, detail="Instagram account is no longer active.")

                    latest_insight_date = await db.scalar(
                        select(func.max(InstagramInsightSnapshot.snapshot_date)).where(
                            InstagramInsightSnapshot.account_id == account_id,
                            InstagramInsightSnapshot.metric_name == "reach",
                            InstagramInsightSnapshot.period == "day",
                        )
                    )
                    first_sync_date = today - timedelta(days=29)
                    backfill_start = (latest_insight_date - timedelta(days=1)) if latest_insight_date else first_sync_date
                    since = max(backfill_start, today - timedelta(days=89))
                    metrics = await fetch_account_insights_range(
                        refreshed, since=since, until=today, period="day", metric_type="time_series"
                    )
                    insight_rows = insight_snapshot_rows(account_id, metrics)
                    if insight_rows:
                        statement = pg_insert(InstagramInsightSnapshot).values(insight_rows)
                        statement = statement.on_conflict_do_update(
                            constraint="uq_instagram_insight_snapshot",
                            set_={
                                "value": statement.excluded.value,
                                "captured_at": statement.excluded.captured_at,
                                "updated_at": statement.excluded.updated_at,
                            },
                        )
                        await db.execute(statement)
                        snapshots_saved += len(insight_rows)
                    await db.commit()
                    account_succeeded = True
                except HTTPException as exc:
                    await db.rollback()
                    logger.warning(
                        "Instagram insight sync skipped for account %s (HTTP %s)",
                        account_id,
                        exc.status_code,
                    )
                except Exception:
                    await db.rollback()
                    logger.exception("Instagram insight sync failed for account %s", account_id)

            # Advance the account's sync cursor even after a provider error so one
            # failing account cannot monopolize every batch. A crashed worker leaves
            # untouched accounts at the front of the queue for the next run.
            async with SessionFactory() as checkpoint_db:
                checkpoint = await checkpoint_db.get(SocialAccount, account_id)
                if checkpoint is not None:
                    checkpoint.last_insights_synced_at = datetime.now(timezone.utc)
                    await checkpoint_db.commit()

            if account_succeeded:
                accounts_processed += 1
            else:
                accounts_failed += 1

    return {
        "accounts_processed": accounts_processed,
        "snapshots_saved": snapshots_saved,
        "accounts_failed": accounts_failed,
    }

class WorkerSettings:
    functions = [
        worker_health_check,
        process_scheduled_posts,
        recover_stale_publishing_jobs,
        sync_instagram_insights,
        sync_instagram_token_health,
    ]
    cron_jobs = [
        cron(process_scheduled_posts, minute=set(range(60)), run_at_startup=True),
        cron(recover_stale_publishing_jobs, minute=set(range(60))),
        cron(sync_instagram_insights, hour={4}, minute={15}),
        cron(sync_instagram_token_health, hour={5}, minute={0}),
    ]
    on_startup = startup
    on_shutdown = shutdown
    redis_settings = RedisSettings.from_dsn(settings.redis_url)
    max_jobs = 10
    job_timeout = 600
