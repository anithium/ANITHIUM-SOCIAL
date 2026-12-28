"""Meta access-token health inspection for Instagram business integrations."""

from datetime import datetime, timezone
from typing import Any

import httpx
from fastapi import HTTPException

from app.core.config import settings
from app.core.security import decrypt_secret
from app.db.models import SocialAccount


def _timestamp(value: object) -> datetime | None:
    if not isinstance(value, (int, float)) or value <= 0:
        return None
    return datetime.fromtimestamp(value, tz=timezone.utc)


def normalize_debug_token(payload: object) -> dict[str, Any]:
    """Normalize only allow-listed token metadata returned by Meta's debug_token edge."""
    if not isinstance(payload, dict):
        raise ValueError("Meta returned an invalid token inspection response")
    data = payload.get("data")
    if not isinstance(data, dict) or not isinstance(data.get("is_valid"), bool):
        raise ValueError("Meta returned incomplete token inspection metadata")
    scopes = data.get("scopes")
    return {
        "is_valid": data["is_valid"],
        "token_type": data.get("type") if isinstance(data.get("type"), str) else None,
        "scopes": sorted({item for item in scopes if isinstance(item, str)}) if isinstance(scopes, list) else None,
        "expires_at": _timestamp(data.get("expires_at")),
        "data_access_expires_at": _timestamp(data.get("data_access_expires_at")),
    }


async def inspect_instagram_token(account: SocialAccount) -> dict[str, Any]:
    """Inspect a stored token without logging or returning the credential itself."""
    if account.platform != "instagram" or not account.access_token_encrypted:
        raise HTTPException(status_code=409, detail="Instagram account has no stored credential")
    try:
        token = decrypt_secret(account.access_token_encrypted)
    except (ValueError, RuntimeError):
        raise HTTPException(status_code=503, detail="Stored Instagram credential cannot be decrypted") from None

    if not settings.meta_app_id or not settings.meta_app_secret:
        raise HTTPException(status_code=503, detail="Meta token inspection is not configured")

    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(15.0, connect=5.0), follow_redirects=False) as client:
            response = await client.get(
                f"https://graph.facebook.com/{settings.meta_graph_api_version}/debug_token",
                params={
                    "input_token": token,
                    "access_token": f"{settings.meta_app_id}|{settings.meta_app_secret}",
                },
            )
    except httpx.TimeoutException:
        raise HTTPException(status_code=504, detail="Meta token inspection timed out") from None
    except httpx.RequestError:
        raise HTTPException(status_code=502, detail="Unable to reach Meta for token inspection") from None

    try:
        payload = response.json()
    except ValueError:
        raise HTTPException(status_code=502, detail="Meta returned an invalid token inspection response") from None
    if response.is_error or (isinstance(payload, dict) and "error" in payload):
        raise HTTPException(status_code=502, detail="Meta could not inspect the Instagram credential")
    try:
        return normalize_debug_token(payload)
    except ValueError:
        raise HTTPException(status_code=502, detail="Meta returned incomplete token inspection metadata") from None


def token_requires_reauthorization(metadata: dict[str, Any], now: datetime | None = None) -> bool:
    """Treat invalid credentials or elapsed token/data-access deadlines as reconnect-required."""
    reference = now or datetime.now(timezone.utc)
    if reference.tzinfo is None or reference.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    if metadata.get("is_valid") is not True:
        return True
    for key in ("expires_at", "data_access_expires_at"):
        deadline = metadata.get(key)
        if isinstance(deadline, datetime) and deadline <= reference:
            return True
    return False
