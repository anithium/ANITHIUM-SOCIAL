import asyncio
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import HTTPException

from app.services.facebook_publishing import publish_facebook_page_post


def _client(response: httpx.Response) -> httpx.AsyncClient:
    client = AsyncMock(spec=httpx.AsyncClient)
    client.post.return_value = response
    return client


@pytest.mark.parametrize(
    ("media_url", "content_type", "expected_path", "expected_key"),
    [
        (None, None, "/page-1/feed", "message"),
        ("https://cdn.example.com/image.jpg", "image/jpeg", "/page-1/photos", "url"),
        ("https://cdn.example.com/image.png", "image/png", "/page-1/photos", "url"),
        ("https://cdn.example.com/video.mp4", "video/mp4", "/page-1/videos", "file_url"),
    ],
)
def test_facebook_publisher_selects_expected_page_endpoint_and_payload(
    media_url, content_type, expected_path, expected_key
) -> None:
    client = _client(httpx.Response(200, json={"id": "page-post-123"}))

    result = asyncio.run(publish_facebook_page_post(
        client,
        graph_base_url="https://graph.facebook.com/v27.0",
        page_id="page-1",
        access_token="page-token",
        caption="Hello Page",
        media_url=media_url,
        media_content_type=content_type,
    ))

    assert result == "page-post-123"
    args = client.post.await_args
    assert args.args[0].endswith(expected_path)
    assert args.kwargs["data"][expected_key] == ("Hello Page" if expected_key == "message" else media_url)
    assert args.kwargs["data"]["access_token"] == "page-token"


def test_facebook_publisher_rejects_empty_post() -> None:
    client = _client(httpx.Response(200, json={"id": "post"}))
    with pytest.raises(HTTPException) as exc:
        asyncio.run(publish_facebook_page_post(
            client,
            graph_base_url="https://graph.facebook.com/v27.0",
            page_id="page-1",
            access_token="token",
            caption=" ",
            media_url=None,
            media_content_type=None,
        ))
    assert exc.value.status_code == 422
    client.post.assert_not_awaited()


def test_facebook_publisher_rejects_unsupported_media_type() -> None:
    client = _client(httpx.Response(200, json={"id": "post"}))
    with pytest.raises(HTTPException) as exc:
        asyncio.run(publish_facebook_page_post(
            client,
            graph_base_url="https://graph.facebook.com/v27.0",
            page_id="page-1",
            access_token="token",
            caption="Hello",
            media_url="https://cdn.example.com/file.gif",
            media_content_type="image/gif",
        ))
    assert exc.value.status_code == 422
    client.post.assert_not_awaited()


def test_facebook_publisher_classifies_rate_limit_without_exposing_body() -> None:
    client = _client(httpx.Response(429, headers={"Retry-After": "60"}, text="private provider details"))
    with pytest.raises(HTTPException) as exc:
        asyncio.run(publish_facebook_page_post(
            client,
            graph_base_url="https://graph.facebook.com/v27.0",
            page_id="page-1",
            access_token="token",
            caption="Hello",
            media_url=None,
            media_content_type=None,
        ))
    assert exc.value.status_code == 429
    assert exc.value.headers == {"Retry-After": "60"}
    assert "private provider details" not in exc.value.detail


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(500, text="provider internal details"),
        httpx.Response(200, json={"error": {"message": "secret diagnostic"}}),
        httpx.Response(200, json={"success": True}),
    ],
)
def test_facebook_publisher_rejects_unconfirmed_provider_responses(response) -> None:
    client = _client(response)
    with pytest.raises(HTTPException) as exc:
        asyncio.run(publish_facebook_page_post(
            client,
            graph_base_url="https://graph.facebook.com/v27.0",
            page_id="page-1",
            access_token="token",
            caption="Hello",
            media_url=None,
            media_content_type=None,
        ))
    assert exc.value.status_code == 502
    assert "secret diagnostic" not in exc.value.detail
