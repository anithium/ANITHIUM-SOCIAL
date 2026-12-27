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
from app.db.models import InstagramInsightSnapshot, Notification, Post, PostVariant, PublishingJob, SocialAccount, User
from app.services.instagram_insights import (
    fetch_account_insights_range,
    fetch_account_profile,
    insight_snapshot_rows,
    profile_snapshot_rows,
)
from app.db.session import SessionFactory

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
    """Claim and publish due jobs; PostgreSQL locks prevent two workers claiming one job."""
    processed = 0
    async with SessionFactory() as db:
        result = await db.execute(
            select(PublishingJob, PostVariant, Post, User)
            .join(PostVariant, PostVariant.id == PublishingJob.post_variant_id)
            .join(Post, Post.id == PostVariant.post_id)
            .join(User, User.id == Post.created_by)
            .where(
                PublishingJob.status == "scheduled",
                PublishingJob.scheduled_at <= datetime.now(timezone.utc),
                Post.status == "scheduled",
            )
            .order_by(PublishingJob.scheduled_at.asc())
            .limit(10)
            .with_for_update(skip_locked=True, of=PublishingJob)
        )
        due_jobs = result.all()
        for job, variant, post, user in due_jobs:
            job.status = "processing"
            job.attempts += 1
            job.started_at = datetime.now(timezone.utc)
        await db.commit()

        for job, variant, post, user in due_jobs:
            try:
                publish_result = await publish_post_now(post.workspace_id, post.id, user, db)
                job.provider_post_id = str(publish_result.get("provider_post_id", "")) or None
                job.status = "published"
                job.finished_at = datetime.now(timezone.utc)
                job.last_error = None
                db.add(Notification(user_id=post.created_by, workspace_id=post.workspace_id, post_id=post.id, event_type="published", title="Post published", message="Your Instagram post was published successfully."))
                await db.commit()
                processed += 1
            except HTTPException as exc:
                await db.rollback()
                job_result = await db.execute(
                    select(PublishingJob).where(PublishingJob.id == job.id)
                )
                current_job = job_result.scalar_one_or_none()
                if current_job is not None:
                    current_job.status = "failed" if exc.status_code < 500 else "unknown"
                    current_job.last_error = str(exc.detail)[:2000]
                    current_job.finished_at = datetime.now(timezone.utc)
                    db.add(Notification(user_id=post.created_by, workspace_id=post.workspace_id, post_id=post.id, event_type=current_job.status, title="Publishing needs attention" if current_job.status == "unknown" else "Post publishing failed", message=str(exc.detail)[:500]))
                    await db.commit()
            except Exception:
                await db.rollback()
                job_result = await db.execute(
                    select(PublishingJob).where(PublishingJob.id == job.id)
                )
                current_job = job_result.scalar_one_or_none()
                if current_job is not None:
                    current_job.status = "unknown"
                    current_job.last_error = "Unexpected worker error; verify Instagram before retrying."
                    current_job.finished_at = datetime.now(timezone.utc)
                    db.add(Notification(user_id=post.created_by, workspace_id=post.workspace_id, post_id=post.id, event_type="unknown", title="Publishing needs attention", message="An unexpected worker error occurred. Check Instagram before retrying."))
                    await db.commit()
    return {"processed": processed, "claimed": len(due_jobs)}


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
            .order_by(SocialAccount.created_at.asc())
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
    functions = [worker_health_check, process_scheduled_posts, sync_instagram_insights]
    cron_jobs = [
        cron(process_scheduled_posts, minute=set(range(60)), run_at_startup=True),
        cron(recover_stale_publishing_jobs, minute=set(range(60))),
        cron(sync_instagram_insights, hour={4}, minute={15}),
    ]
    on_startup = startup
    on_shutdown = shutdown
    redis_settings = RedisSettings.from_dsn(settings.redis_url)
    max_jobs = 10
    job_timeout = 600
