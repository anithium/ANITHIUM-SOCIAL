"""LinkedIn member text publishing through the versioned Posts API."""

import asyncio
from urllib.parse import quote, urlparse

import httpx
from fastapi import HTTPException


async def publish_linkedin_member_text_post(
    client: httpx.AsyncClient,
    *,
    access_token: str,
    member_id: str,
    organization: bool = False,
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
            "author": f"urn:li:{'organization' if organization else 'person'}:{member_id}",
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
    organization: bool = False,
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
        json={"initializeUploadRequest": {"owner": f"urn:li:{'organization' if organization else 'person'}:{member_id}"}},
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
    organization: bool = False,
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
            "author": f"urn:li:{'organization' if organization else 'person'}:{member_id}",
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



async def upload_linkedin_member_video(
    client: httpx.AsyncClient,
    *,
    access_token: str,
    member_id: str,
    organization: bool = False,
    video_bytes: bytes,
    api_version: str,
) -> str:
    """Upload an MP4 to LinkedIn using its multipart Videos API workflow."""
    minimum_size = 75 * 1024
    maximum_size = 500 * 1024 * 1024
    part_size = 4 * 1024 * 1024
    if len(video_bytes) < minimum_size:
        raise HTTPException(status_code=422, detail="LinkedIn videos must be at least 75 KiB.")
    if len(video_bytes) > maximum_size:
        raise HTTPException(status_code=413, detail="LinkedIn videos must be 500 MiB or smaller.")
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
        "https://api.linkedin.com/rest/videos?action=initializeUpload",
        headers={**headers, "Content-Type": "application/json"},
        json={
            "initializeUploadRequest": {
                "owner": f"urn:li:{'organization' if organization else 'person'}:{member_id}",
                "fileSizeBytes": len(video_bytes),
                "uploadCaptions": False,
                "uploadThumbnail": False,
            }
        },
    )
    if response.status_code == 429:
        retry_after = response.headers.get("Retry-After")
        raise HTTPException(
            status_code=429,
            detail="LinkedIn rate limit reached while registering the video.",
            headers={"Retry-After": retry_after} if retry_after else None,
        )
    if response.is_error:
        raise HTTPException(status_code=502, detail=f"LinkedIn video registration failed with HTTP {response.status_code}.")
    try:
        payload = response.json()
    except ValueError:
        payload = None
    value = payload.get("value") if isinstance(payload, dict) else None
    video_urn = value.get("video") if isinstance(value, dict) else None
    upload_token = value.get("uploadToken") if isinstance(value, dict) else None
    instructions = value.get("uploadInstructions") if isinstance(value, dict) else None
    if (
        not isinstance(video_urn, str)
        or not video_urn.startswith("urn:li:video:")
        or not isinstance(upload_token, str)
        or not isinstance(instructions, list)
        or not instructions
    ):
        raise HTTPException(status_code=502, detail="LinkedIn returned incomplete video upload instructions.")

    expected_first_byte = 0
    uploaded_part_ids: list[str] = []
    for instruction in instructions:
        if not isinstance(instruction, dict):
            raise HTTPException(status_code=502, detail="LinkedIn returned invalid video upload instructions.")
        upload_url = instruction.get("uploadUrl")
        first_byte = instruction.get("firstByte")
        last_byte = instruction.get("lastByte")
        if (
            not isinstance(upload_url, str)
            or not isinstance(first_byte, int)
            or not isinstance(last_byte, int)
            or first_byte != expected_first_byte
            or last_byte < first_byte
            or last_byte >= len(video_bytes)
        ):
            raise HTTPException(status_code=502, detail="LinkedIn returned invalid video byte ranges.")
        parsed = urlparse(upload_url)
        hostname = (parsed.hostname or "").lower()
        trusted_host = (
            hostname == "linkedin.com"
            or hostname.endswith(".linkedin.com")
            or hostname == "linkedin-ei.com"
            or hostname.endswith(".linkedin-ei.com")
        )
        if parsed.scheme != "https" or not trusted_host or parsed.username or parsed.password:
            raise HTTPException(status_code=502, detail="LinkedIn returned an unsafe video upload URL.")
        chunk = video_bytes[first_byte : last_byte + 1]
        if len(chunk) > part_size or len(chunk) != last_byte - first_byte + 1:
            raise HTTPException(status_code=502, detail="LinkedIn returned an invalid video part size.")
        upload_response = await client.put(
            upload_url,
            content=chunk,
            headers={"Content-Type": "application/octet-stream"},
        )
        if upload_response.is_error:
            raise HTTPException(status_code=502, detail=f"LinkedIn video part upload failed with HTTP {upload_response.status_code}.")
        etag = upload_response.headers.get("etag")
        if not etag:
            raise HTTPException(status_code=502, detail="LinkedIn did not return an ETag for a video part.")
        uploaded_part_ids.append(etag.strip().strip('"'))
        expected_first_byte = last_byte + 1

    if expected_first_byte != len(video_bytes):
        raise HTTPException(status_code=502, detail="LinkedIn video upload instructions did not cover the complete file.")

    finalize_response = await client.post(
        "https://api.linkedin.com/rest/videos?action=finalizeUpload",
        headers={**headers, "Content-Type": "application/json"},
        json={
            "finalizeUploadRequest": {
                "video": video_urn,
                "uploadToken": upload_token,
                "uploadedPartIds": uploaded_part_ids,
            }
        },
    )
    if finalize_response.status_code == 429:
        retry_after = finalize_response.headers.get("Retry-After")
        raise HTTPException(
            status_code=429,
            detail="LinkedIn rate limit reached while finalizing the video.",
            headers={"Retry-After": retry_after} if retry_after else None,
        )
    if finalize_response.is_error:
        raise HTTPException(status_code=502, detail=f"LinkedIn video finalization failed with HTTP {finalize_response.status_code}.")

    # A finalized video is not necessarily ready to attach to a post. Wait for
    # LinkedIn's processing state to become AVAILABLE before attempting publish.
    video_url = f"https://api.linkedin.com/rest/videos/{quote(video_urn, safe='')}"
    for attempt in range(15):
        status_response = await client.get(video_url, headers=headers)
        if status_response.status_code == 429:
            retry_after = status_response.headers.get("Retry-After")
            raise HTTPException(
                status_code=429,
                detail="LinkedIn rate limit reached while checking video processing.",
                headers={"Retry-After": retry_after} if retry_after else None,
            )
        if status_response.is_error:
            raise HTTPException(status_code=502, detail=f"LinkedIn video status check failed with HTTP {status_response.status_code}.")
        try:
            status_payload = status_response.json()
        except ValueError:
            status_payload = None
        video_status = status_payload.get("status") if isinstance(status_payload, dict) else None
        if video_status == "AVAILABLE":
            return video_urn
        if video_status == "PROCESSING_FAILED":
            raise HTTPException(status_code=422, detail="LinkedIn could not process this video. Check the MP4 file and try again.")
        if video_status not in {"PROCESSING", "WAITING_UPLOAD"}:
            raise HTTPException(status_code=502, detail="LinkedIn returned an unexpected video processing status.")
        if attempt < 14:
            await asyncio.sleep(2)

    raise HTTPException(
        status_code=425,
        detail="LinkedIn is still processing the uploaded video. Try publishing again after processing completes.",
    )


async def publish_linkedin_member_video_post(
    client: httpx.AsyncClient,
    *,
    access_token: str,
    member_id: str,
    organization: bool = False,
    commentary: str,
    video_urn: str,
    api_version: str,
) -> str:
    text = commentary.strip()
    if len(text) > 3000:
        raise HTTPException(status_code=422, detail="LinkedIn post text cannot exceed 3,000 characters.")
    if not member_id or any(char.isspace() for char in member_id):
        raise HTTPException(status_code=422, detail="The LinkedIn member identity is invalid.")
    if not video_urn.startswith("urn:li:video:"):
        raise HTTPException(status_code=422, detail="The LinkedIn video reference is invalid.")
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
            "author": f"urn:li:{'organization' if organization else 'person'}:{member_id}",
            "commentary": text,
            "visibility": "PUBLIC",
            "distribution": {
                "feedDistribution": "MAIN_FEED",
                "targetEntities": [],
                "thirdPartyDistributionChannels": [],
            },
            "content": {"media": {"id": video_urn}},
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
        raise HTTPException(status_code=502, detail=f"LinkedIn video post creation failed with HTTP {response.status_code}.")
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
