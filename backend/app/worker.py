import asyncio
import logging
import json
from functools import wraps
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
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

def account_token_snapshot_matches(current: SocialAccount, inspected: SocialAccount) -> bool:
    """Reject token-health results if OAuth replaced the credential during provider I/O."""
    return current.access_token_encrypted == inspected.access_token_encrypted


def token_health_checkpoint_is_current(
    current: SocialAccount | None,
    inspected: SocialAccount,
) -> bool:
    """Only advance an attempt cursor for the same active credential we inspected."""
    return (
        current is not None
        and current.status == "active"
        and account_token_snapshot_matches(current, inspected)
    )


def publishing_retry_delay_seconds(
    attempts: int,
    retry_after: str | None = None,
    *,
    now: datetime | None = None,
) -> int:
    """Return backoff that never retries before a valid provider Retry-After."""
    if attempts < 1:
        raise ValueError("attempts must be at least 1")

    backoff = min(60 * (2 ** (attempts - 1)), 900)
    if not retry_after:
        return backoff

    provider_delay: float | None = None
    try:
        provider_delay = max(0.0, float(retry_after))
    except ValueError:
        try:
            retry_at = parsedate_to_datetime(retry_after)
            if retry_at.tzinfo is None:
                retry_at = retry_at.replace(tzinfo=timezone.utc)
            reference_time = now or datetime.now(timezone.utc)
            if reference_time.tzinfo is None:
                reference_time = reference_time.replace(tzinfo=timezone.utc)
            provider_delay = max(
                0.0,
                (retry_at - reference_time.astimezone(timezone.utc)).total_seconds(),
            )
        except (TypeError, ValueError, OverflowError):
            provider_delay = None

    if provider_delay is None:
        return backoff
    return max(backoff, int(provider_delay + 0.999))

def append_publishing_attempt_event(
    job: PublishingJob,
    event: str,
    *,
    occurred_at: datetime | None = None,
    retry_delay_seconds: int | None = None,
) -> None:
    """Append a bounded, secret-free publishing lifecycle event to a job."""
    history = list(job.attempt_history or [])
    item: dict[str, Any] = {
        "attempt": job.attempts,
        "event": event,
        "occurred_at": (occurred_at or datetime.now(timezone.utc)).isoformat(),
    }
    if retry_delay_seconds is not None:
        item["retry_delay_seconds"] = retry_delay_seconds
    history.append(item)
    job.attempt_history = history[-50:]

# ARQ jobs time out after 600 seconds. Keep the Redis lease slightly longer so
# a second worker cannot start the same sync while the first is still running.
WORKER_SYNC_LOCK_TIMEOUT_SECONDS = 660

# Claim only the jobs that can begin immediately. Claiming a larger batch than
# the concurrency limit leaves jobs marked processing while they wait in memory;
# an ARQ timeout could then turn jobs that never reached Meta into stale/unknown.
PUBLISHING_CONCURRENCY = 2
PUBLISHING_BATCH_SIZE = PUBLISHING_CONCURRENCY


def redis_singleton_job(lock_name: str):
    """Prevent the same maintenance job from running concurrently across workers."""
    def decorator(func):
        @wraps(func)
        async def wrapped(ctx: dict[str, Any]):
            redis = ctx.get("redis")
            if redis is None:
                raise RuntimeError("ARQ Redis connection is missing from worker context")

            lock = redis.lock(
                f"anithium-social:worker-lock:{lock_name}",
                timeout=WORKER_SYNC_LOCK_TIMEOUT_SECONDS,
                blocking=False,
            )
            acquired = await lock.acquire()
            if not acquired:
                logger.info("Skipping %s because another worker holds its lock", lock_name)
                return {"skipped": 1}

            try:
                return await func(ctx)
            finally:
                try:
                    await lock.release()
                except Exception:
                    # redis-py checks the lock token before release. If the lease
                    # expired, do not interfere with a newer lock owner.
                    logger.warning("Could not release worker lock %s", lock_name, exc_info=True)

        return wrapped
    return decorator


WORKER_HEARTBEAT_KEY = "anithium-social:worker:heartbeat"
WORKER_HEARTBEAT_INTERVAL_SECONDS = 15
WORKER_HEARTBEAT_TTL_SECONDS = 45
WORKER_JOB_STATE_TTL_SECONDS = 7 * 24 * 60 * 60


def track_worker_job(job_name: str):
    """Record bounded execution metadata for an ARQ job in Redis."""
    def decorator(func):
        @wraps(func)
        async def wrapped(ctx: dict[str, Any]):
            redis = ctx.get("redis")
            if redis is None:
                raise RuntimeError("ARQ Redis connection is missing from worker context")
            key = f"anithium-social:worker:job:{job_name}"
            started = datetime.now(timezone.utc)
            try:
                # A new run must not display timestamps or results from the
                # previous execution while this one is still in progress.
                await redis.hdel(
                    key,
                    "last_finished_at",
                    "last_duration_ms",
                    "last_result",
                )
                await redis.hset(
                    key,
                    mapping={
                        "last_status": "running",
                        "last_started_at": started.isoformat(),
                        "last_error": "",
                    },
                )
                await redis.expire(key, WORKER_JOB_STATE_TTL_SECONDS)
            except Exception:
                logger.exception("Could not record start of worker job %s", job_name)

            try:
                result = await func(ctx)
            except Exception as exc:
                finished = datetime.now(timezone.utc)
                try:
                    await redis.hset(
                        key,
                        mapping={
                            "last_status": "failed",
                            "last_finished_at": finished.isoformat(),
                            "last_duration_ms": str(max(0, int((finished - started).total_seconds() * 1000))),
                            "last_error": type(exc).__name__,
                        },
                    )
                    await redis.expire(key, WORKER_JOB_STATE_TTL_SECONDS)
                except Exception:
                    logger.exception("Could not record failure of worker job %s", job_name)
                raise

            finished = datetime.now(timezone.utc)
            try:
                safe_result = result if isinstance(result, dict) and all(
                    isinstance(value, (str, int, float, bool)) or value is None
                    for value in result.values()
                ) else {}
                await redis.hset(
                    key,
                    mapping={
                        "last_status": "succeeded",
                        "last_finished_at": finished.isoformat(),
                        "last_duration_ms": str(max(0, int((finished - started).total_seconds() * 1000))),
                        "last_result": json.dumps(safe_result, separators=(",", ":")),
                        "last_error": "",
                    },
                )
                await redis.expire(key, WORKER_JOB_STATE_TTL_SECONDS)
            except Exception:
                logger.exception("Could not record success of worker job %s", job_name)
            return result
        return wrapped
    return decorator


async def _worker_heartbeat_loop(redis: Any) -> None:
    """Refresh a short-lived Redis key while this ARQ worker process is alive."""
    while True:
        try:
            await redis.set(
                WORKER_HEARTBEAT_KEY,
                datetime.now(timezone.utc).isoformat(),
                ex=WORKER_HEARTBEAT_TTL_SECONDS,
            )
        except Exception:
            logger.exception("Could not refresh worker heartbeat")
        await asyncio.sleep(WORKER_HEARTBEAT_INTERVAL_SECONDS)


async def startup(ctx: dict[str, Any]) -> None:
    """Start a heartbeat independent of scheduled publishing jobs."""
    redis = ctx.get("redis")
    if redis is None:
        raise RuntimeError("ARQ Redis connection is missing from worker context")
    await redis.set(
        WORKER_HEARTBEAT_KEY,
        datetime.now(timezone.utc).isoformat(),
        ex=WORKER_HEARTBEAT_TTL_SECONDS,
    )
    ctx["worker_heartbeat_task"] = asyncio.create_task(_worker_heartbeat_loop(redis))


async def shutdown(ctx: dict[str, Any]) -> None:
    """Stop the heartbeat task; Redis TTL expires the key after shutdown."""
    task = ctx.get("worker_heartbeat_task")
    if task is not None:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass


async def worker_health_check(_: dict[str, Any]) -> dict[str, str]:
    return {"status": "ok"}


@track_worker_job("publishing")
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
            .limit(PUBLISHING_BATCH_SIZE)
            .with_for_update(skip_locked=True, of=PublishingJob)
        )
        due_jobs = result.scalars().all()
        job_ids = [job.id for job in due_jobs]
        for job in due_jobs:
            job.status = "processing"
            job.attempts += 1
            job.started_at = now
            append_publishing_attempt_event(job, "started", occurred_at=now)
        await db.commit()

    if not job_ids:
        return {"processed": 0, "claimed": 0}

    # Keep this deliberately small: video processing can take minutes and Meta
    # may rate-limit publishing. Each task owns its own AsyncSession.
    semaphore = asyncio.Semaphore(PUBLISHING_CONCURRENCY)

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
                    append_publishing_attempt_event(current_job, "published", occurred_at=current_job.finished_at)
                    db.add(
                        Notification(
                            user_id=user_id,
                            workspace_id=workspace_id,
                            post_id=post_id,
                            event_type="published",
                            title="Post published",
                            message="Your post was published successfully.",
                        )
                    )
                    await db.commit()
                    return True
                except HTTPException as exc:
                    await db.rollback()
                    # Keep the global Post -> PublishingJob lock order used by
                    # API mutations and manual retries.
                    await db.execute(
                        select(Post.id)
                        .where(Post.id == post_id)
                        .with_for_update()
                    )
                    active_job_result = await db.execute(
                        select(PublishingJob)
                        .where(
                            PublishingJob.id == job_id,
                            PublishingJob.status == "processing",
                        )
                        .with_for_update()
                    )
                    current_job = active_job_result.scalar_one_or_none()
                    if current_job is not None:
                        retry_scheduled = (
                            exc.status_code == 429
                            and current_job.attempts < current_job.max_attempts
                        )
                        now = datetime.now(timezone.utc)
                        if retry_scheduled:
                            retry_delay = publishing_retry_delay_seconds(
                                current_job.attempts,
                                (exc.headers or {}).get("Retry-After"),
                            )
                            current_job.status = "scheduled"
                            current_job.scheduled_at = now + timedelta(seconds=retry_delay)
                            current_job.started_at = None
                            current_job.finished_at = None
                            current_job.last_error = str(exc.detail)[:2000]
                            append_publishing_attempt_event(
                                current_job, "retry_scheduled", occurred_at=now,
                                retry_delay_seconds=retry_delay,
                            )
                            current_post = await db.get(Post, post_id)
                            current_variant = await db.get(PostVariant, variant.id)
                            if current_post is not None:
                                current_post.status = "scheduled"
                                current_post.scheduled_at = current_job.scheduled_at
                            if current_variant is not None:
                                current_variant.status = "scheduled"
                            notification_type = "retry_scheduled"
                            notification_title = "Publishing retry scheduled"
                            notification_message = f"The platform rejected the request due to rate limiting. We will retry in {retry_delay} seconds."
                        else:
                            current_job.status = (
                                "failed" if exc.status_code < 500 else "unknown"
                            )
                            current_job.finished_at = now
                            current_job.last_error = str(exc.detail)[:2000]
                            append_publishing_attempt_event(current_job, current_job.status, occurred_at=now)
                            current_post = await db.get(Post, post_id)
                            current_variant = await db.get(PostVariant, variant.id)
                            if current_post is not None:
                                current_post.status = current_job.status
                                if current_job.status == "failed":
                                    current_post.scheduled_at = None
                            if current_variant is not None:
                                current_variant.status = current_job.status
                            notification_type = current_job.status
                            notification_title = (
                                "Publishing needs attention"
                                if current_job.status == "unknown"
                                else "Post publishing failed"
                            )
                            notification_message = str(exc.detail)[:500]
                        db.add(
                            Notification(
                                user_id=user_id,
                                workspace_id=workspace_id,
                                post_id=post_id,
                                event_type=notification_type,
                                title=notification_title,
                                message=notification_message,
                            )
                        )
                        await db.commit()
                    return False
                except Exception:
                    await db.rollback()
                    logger.exception("Unexpected publishing worker error for job %s", job_id)
                    # Lock Post before PublishingJob to match API retry,
                    # cancellation and other post-state mutations.
                    await db.execute(
                        select(Post.id)
                        .where(Post.id == post_id)
                        .with_for_update()
                    )
                    recovery_result = await db.execute(
                        select(PublishingJob, PostVariant, Post)
                        .join(PostVariant, PostVariant.id == PublishingJob.post_variant_id)
                        .join(Post, Post.id == PostVariant.post_id)
                        .where(
                            PublishingJob.id == job_id,
                            PublishingJob.status == "processing",
                        )
                        .with_for_update(of=PublishingJob)
                    )
                    recovery_row = recovery_result.one_or_none()
                    if recovery_row is not None:
                        current_job, current_variant, current_post = recovery_row
                        outcome = reconcile_stale_publishing_job(
                            current_job,
                            current_variant,
                            current_post,
                            now=datetime.now(timezone.utc),
                        )
                        if outcome == "published":
                            notification_type = "published"
                            notification_title = "Post published"
                            notification_message = (
                                "Publishing was confirmed, but the worker "
                                "encountered an error while finalizing its job record."
                            )
                        else:
                            notification_type = "unknown"
                            notification_title = "Publishing needs attention"
                            notification_message = (
                                "An unexpected worker error occurred. "
                                "Check Instagram before retrying."
                            )
                        db.add(
                            Notification(
                                user_id=user_id,
                                workspace_id=workspace_id,
                                post_id=post_id,
                                event_type=notification_type,
                                title=notification_title,
                                message=notification_message,
                            )
                        )
                        await db.commit()
                        return outcome == "published"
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


def reconcile_stale_publishing_job(
    job: PublishingJob,
    variant: PostVariant,
    post: Post,
    *,
    now: datetime,
) -> str:
    """Preserve a publish confirmation committed just before stale recovery ran."""
    if post.status == "published":
        job.status = "published"
        job.finished_at = post.published_at or now
        job.last_error = None
        variant.status = "published"
        append_publishing_attempt_event(job, "published", occurred_at=job.finished_at)
        return "published"

    job.status = "unknown"
    job.last_error = (
        "Worker did not confirm the publishing result before its recovery timeout. "
        "Check Instagram before attempting another publish."
    )
    job.finished_at = now
    append_publishing_attempt_event(job, "unknown", occurred_at=now)
    if variant.status != "published":
        variant.status = "unknown"
    if post.status != "published":
        post.status = "unknown"
    return "unknown"


@track_worker_job("stale-job-recovery")
async def recover_stale_publishing_jobs(ctx: dict[str, Any]) -> dict[str, int]:
    """Reconcile abandoned jobs without overwriting a publish already confirmed in the DB."""
    cutoff = stale_job_cutoff()
    recovered = 0
    reconciled_published = 0
    async with SessionFactory() as db:
        # Select candidate IDs without locks, then acquire each Post lock before
        # its PublishingJob lock. API mutations and manual retries use this same
        # Post -> PublishingJob order.
        candidate_result = await db.execute(
            select(PublishingJob.id)
            .where(
                PublishingJob.status == "processing",
                PublishingJob.started_at.is_not(None),
                PublishingJob.started_at <= cutoff,
            )
            .order_by(PublishingJob.started_at.asc())
            .limit(100)
        )
        candidate_ids = list(candidate_result.scalars().all())
        now = datetime.now(timezone.utc)
        for job_id in candidate_ids:
            post_result = await db.execute(
                select(Post, PostVariant)
                .join(PostVariant, PostVariant.post_id == Post.id)
                .join(PublishingJob, PublishingJob.post_variant_id == PostVariant.id)
                .where(PublishingJob.id == job_id)
                .with_for_update(of=Post, skip_locked=True)
            )
            post_row = post_result.one_or_none()
            if post_row is None:
                continue
            post, variant = post_row

            job_result = await db.execute(
                select(PublishingJob)
                .where(
                    PublishingJob.id == job_id,
                    PublishingJob.status == "processing",
                    PublishingJob.started_at.is_not(None),
                    PublishingJob.started_at <= cutoff,
                )
                .with_for_update(skip_locked=True)
            )
            job = job_result.scalar_one_or_none()
            if job is None:
                continue

            outcome = reconcile_stale_publishing_job(
                job, variant, post, now=now
            )
            if outcome == "published":
                reconciled_published += 1
                event_type = "published"
                title = "Post published"
                message = "The platform confirmed this post before stale-job recovery completed."
            else:
                recovered += 1
                event_type = "unknown"
                title = "Publishing result needs checking"
                message = "The worker stopped before confirming this post. Check the destination platform before retrying."
            db.add(Notification(
                user_id=post.created_by,
                workspace_id=post.workspace_id,
                post_id=post.id,
                event_type=event_type,
                title=title,
                message=message,
            ))
        if candidate_ids:
            await db.commit()
    return {"recovered": recovered, "reconciled_published": reconciled_published}



async def _mark_instagram_account_reauthorization_required(
    account_id: Any,
    *,
    expected_token_encrypted: str,
    reason: str,
) -> bool:
    """Persist reconnect state and fail queued posts without holding a DB session during HTTP calls."""
    now = datetime.now(timezone.utc)
    async with SessionFactory() as db:
        account = await db.scalar(
            select(SocialAccount)
            .where(SocialAccount.id == account_id)
            .with_for_update()
        )
        if (
            account is None
            or account.status != "active"
            or account.access_token_encrypted != expected_token_encrypted
        ):
            # A user may have reconnected while Meta was checking the old token.
            # Never let that stale result invalidate the newly saved credential.
            return False
        account.status = "reauth_required"
        account.last_token_checked_at = now
        workspace = await db.get(Workspace, account.workspace_id)
        if workspace is not None:
            db.add(Notification(
                user_id=workspace.owner_id,
                workspace_id=account.workspace_id,
                event_type="account_reauthorization_required",
                title="Reconnect your Instagram account",
                message=f"{account.account_name} authorization needs renewal. Reconnect it before publishing.",
            ))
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
            job.last_error = reason
            post.status = "failed"
            variant.status = "failed"
            db.add(Notification(
                user_id=post.created_by,
                workspace_id=post.workspace_id,
                post_id=post.id,
                event_type="failed",
                title="Scheduled post needs attention",
                message="Instagram authorization needs renewal. Reconnect the account and schedule this post again.",
            ))
        await db.commit()
        return True


@redis_singleton_job("instagram-token-health")
@track_worker_job("instagram-token-health")
async def sync_instagram_token_health(ctx: dict[str, Any]) -> dict[str, int]:
    """Inspect active Instagram credentials without holding DB connections during provider I/O."""
    checked = 0
    reconnect_required = 0
    failed = 0

    # Read only IDs in the batch-selection session. Each account is then loaded,
    # detached and its DB session closed before any request to Meta is made.
    async with SessionFactory() as selection_db:
        result = await selection_db.execute(
            select(SocialAccount.id)
            .where(SocialAccount.platform == "instagram", SocialAccount.status == "active")
            .order_by(
                SocialAccount.last_token_check_attempted_at.asc().nullsfirst(),
                SocialAccount.id.asc(),
            )
            .limit(100)
        )
        account_ids = list(result.scalars().all())

    for account_id in account_ids:
        async with SessionFactory() as load_db:
            account = await load_db.get(SocialAccount, account_id)
            if account is None or account.status != "active":
                continue
            load_db.expunge(account)

        try:
            now = datetime.now(timezone.utc)
            refreshed = await refresh_expiring_system_user_token(account, now=now)
            if refreshed is not None:
                encrypted_token, metadata = refreshed
            else:
                encrypted_token = None
                metadata = await inspect_instagram_token(account)

            if token_requires_reauthorization(metadata, now):
                marked = await _mark_instagram_account_reauthorization_required(
                    account_id,
                    expected_token_encrypted=account.access_token_encrypted,
                    reason="Instagram authorization is invalid. Reconnect the account, then schedule the post again.",
                )
                reconnect_required += int(marked)
            else:
                async with SessionFactory() as save_db:
                    current = await save_db.scalar(
                        select(SocialAccount)
                        .where(SocialAccount.id == account_id)
                        .with_for_update()
                    )
                    if (
                        current is not None
                        and current.status == "active"
                        and account_token_snapshot_matches(current, account)
                    ):
                        if encrypted_token is not None:
                            current.access_token_encrypted = encrypted_token
                        current.token_expires_at = metadata.get("expires_at")
                        current.token_data_access_expires_at = metadata.get("data_access_expires_at")
                        current.token_type = metadata.get("token_type") or current.token_type
                        if metadata.get("scopes") is not None:
                            current.scopes = metadata["scopes"]
                        current.last_token_checked_at = now
                        await save_db.commit()
            checked += 1
        except HTTPException as exc:
            failed += 1
            logger.warning(
                "Instagram token inspection failed for account %s (HTTP %s)",
                account_id,
                exc.status_code,
            )
            if exc.status_code == 409:
                marked = await _mark_instagram_account_reauthorization_required(
                    account_id,
                    expected_token_encrypted=account.access_token_encrypted,
                    reason="Instagram authorization needs renewal. Reconnect the account, then schedule the post again.",
                )
                reconnect_required += int(marked)
        except Exception:
            failed += 1
            logger.exception("Instagram token inspection failed for account %s", account_id)
        finally:
            # Track every attempt, including provider errors, so one account cannot
            # monopolize every batch. This short transaction runs after network I/O.
            async with SessionFactory() as checkpoint_db:
                checkpoint = await checkpoint_db.get(SocialAccount, account_id)
                if token_health_checkpoint_is_current(checkpoint, account):
                    checkpoint.last_token_check_attempted_at = datetime.now(timezone.utc)
                    await checkpoint_db.commit()

    return {"checked": checked, "reconnect_required": reconnect_required, "failed": failed}


@redis_singleton_job("instagram-insights")
@track_worker_job("instagram-insights")
async def sync_instagram_insights(ctx: dict[str, Any]) -> dict[str, int]:
    """Collect Instagram snapshots without holding DB connections during provider I/O."""
    today = datetime.now(timezone.utc).date()
    accounts_processed = 0
    snapshots_saved = 0
    accounts_failed = 0

    async with SessionFactory() as selection_db:
        result = await selection_db.execute(
            select(SocialAccount.id)
            .where(
                SocialAccount.platform == "instagram",
                SocialAccount.status == "active",
            )
            .order_by(
                SocialAccount.last_insights_synced_at.asc().nullsfirst(),
                SocialAccount.id.asc(),
            )
            .limit(100)
        )
        account_ids = list(result.scalars().all())

    for account_id in account_ids:
        async with SessionFactory() as load_db:
            account = await load_db.get(SocialAccount, account_id)
            if account is None or account.status != "active":
                continue
            has_insights_scope = "instagram_manage_insights" in (account.scopes or [])
            load_db.expunge(account)

        account_succeeded = False
        try:
            profile = await fetch_account_profile(account)
            profile_rows = profile_snapshot_rows(account_id, profile)
            if profile_rows:
                async with SessionFactory() as save_db:
                    current = await save_db.scalar(
                        select(SocialAccount)
                        .where(SocialAccount.id == account_id)
                        .with_for_update()
                    )
                    if (
                        current is not None
                        and current.status == "active"
                        and account_token_snapshot_matches(current, account)
                    ):
                        statement = pg_insert(InstagramInsightSnapshot).values(profile_rows)
                        statement = statement.on_conflict_do_update(
                            constraint="uq_instagram_insight_snapshot",
                            set_={
                                "value": statement.excluded.value,
                                "captured_at": statement.excluded.captured_at,
                                "updated_at": statement.excluded.updated_at,
                            },
                        )
                        await save_db.execute(statement)
                        await save_db.commit()
                        snapshots_saved += len(profile_rows)
            account_succeeded = True
        except HTTPException as exc:
            logger.warning(
                "Instagram profile snapshot skipped for account %s (HTTP %s)",
                account_id,
                exc.status_code,
            )
        except Exception:
            logger.exception("Instagram profile snapshot failed for account %s", account_id)

        if has_insights_scope:
            try:
                async with SessionFactory() as range_db:
                    latest_insight_date = await range_db.scalar(
                        select(func.max(InstagramInsightSnapshot.snapshot_date)).where(
                            InstagramInsightSnapshot.account_id == account_id,
                            InstagramInsightSnapshot.metric_name == "reach",
                            InstagramInsightSnapshot.period == "day",
                        )
                    )
                first_sync_date = today - timedelta(days=29)
                backfill_start = (
                    latest_insight_date - timedelta(days=1)
                    if latest_insight_date
                    else first_sync_date
                )
                since = max(backfill_start, today - timedelta(days=89))
                metrics = await fetch_account_insights_range(
                    account,
                    since=since,
                    until=today,
                    period="day",
                    metric_type="time_series",
                )
                insight_rows = insight_snapshot_rows(account_id, metrics)
                if insight_rows:
                    async with SessionFactory() as save_db:
                        current = await save_db.scalar(
                            select(SocialAccount)
                            .where(SocialAccount.id == account_id)
                            .with_for_update()
                        )
                        if (
                            current is not None
                            and current.status == "active"
                            and account_token_snapshot_matches(current, account)
                        ):
                            statement = pg_insert(InstagramInsightSnapshot).values(insight_rows)
                            statement = statement.on_conflict_do_update(
                                constraint="uq_instagram_insight_snapshot",
                                set_={
                                    "value": statement.excluded.value,
                                    "captured_at": statement.excluded.captured_at,
                                    "updated_at": statement.excluded.updated_at,
                                },
                            )
                            await save_db.execute(statement)
                            await save_db.commit()
                            snapshots_saved += len(insight_rows)
                account_succeeded = True
            except HTTPException as exc:
                logger.warning(
                    "Instagram insight sync skipped for account %s (HTTP %s)",
                    account_id,
                    exc.status_code,
                )
            except Exception:
                logger.exception("Instagram insight sync failed for account %s", account_id)

        # Always advance the attempt cursor after processing so provider failures
        # cannot starve later accounts in the rotating batch.
        async with SessionFactory() as checkpoint_db:
            checkpoint = await checkpoint_db.scalar(
                select(SocialAccount)
                .where(SocialAccount.id == account_id)
                .with_for_update()
            )
            if (
                checkpoint is not None
                and account_token_snapshot_matches(checkpoint, account)
            ):
                checkpoint.last_insights_synced_at = datetime.now(timezone.utc)
                await checkpoint_db.commit()
            else:
                # OAuth replaced the credential during provider I/O. Discard this
                # run's result and leave the new account's sync cursor untouched.
                continue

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
