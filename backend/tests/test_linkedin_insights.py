import asyncio
from datetime import date
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import HTTPException

from app.services.linkedin_insights import (
    build_linkedin_share_statistics_params,
    fetch_linkedin_organization_share_statistics,
    normalize_linkedin_share_statistics,
    validate_linkedin_organization_insights_access,
)


def test_linkedin_organization_insights_requires_active_organization_and_admin_scope() -> None:
    account = SimpleNamespace(
        status="active",
        access_token_encrypted="encrypted",
        token_type="ORGANIZATION",
        scopes=["rw_organization_admin"],
    )
    validate_linkedin_organization_insights_access(account)


@pytest.mark.parametrize(
    "account",
    [
        SimpleNamespace(status="disconnected", access_token_encrypted="encrypted", token_type="ORGANIZATION", scopes=["rw_organization_admin"]),
        SimpleNamespace(status="active", access_token_encrypted="", token_type="ORGANIZATION", scopes=["rw_organization_admin"]),
        SimpleNamespace(status="active", access_token_encrypted="encrypted", token_type="MEMBER", scopes=["rw_organization_admin"]),
        SimpleNamespace(status="active", access_token_encrypted="encrypted", token_type="ORGANIZATION", scopes=["w_organization_social"]),
    ],
)
def test_linkedin_organization_insights_rejects_invalid_account(account) -> None:
    with pytest.raises(HTTPException) as exc:
        validate_linkedin_organization_insights_access(account)
    assert exc.value.status_code in {409, 422}


def test_linkedin_share_statistics_params_include_utc_daily_window() -> None:
    params = build_linkedin_share_statistics_params(
        "urn:li:organization:123",
        since=date(2026, 12, 1),
        until=date(2026, 12, 2),
    )
    assert params["q"] == "organizationalEntity"
    assert params["organizationalEntity"] == "urn:li:organization:123"
    assert params["timeIntervals"].startswith("(timeGranularityType:DAY,timeRange:(start:")
    assert ",end:" in params["timeIntervals"]


def test_linkedin_share_statistics_params_reject_invalid_organization_urn() -> None:
    with pytest.raises(HTTPException) as exc:
        build_linkedin_share_statistics_params("urn:li:person:123")
    assert exc.value.status_code == 422


def test_linkedin_share_statistics_normalizer_filters_other_organizations_and_bad_metrics() -> None:
    result = normalize_linkedin_share_statistics({
        "elements": [
            {
                "organizationalEntity": "urn:li:organization:123",
                "share": "urn:li:share:1",
                "totalShareStatistics": {
                    "impressionCount": 100,
                    "likeCount": 10,
                    "engagement": 0.1,
                    "unexpected": "ignore",
                },
            },
            {
                "organizationalEntity": "urn:li:organization:456",
                "share": "urn:li:share:2",
                "totalShareStatistics": {"impressionCount": 999},
            },
        ]
    }, "urn:li:organization:123")
    assert result == [{
        "share": "urn:li:share:1",
        "ugc_post": None,
        "statistics": {"impressionCount": 100, "likeCount": 10, "engagement": 0.1},
    }]


def test_linkedin_share_statistics_rejects_malformed_payload() -> None:
    with pytest.raises(HTTPException) as exc:
        normalize_linkedin_share_statistics({"elements": "invalid"}, "urn:li:organization:123")
    assert exc.value.status_code == 502


def test_linkedin_share_statistics_request_uses_rest_headers_and_preserves_rate_limit() -> None:
    client = AsyncMock(spec=httpx.AsyncClient)
    client.get.return_value = httpx.Response(429, headers={"Retry-After": "30"})
    with pytest.raises(HTTPException) as exc:
        asyncio.run(fetch_linkedin_organization_share_statistics(
            client,
            access_token="private-token",
            organization_urn="urn:li:organization:123",
            api_version="202611",
        ))
    assert exc.value.status_code == 429
    assert exc.value.headers == {"Retry-After": "30"}
    call = client.get.await_args
    assert call.args == ("https://api.linkedin.com/rest/organizationalEntityShareStatistics",)
    assert call.kwargs["headers"]["LinkedIn-Version"] == "202611"
    assert call.kwargs["headers"]["X-Restli-Protocol-Version"] == "2.0.0"
    assert call.kwargs["headers"]["Authorization"] == "Bearer private-token"


def test_linkedin_share_statistics_request_normalizes_success_response() -> None:
    client = AsyncMock(spec=httpx.AsyncClient)
    client.get.return_value = httpx.Response(200, json={
        "elements": [{
            "organizationalEntity": "urn:li:organization:123",
            "share": "urn:li:share:1",
            "totalShareStatistics": {"impressionCount": 42, "likeCount": 3},
        }]
    })
    result = asyncio.run(fetch_linkedin_organization_share_statistics(
        client,
        access_token="token",
        organization_urn="urn:li:organization:123",
        api_version="202611",
    ))
    assert result[0]["statistics"] == {"impressionCount": 42, "likeCount": 3}
