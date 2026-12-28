"""Facebook Pages OAuth, account discovery and secure token persistence."""

from datetime import datetime, timezone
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

router = APIRouter(prefix="/integrations/facebook", tags=["integrations"])
_STATE_PREFIX = "anithium:oauth:facebook:state:"
_REQUIRED_PERMISSIONS = {"pages_show_list", "pages_read_engagement", "pages_manage_posts", "read_insights"}
_REQUIRED_PAGE_TASKS = {"CREATE_CONTENT", "ANALYZE"}


def _state_serializer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(settings.app_secret_key, salt="facebook-pages-oauth-v1")


def _graph_url(path: str) -> str:
    version = settings.meta_graph_api_version.strip("/")
    return f"https://graph.facebook.com/{version}/{path.lstrip('/')}"


def _build_authorization_url(state: str) -> str:
    params = {
        "client_id": settings.meta_app_id,
        "redirect_uri": settings.meta_facebook_redirect_uri,
        "response_type": "code",
        "scope": ",".join(sorted(_REQUIRED_PERMISSIONS)),
        "state": state,
    }
    return f"https://www.facebook.com/{settings.meta_graph_api_version}/dialog/oauth?{urlencode(params)}"


def _extract_verified_permissions(payload: dict[str, object]) -> set[str]:
    """Return Meta-debugger verified permissions; never trust requested scopes."""
    data = payload.get("data")
    if not isinstance(data, dict) or data.get("is_valid") is not True:
        raise HTTPException(status_code=502, detail="Meta could not verify the Facebook access token.")
    scopes = data.get("scopes")
    if not isinstance(scopes, list):
        raise HTTPException(status_code=502, detail="Meta did not return verified Facebook permissions.")
    return {scope for scope in scopes if isinstance(scope, str) and scope.strip()}


def _next_page_cursor(payload: dict[str, object]) -> str | None:
    """Read Meta's opaque cursor without following provider-supplied URLs."""
    paging = payload.get("paging")
    if not isinstance(paging, dict):
        return None
    cursors = paging.get("cursors")
    if not isinstance(cursors, dict):
        return None
    after = cursors.get("after")
    return after if isinstance(after, str) and after else None


def _eligible_pages(payload: dict[str, object]) -> list[dict[str, str]]:
    """Keep Pages with both publishing and analytics tasks."""
    raw_pages = payload.get("data")
    if not isinstance(raw_pages, list):
        raise HTTPException(status_code=502, detail="Meta returned an invalid Facebook Page list.")

    pages: list[dict[str, str]] = []
    for item in raw_pages:
        if not isinstance(item, dict):
            continue
        page_id = item.get("id")
        name = item.get("name")
        page_token = item.get("access_token")
        tasks = item.get("tasks")
        if not (
            isinstance(page_id, str) and page_id
            and isinstance(name, str) and name
            and isinstance(page_token, str) and page_token
            and isinstance(tasks, list)
        ):
            continue
        normalized_tasks = {task.upper() for task in tasks if isinstance(task, str)}
        if _REQUIRED_PAGE_TASKS.issubset(normalized_tasks):
            pages.append({"id": page_id, "name": name, "access_token": page_token})
    return pages


async def _response_json(response: httpx.Response, operation: str) -> dict[str, object]:
    if response.is_error:
        raise HTTPException(status_code=502, detail=f"Meta {operation} failed.")
    try:
        payload = response.json()
    except ValueError:
        raise HTTPException(status_code=502, detail=f"Meta returned an invalid response during {operation}.") from None
    if not isinstance(payload, dict) or "error" in payload:
        raise HTTPException(status_code=502, detail=f"Meta {operation} failed.")
    return payload


@router.get("/connect")
async def connect_facebook(
    workspace_id: UUID = Query(...),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    await require_workspace_role(workspace_id, user, db, {"owner"})
    if not settings.meta_app_id or not settings.meta_app_secret:
        raise HTTPException(status_code=503, detail="Meta app credentials are not configured.")
    if not settings.app_encryption_key:
        raise HTTPException(status_code=503, detail="Secure token encryption is not configured.")

    state = _state_serializer().dumps({"user_id": str(user.id), "workspace_id": str(workspace_id)})
    state_key = _STATE_PREFIX + hashlib.sha256(state.encode("utf-8")).hexdigest()
    try:
        stored = await redis_client.set(state_key, "1", ex=600, nx=True)
    except RedisError as exc:
        raise HTTPException(status_code=503, detail="OAuth state storage is temporarily unavailable.") from exc
    if not stored:
        raise HTTPException(status_code=503, detail="Unable to initialize Facebook authorization securely.")
    return {"authorization_url": _build_authorization_url(state)}


@router.get("/callback")
async def facebook_callback(
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
    db: AsyncSession = Depends(get_db),
) -> RedirectResponse:
    if error:
        raise HTTPException(status_code=400, detail="Facebook authorization was not completed.")
    if not code or not state:
        raise HTTPException(status_code=400, detail="Invalid Facebook authorization state.")

    try:
        state_data = _state_serializer().loads(state, max_age=600)
        workspace_id = UUID(state_data["workspace_id"])
        state_user_id = UUID(state_data["user_id"])
    except (BadSignature, SignatureExpired, KeyError, ValueError, TypeError):
        raise HTTPException(status_code=400, detail="Facebook authorization state is invalid or expired.") from None

    state_key = _STATE_PREFIX + hashlib.sha256(state.encode("utf-8")).hexdigest()
    try:
        consumed = await redis_client.getdel(state_key)
    except RedisError as exc:
        raise HTTPException(status_code=503, detail="OAuth state verification is temporarily unavailable.") from exc
    if consumed != "1":
        raise HTTPException(status_code=400, detail="Facebook authorization state is invalid, expired, or already used.")

    user = await db.get(User, state_user_id)
    if user is None or not user.is_active:
        raise HTTPException(status_code=403, detail="The account that started Facebook authorization is unavailable.")
    await require_workspace_role(workspace_id, user, db, {"owner"})

    if not settings.meta_app_id or not settings.meta_app_secret or not settings.app_encryption_key:
        raise HTTPException(status_code=503, detail="Facebook integration is not fully configured.")

    timeout = httpx.Timeout(20.0, connect=5.0)
    try:
        async with httpx.AsyncClient(timeout=timeout, follow_redirects=False) as client:
            token_response = await client.get(
                _graph_url("/oauth/access_token"),
                params={
                    "client_id": settings.meta_app_id,
                    "client_secret": settings.meta_app_secret,
                    "redirect_uri": settings.meta_facebook_redirect_uri,
                    "code": code,
                },
            )
            token_data = await _response_json(token_response, "authorization code exchange")
            user_token = token_data.get("access_token")
            if not isinstance(user_token, str) or not user_token:
                raise HTTPException(status_code=502, detail="Meta did not return a valid Facebook access token.")

            app_token = f"{settings.meta_app_id}|{settings.meta_app_secret}"
            debug_response = await client.get(
                _graph_url("/debug_token"),
                params={"input_token": user_token, "access_token": app_token},
            )
            debug_data = await _response_json(debug_response, "permission verification")
            granted = _extract_verified_permissions(debug_data)
            missing = _REQUIRED_PERMISSIONS - granted
            if missing:
                raise HTTPException(
                    status_code=403,
                    detail="Facebook authorization is missing required permissions: " + ", ".join(sorted(missing)),
                )

            pages: list[dict[str, str]] = []
            after: str | None = None
            # Follow Meta cursor pagination using the fixed Graph endpoint. Do
            # not follow paging.next URLs supplied by the provider.
            for _ in range(20):
                page_params: dict[str, str | int] = {
                    "fields": "id,name,access_token,tasks",
                    "limit": 100,
                    "access_token": user_token,
                }
                if after:
                    page_params["after"] = after
                pages_response = await client.get(
                    _graph_url("/me/accounts"),
                    params=page_params,
                )
                pages_data = await _response_json(pages_response, "Page discovery")
                pages.extend(_eligible_pages(pages_data))
                next_cursor = _next_page_cursor(pages_data)
                if not next_cursor or next_cursor == after:
                    break
                after = next_cursor
    except httpx.TimeoutException:
        raise HTTPException(status_code=504, detail="Meta did not respond in time. Please retry Facebook connection.") from None
    except httpx.RequestError:
        raise HTTPException(status_code=502, detail="Unable to reach Meta. Please retry Facebook connection.") from None

    # De-duplicate by provider ID in case Meta repeats an item across pages.
    pages = list({page["id"]: page for page in pages}.values())
    if not pages:
        raise HTTPException(
            status_code=422,
            detail="No Facebook Pages with both content-creation and analytics access were found for this account.",
        )

    now = datetime.now(timezone.utc)
    for page in pages:
        result = await db.execute(
            select(SocialAccount)
            .where(
                SocialAccount.workspace_id == workspace_id,
                SocialAccount.platform == "facebook",
                SocialAccount.provider_account_id == page["id"],
            )
            .with_for_update()
        )
        account = result.scalar_one_or_none()
        encrypted_page_token = encrypt_secret(page["access_token"])
        if account is None:
            account = SocialAccount(
                workspace_id=workspace_id,
                platform="facebook",
                provider_account_id=page["id"],
                account_name=page["name"],
                access_token_encrypted=encrypted_page_token,
                token_expires_at=None,
                token_type="PAGE",
                last_token_checked_at=now,
                scopes=sorted(granted),
                status="active",
            )
            db.add(account)
        else:
            account.account_name = page["name"]
            account.access_token_encrypted = encrypted_page_token
            account.refresh_token_encrypted = None
            account.token_type = "PAGE"
            account.last_token_checked_at = now
            account.scopes = sorted(granted)
            account.status = "active"

    await db.commit()
    return RedirectResponse(
        url=settings.frontend_url.rstrip("/") + "/accounts?connected=facebook",
        status_code=303,
    )
