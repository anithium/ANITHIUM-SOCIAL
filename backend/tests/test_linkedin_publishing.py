import asyncio

import httpx
import pytest
from fastapi import HTTPException
from unittest.mock import AsyncMock, patch

from app.services.linkedin_publishing import (
    publish_linkedin_member_image_post,
    publish_linkedin_member_text_post,
    publish_linkedin_member_video_post,
    upload_linkedin_member_image,
    upload_linkedin_member_video,
)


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



def test_linkedin_image_upload_registers_member_image_and_uploads_bytes() -> None:
    client = AsyncMock(spec=httpx.AsyncClient)
    client.post.return_value = httpx.Response(200, json={
        "value": {
            "uploadUrl": "https://www.linkedin.com/dms-uploads/signed-upload",
            "image": "urn:li:image:abc123",
        }
    })
    client.put.return_value = httpx.Response(201)
    image = b"fake-jpeg-bytes"

    result = asyncio.run(upload_linkedin_member_image(
        client,
        access_token="private-access-token",
        member_id="member-123",
        image_bytes=image,
        content_type="image/jpeg",
        api_version="202611",
    ))

    assert result == "urn:li:image:abc123"
    init_call = client.post.await_args
    assert init_call.args == ("https://api.linkedin.com/rest/images?action=initializeUpload",)
    assert init_call.kwargs["json"] == {
        "initializeUploadRequest": {"owner": "urn:li:person:member-123"}
    }
    assert init_call.kwargs["headers"]["LinkedIn-Version"] == "202611"
    upload_call = client.put.await_args
    assert upload_call.args == ("https://www.linkedin.com/dms-uploads/signed-upload",)
    assert upload_call.kwargs["content"] == image
    assert upload_call.kwargs["headers"] == {
        "Authorization": "Bearer private-access-token",
        "Content-Type": "image/jpeg",
    }


def test_linkedin_image_upload_rejects_untrusted_upload_url() -> None:
    client = AsyncMock(spec=httpx.AsyncClient)
    client.post.return_value = httpx.Response(200, json={
        "value": {
            "uploadUrl": "https://attacker.example/upload",
            "image": "urn:li:image:abc123",
        }
    })
    with pytest.raises(HTTPException) as exc:
        asyncio.run(upload_linkedin_member_image(
            client,
            access_token="token",
            member_id="member-123",
            image_bytes=b"image",
            content_type="image/png",
            api_version="202611",
        ))
    assert exc.value.status_code == 502
    client.put.assert_not_awaited()


@pytest.mark.parametrize(
    ("image_bytes", "content_type"),
    [
        (b"", "image/jpeg"),
        (b"image", "image/webp"),
        (b"x" * (20 * 1024 * 1024 + 1), "image/png"),
    ],
)
def test_linkedin_image_upload_rejects_invalid_image(image_bytes, content_type) -> None:
    client = AsyncMock(spec=httpx.AsyncClient)
    with pytest.raises(HTTPException) as exc:
        asyncio.run(upload_linkedin_member_image(
            client,
            access_token="token",
            member_id="member-123",
            image_bytes=image_bytes,
            content_type=content_type,
            api_version="202611",
        ))
    assert exc.value.status_code in {413, 422}
    client.post.assert_not_awaited()


def test_linkedin_image_post_references_uploaded_image_and_alt_text() -> None:
    client = _client(httpx.Response(201, headers={"x-restli-id": "urn:li:share:98765"}))
    result = asyncio.run(publish_linkedin_member_image_post(
        client,
        access_token="private-access-token",
        member_id="member-123",
        commentary="Our latest product update.",
        image_urn="urn:li:image:abc123",
        image_title="Product screenshot",
        api_version="202611",
    ))
    assert result == "urn:li:share:98765"
    payload = client.post.await_args.kwargs["json"]
    assert payload["author"] == "urn:li:person:member-123"
    assert payload["commentary"] == "Our latest product update."
    assert payload["content"]["media"] == {
        "altText": "Product screenshot",
        "id": "urn:li:image:abc123",
    }


def test_linkedin_image_upload_preserves_retry_after() -> None:
    client = AsyncMock(spec=httpx.AsyncClient)
    client.post.return_value = httpx.Response(429, headers={"Retry-After": "45"})
    with pytest.raises(HTTPException) as exc:
        asyncio.run(upload_linkedin_member_image(
            client,
            access_token="token",
            member_id="member-123",
            image_bytes=b"image",
            content_type="image/jpeg",
            api_version="202611",
        ))
    assert exc.value.status_code == 429
    assert exc.value.headers == {"Retry-After": "45"}
    client.put.assert_not_awaited()



def test_linkedin_video_upload_uses_multipart_and_finalizes_etags() -> None:
    import asyncio

    video = b"v" * (4 * 1024 * 1024 + 100)
    first_end = 4 * 1024 * 1024 - 1
    client = AsyncMock(spec=httpx.AsyncClient)
    client.post.side_effect = [
        httpx.Response(200, json={
            "value": {
                "video": "urn:li:video:abc123",
                "uploadToken": "upload-token",
                "uploadInstructions": [
                    {
                        "uploadUrl": "https://www.linkedin.com/dms-uploads/part-1",
                        "firstByte": 0,
                        "lastByte": first_end,
                    },
                    {
                        "uploadUrl": "https://www.linkedin.com/dms-uploads/part-2",
                        "firstByte": first_end + 1,
                        "lastByte": len(video) - 1,
                    },
                ],
            }
        }),
        httpx.Response(200),
    ]
    client.put.side_effect = [
        httpx.Response(200, headers={"etag": '"part-one-etag"'}),
        httpx.Response(200, headers={"etag": "part-two-etag"}),
    ]
    client.get.return_value = httpx.Response(200, json={"status": "AVAILABLE"})

    result = asyncio.run(upload_linkedin_member_video(
        client,
        access_token="private-access-token",
        member_id="member-123",
        video_bytes=video,
        api_version="202611",
    ))

    assert result == "urn:li:video:abc123"
    init_call = client.post.await_args_list[0]
    assert init_call.args == ("https://api.linkedin.com/rest/videos?action=initializeUpload",)
    assert init_call.kwargs["json"]["initializeUploadRequest"] == {
        "owner": "urn:li:person:member-123",
        "fileSizeBytes": len(video),
        "uploadCaptions": False,
        "uploadThumbnail": False,
    }
    assert client.put.await_count == 2
    assert client.put.await_args_list[0].kwargs["content"] == video[: first_end + 1]
    assert client.put.await_args_list[1].kwargs["content"] == video[first_end + 1 :]
    assert client.put.await_args_list[0].kwargs["headers"] == {"Content-Type": "application/octet-stream"}
    finalize = client.post.await_args_list[1]
    assert finalize.args == ("https://api.linkedin.com/rest/videos?action=finalizeUpload",)
    assert finalize.kwargs["json"]["finalizeUploadRequest"] == {
        "video": "urn:li:video:abc123",
        "uploadToken": "upload-token",
        "uploadedPartIds": ["part-one-etag", "part-two-etag"],
    }
    assert client.get.await_count == 1


def test_linkedin_video_upload_rejects_untrusted_upload_urls() -> None:
    client = AsyncMock(spec=httpx.AsyncClient)
    client.post.return_value = httpx.Response(200, json={
        "value": {
            "video": "urn:li:video:abc123",
            "uploadToken": "",
            "uploadInstructions": [{
                "uploadUrl": "https://attacker.example/upload",
                "firstByte": 0,
                "lastByte": 75 * 1024 - 1,
            }],
        }
    })
    with pytest.raises(HTTPException) as exc:
        asyncio.run(upload_linkedin_member_video(
            client,
            access_token="token",
            member_id="member-123",
            video_bytes=b"v" * (75 * 1024),
            api_version="202611",
        ))
    assert exc.value.status_code == 502
    client.put.assert_not_awaited()


def test_linkedin_video_upload_requires_part_etags() -> None:
    client = AsyncMock(spec=httpx.AsyncClient)
    client.post.return_value = httpx.Response(200, json={
        "value": {
            "video": "urn:li:video:abc123",
            "uploadToken": "",
            "uploadInstructions": [{
                "uploadUrl": "https://www.linkedin.com/dms-uploads/part-1",
                "firstByte": 0,
                "lastByte": 75 * 1024 - 1,
            }],
        }
    })
    client.put.return_value = httpx.Response(200)
    with pytest.raises(HTTPException) as exc:
        asyncio.run(upload_linkedin_member_video(
            client,
            access_token="token",
            member_id="member-123",
            video_bytes=b"v" * (75 * 1024),
            api_version="202611",
        ))
    assert exc.value.status_code == 502
    client.post.assert_awaited_once()
    client.get.assert_not_awaited()


def test_linkedin_video_upload_rejects_invalid_size_without_network_call() -> None:
    client = AsyncMock(spec=httpx.AsyncClient)
    with pytest.raises(HTTPException) as exc:
        asyncio.run(upload_linkedin_member_video(
            client,
            access_token="token",
            member_id="member-123",
            video_bytes=b"small",
            api_version="202611",
        ))
    assert exc.value.status_code == 422
    client.post.assert_not_awaited()


def test_linkedin_video_post_references_uploaded_video() -> None:
    client = _client(httpx.Response(201, headers={"x-restli-id": "urn:li:share:video123"}))
    result = asyncio.run(publish_linkedin_member_video_post(
        client,
        access_token="private-access-token",
        member_id="member-123",
        commentary="A video update from Anithium.",
        video_urn="urn:li:video:abc123",
        api_version="202611",
    ))
    assert result == "urn:li:share:video123"
    payload = client.post.await_args.kwargs["json"]
    assert payload["author"] == "urn:li:person:member-123"
    assert payload["content"]["media"] == {"id": "urn:li:video:abc123"}
    assert payload["commentary"] == "A video update from Anithium."



def test_linkedin_video_processing_timeout_is_safe_to_retry() -> None:
    video = b"v" * (75 * 1024)
    client = AsyncMock(spec=httpx.AsyncClient)
    client.post.side_effect = [
        httpx.Response(200, json={
            "value": {
                "video": "urn:li:video:pending",
                "uploadToken": "",
                "uploadInstructions": [{
                    "uploadUrl": "https://www.linkedin.com/dms-uploads/part-1",
                    "firstByte": 0,
                    "lastByte": len(video) - 1,
                }],
            }
        }),
        httpx.Response(200),
    ]
    client.put.return_value = httpx.Response(200, headers={"etag": "part-etag"})
    client.get.return_value = httpx.Response(200, json={"status": "PROCESSING"})

    with patch("app.services.linkedin_publishing.asyncio.sleep", new=AsyncMock()):
        with pytest.raises(HTTPException) as exc:
            asyncio.run(upload_linkedin_member_video(
                client,
                access_token="token",
                member_id="member-123",
                video_bytes=video,
                api_version="202611",
            ))

    assert exc.value.status_code == 425
    assert client.get.await_count == 15
    # The post-creation endpoint is never called while the asset is processing.
    assert client.post.await_count == 2


def test_linkedin_video_processing_failure_does_not_publish() -> None:
    video = b"v" * (75 * 1024)
    client = AsyncMock(spec=httpx.AsyncClient)
    client.post.side_effect = [
        httpx.Response(200, json={
            "value": {
                "video": "urn:li:video:failed",
                "uploadToken": "",
                "uploadInstructions": [{
                    "uploadUrl": "https://www.linkedin.com/dms-uploads/part-1",
                    "firstByte": 0,
                    "lastByte": len(video) - 1,
                }],
            }
        }),
        httpx.Response(200),
    ]
    client.put.return_value = httpx.Response(200, headers={"etag": "part-etag"})
    client.get.return_value = httpx.Response(200, json={"status": "PROCESSING_FAILED"})

    with pytest.raises(HTTPException) as exc:
        asyncio.run(upload_linkedin_member_video(
            client,
            access_token="token",
            member_id="member-123",
            video_bytes=video,
            api_version="202611",
        ))

    assert exc.value.status_code == 422
    assert client.post.await_count == 2


def test_linkedin_organization_text_post_uses_organization_author_urn() -> None:
    client = _client(httpx.Response(201, headers={"x-restli-id": "urn:li:share:org123"}))
    result = asyncio.run(publish_linkedin_member_text_post(
        client,
        access_token="organization-token",
        member_id="123",
        commentary="Page announcement",
        api_version="202611",
        organization=True,
    ))
    assert result == "urn:li:share:org123"
    assert client.post.await_args.kwargs["json"]["author"] == "urn:li:organization:123"


def test_linkedin_organization_image_registration_uses_organization_owner() -> None:
    client = AsyncMock(spec=httpx.AsyncClient)
    client.post.return_value = httpx.Response(200, json={
        "value": {
            "uploadUrl": "https://www.linkedin.com/dms-uploads/signed-upload",
            "image": "urn:li:image:org123",
        }
    })
    client.put.return_value = httpx.Response(201)
    result = asyncio.run(upload_linkedin_member_image(
        client,
        access_token="organization-token",
        member_id="123",
        image_bytes=b"image-bytes",
        content_type="image/png",
        api_version="202611",
        organization=True,
    ))
    assert result == "urn:li:image:org123"
    assert client.post.await_args.kwargs["json"] == {
        "initializeUploadRequest": {"owner": "urn:li:organization:123"}
    }
