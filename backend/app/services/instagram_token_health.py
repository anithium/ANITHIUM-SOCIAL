"""Meta access-token health inspection for Instagram business integrations."""

from datetime import datetime, timedelta, timezone
from typing import Any

import httpx
from fastapi import HTTPException

from app.core.config import settings
from app.core.security import decrypt_secret, encrypt_secret
from app.db.models import SocialAccount
from app.services.meta_http import meta_get_with_retry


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
            response = await meta_get_with_retry(
                client,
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
    if response.status_code == 429:
        raise HTTPException(status_code=429, detail="Meta token inspection rate limit reached. Try again later.")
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



def system_user_token_refresh_due(
    token_type: str | None,
    expires_at: datetime | None,
    now: datetime | None = None,
) -> bool:
    """Return true only for a known expiring system-user token inside the seven-day window."""
    reference = now or datetime.now(timezone.utc)
    if reference.tzinfo is None or reference.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    if token_type != "SYSTEM_USER" or expires_at is None:
        return False
    if expires_at.tzinfo is None or expires_at.utcoffset() is None:
        raise ValueError("expires_at must be timezone-aware")
    return reference < expires_at <= reference + timedelta(days=7)


async def refresh_expiring_system_user_token(
    account: SocialAccount,
    *,
    now: datetime | None = None,
) -> tuple[str, dict[str, Any]] | None:
    """Refresh only verified expiring System User tokens; never rotate other token types."""
    reference = now or datetime.now(timezone.utc)
    if reference.tzinfo is None or reference.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    if account.token_type != "SYSTEM_USER":
        return None
    if account.token_expires_at is not None and account.token_expires_at <= reference:
        raise HTTPException(status_code=409, detail="Instagram system-user token has expired; reconnect the account.")
    if not system_user_token_refresh_due(account.token_type, account.token_expires_at, reference):
        return None
    if not settings.meta_app_id or not settings.meta_app_secret:
        raise HTTPException(status_code=503, detail="Meta token refresh is not configured.")
    try:
        old_token = decrypt_secret(account.access_token_encrypted)
    except (ValueError, RuntimeError):
        raise HTTPException(status_code=503, detail="Stored Instagram credential cannot be decrypted.") from None

    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(20.0, connect=5.0), follow_redirects=False) as client:
            response = await client.get(
                f"https://graph.facebook.com/{settings.meta_graph_api_version}/oauth/access_token",
                params={
                    "grant_type": "fb_exchange_token",
                    "client_id": settings.meta_app_id,
                    "client_secret": settings.meta_app_secret,
                    "set_token_expires_in_60_days": "true",
                    "fb_exchange_token": old_token,
                },
            )
            try:
                payload = response.json()
            except ValueError:
                raise HTTPException(status_code=502, detail="Meta returned an invalid token refresh response.") from None
            if response.is_error or not isinstance(payload, dict) or "error" in payload:
                error = payload.get("error") if isinstance(payload, dict) else None
                code = error.get("code") if isinstance(error, dict) else None
                if code == 190:
                    raise HTTPException(status_code=409, detail="Instagram authorization expired. Reconnect the account.")
                raise HTTPException(status_code=502, detail="Meta could not refresh the Instagram system-user token.")
            new_token = payload.get("access_token")
            if not isinstance(new_token, str) or not new_token:
                raise HTTPException(status_code=502, detail="Meta did not return a refreshed access token.")
            metadata_response = await meta_get_with_retry(
                client,
                f"https://graph.facebook.com/{settings.meta_graph_api_version}/debug_token",
                params={
                    "input_token": new_token,
                    "access_token": f"{settings.meta_app_id}|{settings.meta_app_secret}",
                },
            )
            try:
                metadata_payload = metadata_response.json()
            except ValueError:
                raise HTTPException(status_code=502, detail="Meta returned invalid refreshed-token metadata.") from None
            if metadata_response.is_error or (isinstance(metadata_payload, dict) and "error" in metadata_payload):
                raise HTTPException(status_code=502, detail="Meta could not verify the refreshed token.")
            metadata = normalize_debug_token(metadata_payload)
            if metadata.get("is_valid") is not True or metadata.get("token_type") != "SYSTEM_USER":
                raise HTTPException(status_code=502, detail="Meta did not validate the refreshed system-user token.")
            previous_scopes = set(account.scopes or [])
            refreshed_scopes = set(metadata.get("scopes") or [])
            if not previous_scopes.issubset(refreshed_scopes):
                raise HTTPException(status_code=502, detail="Refreshed token is missing previously granted permissions.")
            if token_requires_reauthorization(metadata, reference):
                raise HTTPException(status_code=409, detail="Refreshed Instagram token is not currently valid.")
            return encrypt_secret(new_token), metadata
    except httpx.TimeoutException:
        raise HTTPException(status_code=504, detail="Meta token refresh timed out; the existing credential was preserved.") from None
    except httpx.RequestError:
        raise HTTPException(status_code=502, detail="Unable to reach Meta for token refresh; the existing credential was preserved.") from None
