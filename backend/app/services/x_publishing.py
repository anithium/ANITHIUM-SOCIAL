"""Cost-gated X API v2 text publishing."""

import re

import httpx
from fastapi import HTTPException

_URL_PATTERN = re.compile(r"(?:https?://|www\.)", re.IGNORECASE)


def validate_x_text(text: str, *, allow_url_posts: bool = False) -> str:
    commentary = validate_x_text(text, allow_url_posts=allow_url_posts)
    return commentary


async def publish_x_text_post(
    client: httpx.AsyncClient,
    *,
    access_token: str,
    text: str,
    allow_url_posts: bool = False,
) -> str:
    commentary = text.strip()
    if not commentary:
        raise HTTPException(status_code=422, detail="An X post needs text.")
    if len(commentary) > 280:
        raise HTTPException(status_code=422, detail="X posts cannot exceed 280 characters.")
    if not allow_url_posts and _URL_PATTERN.search(commentary):
        raise HTTPException(
            status_code=422,
            detail="URL-containing X posts are disabled because X charges a higher per-post rate. Enable X_ALLOW_URL_POSTS only after reviewing the cost.",
        )

    response = await client.post(
        "https://api.x.com/2/tweets",
        headers={
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json",
        },
        json={"text": commentary},
    )
    if response.status_code == 429:
        retry_after = response.headers.get("Retry-After")
        raise HTTPException(
            status_code=429,
            detail="X API rate limit reached. Please retry later.",
            headers={"Retry-After": retry_after} if retry_after else None,
        )
    if response.status_code == 402:
        raise HTTPException(status_code=402, detail="X API credits are insufficient. Add credits in the X Developer Console before publishing.")
    if response.is_error:
        raise HTTPException(status_code=502, detail=f"X post creation failed with HTTP {response.status_code}.")
    try:
        payload = response.json()
    except ValueError:
        payload = None
    data = payload.get("data") if isinstance(payload, dict) else None
    post_id = data.get("id") if isinstance(data, dict) else None
    if not isinstance(post_id, str) or not post_id:
        raise HTTPException(status_code=502, detail="X did not confirm the created post ID.")
    return post_id
