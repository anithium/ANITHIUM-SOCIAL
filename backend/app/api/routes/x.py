"""X OAuth 2.0 Authorization Code with PKCE and encrypted account credentials."""

import base64
import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import RedirectResponse
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from redis.exceptions import RedisError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, require_workspace_role
from app.core.config import settings
from app.core.rate_limit import redis_client
from app.core.security import encrypt_secret
from app.db.models import SocialAccount, User
from app.db.session import get_db

router = APIRouter(prefix="/integrations/x", tags=["integrations"])
_STATE_PREFIX = "anithium:oauth:x:state:"
_AUTHORIZATION_URL = "https://x.com/i/oauth2/authorize"
_TOKEN_URL = "https://api.x.com/2/oauth2/token"
_USER_URL = "https://api.x.com/2/users/me"
_REQUESTED_SCOPES = {"tweet.read", "tweet.write", "users.read", "media", "offline.access"}


def _state_serializer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(settings.app_secret_key, salt="x-oauth-pkce-v1")


def _base64url(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def _create_pkce_pair() -> tuple[str, str]:
    verifier = _base64url(secrets.token_bytes(32))
    challenge = _base64url(hashlib.sha256(verifier.encode("ascii")).digest())
    return verifier, challenge


def _build_authorization_url(state: str, challenge: str) -> str:
    params = {
        "response_type": "code",
        "client_id": settings.x_client_id,
        "redirect_uri": settings.x_redirect_uri,
        "scope": " ".join(sorted(_REQUESTED_SCOPES)),
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    return _AUTHORIZATION_URL + "?" + urlencode(params)


def _parse_token_payload(payload: object) -> tuple[str, int, str | None, set[str]]:
    if not isinstance(payload, dict):
        raise HTTPException(status_code=502, detail="X returned an invalid token response.")
    access_token = payload.get("access_token")
    expires_in = payload.get("expires_in")
    if not isinstance(access_token, str) or not access_token or not isinstance(expires_in, int) or expires_in < 1:
        raise HTTPException(status_code=502, detail="X returned an incomplete token response.")
    refresh_token = payload.get("refresh_token")
    if refresh_token is not None and not isinstance(refresh_token, str):
        refresh_token = None
    raw_scope = payload.get("scope")
    if isinstance(raw_scope, list):
        scopes = {item for item in raw_scope if isinstance(item, str)}
    elif isinstance(raw_scope, str):
        scopes = {item for item in raw_scope.split() if item}
    else:
        scopes = set()
    return access_token, expires_in, refresh_token, scopes


def _parse_x_user(payload: object) -> tuple[str, str]:
    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, dict):
        raise HTTPException(status_code=502, detail="X returned an invalid user profile.")
    user_id = data.get("id")
    username = data.get("username")
    if not isinstance(user_id, str) or not user_id or not isinstance(username, str) or not username:
        raise HTTPException(status_code=502, detail="X did not return a usable account identity.")
    return user_id, "@" + username.lstrip("@")[:150]


@router.get("/connect")
async def connect_x(
    workspace_id: UUID = Query(...),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    await require_workspace_role(workspace_id, user, db, {"owner"})
    if not settings.x_client_id or not settings.x_redirect_uri:
        raise HTTPException(status_code=503, detail="X OAuth client ID and redirect URI are not configured.")
    if not settings.app_encryption_key:
        raise HTTPException(status_code=503, detail="Secure token encryption is not configured.")

    verifier, challenge = _create_pkce_pair()
    state = _state_serializer().dumps({"user_id": str(user.id), "workspace_id": str(workspace_id)})
    state_key = _STATE_PREFIX + hashlib.sha256(state.encode("utf-8")).hexdigest()
    try:
        stored = await redis_client.set(state_key, verifier, ex=600, nx=True)
    except RedisError as exc:
        raise HTTPException(status_code=503, detail="OAuth state storage is temporarily unavailable.") from exc
    if not stored:
        raise HTTPException(status_code=503, detail="Unable to initialize X authorization securely.")
    return {"authorization_url": _build_authorization_url(state, challenge)}


@router.get("/callback")
async def x_callback(
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
    db: AsyncSession = Depends(get_db),
) -> RedirectResponse:
    if error:
        raise HTTPException(status_code=400, detail="X authorization was not completed.")
    if not code or not state:
        raise HTTPException(status_code=400, detail="Invalid X authorization state.")
    try:
        state_data = _state_serializer().loads(state, max_age=600)
        workspace_id = UUID(state_data["workspace_id"])
        state_user_id = UUID(state_data["user_id"])
    except (BadSignature, SignatureExpired, KeyError, ValueError, TypeError):
        raise HTTPException(status_code=400, detail="X authorization state is invalid or expired.") from None

    state_key = _STATE_PREFIX + hashlib.sha256(state.encode("utf-8")).hexdigest()
    try:
        verifier = await redis_client.getdel(state_key)
    except RedisError as exc:
        raise HTTPException(status_code=503, detail="OAuth state verification is temporarily unavailable.") from exc
    if not isinstance(verifier, str) or not verifier:
        raise HTTPException(status_code=400, detail="X authorization state is invalid, expired, or already used.")

    user = await db.get(User, state_user_id)
    if user is None or not user.is_active:
        raise HTTPException(status_code=403, detail="The account that started X authorization is unavailable.")
    await require_workspace_role(workspace_id, user, db, {"owner"})
    if not settings.x_client_id or not settings.x_redirect_uri or not settings.app_encryption_key:
        raise HTTPException(status_code=503, detail="X integration is not fully configured.")

    timeout = httpx.Timeout(20.0, connect=5.0)
    try:
        async with httpx.AsyncClient(timeout=timeout, follow_redirects=False) as client:
            headers = {"Content-Type": "application/x-www-form-urlencoded"}
            auth = None
            if settings.x_client_secret:
                auth = (settings.x_client_id, settings.x_client_secret)
            token_response = await client.post(
                _TOKEN_URL,
                data={
                    "grant_type": "authorization_code",
                    "code": code,
                    "redirect_uri": settings.x_redirect_uri,
                    "code_verifier": verifier,
                    **({"client_id": settings.x_client_id} if auth is None else {}),
                },
                headers=headers,
                auth=auth,
            )
            if token_response.is_error:
                raise HTTPException(status_code=502, detail="X could not exchange the authorization code.")
            try:
                token_payload = token_response.json()
            except ValueError:
                raise HTTPException(status_code=502, detail="X returned an invalid token response.") from None
            access_token, expires_in, refresh_token, scopes = _parse_token_payload(token_payload)
            missing = {"users.read", "tweet.write", "media"} - scopes
            if missing:
                raise HTTPException(status_code=403, detail="X authorization is missing required permissions: " + ", ".join(sorted(missing)))
            profile_response = await client.get(_USER_URL, headers={"Authorization": f"Bearer {access_token}"})
            if profile_response.is_error:
                raise HTTPException(status_code=502, detail="X could not verify the authorized account.")
            try:
                profile_payload = profile_response.json()
            except ValueError:
                raise HTTPException(status_code=502, detail="X returned an invalid account profile.") from None
            provider_id, account_name = _parse_x_user(profile_payload)
    except HTTPException:
        raise
    except httpx.TimeoutException:
        raise HTTPException(status_code=504, detail="X did not respond in time. Please retry the connection.") from None
    except httpx.RequestError:
        raise HTTPException(status_code=502, detail="Unable to reach X. Please retry the connection.") from None

    now = datetime.now(timezone.utc)
    encrypted_token = encrypt_secret(access_token)
    encrypted_refresh = encrypt_secret(refresh_token) if refresh_token else None
    result = await db.execute(
        select(SocialAccount).where(
            SocialAccount.workspace_id == workspace_id,
            SocialAccount.platform == "x",
            SocialAccount.provider_account_id == provider_id,
        )
    )
    account = result.scalar_one_or_none()
    if account is None:
        db.add(SocialAccount(
            workspace_id=workspace_id,
            platform="x",
            provider_account_id=provider_id,
            account_name=account_name,
            access_token_encrypted=encrypted_token,
            refresh_token_encrypted=encrypted_refresh,
            token_expires_at=now + timedelta(seconds=expires_in),
            token_type="USER",
            scopes=sorted(scopes),
            status="active",
        ))
    else:
        account.account_name = account_name
        account.access_token_encrypted = encrypted_token
        account.refresh_token_encrypted = encrypted_refresh
        account.token_expires_at = now + timedelta(seconds=expires_in)
        account.token_type = "USER"
        account.scopes = sorted(scopes)
        account.status = "active"
        account.last_token_checked_at = None
        account.last_token_check_attempted_at = None
    await db.commit()
    return RedirectResponse(
        url=settings.frontend_url.rstrip("/") + "/accounts?connected=x",
        status_code=303,
    )
