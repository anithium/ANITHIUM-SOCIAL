"""LinkedIn member text publishing through the versioned Posts API."""

from urllib.parse import urlparse

import httpx
from fastapi import HTTPException


async def publish_linkedin_member_text_post(
    client: httpx.AsyncClient,
    *,
    access_token: str,
    member_id: str,
    commentary: str,
    api_version: str,
) -> str:
    text = commentary.strip()
    if not text:
        raise HTTPException(status_code=422, detail="A LinkedIn post needs text.")
    if len(text) > 3000:
        raise HTTPException(status_code=422, detail="LinkedIn text posts cannot exceed 3,000 characters.")
    if not member_id or any(char.isspace() for char in member_id):
        raise HTTPException(status_code=422, detail="The LinkedIn member identity is invalid.")
    if len(api_version) != 6 or not api_version.isdigit():
        raise HTTPException(status_code=503, detail="LinkedIn API version is not configured correctly.")

    response = await client.post(
        "https://api.linkedin.com/rest/posts",
        headers={
            "Authorization": f"Bearer {access_token}",
            "LinkedIn-Version": api_version,
            "X-Restli-Protocol-Version": "2.0.0",
            "Content-Type": "application/json",
        },
        json={
            "author": f"urn:li:person:{member_id}",
            "commentary": text,
            "visibility": "PUBLIC",
            "distribution": {
                "feedDistribution": "MAIN_FEED",
                "targetEntities": [],
                "thirdPartyDistributionChannels": [],
            },
            "lifecycleState": "PUBLISHED",
            "isReshareDisabledByAuthor": False,
        },
    )
    if response.status_code == 429:
        retry_after = response.headers.get("Retry-After")
        raise HTTPException(
            status_code=429,
            detail="LinkedIn rate limit reached. Please retry later.",
            headers={"Retry-After": retry_after} if retry_after else None,
        )
    if response.is_error:
        raise HTTPException(
            status_code=502,
            detail=f"LinkedIn post creation failed with HTTP {response.status_code}.",
        )
    provider_post_id = response.headers.get("x-restli-id")
    if not provider_post_id:
        try:
            payload = response.json()
        except ValueError:
            payload = None
        if isinstance(payload, dict):
            candidate = payload.get("id")
            if isinstance(candidate, str):
                provider_post_id = candidate
    if not provider_post_id:
        raise HTTPException(status_code=502, detail="LinkedIn did not confirm the published post ID.")
    return provider_post_id



async def upload_linkedin_member_image(
    client: httpx.AsyncClient,
    *,
    access_token: str,
    member_id: str,
    image_bytes: bytes,
    content_type: str,
    api_version: str,
) -> str:
    if not image_bytes:
        raise HTTPException(status_code=422, detail="The LinkedIn image is empty.")
    if content_type not in {"image/jpeg", "image/png", "image/gif"}:
        raise HTTPException(status_code=422, detail="LinkedIn member posts support JPEG, PNG, or GIF images.")
    if len(image_bytes) > 20 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="LinkedIn images must be 20 MiB or smaller.")
    if not member_id or any(char.isspace() for char in member_id):
        raise HTTPException(status_code=422, detail="The LinkedIn member identity is invalid.")
    if len(api_version) != 6 or not api_version.isdigit():
        raise HTTPException(status_code=503, detail="LinkedIn API version is not configured correctly.")

    headers = {
        "Authorization": f"Bearer {access_token}",
        "LinkedIn-Version": api_version,
        "X-Restli-Protocol-Version": "2.0.0",
    }
    response = await client.post(
        "https://api.linkedin.com/rest/images?action=initializeUpload",
        headers={**headers, "Content-Type": "application/json"},
        json={"initializeUploadRequest": {"owner": f"urn:li:person:{member_id}"}},
    )
    if response.status_code == 429:
        retry_after = response.headers.get("Retry-After")
        raise HTTPException(
            status_code=429,
            detail="LinkedIn rate limit reached while registering the image.",
            headers={"Retry-After": retry_after} if retry_after else None,
        )
    if response.is_error:
        raise HTTPException(status_code=502, detail=f"LinkedIn image registration failed with HTTP {response.status_code}.")
    try:
        payload = response.json()
    except ValueError:
        payload = None
    value = payload.get("value") if isinstance(payload, dict) else None
    upload_url = value.get("uploadUrl") if isinstance(value, dict) else None
    image_urn = value.get("image") if isinstance(value, dict) else None
    if not isinstance(upload_url, str) or not isinstance(image_urn, str) or not image_urn.startswith("urn:li:image:"):
        raise HTTPException(status_code=502, detail="LinkedIn returned an incomplete image upload registration.")

    parsed = urlparse(upload_url)
    hostname = (parsed.hostname or "").lower()
    if parsed.scheme != "https" or not (hostname == "linkedin.com" or hostname.endswith(".linkedin.com")) or parsed.username or parsed.password:
        raise HTTPException(status_code=502, detail="LinkedIn returned an unsafe image upload URL.")

    upload_response = await client.put(
        upload_url,
        content=image_bytes,
        headers={
            "Authorization": f"Bearer {access_token}",
            "Content-Type": content_type,
        },
    )
    if upload_response.is_error:
        raise HTTPException(status_code=502, detail=f"LinkedIn image upload failed with HTTP {upload_response.status_code}.")
    return image_urn


async def publish_linkedin_member_image_post(
    client: httpx.AsyncClient,
    *,
    access_token: str,
    member_id: str,
    commentary: str,
    image_urn: str,
    image_title: str,
    api_version: str,
) -> str:
    text = commentary.strip()
    if len(text) > 3000:
        raise HTTPException(status_code=422, detail="LinkedIn post text cannot exceed 3,000 characters.")
    if not member_id or any(char.isspace() for char in member_id):
        raise HTTPException(status_code=422, detail="The LinkedIn member identity is invalid.")
    if not image_urn.startswith("urn:li:image:"):
        raise HTTPException(status_code=422, detail="The LinkedIn image reference is invalid.")
    if len(api_version) != 6 or not api_version.isdigit():
        raise HTTPException(status_code=503, detail="LinkedIn API version is not configured correctly.")

    response = await client.post(
        "https://api.linkedin.com/rest/posts",
        headers={
            "Authorization": f"Bearer {access_token}",
            "LinkedIn-Version": api_version,
            "X-Restli-Protocol-Version": "2.0.0",
            "Content-Type": "application/json",
        },
        json={
            "author": f"urn:li:person:{member_id}",
            "commentary": text,
            "visibility": "PUBLIC",
            "distribution": {
                "feedDistribution": "MAIN_FEED",
                "targetEntities": [],
                "thirdPartyDistributionChannels": [],
            },
            "content": {
                "media": {
                    "altText": image_title[:120] or "Image",
                    "id": image_urn,
                }
            },
            "lifecycleState": "PUBLISHED",
            "isReshareDisabledByAuthor": False,
        },
    )
    if response.status_code == 429:
        retry_after = response.headers.get("Retry-After")
        raise HTTPException(
            status_code=429,
            detail="LinkedIn rate limit reached. Please retry later.",
            headers={"Retry-After": retry_after} if retry_after else None,
        )
    if response.is_error:
        raise HTTPException(status_code=502, detail=f"LinkedIn image post creation failed with HTTP {response.status_code}.")
    provider_post_id = response.headers.get("x-restli-id")
    if not provider_post_id:
        try:
            payload = response.json()
        except ValueError:
            payload = None
        if isinstance(payload, dict) and isinstance(payload.get("id"), str):
            provider_post_id = payload["id"]
    if not provider_post_id:
        raise HTTPException(status_code=502, detail="LinkedIn did not confirm the published post ID.")
    return provider_post_id
