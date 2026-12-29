import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import HTTPException

from app.services.x_analytics import (
    fetch_x_post_analytics,
    normalize_x_post_metrics,
    validate_x_analytics_access,
)


@pytest.mark.parametrize(
    "account",
    [
        SimpleNamespace(status="disconnected", access_token_encrypted="encrypted", token_type="USER", scopes=["tweet.read", "users.read"]),
        SimpleNamespace(status="active", access_token_encrypted="", token_type="USER", scopes=["tweet.read", "users.read"]),
        SimpleNamespace(status="active", access_token_encrypted="encrypted", token_type="USER", scopes=["users.read"]),
        SimpleNamespace(status="active", access_token_encrypted="encrypted", token_type="APP", scopes=["tweet.read", "users.read"]),
    ],
)
def test_x_analytics_rejects_inactive_or_insufficiently_authorized_accounts(account) -> None:
    with pytest.raises(HTTPException) as exc:
        validate_x_analytics_access(account)
    assert exc.value.status_code == 409


def test_x_analytics_accepts_active_user_token_with_read_scopes() -> None:
    validate_x_analytics_access(SimpleNamespace(
        status="active",
        access_token_encrypted="encrypted",
        token_type="USER",
        scopes=["tweet.read", "users.read", "tweet.write"],
    ))


def test_normalize_x_post_metrics_keeps_metric_groups_and_numeric_values() -> None:
    result = normalize_x_post_metrics({
        "data": {
            "id": "12345",
            "created_at": "2026-12-29T05:00:00.000Z",
            "public_metrics": {"like_count": 12, "reply_count": 2, "is_pinned": True},
            "organic_metrics": {"impression_count": 900, "url_link_clicks": 4},
            "non_public_metrics": {"user_profile_clicks": 7},
        }
    }, "12345")
    assert result["post_id"] == "12345"
    assert result["available_metric_groups"] == ["public_metrics", "organic_metrics", "non_public_metrics"]
    assert {(m["group"], m["name"], m["values"][0]["value"]) for m in result["metrics"]} == {
        ("public_metrics", "like_count", 12),
        ("public_metrics", "reply_count", 2),
        ("organic_metrics", "impression_count", 900),
        ("organic_metrics", "url_link_clicks", 4),
        ("non_public_metrics", "user_profile_clicks", 7),
    }


def test_normalize_x_post_metrics_rejects_mismatched_or_missing_post() -> None:
    with pytest.raises(HTTPException) as exc:
        normalize_x_post_metrics({"data": {"id": "other"}}, "12345")
    assert exc.value.status_code == 502


def test_fetch_x_post_analytics_requests_only_selected_post_metrics() -> None:
    client = AsyncMock(spec=httpx.AsyncClient)
    client.get.return_value = httpx.Response(200, json={
        "data": {"id": "12345", "public_metrics": {"like_count": 4}}
    })
    result = asyncio.run(fetch_x_post_analytics(client, access_token="private-token", post_id="12345"))
    assert result["metrics"][0]["name"] == "like_count"
    call = client.get.await_args
    assert call.args == ("https://api.x.com/2/tweets/12345",)
    assert call.kwargs["headers"]["Authorization"] == "Bearer private-token"
    assert call.kwargs["params"]["tweet.fields"] == "created_at,public_metrics,organic_metrics,non_public_metrics"


@pytest.mark.parametrize(
    "response, expected_status",
    [
        (httpx.Response(402), 402),
        (httpx.Response(403), 403),
        (httpx.Response(404), 404),
        (httpx.Response(429, headers={"Retry-After": "45"}), 429),
        (httpx.Response(500), 502),
    ],
)
def test_fetch_x_post_analytics_maps_provider_errors(response, expected_status) -> None:
    client = AsyncMock(spec=httpx.AsyncClient)
    client.get.return_value = response
    with pytest.raises(HTTPException) as exc:
        asyncio.run(fetch_x_post_analytics(client, access_token="token", post_id="12345"))
    assert exc.value.status_code == expected_status
    if expected_status == 429:
        assert exc.value.headers == {"Retry-After": "45"}


def test_fetch_x_post_analytics_rejects_invalid_post_id_without_request() -> None:
    client = AsyncMock(spec=httpx.AsyncClient)
    with pytest.raises(HTTPException) as exc:
        asyncio.run(fetch_x_post_analytics(client, access_token="token", post_id="abc"))
    assert exc.value.status_code == 422
    client.get.assert_not_awaited()
