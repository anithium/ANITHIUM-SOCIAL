"""Facebook Page Insights client with a deliberately small supported metric set."""

from datetime import date, datetime, time, timedelta, timezone

import httpx
from fastapi import HTTPException


FACEBOOK_PAGE_INSIGHT_METRICS = (
    "page_posts_impressions",
    "page_post_engagements",
    "page_daily_follows_unique",
    "page_media_view",
)


def _unix_utc(value: date, *, end_of_day: bool = False) -> int:
    moment = datetime.combine(
        value + (timedelta(days=1) if end_of_day else timedelta()),
        time.min,
        tzinfo=timezone.utc,
    )
    return int(moment.timestamp())


def normalize_facebook_insights(payload: object) -> list[dict[str, object]]:
    if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
        raise HTTPException(status_code=502, detail="Facebook returned an invalid Page insights response.")

    metrics: list[dict[str, object]] = []
    for item in payload["data"]:
        if not isinstance(item, dict):
            continue
        values = item.get("values")
        metrics.append({
            "name": item.get("name"),
            "title": item.get("title"),
            "description": item.get("description"),
            "period": item.get("period"),
            "values": values if isinstance(values, list) else [],
        })
    return metrics


async def fetch_facebook_page_insights(
    client: httpx.AsyncClient,
    *,
    graph_base_url: str,
    page_id: str,
    access_token: str,
    since: date,
    until: date,
) -> list[dict[str, object]]:
    if since > until:
        raise HTTPException(status_code=422, detail="since must be on or before until.")
    if (until - since).days > 90:
        raise HTTPException(status_code=422, detail="Facebook Page insights date ranges are limited to 90 days.")

    response = await client.get(
        f"{graph_base_url}/{page_id}/insights",
        params={
            "metric": ",".join(FACEBOOK_PAGE_INSIGHT_METRICS),
            "period": "day",
            "since": _unix_utc(since),
            "until": _unix_utc(until, end_of_day=True),
            "access_token": access_token,
        },
    )
    if response.status_code == 429:
        raise HTTPException(
            status_code=429,
            detail="Facebook insights rate limit reached. Please retry later.",
            headers={"Retry-After": response.headers.get("Retry-After")} if response.headers.get("Retry-After") else None,
        )
    if response.is_error:
        raise HTTPException(status_code=502, detail=f"Facebook Page insights failed with HTTP {response.status_code}.")
    try:
        payload = response.json()
    except ValueError:
        raise HTTPException(status_code=502, detail="Facebook returned an invalid Page insights response.") from None
    if isinstance(payload, dict) and "error" in payload:
        raise HTTPException(status_code=502, detail="Facebook could not provide Page insights for this account.")
    return normalize_facebook_insights(payload)
