import asyncio
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import HTTPException

from app.services.x_publishing import publish_x_text_post, validate_x_text


def test_x_text_validation_trims_text_and_accepts_plain_text() -> None:
    assert validate_x_text("  Hello from Anithium  ") == "Hello from Anithium"


@pytest.mark.parametrize("text", ["", "   ", "x" * 281])
def test_x_text_validation_rejects_empty_or_overlong_posts(text) -> None:
    with pytest.raises(HTTPException) as exc:
        validate_x_text(text)
    assert exc.value.status_code == 422


@pytest.mark.parametrize("text", ["Read https://example.com", "Visit www.example.com"])
def test_x_text_validation_blocks_url_posts_by_default(text) -> None:
    with pytest.raises(HTTPException) as exc:
        validate_x_text(text)
    assert exc.value.status_code == 422
    assert "higher per-post rate" in exc.value.detail


def test_x_text_validation_allows_url_only_when_explicitly_enabled() -> None:
    assert validate_x_text("Read https://example.com", allow_url_posts=True) == "Read https://example.com"


def test_x_publish_creates_post_with_user_access_token() -> None:
    client = AsyncMock(spec=httpx.AsyncClient)
    client.post.return_value = httpx.Response(201, json={"data": {"id": "123456789"}})
    post_id = asyncio.run(publish_x_text_post(
        client,
        access_token="user-access-token",
        text="Hello from Anithium",
    ))
    assert post_id == "123456789"
    call = client.post.await_args
    assert call.args == ("https://api.x.com/2/tweets",)
    assert call.kwargs["headers"]["Authorization"] == "Bearer user-access-token"
    assert call.kwargs["json"] == {"text": "Hello from Anithium"}


def test_x_publish_does_not_make_request_when_url_cost_gate_is_closed() -> None:
    client = AsyncMock(spec=httpx.AsyncClient)
    with pytest.raises(HTTPException) as exc:
        asyncio.run(publish_x_text_post(
            client,
            access_token="token",
            text="Read https://example.com",
        ))
    assert exc.value.status_code == 422
    client.post.assert_not_awaited()


def test_x_publish_preserves_retry_after_on_rate_limit() -> None:
    client = AsyncMock(spec=httpx.AsyncClient)
    client.post.return_value = httpx.Response(429, headers={"Retry-After": "30"})
    with pytest.raises(HTTPException) as exc:
        asyncio.run(publish_x_text_post(client, access_token="token", text="hello"))
    assert exc.value.status_code == 429
    assert exc.value.headers == {"Retry-After": "30"}


def test_x_publish_reports_insufficient_api_credits() -> None:
    client = AsyncMock(spec=httpx.AsyncClient)
    client.post.return_value = httpx.Response(402)
    with pytest.raises(HTTPException) as exc:
        asyncio.run(publish_x_text_post(client, access_token="token", text="hello"))
    assert exc.value.status_code == 402


def test_x_publish_requires_confirmed_post_id() -> None:
    client = AsyncMock(spec=httpx.AsyncClient)
    client.post.return_value = httpx.Response(201, json={"data": {"text": "created"}})
    with pytest.raises(HTTPException) as exc:
        asyncio.run(publish_x_text_post(client, access_token="token", text="hello"))
    assert exc.value.status_code == 502
