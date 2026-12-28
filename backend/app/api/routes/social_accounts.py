from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Depends
from fastapi import HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, require_workspace_member
from app.db.models import PostVariant, PublishingJob, SocialAccount, User
from app.db.session import get_db

router = APIRouter(prefix="/workspaces/{workspace_id}/social-accounts", tags=["social accounts"])


@router.get("")
async def list_social_accounts(
    workspace_id: UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, object]]:
    await require_workspace_member(workspace_id, user, db)
    result = await db.execute(
        select(SocialAccount)
        .where(SocialAccount.workspace_id == workspace_id)
        .order_by(SocialAccount.platform.asc(), SocialAccount.account_name.asc())
    )
    return [
        {
            "id": account.id,
            "workspace_id": account.workspace_id,
            "platform": account.platform,
            "account_name": account.account_name,
            "status": account.status,
            "token_expires_at": account.token_expires_at,
            "token_data_access_expires_at": account.token_data_access_expires_at,
            "token_type": account.token_type,
            "last_token_checked_at": account.last_token_checked_at,
            "scopes": account.scopes,
            "created_at": account.created_at,
            "updated_at": account.updated_at,
        }
        for account in result.scalars().all()
    ]



@router.delete("/{account_id}", status_code=status.HTTP_204_NO_CONTENT)
async def disconnect_social_account(
    workspace_id: UUID,
    account_id: UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Response:
    """Disconnect an account without deleting its publishing history."""
    membership = await require_workspace_member(workspace_id, user, db)
    if membership.role != "owner":
        raise HTTPException(status_code=403, detail="Only workspace owners can disconnect social accounts")

    result = await db.execute(
        select(SocialAccount).where(
            SocialAccount.id == account_id,
            SocialAccount.workspace_id == workspace_id,
        )
    )
    account = result.scalar_one_or_none()
    if account is None:
        raise HTTPException(status_code=404, detail="Social account not found")

    active_jobs = await db.execute(
        select(PublishingJob.id)
        .join(PostVariant, PostVariant.id == PublishingJob.post_variant_id)
        .where(
            PostVariant.social_account_id == account.id,
            PublishingJob.status.in_({"scheduled", "processing"}),
        )
        .limit(1)
    )
    if active_jobs.scalar_one_or_none() is not None:
        raise HTTPException(
            status_code=409,
            detail="Cancel or finish scheduled publishing jobs before disconnecting this account.",
        )

    account.status = "disconnected"
    account.access_token_encrypted = ""
    account.refresh_token_encrypted = None
    account.token_expires_at = None
    account.token_data_access_expires_at = None
    account.token_type = None
    account.last_token_checked_at = None
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
