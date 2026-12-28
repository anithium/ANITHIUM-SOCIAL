"""Facebook Pages publishing adapter using the Meta Graph API."""

from typing import Any

import httpx
from fastapi import HTTPException


async def publish_facebook_page_post(
    client: httpx.AsyncClient,
    *,
    graph_base_url: str,
    page_id: str,
    access_token: str,
    caption: str,
    media_url: str | None,
    media_content_type: str | None,
) -> str:
    """Publish one text, JPEG/PNG image, or MP4 video to a Facebook Page."""
    if not caption.strip() and not media_url:
        raise HTTPException(status_code=422, detail="A Facebook Page post needs text or media.")

    if media_url and media_content_type not in {"image/jpeg", "image/png", "video/mp4"}:
        raise HTTPException(status_code=422, detail="Facebook Pages support JPEG/PNG images and MP4 videos.")

    if not media_url:
        endpoint = f"{graph_base_url}/{page_id}/feed"
        data: dict[str, Any] = {"message": caption, "access_token": access_token}
    elif media_content_type in {"image/jpeg", "image/png"}:
        endpoint = f"{graph_base_url}/{page_id}/photos"
        data = {
            "url": media_url,
            "caption": caption,
            "published": "true",
            "access_token": access_token,
        }
    else:
        endpoint = f"{graph_base_url}/{page_id}/videos"
        data = {
            "file_url": media_url,
            "description": caption,
            "published": "true",
            "access_token": access_token,
        }

    response = await client.post(endpoint, data=data)
    if response.status_code == 429:
        retry_after = response.headers.get("Retry-After")
        raise HTTPException(
            status_code=429,
            detail="Facebook rate limit reached. The publishing request was rejected.",
            headers={"Retry-After": retry_after} if retry_after else None,
        )
    if response.is_error:
        raise HTTPException(status_code=502, detail=f"Facebook publishing failed with HTTP {response.status_code}.")

    try:
        payload = response.json()
    except ValueError:
        raise HTTPException(status_code=502, detail="Facebook returned an invalid publishing response.") from None
    if not isinstance(payload, dict) or "error" in payload:
        raise HTTPException(status_code=502, detail="Facebook rejected the publishing request.")

    provider_post_id = payload.get("post_id") or payload.get("id")
    if not isinstance(provider_post_id, str) or not provider_post_id:
        raise HTTPException(status_code=502, detail="Facebook did not confirm the published post ID.")
    return provider_post_id
