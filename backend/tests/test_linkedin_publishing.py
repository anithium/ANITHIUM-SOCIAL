import asyncio

import httpx
import pytest
from fastapi import HTTPException
from unittest.mock import AsyncMock

from app.services.linkedin_publishing import publish_linkedin_member_text_post


def _client(response: httpx.Response) -> httpx.AsyncClient:
    client = AsyncMock(spec=httpx.AsyncClient)
    client.post.return_value = response
    return client


def test_linkedin_text_post_uses_versioned_rest_posts_api() -> None:
    client = _client(httpx.Response(201, headers={"x-restli-id": "urn:li:share:12345"}))
    result = asyncio.run(publish_linkedin_member_text_post(
        client,
        access_token="private-access-token",
        member_id="member-123",
        commentary="Anithium is building useful tools.",
        api_version="202611",
    ))
    assert result == "urn:li:share:12345"
    call = client.post.await_args
    assert call.args == ("https://api.linkedin.com/rest/posts",)
    assert call.kwargs["headers"]["LinkedIn-Version"] == "202611"
    assert call.kwargs["headers"]["X-Restli-Protocol-Version"] == "2.0.0"
    assert call.kwargs["headers"]["Authorization"] == "Bearer private-access-token"
    assert call.kwargs["json"]["author"] == "urn:li:person:member-123"
    assert call.kwargs["json"]["commentary"] == "Anithium is building useful tools."
    assert call.kwargs["json"]["lifecycleState"] == "PUBLISHED"


@pytest.mark.parametrize(
    ("commentary", "member_id", "api_version"),
    [
        ("", "member-1", "202611"),
        ("hello", "", "202611"),
        ("hello", "member-1", "bad"),
        ("x" * 3001, "member-1", "202611"),
    ],
)
def test_linkedin_text_post_rejects_invalid_input(commentary, member_id, api_version) -> None:
    client = _client(httpx.Response(201, headers={"x-restli-id": "urn:li:share:123"}))
    with pytest.raises(HTTPException) as exc:
        asyncio.run(publish_linkedin_member_text_post(
            client,
            access_token="token",
            member_id=member_id,
            commentary=commentary,
            api_version=api_version,
        ))
    assert exc.value.status_code == 422 if api_version == "202611" else exc.value.status_code == 503
    client.post.assert_not_awaited()


def test_linkedin_text_post_preserves_retry_after_on_rate_limit() -> None:
    client = _client(httpx.Response(429, headers={"Retry-After": "60"}))
    with pytest.raises(HTTPException) as exc:
        asyncio.run(publish_linkedin_member_text_post(
            client,
            access_token="token",
            member_id="member-1",
            commentary="hello",
            api_version="202611",
        ))
    assert exc.value.status_code == 429
    assert exc.value.headers == {"Retry-After": "60"}


def test_linkedin_text_post_does_not_expose_provider_error_body() -> None:
    client = _client(httpx.Response(403, text="private token detail"))
    with pytest.raises(HTTPException) as exc:
        asyncio.run(publish_linkedin_member_text_post(
            client,
            access_token="token",
            member_id="member-1",
            commentary="hello",
            api_version="202611",
        ))
    assert exc.value.status_code == 502
    assert "private token detail" not in exc.value.detail


def test_linkedin_text_post_requires_provider_post_id() -> None:
    client = _client(httpx.Response(201, json={"message": "created"}))
    with pytest.raises(HTTPException) as exc:
        asyncio.run(publish_linkedin_member_text_post(
            client,
            access_token="token",
            member_id="member-1",
            commentary="hello",
            api_version="202611",
        ))
    assert exc.value.status_code == 502
