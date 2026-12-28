"""Bounded retries for idempotent Meta Graph API reads."""

import asyncio
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any

import httpx

MAX_META_READ_ATTEMPTS = 3
MAX_META_RETRY_DELAY_SECONDS = 8.0
RETRYABLE_META_STATUSES = {429, 500, 502, 503, 504}


def _retry_after_seconds(value: str | None) -> float | None:
    if not value:
        return None
    try:
        return max(0.0, min(float(value), MAX_META_RETRY_DELAY_SECONDS))
    except ValueError:
        try:
            retry_at = parsedate_to_datetime(value)
            if retry_at.tzinfo is None:
                retry_at = retry_at.replace(tzinfo=timezone.utc)
            return max(
                0.0,
                min(
                    (retry_at - datetime.now(timezone.utc)).total_seconds(),
                    MAX_META_RETRY_DELAY_SECONDS,
                ),
            )
        except (TypeError, ValueError, OverflowError):
            return None


async def meta_get_with_retry(
    client: httpx.AsyncClient,
    url: str,
    *,
    params: dict[str, Any],
    max_attempts: int = MAX_META_READ_ATTEMPTS,
) -> httpx.Response:
    """Retry safe GET requests on transient transport errors, 429 and 5xx only."""
    if max_attempts < 1 or max_attempts > 5:
        raise ValueError("max_attempts must be between 1 and 5")

    for attempt in range(max_attempts):
        try:
            response = await client.get(url, params=params)
        except (httpx.TimeoutException, httpx.RequestError):
            if attempt == max_attempts - 1:
                raise
            await asyncio.sleep(min(0.5 * (2**attempt), MAX_META_RETRY_DELAY_SECONDS))
            continue

        if response.status_code not in RETRYABLE_META_STATUSES or attempt == max_attempts - 1:
            return response

        delay = _retry_after_seconds(response.headers.get("Retry-After"))
        if delay is None:
            delay = min(0.5 * (2**attempt), MAX_META_RETRY_DELAY_SECONDS)
        await asyncio.sleep(delay)

    raise RuntimeError("Meta retry loop exited unexpectedly")
