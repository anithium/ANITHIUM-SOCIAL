from datetime import datetime, timedelta, timezone
from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, require_workspace_member
from app.db.models import Post, PostVariant, PublishingJob, User
from app.db.session import get_db
from app.core.rate_limit import redis_client
from redis.exceptions import RedisError

router = APIRouter(
    prefix="/workspaces/{workspace_id}/publishing",
    tags=["publishing"],
)

STALE_PROCESSING_MINUTES = 20
WORKER_JOB_STALE_MINUTES = 15


@router.get("/health")
async def publishing_queue_health(
    workspace_id: UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    """Return workspace-scoped publishing queue counts without exposing job payloads."""
    await require_workspace_member(workspace_id, user, db)

    now = datetime.now(timezone.utc)
    stale_cutoff = now - timedelta(minutes=STALE_PROCESSING_MINUTES)
    scope = (
        select(PublishingJob)
        .join(PostVariant, PostVariant.id == PublishingJob.post_variant_id)
        .join(Post, Post.id == PostVariant.post_id)
        .where(Post.workspace_id == workspace_id)
    )

    status_result = await db.execute(
        select(PublishingJob.status, func.count(PublishingJob.id))
        .select_from(PublishingJob)
        .join(PostVariant, PostVariant.id == PublishingJob.post_variant_id)
        .join(Post, Post.id == PostVariant.post_id)
        .where(Post.workspace_id == workspace_id)
        .group_by(PublishingJob.status)
    )
    status_counts = {status: count for status, count in status_result.all()}

    overdue_result = await db.execute(
        select(func.count())
        .select_from(scope.where(
            PublishingJob.status == "scheduled",
            PublishingJob.scheduled_at <= now,
        ).subquery())
    )
    stale_result = await db.execute(
        select(func.count())
        .select_from(scope.where(
            PublishingJob.status == "processing",
            PublishingJob.started_at.is_not(None),
            PublishingJob.started_at <= stale_cutoff,
        ).subquery())
    )

    known_statuses = (
        "scheduled",
        "processing",
        "published",
        "failed",
        "unknown",
        "cancelled",
    )
    normalized_counts = {status: int(status_counts.get(status, 0)) for status in known_statuses}
    normalized_counts["other"] = sum(
        int(count) for status, count in status_counts.items()
        if status not in known_statuses
    )

    worker_job_names = (
        "publishing",
        "stale-job-recovery",
        "instagram-insights",
        "instagram-token-health",
    )
    try:
        worker_last_seen_at = await redis_client.get(
            "anithium-social:worker:heartbeat"
        )
        worker_jobs = {}
        worker_job_cutoff = now - timedelta(minutes=WORKER_JOB_STALE_MINUTES)
        for name in worker_job_names:
            state = await redis_client.hgetall(
                f"anithium-social:worker:job:{name}"
            )
            if not state:
                worker_jobs[name] = state
                continue
            state["is_stale"] = "false"
            if state.get("last_status") == "running" and state.get("last_started_at"):
                try:
                    started_at = datetime.fromisoformat(state["last_started_at"])
                    if started_at.tzinfo is not None and started_at.utcoffset() is not None:
                        state["is_stale"] = str(
                            started_at.astimezone(timezone.utc) <= worker_job_cutoff
                        ).lower()
                except (TypeError, ValueError):
                    # Malformed timestamps are not enough evidence to flag a job.
                    pass
            worker_jobs[name] = state
    except RedisError:
        worker_last_seen_at = None
        worker_status = "unavailable"
        worker_jobs = {name: {} for name in worker_job_names}
    else:
        worker_status = "healthy" if worker_last_seen_at else "unavailable"

    return {
        "workspace_id": str(workspace_id),
        "generated_at": now.isoformat(),
        "jobs_by_status": normalized_counts,
        "overdue_scheduled": int(overdue_result.scalar_one() or 0),
        "stale_processing": int(stale_result.scalar_one() or 0),
        "needs_attention": normalized_counts["failed"] + normalized_counts["unknown"],
        "stale_after_minutes": STALE_PROCESSING_MINUTES,
        "worker": {
            "status": worker_status,
            "last_seen_at": worker_last_seen_at,
            "jobs": worker_jobs,
        },
    }
