import csv
import json
from datetime import date, datetime, time, timedelta, timezone
from io import StringIO
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, require_workspace_member
from app.core.config import settings
from app.core.security import decrypt_secret
from app.db.models import InstagramInsightSnapshot, Post, PostVariant, PublishingJob, SocialAccount, User
from app.services.instagram_insights import fetch_account_insights_range
from app.services.facebook_insights import fetch_facebook_page_insights
from app.services.linkedin_insights import (
    fetch_linkedin_organization_share_statistics,
    validate_linkedin_organization_insights_access,
)
from app.services.x_analytics import fetch_x_post_analytics, validate_x_analytics_access
from app.db.session import get_db

router = APIRouter(
    prefix="/workspaces/{workspace_id}/analytics",
    tags=["analytics"],
)


def _csv_safe_cell(value: object) -> object:
    """Neutralize spreadsheet formulas in untrusted text exported to CSV."""
    if not isinstance(value, str):
        return value
    probe = value.lstrip(" \t\r\n")
    if probe.startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def _normalize_insights_metrics(raw_metrics: object) -> list[dict[str, object]]:
    if not isinstance(raw_metrics, list):
        raise HTTPException(status_code=502, detail="Meta returned no usable Instagram insights data.")
    metrics: list[dict[str, object]] = []
    for item in raw_metrics:
        if not isinstance(item, dict):
            continue
        values = item.get("values")
        metrics.append({
            "name": item.get("name"),
            "title": item.get("title"),
            "description": item.get("description"),
            "period": item.get("period", "lifetime"),
            "values": values if isinstance(values, list) else [],
        })
    return metrics


def _utc_bounds(since: date | None, until: date | None) -> tuple[datetime | None, datetime | None]:
    if since and until and since > until:
        raise HTTPException(status_code=422, detail="since must be on or before until")
    start = datetime.combine(since, time.min, tzinfo=timezone.utc) if since else None
    end = datetime.combine(until + timedelta(days=1), time.min, tzinfo=timezone.utc) if until else None
    return start, end


def validate_insights_account_access(account: SocialAccount) -> None:
    """Reject disconnected accounts and missing insights grants before Meta requests."""
    if account.status != "active" or not account.access_token_encrypted:
        raise HTTPException(
            status_code=409,
            detail="Reconnect this Instagram account before loading insights.",
        )
    if "instagram_manage_insights" not in (account.scopes or []):
        raise HTTPException(
            status_code=409,
            detail="Insights permission is missing. Reconnect Instagram after granting instagram_manage_insights.",
        )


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
    pending_approvals = int((await db.execute(
        select(func.count(Post.id)).where(*post_filters, Post.approval_status == "pending")
    )).scalar_one())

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
            "pending_approvals": pending_approvals,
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
            "reason": "Connect Instagram with the instagram_manage_insights permission to load live account insights.",
        },
    }


@router.get("/instagram/{account_id}")
async def instagram_account_insights(
    workspace_id: UUID,
    account_id: UUID,
    period: str = Query(default="day", pattern="^(day|week|days_28)$"),
    since: date | None = Query(default=None, description="Inclusive UTC date"),
    until: date | None = Query(default=None, description="Inclusive UTC date"),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    """Fetch live Instagram professional-account insights from Meta."""
    await require_workspace_member(workspace_id, user, db)
    start, end = _utc_bounds(since, until)
    if start and end and (end - start).days > 90:
        raise HTTPException(status_code=422, detail="Instagram insights date ranges are limited to 90 days.")

    result = await db.execute(
        select(SocialAccount).where(
            SocialAccount.id == account_id,
            SocialAccount.workspace_id == workspace_id,
            SocialAccount.platform == "instagram",
        )
    )
    account = result.scalar_one_or_none()
    if account is None:
        raise HTTPException(status_code=404, detail="Instagram account not found in this workspace.")
    validate_insights_account_access(account)
    time_series_metrics = await fetch_account_insights_range(
        account,
        since=since,
        until=until,
        period=period,
        metric_type="time_series",
    )
    total_value_metrics = await fetch_account_insights_range(
        account,
        since=since,
        until=until,
        period=period,
        metric_type="total_value",
    )
    metrics = [*time_series_metrics, *total_value_metrics]

    return {
        "account_id": str(account.id),
        "account_name": account.account_name,
        "platform": "instagram",
        "period": period,
        "range": {"since": since.isoformat() if since else None, "until": until.isoformat() if until else None, "timezone": "UTC"},
        "metrics": metrics,
        "source": "Meta Graph API",
    }


@router.get("/instagram/publishing-jobs/{job_id}")
async def instagram_media_insights(
    workspace_id: UUID,
    job_id: UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    """Fetch lifetime insights for a successfully published Instagram media item."""
    await require_workspace_member(workspace_id, user, db)
    result = await db.execute(
        select(PublishingJob, Post, SocialAccount)
        .join(PostVariant, PostVariant.id == PublishingJob.post_variant_id)
        .join(Post, Post.id == PostVariant.post_id)
        .join(SocialAccount, SocialAccount.id == PostVariant.social_account_id)
        .where(
            PublishingJob.id == job_id,
            PublishingJob.status == "published",
            Post.workspace_id == workspace_id,
            SocialAccount.workspace_id == workspace_id,
            SocialAccount.platform == "instagram",
        )
    )
    row = result.one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Published Instagram item not found in this workspace.")
    job, post, account = row
    if not job.provider_post_id:
        raise HTTPException(status_code=409, detail="Instagram did not provide a media ID for this published item.")
    validate_insights_account_access(account)

    try:
        access_token = decrypt_secret(account.access_token_encrypted)
    except (ValueError, RuntimeError):
        raise HTTPException(status_code=503, detail="The Instagram credential cannot be read. Reconnect the account.") from None

    params = {
        "metric": "views,reach,likes,comments,shares,saved,total_interactions",
        "access_token": access_token,
    }
    base = f"https://graph.facebook.com/{settings.meta_graph_api_version}"
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(20.0, connect=5.0), follow_redirects=False) as client:
            response = await client.get(f"{base}/{job.provider_post_id}/insights", params=params)
    except httpx.TimeoutException:
        raise HTTPException(status_code=504, detail="Meta timed out while loading post insights.") from None
    except httpx.RequestError:
        raise HTTPException(status_code=502, detail="Unable to reach Meta for post insights.") from None

    try:
        payload = response.json()
    except ValueError:
        raise HTTPException(status_code=502, detail="Meta returned an invalid post insights response.") from None
    if not isinstance(payload, dict):
        raise HTTPException(status_code=502, detail="Meta returned an unexpected post insights response.")
    if response.is_error or isinstance(payload.get("error"), dict):
        error = payload.get("error")
        code = error.get("code") if isinstance(error, dict) else None
        if code == 190:
            raise HTTPException(status_code=409, detail="Instagram authorization expired. Reconnect the account.")
        if code == 200:
            raise HTTPException(status_code=403, detail="Meta denied Instagram media insights access. Check App Review and granted permissions.")
        if code == 80002 or response.status_code == 429:
            raise HTTPException(status_code=429, detail="Instagram insights rate limit reached. Try again later.")
        raise HTTPException(status_code=502, detail="Meta could not provide insights for this media item. It may be unavailable or not eligible.")

    metrics = _normalize_insights_metrics(payload.get("data"))

    return {
        "job_id": str(job.id),
        "post_id": str(post.id),
        "account_id": str(account.id),
        "account_name": account.account_name,
        "provider_media_id": job.provider_post_id,
        "metrics": metrics,
        "source": "Meta Graph API",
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

    # Include persisted Instagram history so exports contain both workspace
    # publishing activity and the account-level metrics shown in Analytics.
    snapshot_filters = [SocialAccount.workspace_id == workspace_id]
    if since:
        snapshot_filters.append(InstagramInsightSnapshot.snapshot_date >= since)
    if until:
        snapshot_filters.append(InstagramInsightSnapshot.snapshot_date <= until)
    snapshot_result = await db.execute(
        select(InstagramInsightSnapshot, SocialAccount)
        .join(SocialAccount, SocialAccount.id == InstagramInsightSnapshot.account_id)
        .where(*snapshot_filters, SocialAccount.platform == "instagram")
        .order_by(
            SocialAccount.account_name.asc(),
            InstagramInsightSnapshot.metric_name.asc(),
            InstagramInsightSnapshot.snapshot_date.asc(),
        )
    )
    write_row(["instagram_insights", "account", "metric", "period", "snapshot_date", "value", "captured_at"])
    for snapshot, account in snapshot_result.all():
        value = json.dumps(snapshot.value, ensure_ascii=False, separators=(",", ":"))
        write_row([
            "instagram_insights",
            account.account_name,
            snapshot.metric_name,
            snapshot.period,
            snapshot.snapshot_date.isoformat(),
            value,
            snapshot.captured_at.isoformat(),
        ])

    output.seek(0)
    filename = f"anithium-analytics-{workspace_id}.csv"
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )



@router.get("/instagram/{account_id}/history")
async def instagram_account_insights_history(
    workspace_id: UUID,
    account_id: UUID,
    period: str = Query(default="day", pattern="^(day|week|days_28)$"),
    since: date | None = Query(default=None, description="Inclusive UTC date"),
    until: date | None = Query(default=None, description="Inclusive UTC date"),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    """Return persisted Instagram insight snapshots for a workspace account."""
    await require_workspace_member(workspace_id, user, db)
    _utc_bounds(since, until)
    if since and until and (until - since).days > 365:
        raise HTTPException(status_code=422, detail="Historical Instagram insights are limited to 365 days.")

    account_result = await db.execute(
        select(SocialAccount).where(
            SocialAccount.id == account_id,
            SocialAccount.workspace_id == workspace_id,
            SocialAccount.platform == "instagram",
        )
    )
    account = account_result.scalar_one_or_none()
    if account is None:
        raise HTTPException(status_code=404, detail="Instagram account not found in this workspace.")

    filters = [
        InstagramInsightSnapshot.account_id == account.id,
        InstagramInsightSnapshot.period == period,
    ]
    if since:
        filters.append(InstagramInsightSnapshot.snapshot_date >= since)
    if until:
        filters.append(InstagramInsightSnapshot.snapshot_date <= until)

    result = await db.execute(
        select(InstagramInsightSnapshot)
        .where(*filters)
        .order_by(InstagramInsightSnapshot.metric_name.asc(), InstagramInsightSnapshot.snapshot_date.asc())
    )
    snapshots = result.scalars().all()
    metrics: dict[str, dict[str, object]] = {}
    latest_captured_at: datetime | None = None
    for snapshot in snapshots:
        metric = metrics.setdefault(
            snapshot.metric_name,
            {"name": snapshot.metric_name, "period": snapshot.period, "values": []},
        )
        values = metric["values"]
        if isinstance(values, list):
            values.append({
                "value": snapshot.value,
                "end_time": snapshot.snapshot_date.isoformat(),
            })
        if latest_captured_at is None or snapshot.captured_at > latest_captured_at:
            latest_captured_at = snapshot.captured_at

    return {
        "account_id": str(account.id),
        "account_name": account.account_name,
        "period": period,
        "range": {"since": since.isoformat() if since else None, "until": until.isoformat() if until else None, "timezone": "UTC"},
        "metrics": list(metrics.values()),
        "latest_captured_at": latest_captured_at.isoformat() if latest_captured_at else None,
        "source": "Anithium Social historical snapshots",
    }


@router.get("/facebook/{account_id}")
async def facebook_page_insights(
    workspace_id: UUID,
    account_id: UUID,
    since: date | None = Query(default=None, description="Inclusive UTC date"),
    until: date | None = Query(default=None, description="Inclusive UTC date"),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    """Fetch Page-level Facebook insights for a Page connected to this workspace."""
    await require_workspace_member(workspace_id, user, db)
    today = datetime.now(timezone.utc).date()
    end_date = until or today
    start_date = since or (end_date - timedelta(days=27))
    if start_date > end_date:
        raise HTTPException(status_code=422, detail="since must be on or before until.")
    if (end_date - start_date).days > 90:
        raise HTTPException(status_code=422, detail="Facebook Page insights date ranges are limited to 90 days.")

    result = await db.execute(
        select(SocialAccount).where(
            SocialAccount.id == account_id,
            SocialAccount.workspace_id == workspace_id,
            SocialAccount.platform == "facebook",
        )
    )
    account = result.scalar_one_or_none()
    if account is None:
        raise HTTPException(status_code=404, detail="Facebook Page not found in this workspace.")
    if account.status != "active" or not account.access_token_encrypted:
        raise HTTPException(status_code=409, detail="Reconnect this Facebook Page before loading insights.")
    required_scopes = {"read_insights", "pages_read_engagement"}
    missing_scopes = required_scopes - set(account.scopes or [])
    if missing_scopes:
        raise HTTPException(
            status_code=409,
            detail="Facebook insights permissions are missing. Reconnect the Page and grant read_insights.",
        )
    if account.token_type != "PAGE":
        raise HTTPException(status_code=409, detail="Reconnect this account to obtain a Facebook Page access token.")

    try:
        access_token = decrypt_secret(account.access_token_encrypted)
    except (ValueError, RuntimeError):
        raise HTTPException(status_code=503, detail="The Facebook Page credential cannot be read. Reconnect the Page.") from None

    timeout = httpx.Timeout(20.0, connect=5.0)
    try:
        async with httpx.AsyncClient(timeout=timeout, follow_redirects=False) as client:
            metrics = await fetch_facebook_page_insights(
                client,
                graph_base_url=f"https://graph.facebook.com/{settings.meta_graph_api_version}",
                page_id=account.provider_account_id,
                access_token=access_token,
                since=start_date,
                until=end_date,
            )
    except httpx.TimeoutException:
        raise HTTPException(status_code=504, detail="Facebook insights request timed out. Please retry.") from None
    except httpx.RequestError:
        raise HTTPException(status_code=502, detail="Unable to reach Facebook insights. Please retry.") from None

    return {
        "account_id": str(account.id),
        "account_name": account.account_name,
        "platform": "facebook",
        "period": "day",
        "range": {"since": start_date.isoformat(), "until": end_date.isoformat(), "timezone": "UTC"},
        "metrics": metrics,
        "source": "Meta Graph API",
        "limitations": ["Page insights require at least 100 Page likes and an ANALYZE task."],
    }


@router.get("/linkedin/{account_id}")
async def linkedin_organization_insights(
    workspace_id: UUID,
    account_id: UUID,
    since: date | None = Query(default=None, description="Inclusive UTC date"),
    until: date | None = Query(default=None, description="Inclusive UTC date"),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    """Fetch organic share analytics for an administered LinkedIn organization Page."""
    await require_workspace_member(workspace_id, user, db)
    _utc_bounds(since, until)
    end_date = until or datetime.now(timezone.utc).date()
    start_date = since or (end_date - timedelta(days=27))
    if (end_date - start_date).days > 365:
        raise HTTPException(status_code=422, detail="LinkedIn organization share analytics are limited to a rolling 12-month window.")

    result = await db.execute(
        select(SocialAccount).where(
            SocialAccount.id == account_id,
            SocialAccount.workspace_id == workspace_id,
            SocialAccount.platform == "linkedin",
        )
    )
    account = result.scalar_one_or_none()
    if account is None:
        raise HTTPException(status_code=404, detail="LinkedIn account not found in this workspace.")
    validate_linkedin_organization_insights_access(account)
    try:
        access_token = decrypt_secret(account.access_token_encrypted)
    except (ValueError, RuntimeError):
        raise HTTPException(status_code=503, detail="The LinkedIn credential cannot be read. Reconnect the organization Page.") from None

    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(20.0, connect=5.0), follow_redirects=False) as client:
            shares = await fetch_linkedin_organization_share_statistics(
                client,
                access_token=access_token,
                organization_urn=account.provider_account_id,
                api_version=settings.linkedin_api_version,
                since=start_date if since or until else None,
                until=end_date if since or until else None,
            )
    except httpx.TimeoutException:
        raise HTTPException(status_code=504, detail="LinkedIn analytics request timed out. Please retry.") from None
    except httpx.RequestError:
        raise HTTPException(status_code=502, detail="Unable to reach LinkedIn analytics. Please retry.") from None

    totals = {
        key: sum(item["statistics"].get(key, 0) for item in shares)
        for key in ("impressionCount", "uniqueImpressionsCount", "clickCount", "likeCount", "commentCount", "shareCount")
    }
    totals["engagement"] = (
        (totals["clickCount"] + totals["likeCount"] + totals["commentCount"] + totals["shareCount"])
        / totals["impressionCount"]
        if totals["impressionCount"] else 0
    )
    return {
        "account_id": str(account.id),
        "account_name": account.account_name,
        "platform": "linkedin",
        "range": {"since": start_date.isoformat(), "until": end_date.isoformat(), "timezone": "UTC"},
        "totals": totals,
        "shares": shares,
        "source": "LinkedIn Community Management API",
        "limitations": ["Organic share statistics only; sponsored activity is not included.", "LinkedIn returns share statistics within a rolling 12-month window."],
    }


@router.get("/x/publishing-jobs/{job_id}")
async def x_post_insights(
    workspace_id: UUID,
    job_id: UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    """Fetch on-demand metrics for one X post published by this workspace."""
    await require_workspace_member(workspace_id, user, db)
    result = await db.execute(
        select(PublishingJob, Post, SocialAccount)
        .join(PostVariant, PostVariant.id == PublishingJob.post_variant_id)
        .join(Post, Post.id == PostVariant.post_id)
        .join(SocialAccount, SocialAccount.id == PostVariant.social_account_id)
        .where(
            PublishingJob.id == job_id,
            PublishingJob.status == "published",
            Post.workspace_id == workspace_id,
            SocialAccount.workspace_id == workspace_id,
            SocialAccount.platform == "x",
        )
    )
    row = result.one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Published X post not found in this workspace.")
    job, post, account = row
    if not job.provider_post_id:
        raise HTTPException(status_code=409, detail="X did not provide a post ID for this published item.")
    validate_x_analytics_access(account)
    try:
        access_token = decrypt_secret(account.access_token_encrypted)
    except (ValueError, RuntimeError):
        raise HTTPException(status_code=503, detail="The X credential cannot be read. Reconnect the account.") from None

    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(20.0, connect=5.0), follow_redirects=False) as client:
            analytics = await fetch_x_post_analytics(
                client,
                access_token=access_token,
                post_id=job.provider_post_id,
            )
    except httpx.TimeoutException:
        raise HTTPException(status_code=504, detail="X analytics request timed out. Please retry.") from None
    except httpx.RequestError:
        raise HTTPException(status_code=502, detail="Unable to reach X analytics. Please retry.") from None

    return {
        "job_id": str(job.id),
        "post_id": str(post.id),
        "account_id": str(account.id),
        "account_name": account.account_name,
        "provider_post_id": job.provider_post_id,
        **analytics,
        "source": "X API v2",
        "billing_note": "Fetched on demand; X API read usage may be billable. No background polling is enabled.",
    }
