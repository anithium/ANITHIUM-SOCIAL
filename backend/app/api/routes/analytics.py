import csv
from datetime import date, datetime, time, timedelta, timezone
from io import StringIO
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, require_workspace_member
from app.db.models import Post, PostVariant, PublishingJob, SocialAccount, User
from app.db.session import get_db

router = APIRouter(
    prefix="/workspaces/{workspace_id}/analytics",
    tags=["analytics"],
)


def _csv_safe_cell(value: object) -> object:
    """Neutralize spreadsheet formulas in untrusted text exported to CSV."""
    if not isinstance(value, str):
        return value
    probe = value.lstrip(" \\t\\r\\n")
    if probe.startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def _utc_bounds(since: date | None, until: date | None) -> tuple[datetime | None, datetime | None]:
    if since and until and since > until:
        raise HTTPException(status_code=422, detail="since must be on or before until")
    start = datetime.combine(since, time.min, tzinfo=timezone.utc) if since else None
    end = datetime.combine(until + timedelta(days=1), time.min, tzinfo=timezone.utc) if until else None
    return start, end


@router.get("/overview")
async def analytics_overview(
    workspace_id: UUID,
    since: date | None = Query(default=None, description="Inclusive UTC calendar date"),
    until: date | None = Query(default=None, description="Inclusive UTC calendar date"),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    """Return workspace-scoped publishing analytics from our own database records."""
    await require_workspace_member(workspace_id, user, db)
    start, end = _utc_bounds(since, until)

    post_filters = [Post.workspace_id == workspace_id]
    if start:
        post_filters.append(Post.created_at >= start)
    if end:
        post_filters.append(Post.created_at < end)

    post_counts_result = await db.execute(
        select(Post.status, func.count(Post.id))
        .where(*post_filters)
        .group_by(Post.status)
    )
    post_counts = {str(status): int(count) for status, count in post_counts_result.all()}

    job_filters = [
        Post.workspace_id == workspace_id,
        SocialAccount.workspace_id == workspace_id,
    ]
    if start:
        job_filters.append(func.coalesce(PublishingJob.finished_at, PublishingJob.scheduled_at) >= start)
    if end:
        job_filters.append(func.coalesce(PublishingJob.finished_at, PublishingJob.scheduled_at) < end)

    job_counts_result = await db.execute(
        select(PublishingJob.status, func.count(PublishingJob.id))
        .select_from(PublishingJob)
        .join(PostVariant, PostVariant.id == PublishingJob.post_variant_id)
        .join(Post, Post.id == PostVariant.post_id)
        .join(SocialAccount, SocialAccount.id == PostVariant.social_account_id)
        .where(*job_filters)
        .group_by(PublishingJob.status)
    )
    job_counts = {str(status): int(count) for status, count in job_counts_result.all()}

    account_result = await db.execute(
        select(
            SocialAccount.id,
            SocialAccount.platform,
            SocialAccount.account_name,
            PublishingJob.status,
            func.count(PublishingJob.id),
        )
        .select_from(PublishingJob)
        .join(PostVariant, PostVariant.id == PublishingJob.post_variant_id)
        .join(Post, Post.id == PostVariant.post_id)
        .join(SocialAccount, SocialAccount.id == PostVariant.social_account_id)
        .where(*job_filters)
        .group_by(
            SocialAccount.id,
            SocialAccount.platform,
            SocialAccount.account_name,
            PublishingJob.status,
        )
        .order_by(SocialAccount.platform.asc(), SocialAccount.account_name.asc())
    )

    accounts: dict[str, dict[str, object]] = {}
    for account_id, platform, account_name, job_status, count in account_result.all():
        key = str(account_id)
        if key not in accounts:
            accounts[key] = {
                "account_id": key,
                "platform": platform,
                "account_name": account_name,
                "jobs": {"scheduled": 0, "processing": 0, "published": 0, "failed": 0, "cancelled": 0, "unknown": 0},
            }
        jobs = accounts[key]["jobs"]
        if isinstance(jobs, dict):
            jobs[str(job_status)] = int(count)

    published_jobs = job_counts.get("published", 0)
    failed_jobs = job_counts.get("failed", 0)
    completed_jobs = published_jobs + failed_jobs
    success_rate = round((published_jobs / completed_jobs) * 100, 2) if completed_jobs else None

    return {
        "range": {
            "since": since.isoformat() if since else None,
            "until": until.isoformat() if until else None,
            "timezone": "UTC",
        },
        "posts": {
            "total": sum(post_counts.values()),
            "draft": post_counts.get("draft", 0),
            "scheduled": post_counts.get("scheduled", 0),
            "published": post_counts.get("published", 0),
            "failed": post_counts.get("failed", 0),
            "unknown": post_counts.get("unknown", 0),
        },
        "publishing": {
            "total_jobs": sum(job_counts.values()),
            "published": published_jobs,
            "failed": failed_jobs,
            "scheduled": job_counts.get("scheduled", 0),
            "processing": job_counts.get("processing", 0),
            "cancelled": job_counts.get("cancelled", 0),
            "unknown": job_counts.get("unknown", 0),
            "success_rate": success_rate,
        },
        "accounts": list(accounts.values()),
        "external_insights": {
            "available": False,
            "reason": "Instagram Insights permission and metric sync are not configured yet.",
        },
    }


@router.get("/export.csv")
async def export_analytics_csv(
    workspace_id: UUID,
    since: date | None = Query(default=None, description="Inclusive UTC calendar date"),
    until: date | None = Query(default=None, description="Inclusive UTC calendar date"),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> StreamingResponse:
    """Export the same workspace-scoped analytics shown in the dashboard."""
    overview = await analytics_overview(workspace_id, since, until, user, db)
    output = StringIO()
    writer = csv.writer(output)
    def write_row(values: list[object]) -> None:
        writer.writerow([_csv_safe_cell(value) for value in values])

    write_row(["section", "name", "value"])
    write_row(["range", "since", since.isoformat() if since else "all"])
    write_row(["range", "until", until.isoformat() if until else "all"])
    write_row(["range", "timezone", "UTC"])

    for name, value in overview["posts"].items():
        write_row(["posts", name, value])
    for name, value in overview["publishing"].items():
        write_row(["publishing", name, value])

    for account in overview["accounts"]:
        account_name = f'{account["platform"]}:{account["account_name"]}'
        jobs = account["jobs"]
        if isinstance(jobs, dict):
            for status, count in jobs.items():
                write_row([account_name, status, count])

    output.seek(0)
    filename = f"anithium-analytics-{workspace_id}.csv"
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
