"""X API v2 media uploads and cost-gated post creation."""

import asyncio
import re
from pathlib import Path
from typing import Any

import httpx
from fastapi import HTTPException

_URL_PATTERN = re.compile(r"(?:https?://|www\.)", re.IGNORECASE)
_X_API = "https://api.x.com/2"
_IMAGE_TYPES = {"image/jpeg", "image/png", "image/webp", "image/gif"}
_MAX_IMAGE_BYTES = 5 * 1024 * 1024
_MAX_VIDEO_BYTES = 512 * 1024 * 1024
_CHUNK_BYTES = 8 * 1024 * 1024


def validate_x_text(
    text: str,
    *,
    allow_url_posts: bool = False,
    allow_empty: bool = False,
) -> str:
    commentary = text.strip()
    if not commentary and not allow_empty:
        raise HTTPException(status_code=422, detail="An X post needs text or media.")
    if len(commentary) > 280:
        raise HTTPException(status_code=422, detail="X posts cannot exceed 280 characters.")
    if not allow_url_posts and _URL_PATTERN.search(commentary):
        raise HTTPException(
            status_code=422,
            detail="URL-containing X posts are disabled because X charges a higher per-post rate. Enable X_ALLOW_URL_POSTS only after reviewing the cost.",
        )
    return commentary


def validate_x_media(items: list[tuple[str, int]]) -> str:
    """Validate the supported X post media combination and return its kind."""
    if not items:
        return "text"
    if len(items) == 1 and items[0][0] == "video/mp4":
        if not 1 <= items[0][1] <= _MAX_VIDEO_BYTES:
            raise HTTPException(status_code=413, detail="X videos must be 512 MiB or smaller.")
        return "video"
    if len(items) == 1 and items[0][0] == "image/gif":
        if not 1 <= items[0][1] <= _MAX_IMAGE_BYTES:
            raise HTTPException(status_code=413, detail="X animated GIFs must be 5 MiB or smaller with the simple upload endpoint.")
        return "gif"
    if len(items) > 4:
        raise HTTPException(status_code=422, detail="X posts support up to four images.")
    for content_type, size_bytes in items:
        if content_type == "image/gif":
            raise HTTPException(status_code=422, detail="An animated GIF must be the only media item in an X post.")
        if content_type not in _IMAGE_TYPES:
            raise HTTPException(status_code=422, detail="X supports JPEG, PNG, WebP images or one MP4 video.")
        if not 1 <= size_bytes <= _MAX_IMAGE_BYTES:
            raise HTTPException(status_code=413, detail="Each X image must be 5 MiB or smaller.")
    return "images"


def _json_payload(response: httpx.Response, operation: str) -> dict[str, Any]:
    if response.status_code == 429:
        retry_after = response.headers.get("Retry-After")
        raise HTTPException(
            status_code=429,
            detail=f"X rate limit reached during {operation}.",
            headers={"Retry-After": retry_after} if retry_after else None,
        )
    if response.status_code == 402:
        raise HTTPException(status_code=402, detail="X API credits are insufficient. Add credits in the X Developer Console.")
    if response.is_error:
        raise HTTPException(status_code=502, detail=f"X {operation} failed with HTTP {response.status_code}.")
    try:
        payload = response.json()
    except ValueError:
        payload = None
    if not isinstance(payload, dict):
        raise HTTPException(status_code=502, detail=f"X returned an invalid response during {operation}.")
    if payload.get("errors"):
        raise HTTPException(status_code=502, detail=f"X rejected the request during {operation}.")
    return payload


def _media_id(payload: dict[str, Any], operation: str) -> str:
    data = payload.get("data")
    media_id = data.get("id") if isinstance(data, dict) else None
    if not isinstance(media_id, str) or not media_id:
        raise HTTPException(status_code=502, detail=f"X did not return a media ID during {operation}.")
    return media_id


async def upload_x_image(
    client: httpx.AsyncClient,
    *,
    access_token: str,
    file_path: Path,
    content_type: str,
) -> str:
    if content_type not in _IMAGE_TYPES:
        raise HTTPException(status_code=422, detail="Unsupported X image type.")
    try:
        with file_path.open("rb") as media_file:
            response = await client.post(
                f"{_X_API}/media/upload",
                headers={"Authorization": f"Bearer {access_token}"},
                data={"media_category": "tweet_gif" if content_type == "image/gif" else "tweet_image"},
                files={"media": (file_path.name, media_file, content_type)},
            )
    except OSError:
        raise HTTPException(status_code=503, detail="The selected X image could not be read from storage.") from None
    return _media_id(_json_payload(response, "image upload"), "image upload")


async def upload_x_video(
    client: httpx.AsyncClient,
    *,
    access_token: str,
    file_path: Path,
    total_bytes: int,
    max_processing_polls: int = 30,
) -> str:
    if not 1 <= total_bytes <= _MAX_VIDEO_BYTES:
        raise HTTPException(status_code=413, detail="X videos must be 512 MiB or smaller.")
    init_response = await client.post(
        f"{_X_API}/media/upload/initialize",
        headers={"Authorization": f"Bearer {access_token}", "Content-Type": "application/json"},
        json={
            "media_type": "video/mp4",
            "media_category": "tweet_video",
            "total_bytes": total_bytes,
        },
    )
    media_id = _media_id(_json_payload(init_response, "video upload initialization"), "video upload initialization")

    try:
        with file_path.open("rb") as media_file:
            segment_index = 0
            while chunk := media_file.read(_CHUNK_BYTES):
                append_response = await client.post(
                    f"{_X_API}/media/upload/{media_id}/append",
                    headers={"Authorization": f"Bearer {access_token}"},
                    data={"segment_index": str(segment_index)},
                    files={"media": ("chunk.mp4", chunk, "application/octet-stream")},
                )
                if append_response.status_code == 429 or append_response.status_code == 402 or append_response.is_error:
                    _json_payload(append_response, "video upload segment")
                segment_index += 1
    except OSError:
        raise HTTPException(status_code=503, detail="The selected X video could not be read from storage.") from None

    finalize_response = await client.post(
        f"{_X_API}/media/upload/{media_id}/finalize",
        headers={"Authorization": f"Bearer {access_token}"},
    )
    finalize_payload = _json_payload(finalize_response, "video upload finalization")
    processing = finalize_payload.get("data", {}).get("processing_info") if isinstance(finalize_payload.get("data"), dict) else None
    if not isinstance(processing, dict):
        return media_id

    for _ in range(max_processing_polls):
        state = processing.get("state")
        if state == "succeeded":
            return media_id
        if state == "failed":
            error = processing.get("error")
            message = error.get("message") if isinstance(error, dict) else None
            raise HTTPException(status_code=422, detail=f"X could not process this video: {str(message or 'unsupported video')[:200]}")
        wait_seconds = processing.get("check_after_secs", 1)
        try:
            delay = min(max(float(wait_seconds), 0.5), 10.0)
        except (TypeError, ValueError):
            delay = 1.0
        await asyncio.sleep(delay)
        status_response = await client.get(
            f"{_X_API}/media/upload",
            headers={"Authorization": f"Bearer {access_token}"},
            params={"media_id": media_id, "command": "STATUS"},
        )
        status_payload = _json_payload(status_response, "video processing status")
        data = status_payload.get("data")
        processing = data.get("processing_info") if isinstance(data, dict) else None
        if not isinstance(processing, dict):
            raise HTTPException(status_code=502, detail="X returned no video processing status.")
    raise HTTPException(status_code=504, detail="X video processing is taking longer than expected. Please retry publishing after checking the account's post status.")


async def publish_x_text_post(
    client: httpx.AsyncClient,
    *,
    access_token: str,
    text: str,
    allow_url_posts: bool = False,
    media_ids: list[str] | None = None,
) -> str:
    commentary = validate_x_text(text, allow_url_posts=allow_url_posts, allow_empty=bool(media_ids))
    payload: dict[str, Any] = {"text": commentary}
    if media_ids:
        payload["media"] = {"media_ids": media_ids}
    response = await client.post(
        f"{_X_API}/tweets",
        headers={
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json",
        },
        json=payload,
    )
    data = _json_payload(response, "post creation").get("data")
    post_id = data.get("id") if isinstance(data, dict) else None
    if not isinstance(post_id, str) or not post_id:
        raise HTTPException(status_code=502, detail="X did not confirm the created post ID.")
    return post_id
