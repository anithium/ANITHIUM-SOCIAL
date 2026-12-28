from datetime import datetime, timezone
import hashlib
from urllib.parse import urlencode
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import RedirectResponse
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from redis.exceptions import RedisError

from app.api.deps import get_current_user, require_workspace_role
from app.core.config import settings
from app.core.security import encrypt_secret
from app.core.rate_limit import redis_client
from app.db.models import SocialAccount, User
from app.db.session import get_db

router = APIRouter(prefix="/integrations/instagram", tags=["integrations"])
_STATE_PREFIX = "anithium:oauth:instagram:state:"


def _state_serializer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(settings.app_secret_key, salt="instagram-unified-login-v1")


def _graph_url(path: str) -> str:
    version = settings.meta_graph_api_version.strip("/")
    return f"https://graph.facebook.com/{version}/{path.lstrip('/')}"


def _build_authorization_url(state: str) -> str:
    params = {
        "client_id": settings.meta_app_id,
        "redirect_uri": settings.meta_redirect_uri,
        "response_type": "code",
        "config_id": settings.meta_login_config_id,
        "override_default_response_type": "true",
        "state": state,
    }
    return f"https://www.facebook.com/{settings.meta_graph_api_version}/dialog/oauth?{urlencode(params)}"


def _extract_granted_permissions(payload: dict[str, object]) -> list[str]:
    """Return permissions verified by Meta's token debugger, never configured assumptions."""
    data = payload.get("data")
    if not isinstance(data, dict) or data.get("is_valid") is not True:
        raise HTTPException(status_code=502, detail="Meta could not verify the Instagram access token.")
    scopes = data.get("scopes")
    if not isinstance(scopes, list):
        raise HTTPException(status_code=502, detail="Meta did not return verified Instagram permissions.")
    return sorted({scope for scope in scopes if isinstance(scope, str) and scope.strip()})


async def _fetch_token_metadata(
    client: httpx.AsyncClient, access_token: str
) -> dict[str, object]:
    """Read verified token grants and expiry metadata using the app access token."""
    app_access_token = f"{settings.meta_app_id}|{settings.meta_app_secret}"
    response = await client.get(
        _graph_url("/debug_token"),
        params={"input_token": access_token, "access_token": app_access_token},
    )
    payload = await _response_json(response, "access token permission verification")
    scopes = _extract_granted_permissions(payload)
    data = payload["data"]
    assert isinstance(data, dict)
    expires_at = data.get("expires_at")
    data_access_expires_at = data.get("data_access_expires_at")
    return {
        "scopes": scopes,
        "token_type": data.get("type") if isinstance(data.get("type"), str) else None,
        "expires_at": datetime.fromtimestamp(expires_at, timezone.utc)
        if isinstance(expires_at, (int, float)) and expires_at > 0 else None,
        "data_access_expires_at": datetime.fromtimestamp(data_access_expires_at, timezone.utc)
        if isinstance(data_access_expires_at, (int, float)) and data_access_expires_at > 0 else None,
    }


async def _response_json(response: httpx.Response, operation: str) -> dict[str, object]:
    if response.is_error:
        # Never forward provider response bodies: they can contain sensitive diagnostics.
        raise HTTPException(status_code=502, detail=f"Meta {operation} failed.")
    try:
        payload = response.json()
    except ValueError:
        raise HTTPException(status_code=502, detail=f"Meta returned an invalid response during {operation}.") from None
    if not isinstance(payload, dict):
        raise HTTPException(status_code=502, detail=f"Meta returned an unexpected response during {operation}.")
    if "error" in payload:
        raise HTTPException(status_code=502, detail=f"Meta {operation} failed.")
    return payload


@router.get("/connect")
async def connect_instagram(
    workspace_id: UUID = Query(...),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    if not settings.meta_app_id or not settings.meta_app_secret or not settings.meta_login_config_id:
        raise HTTPException(
            status_code=503,
            detail="Instagram Unified Login is not configured. Set Meta app credentials and the login configuration ID.",
        )
    if not settings.app_encryption_key:
        raise HTTPException(status_code=503, detail="Secure token encryption is not configured.")
    await require_workspace_role(workspace_id, user, db, {"owner"})

    state = _state_serializer().dumps(
        {"user_id": str(user.id), "workspace_id": str(workspace_id)}
    )
    state_key = _STATE_PREFIX + hashlib.sha256(state.encode("utf-8")).hexdigest()
    try:
        stored = await redis_client.set(state_key, "1", ex=600, nx=True)
    except RedisError as exc:
        raise HTTPException(status_code=503, detail="OAuth state storage is temporarily unavailable.") from exc
    if not stored:
        raise HTTPException(status_code=503, detail="Unable to initialize OAuth securely. Please retry.")
    return {"authorization_url": _build_authorization_url(state)}


@router.get("/callback")
async def instagram_callback(
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
    db: AsyncSession = Depends(get_db),
) -> RedirectResponse:
    if error:
        raise HTTPException(status_code=400, detail="Instagram authorization was not completed.")
    if not code or not state:
        raise HTTPException(status_code=400, detail="Invalid Instagram authorization state.")

    try:
        state_data = _state_serializer().loads(state, max_age=600)
        workspace_id = UUID(state_data["workspace_id"])
        state_user_id = UUID(state_data["user_id"])
    except (BadSignature, SignatureExpired, KeyError, ValueError, TypeError):
        raise HTTPException(status_code=400, detail="Instagram authorization state is invalid or expired.") from None

    state_key = _STATE_PREFIX + hashlib.sha256(state.encode("utf-8")).hexdigest()
    try:
        consumed = await redis_client.getdel(state_key)
    except RedisError as exc:
        raise HTTPException(status_code=503, detail="OAuth state verification is temporarily unavailable.") from exc
    if consumed != "1":
        raise HTTPException(status_code=400, detail="Instagram authorization state is invalid, expired, or already used.")

    user = await db.get(User, state_user_id)
    if user is None or not user.is_active:
        raise HTTPException(status_code=403, detail="The account that started Instagram authorization is unavailable.")
    await require_workspace_role(workspace_id, user, db, {"owner"})

    if not settings.meta_app_id or not settings.meta_app_secret or not settings.meta_login_config_id:
        raise HTTPException(status_code=503, detail="Instagram Unified Login is not fully configured.")
    if not settings.app_encryption_key:
        raise HTTPException(status_code=503, detail="Secure token encryption is not configured.")

    timeout = httpx.Timeout(20.0, connect=5.0)
    try:
        async with httpx.AsyncClient(timeout=timeout, follow_redirects=False) as client:
            token_response = await client.get(
                _graph_url("/oauth/access_token"),
                params={
                    "client_id": settings.meta_app_id,
                    "client_secret": settings.meta_app_secret,
                    "redirect_uri": settings.meta_redirect_uri,
                    "code": code,
                },
            )
            token_data = await _response_json(token_response, "authorization code exchange")
            access_token = token_data.get("access_token")
            if not isinstance(access_token, str) or not access_token:
                raise HTTPException(status_code=502, detail="Meta did not return a valid access token.")
            token_metadata = await _fetch_token_metadata(client, access_token)
            granted_permissions = token_metadata["scopes"]

            # Unified Login returns a business integration system-user token.
            # The /me edge identifies the system user; this edge lists only Instagram
            # assets explicitly shared with this app during the business authorization.
            accounts_response = await client.get(
                _graph_url("/me/assigned_instagram_accounts"),
                params={
                    "fields": "id,username",
                    "access_token": access_token,
                },
            )
            accounts_data = await _response_json(accounts_response, "Instagram account discovery")
    except httpx.TimeoutException:
        raise HTTPException(status_code=504, detail="Meta did not respond in time. Please retry the connection.") from None
    except httpx.RequestError:
        raise HTTPException(status_code=502, detail="Unable to reach Meta. Please retry the connection.") from None

    assigned_accounts = accounts_data.get("data")
    if not isinstance(assigned_accounts, list) or not assigned_accounts:
        raise HTTPException(
            status_code=422,
            detail="No Instagram account was shared with this app. Reconnect and select an Instagram professional account.",
        )

    encrypted_token = encrypt_secret(access_token)
    expires_at = token_metadata["expires_at"]
    data_access_expires_at = token_metadata["data_access_expires_at"]

    saved_count = 0
    for item in assigned_accounts:
        if not isinstance(item, dict):
            continue
        provider_id = str(item.get("id") or "")
        username = item.get("username")
        if not provider_id or not isinstance(username, str) or not username:
            continue

        result = await db.execute(
            select(SocialAccount).where(
                SocialAccount.workspace_id == workspace_id,
                SocialAccount.platform == "instagram",
                SocialAccount.provider_account_id == provider_id,
            )
        )
        account = result.scalar_one_or_none()
        if account is None:
            account = SocialAccount(
                workspace_id=workspace_id,
                platform="instagram",
                provider_account_id=provider_id,
                account_name="@" + username.lstrip("@"),
                access_token_encrypted=encrypted_token,
                token_expires_at=expires_at,
                token_data_access_expires_at=data_access_expires_at,
                token_type=token_metadata["token_type"],
                last_token_checked_at=datetime.now(timezone.utc),
                scopes=granted_permissions,
                status="active",
            )
            db.add(account)
        else:
            account.account_name = "@" + username.lstrip("@")
            account.access_token_encrypted = encrypted_token
            account.token_expires_at = expires_at
            account.token_data_access_expires_at = data_access_expires_at
            account.token_type = token_metadata["token_type"]
            account.last_token_checked_at = datetime.now(timezone.utc)
            account.scopes = granted_permissions
            account.status = "active"
        saved_count += 1

    if saved_count == 0:
        raise HTTPException(status_code=502, detail="Meta did not return usable Instagram account details.")

    await db.commit()
    redirect = RedirectResponse(
        url=settings.frontend_url.rstrip("/") + "/accounts?connected=instagram",
        status_code=303,
    )
    return redirect
