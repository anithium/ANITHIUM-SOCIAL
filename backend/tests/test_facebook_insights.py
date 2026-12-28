import asyncio
from datetime import date
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import HTTPException

from app.services.facebook_insights import (
    FACEBOOK_PAGE_INSIGHT_METRICS,
    fetch_facebook_page_insights,
    normalize_facebook_insights,
)


def _client(response: httpx.Response) -> httpx.AsyncClient:
    client = AsyncMock(spec=httpx.AsyncClient)
    client.get.return_value = response
    return client


def test_facebook_insights_requests_supported_non_deprecated_metrics() -> None:
    client = _client(httpx.Response(200, json={"data": [
        {"name": "page_posts_impressions", "period": "day", "values": [{"value": 120}]},
        {"name": "page_post_engagements", "period": "day", "values": [{"value": 14}]},
    ]}))

    result = asyncio.run(fetch_facebook_page_insights(
        client,
        graph_base_url="https://graph.facebook.com/v27.0",
        page_id="page-123",
        access_token="page-token",
        since=date(2026, 12, 1),
        until=date(2026, 12, 7),
    ))

    assert [item["name"] for item in result] == ["page_posts_impressions", "page_post_engagements"]
    params = client.get.await_args.kwargs["params"]
    assert params["metric"] == ",".join(FACEBOOK_PAGE_INSIGHT_METRICS)
    assert params["period"] == "day"
    assert isinstance(params["since"], int)
    assert isinstance(params["until"], int)
    assert "page_impressions_unique" not in params["metric"]


def test_facebook_insights_normalizer_ignores_malformed_metric_items() -> None:
    result = normalize_facebook_insights({
        "data": [
            {"name": "page_posts_impressions", "period": "day", "values": [{"value": 20}]},
            "invalid",
            {"name": "page_post_engagements", "period": "day", "values": "invalid"},
        ],
    })
    assert len(result) == 2
    assert result[1]["values"] == []


@pytest.mark.parametrize(
    ("since", "until", "expected_status"),
    [
        (date(2026, 12, 8), date(2026, 12, 7), 422),
        (date(2026, 1, 1), date(2026, 4, 2), 422),
    ],
)
def test_facebook_insights_rejects_invalid_date_ranges(since, until, expected_status) -> None:
    client = _client(httpx.Response(200, json={"data": []}))
    with pytest.raises(HTTPException) as exc:
        asyncio.run(fetch_facebook_page_insights(
            client,
            graph_base_url="https://graph.facebook.com/v27.0",
            page_id="page-123",
            access_token="page-token",
            since=since,
            until=until,
        ))
    assert exc.value.status_code == expected_status
    client.get.assert_not_awaited()


def test_facebook_insights_sanitizes_provider_errors() -> None:
    client = _client(httpx.Response(400, json={"error": {"message": "private token detail"}}))
    with pytest.raises(HTTPException) as exc:
        asyncio.run(fetch_facebook_page_insights(
            client,
            graph_base_url="https://graph.facebook.com/v27.0",
            page_id="page-123",
            access_token="page-token",
            since=date(2026, 12, 1),
            until=date(2026, 12, 7),
        ))
    assert exc.value.status_code == 502
    assert "private token detail" not in exc.value.detail


def test_facebook_insights_preserves_retry_after_on_rate_limit() -> None:
    client = _client(httpx.Response(429, headers={"Retry-After": "45"}))
    with pytest.raises(HTTPException) as exc:
        asyncio.run(fetch_facebook_page_insights(
            client,
            graph_base_url="https://graph.facebook.com/v27.0",
            page_id="page-123",
            access_token="page-token",
            since=date(2026, 12, 1),
            until=date(2026, 12, 7),
        ))
    assert exc.value.status_code == 429
    assert exc.value.headers == {"Retry-After": "45"}
