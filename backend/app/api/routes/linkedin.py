"""LinkedIn member OAuth connection with encrypted credentials."""

from datetime import datetime, timedelta, timezone
import hashlib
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

router = APIRouter(prefix="/integrations/linkedin", tags=["integrations"])
_STATE_PREFIX = "anithium:oauth:linkedin:state:"
_REQUESTED_SCOPES = {
    "openid", "profile", "email", "w_member_social",
    "w_organization_social", "r_organization_social", "rw_organization_admin",
}
_TOKEN_URL = "https://www.linkedin.com/oauth/v2/accessToken"
_USERINFO_URL = "https://api.linkedin.com/v2/userinfo"


def _state_serializer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(settings.app_secret_key, salt="linkedin-member-oauth-v1")


def _build_authorization_url(state: str) -> str:
    params = {
        "response_type": "code",
        "client_id": settings.linkedin_client_id,
        "redirect_uri": settings.linkedin_redirect_uri,
        "state": state,
        "scope": " ".join(sorted(_REQUESTED_SCOPES)),
    }
    return "https://www.linkedin.com/oauth/v2/authorization?" + urlencode(params)


def _parse_token_payload(payload: object) -> tuple[str, int, str | None, set[str]]:
    if not isinstance(payload, dict):
        raise HTTPException(status_code=502, detail="LinkedIn returned an invalid token response.")
    access_token = payload.get("access_token")
    expires_in = payload.get("expires_in")
    if not isinstance(access_token, str) or not access_token or not isinstance(expires_in, int) or expires_in < 1:
        raise HTTPException(status_code=502, detail="LinkedIn returned an incomplete token response.")
    refresh_token = payload.get("refresh_token")
    if refresh_token is not None and not isinstance(refresh_token, str):
        refresh_token = None
    raw_scopes = payload.get("scope")
    scopes = {scope for scope in raw_scopes.split() if scope} if isinstance(raw_scopes, str) else set(_REQUESTED_SCOPES)
    return access_token, expires_in, refresh_token, scopes


def _parse_organization_acls(payload: object) -> list[tuple[str, str]]:
    if not isinstance(payload, dict) or not isinstance(payload.get("elements"), list):
        raise HTTPException(status_code=502, detail="LinkedIn returned an invalid organization access list.")
    organizations: dict[str, str] = {}
    for item in payload["elements"]:
        if not isinstance(item, dict) or item.get("role") != "ADMINISTRATOR" or item.get("state") != "APPROVED":
            continue
        urn = item.get("organization")
        if not isinstance(urn, str) or not urn.startswith("urn:li:organization:"):
            continue
        organization_id = urn.rsplit(":", 1)[-1]
        if not organization_id.isdigit():
            continue
        organizations[organization_id] = f"Organization {organization_id}"
    return [(key, value) for key, value in organizations.items()]


def _parse_organization_profile(payload: object, expected_id: str) -> str:
    if not isinstance(payload, dict) or str(payload.get("id", "")) != expected_id:
        raise HTTPException(status_code=502, detail="LinkedIn returned an invalid organization profile.")
    name = payload.get("localizedName")
    if not isinstance(name, str) or not name.strip():
        name = payload.get("vanityName")
    if not isinstance(name, str) or not name.strip():
        name = f"Organization {expected_id}"
    return name.strip()[:160]


def _parse_member_profile(payload: object) -> tuple[str, str]:
    if not isinstance(payload, dict):
        raise HTTPException(status_code=502, detail="LinkedIn returned an invalid member profile.")
    member_id = payload.get("sub")
    name = payload.get("name")
    if not isinstance(member_id, str) or not member_id or not isinstance(name, str) or not name.strip():
        raise HTTPException(status_code=502, detail="LinkedIn did not return a usable member identity.")
    return member_id, name.strip()[:160]


@router.get("/connect")
async def connect_linkedin(
    workspace_id: UUID = Query(...),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    await require_workspace_role(workspace_id, user, db, {"owner"})
    if not settings.linkedin_client_id or not settings.linkedin_client_secret:
        raise HTTPException(status_code=503, detail="LinkedIn app credentials are not configured.")
    if not settings.app_encryption_key:
        raise HTTPException(status_code=503, detail="Secure token encryption is not configured.")
    state = _state_serializer().dumps({"user_id": str(user.id), "workspace_id": str(workspace_id)})
    state_key = _STATE_PREFIX + hashlib.sha256(state.encode("utf-8")).hexdigest()
    try:
        stored = await redis_client.set(state_key, "1", ex=600, nx=True)
    except RedisError as exc:
        raise HTTPException(status_code=503, detail="OAuth state storage is temporarily unavailable.") from exc
    if not stored:
        raise HTTPException(status_code=503, detail="Unable to initialize LinkedIn authorization securely.")
    return {"authorization_url": _build_authorization_url(state)}


@router.get("/callback")
async def linkedin_callback(
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
    db: AsyncSession = Depends(get_db),
) -> RedirectResponse:
    if error:
        raise HTTPException(status_code=400, detail="LinkedIn authorization was not completed.")
    if not code or not state:
        raise HTTPException(status_code=400, detail="Invalid LinkedIn authorization state.")
    try:
        state_data = _state_serializer().loads(state, max_age=600)
        workspace_id = UUID(state_data["workspace_id"])
        state_user_id = UUID(state_data["user_id"])
    except (BadSignature, SignatureExpired, KeyError, ValueError, TypeError):
        raise HTTPException(status_code=400, detail="LinkedIn authorization state is invalid or expired.") from None

    state_key = _STATE_PREFIX + hashlib.sha256(state.encode("utf-8")).hexdigest()
    try:
        consumed = await redis_client.getdel(state_key)
    except RedisError as exc:
        raise HTTPException(status_code=503, detail="OAuth state verification is temporarily unavailable.") from exc
    if consumed != "1":
        raise HTTPException(status_code=400, detail="LinkedIn authorization state is invalid, expired, or already used.")

    user = await db.get(User, state_user_id)
    if user is None or not user.is_active:
        raise HTTPException(status_code=403, detail="The account that started LinkedIn authorization is unavailable.")
    await require_workspace_role(workspace_id, user, db, {"owner"})
    if not settings.linkedin_client_id or not settings.linkedin_client_secret or not settings.linkedin_redirect_uri:
        raise HTTPException(status_code=503, detail="LinkedIn integration is not fully configured.")
    if not settings.app_encryption_key:
        raise HTTPException(status_code=503, detail="Secure token encryption is not configured.")

    timeout = httpx.Timeout(20.0, connect=5.0)
    try:
        async with httpx.AsyncClient(timeout=timeout, follow_redirects=False) as client:
            token_response = await client.post(
                _TOKEN_URL,
                data={
                    "grant_type": "authorization_code",
                    "code": code,
                    "redirect_uri": settings.linkedin_redirect_uri,
                    "client_id": settings.linkedin_client_id,
                    "client_secret": settings.linkedin_client_secret,
                },
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )
            if token_response.is_error:
                raise HTTPException(status_code=502, detail="LinkedIn could not exchange the authorization code.")
            try:
                token_payload = token_response.json()
            except ValueError:
                raise HTTPException(status_code=502, detail="LinkedIn returned an invalid token response.") from None
            access_token, expires_in, refresh_token, scopes = _parse_token_payload(token_payload)
            profile_response = await client.get(
                _USERINFO_URL,
                headers={"Authorization": f"Bearer {access_token}"},
            )
            if profile_response.is_error:
                raise HTTPException(status_code=502, detail="LinkedIn could not verify the authorized member.")
            try:
                profile_payload = profile_response.json()
            except ValueError:
                raise HTTPException(status_code=502, detail="LinkedIn returned an invalid member profile.") from None
            provider_id, account_name = _parse_member_profile(profile_payload)
            organizations: list[tuple[str, str]] = []
            if {"w_organization_social", "rw_organization_admin"}.issubset(scopes):
                acl_response = await client.get(
                    "https://api.linkedin.com/rest/organizationAcls",
                    params={"q": "roleAssignee", "role": "ADMINISTRATOR", "state": "APPROVED"},
                    headers={
                        "Authorization": f"Bearer {access_token}",
                        "LinkedIn-Version": settings.linkedin_api_version,
                        "X-Restli-Protocol-Version": "2.0.0",
                    },
                )
                if not acl_response.is_error:
                    try:
                        acl_payload = acl_response.json()
                    except ValueError:
                        acl_payload = None
                    organizations = _parse_organization_acls(acl_payload)
                    verified_organizations = []
                    for organization_id, fallback_name in organizations:
                        org_response = await client.get(
                            f"https://api.linkedin.com/rest/organizations/{organization_id}",
                            headers={
                                "Authorization": f"Bearer {access_token}",
                                "LinkedIn-Version": settings.linkedin_api_version,
                                "X-Restli-Protocol-Version": "2.0.0",
                            },
                        )
                        if org_response.is_error:
                            continue
                        try:
                            org_payload = org_response.json()
                        except ValueError:
                            continue
                        verified_organizations.append((organization_id, _parse_organization_profile(org_payload, organization_id)))
                    organizations = verified_organizations
    except HTTPException:
        raise
    except httpx.TimeoutException:
        raise HTTPException(status_code=504, detail="LinkedIn did not respond in time. Please retry the connection.") from None
    except httpx.RequestError:
        raise HTTPException(status_code=502, detail="Unable to reach LinkedIn. Please retry the connection.") from None

    now = datetime.now(timezone.utc)
    encrypted_token = encrypt_secret(access_token)
    encrypted_refresh_token = encrypt_secret(refresh_token) if refresh_token else None
    result = await db.execute(
        select(SocialAccount).where(
            SocialAccount.workspace_id == workspace_id,
            SocialAccount.platform == "linkedin",
            SocialAccount.provider_account_id == provider_id,
        )
    )
    account = result.scalar_one_or_none()
    if account is None:
        db.add(SocialAccount(
            workspace_id=workspace_id,
            platform="linkedin",
            provider_account_id=provider_id,
            account_name=account_name,
            access_token_encrypted=encrypted_token,
            refresh_token_encrypted=encrypted_refresh_token,
            token_expires_at=now + timedelta(seconds=expires_in),
            token_type="MEMBER",
            scopes=sorted(scopes),
            status="active",
        ))
    else:
        account.account_name = account_name
        account.access_token_encrypted = encrypted_token
        account.refresh_token_encrypted = encrypted_refresh_token
        account.token_expires_at = now + timedelta(seconds=expires_in)
        account.token_type = "MEMBER"
        account.scopes = sorted(scopes)
        account.status = "active"
        account.last_token_checked_at = None
        account.last_token_check_attempted_at = None
    for organization_id, organization_name in organizations:
        organization_urn = f"urn:li:organization:{organization_id}"
        org_result = await db.execute(
            select(SocialAccount).where(
                SocialAccount.workspace_id == workspace_id,
                SocialAccount.platform == "linkedin",
                SocialAccount.provider_account_id == organization_urn,
            )
        )
        org_account = org_result.scalar_one_or_none()
        if org_account is None:
            db.add(SocialAccount(
                workspace_id=workspace_id,
                platform="linkedin",
                provider_account_id=organization_urn,
                account_name=organization_name,
                access_token_encrypted=encrypted_token,
                refresh_token_encrypted=encrypted_refresh_token,
                token_expires_at=now + timedelta(seconds=expires_in),
                token_type="ORGANIZATION",
                scopes=sorted(scopes),
                status="active",
            ))
        else:
            org_account.account_name = organization_name
            org_account.access_token_encrypted = encrypted_token
            org_account.refresh_token_encrypted = encrypted_refresh_token
            org_account.token_expires_at = now + timedelta(seconds=expires_in)
            org_account.token_type = "ORGANIZATION"
            org_account.scopes = sorted(scopes)
            org_account.status = "active"
            org_account.last_token_checked_at = None
            org_account.last_token_check_attempted_at = None
    await db.commit()
    return RedirectResponse(
        url=settings.frontend_url.rstrip("/") + "/accounts?connected=linkedin",
        status_code=303,
    )
