import logging
from datetime import date, datetime, timedelta, timezone
from typing import Any

import httpx
from fastapi import HTTPException

from app.core.config import settings
from app.core.security import decrypt_secret
from app.db.models import SocialAccount
from app.services.meta_http import meta_get_with_retry

logger = logging.getLogger(__name__)


def normalize_insights_metrics(raw_metrics: object) -> list[dict[str, Any]]:
    if not isinstance(raw_metrics, list):
        raise HTTPException(status_code=502, detail="Meta returned no usable Instagram insights data.")
    metrics: list[dict[str, Any]] = []
    for item in raw_metrics:
        if not isinstance(item, dict):
            continue
        values = item.get("values")
        total_value = item.get("total_value")
        if isinstance(values, list):
            normalized_values = values
        elif isinstance(total_value, dict) and "value" in total_value:
            normalized_values = [{"value": total_value["value"]}]
        else:
            normalized_values = []
        metrics.append({
            "name": item.get("name"),
            "title": item.get("title"),
            "description": item.get("description"),
            "period": item.get("period", "lifetime"),
            "values": normalized_values,
        })
    return metrics


def insight_snapshot_rows(
    account_id: object,
    metrics: list[dict[str, Any]],
    captured_at: datetime | None = None,
) -> list[dict[str, Any]]:
    """Convert Meta metric values into idempotent daily snapshot records."""
    captured = captured_at or datetime.now(timezone.utc)
    if captured.tzinfo is None or captured.utcoffset() is None:
        raise ValueError("captured_at must be timezone-aware")
    rows: list[dict[str, Any]] = []
    for metric in metrics:
        name = metric.get("name")
        period = metric.get("period", "day")
        values = metric.get("values")
        if not isinstance(name, str) or not name or not isinstance(period, str) or not isinstance(values, list):
            continue
        for item in values:
            if not isinstance(item, dict) or "value" not in item:
                continue
            snapshot_date = captured.astimezone(timezone.utc).date()
            end_time = item.get("end_time")
            if isinstance(end_time, str):
                try:
                    parsed = datetime.fromisoformat(end_time.replace("Z", "+00:00"))
                    if parsed.tzinfo is None:
                        parsed = parsed.replace(tzinfo=timezone.utc)
                    snapshot_date = parsed.astimezone(timezone.utc).date()
                except ValueError:
                    continue
            rows.append({
                "account_id": account_id,
                "metric_name": name,
                "period": period,
                "snapshot_date": snapshot_date,
                "value": item["value"],
                "captured_at": captured,
            })
    unique_rows: dict[tuple[object, str, str, date], dict[str, Any]] = {}
    for row in rows:
        key = (row["account_id"], row["metric_name"], row["period"], row["snapshot_date"])
        unique_rows[key] = row
    return list(unique_rows.values())


async def fetch_account_insights(
    account: SocialAccount,
    *,
    since: date | None = None,
    until: date | None = None,
    period: str = "day",
    metric_type: str = "time_series",
) -> list[dict[str, Any]]:
    """Fetch eligible professional-account insights without exposing provider errors or tokens."""
    if account.status != "active" or not account.access_token_encrypted:
        raise HTTPException(status_code=409, detail="Reconnect this Instagram account before loading insights.")
    if "instagram_manage_insights" not in (account.scopes or []):
        raise HTTPException(status_code=409, detail="Instagram insights permission is missing.")
    try:
        access_token = decrypt_secret(account.access_token_encrypted)
    except (ValueError, RuntimeError):
        raise HTTPException(status_code=503, detail="The Instagram credential cannot be read. Reconnect the account.") from None

    if metric_type == "time_series":
        # Only request metrics Meta exposes as date-indexed values.
        metric_names = "reach,follower_count"
    elif metric_type == "total_value":
        # These account metrics require total_value; they are not daily time-series.
        metric_names = "profile_views,total_interactions"
    else:
        raise ValueError("metric_type must be 'time_series' or 'total_value'")

    params: dict[str, str] = {
        "metric": metric_names,
        "period": period,
        "metric_type": metric_type,
        "access_token": access_token,
    }
    if since:
        start = datetime.combine(since, datetime.min.time(), tzinfo=timezone.utc)
        params["since"] = str(int(start.timestamp()))
    if until:
        end = datetime.combine(until + timedelta(days=1), datetime.min.time(), tzinfo=timezone.utc)
        params["until"] = str(int(end.timestamp()))

    base = f"https://graph.facebook.com/{settings.meta_graph_api_version}"
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(20.0, connect=5.0), follow_redirects=False) as client:
            response = await meta_get_with_retry(client, f"{base}/{account.provider_account_id}/insights", params=params)
    except httpx.TimeoutException:
        raise HTTPException(status_code=504, detail="Meta timed out while loading Instagram insights.") from None
    except httpx.RequestError:
        raise HTTPException(status_code=502, detail="Unable to reach Meta for Instagram insights.") from None

    try:
        payload = response.json()
    except ValueError:
        raise HTTPException(status_code=502, detail="Meta returned an invalid insights response.") from None
    if not isinstance(payload, dict):
        raise HTTPException(status_code=502, detail="Meta returned an unexpected insights response.")
    if response.is_error or isinstance(payload.get("error"), dict):
        error = payload.get("error")
        code = error.get("code") if isinstance(error, dict) else None
        logger.warning(
            "Meta Instagram insights request rejected (status=%s, type=%s, code=%s, subcode=%s, message=%s, fbtrace_id=%s)",
            response.status_code,
            error.get("type") if isinstance(error, dict) else None,
            code,
            error.get("error_subcode") if isinstance(error, dict) else None,
            str(error.get("message", ""))[:500] if isinstance(error, dict) else None,
            str(error.get("fbtrace_id", ""))[:100] if isinstance(error, dict) else None,
        )
        if code == 190:
            raise HTTPException(status_code=409, detail="Instagram authorization expired. Reconnect the account.")
        if code == 200:
            raise HTTPException(status_code=403, detail="Meta denied Instagram insights access. Check App Review and granted permissions.")
        if code == 80002 or response.status_code == 429:
            raise HTTPException(status_code=429, detail="Instagram insights rate limit reached. Try again later.")
        raise HTTPException(status_code=502, detail="Meta could not provide Instagram insights. Verify account eligibility and requested metrics.")
    return normalize_insights_metrics(payload.get("data"))



async def fetch_account_profile(account: SocialAccount) -> dict[str, Any]:
    """Fetch current Instagram profile counters independently of Insights eligibility."""
    if account.status != "active" or not account.access_token_encrypted:
        raise HTTPException(status_code=409, detail="Reconnect this Instagram account before loading profile data.")
    try:
        access_token = decrypt_secret(account.access_token_encrypted)
    except (ValueError, RuntimeError):
        raise HTTPException(status_code=503, detail="The Instagram credential cannot be read. Reconnect the account.") from None

    base = f"https://graph.facebook.com/{settings.meta_graph_api_version}"
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(20.0, connect=5.0), follow_redirects=False) as client:
            response = await meta_get_with_retry(
                client,
                f"{base}/{account.provider_account_id}",
                params={"fields": "username,followers_count,media_count", "access_token": access_token},
            )
    except httpx.TimeoutException:
        raise HTTPException(status_code=504, detail="Meta timed out while loading Instagram profile data.") from None
    except httpx.RequestError:
        raise HTTPException(status_code=502, detail="Unable to reach Meta for Instagram profile data.") from None

    try:
        payload = response.json()
    except ValueError:
        raise HTTPException(status_code=502, detail="Meta returned an invalid Instagram profile response.") from None
    if not isinstance(payload, dict):
        raise HTTPException(status_code=502, detail="Meta returned an unexpected Instagram profile response.")
    if response.is_error or isinstance(payload.get("error"), dict):
        error = payload.get("error")
        logger.warning(
            "Meta Instagram profile request rejected (status=%s, type=%s, code=%s, message=%s, fbtrace_id=%s)",
            response.status_code,
            error.get("type") if isinstance(error, dict) else None,
            error.get("code") if isinstance(error, dict) else None,
            str(error.get("message", ""))[:500] if isinstance(error, dict) else None,
            str(error.get("fbtrace_id", ""))[:100] if isinstance(error, dict) else None,
        )
        code = error.get("code") if isinstance(error, dict) else None
        if response.status_code == 429:
            raise HTTPException(status_code=429, detail="Instagram API rate limit reached. Try again later.") from None
        if code == 190:
            raise HTTPException(status_code=409, detail="Instagram authorization expired. Reconnect the account.") from None
        if code == 200:
            raise HTTPException(status_code=403, detail="Meta denied Instagram profile access. Check granted permissions.") from None
        raise HTTPException(status_code=502, detail="Meta could not provide Instagram profile data.") from None

    profile: dict[str, Any] = {"username": payload.get("username")}
    for field in ("followers_count", "media_count"):
        value = payload.get(field)
        if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
            profile[field] = value
    return profile


def profile_snapshot_rows(
    account_id: object,
    profile: dict[str, Any],
    captured_at: datetime | None = None,
) -> list[dict[str, Any]]:
    """Convert current profile counters into one daily snapshot per available counter."""
    captured = captured_at or datetime.now(timezone.utc)
    if captured.tzinfo is None or captured.utcoffset() is None:
        raise ValueError("captured_at must be timezone-aware")
    snapshot_date = captured.astimezone(timezone.utc).date()
    rows: list[dict[str, Any]] = []
    for name in ("followers_count", "media_count"):
        value = profile.get(name)
        if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
            rows.append({
                "account_id": account_id,
                "metric_name": name,
                "period": "day",
                "snapshot_date": snapshot_date,
                "value": value,
                "captured_at": captured,
            })
    return rows

def split_insights_date_range(
    since: date,
    until: date,
    *,
    max_days: int = 30,
) -> list[tuple[date, date]]:
    """Split an inclusive date range into provider-safe windows."""
    if max_days < 1:
        raise ValueError("max_days must be at least 1")
    if since > until:
        raise ValueError("since must be on or before until")
    windows: list[tuple[date, date]] = []
    cursor = since
    while cursor <= until:
        window_end = min(cursor + timedelta(days=max_days - 1), until)
        windows.append((cursor, window_end))
        cursor = window_end + timedelta(days=1)
    return windows


async def fetch_account_insights_range(
    account: SocialAccount,
    *,
    since: date | None = None,
    until: date | None = None,
    period: str = "day",
    metric_type: str = "time_series",
) -> list[dict[str, Any]]:
    """Fetch an inclusive date range in chunks accepted by Meta's 30-day limit."""
    if since is None or until is None:
        return await fetch_account_insights(
            account, since=since, until=until, period=period, metric_type=metric_type
        )
    metrics: list[dict[str, Any]] = []
    for window_since, window_until in split_insights_date_range(since, until):
        metrics.extend(await fetch_account_insights(
            account,
            since=window_since,
            until=window_until,
            period=period,
            metric_type=metric_type,
        ))
    return metrics
