"""LinkedIn organization Page share analytics via Community Management API."""

from datetime import date, datetime, time, timezone
from urllib.parse import quote

import httpx
from fastapi import HTTPException


def validate_linkedin_organization_insights_access(account: object) -> None:
    if getattr(account, "status", None) != "active" or not getattr(account, "access_token_encrypted", None):
        raise HTTPException(status_code=409, detail="Reconnect this LinkedIn organization Page before loading analytics.")
    if getattr(account, "token_type", None) != "ORGANIZATION":
        raise HTTPException(status_code=422, detail="LinkedIn analytics are currently available only for organization Pages.")
    if "rw_organization_admin" not in (getattr(account, "scopes", None) or []):
        raise HTTPException(status_code=409, detail="LinkedIn organization analytics permission is missing. Reconnect after Community Management API access is approved.")


def build_linkedin_share_statistics_params(
    organization_urn: str,
    *,
    since: date | None = None,
    until: date | None = None,
) -> dict[str, str]:
    if not organization_urn.startswith("urn:li:organization:"):
        raise HTTPException(status_code=422, detail="The LinkedIn organization identifier is invalid.")
    if since and until and since > until:
        raise HTTPException(status_code=422, detail="since must be on or before until.")
    params = {"q": "organizationalEntity", "organizationalEntity": organization_urn}
    if since or until:
        start_date = since or date(2000, 1, 1)
        end_date = until or datetime.now(timezone.utc).date()
        start_ms = int(datetime.combine(start_date, time.min, tzinfo=timezone.utc).timestamp() * 1000)
        end_ms = int(datetime.combine(end_date + __import__("datetime").timedelta(days=1), time.min, tzinfo=timezone.utc).timestamp() * 1000)
        params["timeIntervals"] = f"(timeGranularityType:DAY,timeRange:(start:{start_ms},end:{end_ms}))"
    return params


def normalize_linkedin_share_statistics(payload: object, organization_urn: str) -> list[dict[str, object]]:
    if not isinstance(payload, dict) or not isinstance(payload.get("elements"), list):
        raise HTTPException(status_code=502, detail="LinkedIn returned an invalid organization analytics response.")
    normalized = []
    for item in payload["elements"]:
        if not isinstance(item, dict) or item.get("organizationalEntity") != organization_urn:
            continue
        stats = item.get("totalShareStatistics")
        if not isinstance(stats, dict):
            continue
        normalized.append({
            "share": item.get("share"),
            "ugc_post": item.get("ugcPost"),
            "statistics": {
                key: stats[key]
                for key in (
                    "impressionCount", "uniqueImpressionsCount", "clickCount",
                    "likeCount", "commentCount", "shareCount", "engagement",
                )
                if isinstance(stats.get(key), (int, float)) and not isinstance(stats.get(key), bool)
            },
        })
    return normalized


async def fetch_linkedin_organization_share_statistics(
    client: httpx.AsyncClient,
    *,
    access_token: str,
    organization_urn: str,
    api_version: str,
    since: date | None = None,
    until: date | None = None,
) -> list[dict[str, object]]:
    response = await client.get(
        "https://api.linkedin.com/rest/organizationalEntityShareStatistics",
        params=build_linkedin_share_statistics_params(organization_urn, since=since, until=until),
        headers={
            "Authorization": f"Bearer {access_token}",
            "LinkedIn-Version": api_version,
            "X-Restli-Protocol-Version": "2.0.0",
        },
    )
    if response.status_code == 429:
        retry_after = response.headers.get("Retry-After")
        raise HTTPException(status_code=429, detail="LinkedIn analytics rate limit reached.", headers={"Retry-After": retry_after} if retry_after else None)
    if response.status_code in {401, 403}:
        raise HTTPException(status_code=403, detail="LinkedIn denied organization analytics access. Verify Community Management API approval and administrator permissions.")
    if response.is_error:
        raise HTTPException(status_code=502, detail=f"LinkedIn organization analytics failed with HTTP {response.status_code}.")
    try:
        payload = response.json()
    except ValueError:
        raise HTTPException(status_code=502, detail="LinkedIn returned invalid organization analytics JSON.") from None
    return normalize_linkedin_share_statistics(payload, organization_urn)
