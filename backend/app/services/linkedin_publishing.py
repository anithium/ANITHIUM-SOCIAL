"""LinkedIn member text publishing through the versioned Posts API."""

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
