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

from pathlib import Path

from app.services.x_publishing import upload_x_image, upload_x_video, validate_x_media


def test_x_media_validation_accepts_up_to_four_small_images() -> None:
    assert validate_x_media([("image/jpeg", 1024)] * 4) == "images"


def test_x_media_validation_accepts_one_mp4_video() -> None:
    assert validate_x_media([("video/mp4", 1024)]) == "video"


def test_x_media_validation_rejects_more_than_four_images() -> None:
    with pytest.raises(HTTPException) as exc:
        validate_x_media([("image/jpeg", 1024)] * 5)
    assert exc.value.status_code == 422


@pytest.mark.parametrize(
    "items",
    [
        [("image/jpeg", 5 * 1024 * 1024 + 1)],
        [("image/gif", 1024), ("image/jpeg", 1024)],
        [("video/mp4", 512 * 1024 * 1024 + 1)],
        [("video/mp4", 1024), ("image/jpeg", 1024)],
    ],
)
def test_x_media_validation_rejects_unsupported_or_oversized_combinations(items) -> None:
    with pytest.raises(HTTPException):
        validate_x_media(items)


def test_x_image_upload_uses_user_token_and_tweet_image_category(tmp_path: Path) -> None:
    image = tmp_path / "cover.jpg"
    image.write_bytes(b"jpeg-data")
    client = AsyncMock(spec=httpx.AsyncClient)
    client.post.return_value = httpx.Response(200, json={"data": {"id": "987654"}})

    media_id = asyncio.run(upload_x_image(
        client,
        access_token="x-user-token",
        file_path=image,
        content_type="image/jpeg",
    ))

    assert media_id == "987654"
    call = client.post.await_args
    assert call.args == ("https://api.x.com/2/media/upload",)
    assert call.kwargs["headers"]["Authorization"] == "Bearer x-user-token"
    assert call.kwargs["data"] == {"media_category": "tweet_image"}
    assert call.kwargs["files"]["media"][0] == "cover.jpg"


def test_x_video_upload_uses_chunked_v2_endpoints(tmp_path: Path) -> None:
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"video-bytes")
    client = AsyncMock(spec=httpx.AsyncClient)
    client.post.side_effect = [
        httpx.Response(202, json={"data": {"id": "123456"}}),
        httpx.Response(204),
        httpx.Response(200, json={"data": {"id": "123456"}}),
    ]

    media_id = asyncio.run(upload_x_video(
        client,
        access_token="x-user-token",
        file_path=video,
        total_bytes=video.stat().st_size,
    ))

    assert media_id == "123456"
    calls = client.post.await_args_list
    assert calls[0].args == ("https://api.x.com/2/media/upload/initialize",)
    assert calls[0].kwargs["json"] == {
        "media_type": "video/mp4",
        "media_category": "tweet_video",
        "total_bytes": len(b"video-bytes"),
    }
    assert calls[1].args == ("https://api.x.com/2/media/upload/123456/append",)
    assert calls[1].kwargs["data"] == {"segment_index": "0"}
    assert calls[2].args == ("https://api.x.com/2/media/upload/123456/finalize",)


def test_x_post_includes_uploaded_media_ids() -> None:
    client = AsyncMock(spec=httpx.AsyncClient)
    client.post.return_value = httpx.Response(201, json={"data": {"id": "post-123"}})
    post_id = asyncio.run(publish_x_text_post(
        client,
        access_token="token",
        text="A photo",
        media_ids=["media-1", "media-2"],
    ))
    assert post_id == "post-123"
    assert client.post.await_args.kwargs["json"] == {
        "text": "A photo",
        "media": {"media_ids": ["media-1", "media-2"]},
    }


def test_x_video_upload_rejects_processing_failure(tmp_path: Path) -> None:
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"video")
    client = AsyncMock(spec=httpx.AsyncClient)
    client.post.side_effect = [
        httpx.Response(202, json={"data": {"id": "123456"}}),
        httpx.Response(204),
        httpx.Response(200, json={"data": {"processing_info": {"state": "failed"}}}),
    ]
    with pytest.raises(HTTPException) as exc:
        asyncio.run(upload_x_video(
            client,
            access_token="token",
            file_path=video,
            total_bytes=5,
        ))
    assert exc.value.status_code == 422


def test_x_media_validation_accepts_one_animated_gif() -> None:
    assert validate_x_media([("image/gif", 1024)]) == "gif"


def test_x_media_validation_rejects_gif_mixed_with_other_images() -> None:
    with pytest.raises(HTTPException):
        validate_x_media([("image/gif", 1024), ("image/jpeg", 1024)])


def test_x_gif_upload_uses_tweet_gif_category(tmp_path: Path) -> None:
    image = tmp_path / "animation.gif"
    image.write_bytes(b"gif-data")
    client = AsyncMock(spec=httpx.AsyncClient)
    client.post.return_value = httpx.Response(200, json={"data": {"id": "gif-123"}})
    media_id = asyncio.run(upload_x_image(
        client,
        access_token="token",
        file_path=image,
        content_type="image/gif",
    ))
    assert media_id == "gif-123"
    assert client.post.await_args.kwargs["data"] == {"media_category": "tweet_gif"}


def test_x_video_upload_waits_until_processing_succeeds(tmp_path: Path, monkeypatch) -> None:
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"video")
    client = AsyncMock(spec=httpx.AsyncClient)
    client.post.side_effect = [
        httpx.Response(202, json={"data": {"id": "123456"}}),
        httpx.Response(204),
        httpx.Response(200, json={"data": {"processing_info": {"state": "pending", "check_after_secs": 1}}}),
    ]
    client.get.return_value = httpx.Response(200, json={"data": {"processing_info": {"state": "succeeded"}}})
    monkeypatch.setattr("app.services.x_publishing.asyncio.sleep", AsyncMock())

    media_id = asyncio.run(upload_x_video(
        client,
        access_token="token",
        file_path=video,
        total_bytes=5,
    ))
    assert media_id == "123456"
    client.get.assert_awaited_once()


def test_x_text_validation_allows_empty_caption_when_media_is_attached() -> None:
    assert validate_x_text("", allow_empty=True) == ""


def test_x_media_only_post_sends_empty_text_and_media_ids() -> None:
    client = AsyncMock(spec=httpx.AsyncClient)
    client.post.return_value = httpx.Response(201, json={"data": {"id": "media-post"}})
    post_id = asyncio.run(publish_x_text_post(
        client,
        access_token="token",
        text="",
        media_ids=["media-1"],
    ))
    assert post_id == "media-post"
    assert client.post.await_args.kwargs["json"] == {
        "text": "",
        "media": {"media_ids": ["media-1"]},
    }
