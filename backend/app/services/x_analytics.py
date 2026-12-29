"""On-demand analytics for posts published by an authenticated X account.

Metrics are fetched only when a workspace member opens a published job. There
is deliberately no polling or background sync because X API reads are billed.
"""

from typing import Any

import httpx
from fastapi import HTTPException

_X_TWEET_FIELDS = "created_at,public_metrics,organic_metrics,non_public_metrics"


def validate_x_analytics_access(account: object) -> None:
    if getattr(account, "status", None) != "active" or not getattr(account, "access_token_encrypted", None):
        raise HTTPException(status_code=409, detail="Reconnect this X account before loading post analytics.")
    if getattr(account, "token_type", None) != "USER":
        raise HTTPException(status_code=409, detail="X post analytics require a user-authorized account.")
    scopes = set(getattr(account, "scopes", None) or [])
    if "tweet.read" not in scopes or "users.read" not in scopes:
        raise HTTPException(status_code=409, detail="X read permissions are missing. Reconnect and grant tweet.read and users.read.")


def normalize_x_post_metrics(payload: object, expected_post_id: str) -> dict[str, Any]:
    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, dict) or data.get("id") != expected_post_id:
        raise HTTPException(status_code=502, detail="X returned analytics for an unexpected post.")
    metrics: list[dict[str, object]] = []
    for group in ("public_metrics", "organic_metrics", "non_public_metrics"):
        values = data.get(group)
        if not isinstance(values, dict):
            continue
        for name, value in values.items():
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                metrics.append({
                    "name": name,
                    "title": name.replace("_", " ").title(),
                    "group": group,
                    "period": "lifetime",
                    "values": [{"value": value}],
                })
    return {
        "post_id": expected_post_id,
        "created_at": data.get("created_at"),
        "metrics": metrics,
        "available_metric_groups": [
            group for group in ("public_metrics", "organic_metrics", "non_public_metrics")
            if isinstance(data.get(group), dict)
        ],
    }


async def fetch_x_post_analytics(
    client: httpx.AsyncClient,
    *,
    access_token: str,
    post_id: str,
) -> dict[str, Any]:
    if not post_id.isdigit():
        raise HTTPException(status_code=422, detail="The stored X post identifier is invalid.")
    response = await client.get(
        f"https://api.x.com/2/tweets/{post_id}",
        headers={"Authorization": f"Bearer {access_token}"},
        params={"tweet.fields": _X_TWEET_FIELDS},
    )
    if response.status_code == 402:
        raise HTTPException(status_code=402, detail="X API credits are insufficient. Add credits in the X Developer Console.")
    if response.status_code == 429:
        retry_after = response.headers.get("Retry-After")
        raise HTTPException(
            status_code=429,
            detail="X analytics rate limit reached. Try again later.",
            headers={"Retry-After": retry_after} if retry_after else None,
        )
    if response.status_code in {401, 403}:
        raise HTTPException(status_code=403, detail="X denied access to this post's analytics. Reconnect the account and verify API access.")
    if response.status_code == 404:
        raise HTTPException(status_code=404, detail="X could not find this published post. It may have been deleted.")
    if response.is_error:
        raise HTTPException(status_code=502, detail=f"X post analytics failed with HTTP {response.status_code}.")
    try:
        payload = response.json()
    except ValueError:
        raise HTTPException(status_code=502, detail="X returned invalid analytics JSON.") from None
    if isinstance(payload, dict) and payload.get("errors"):
        raise HTTPException(status_code=502, detail="X could not provide analytics for this post.")
    return normalize_x_post_metrics(payload, post_id)
