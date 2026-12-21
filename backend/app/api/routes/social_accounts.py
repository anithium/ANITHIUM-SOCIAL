from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, require_workspace_member
from app.db.models import SocialAccount, User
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
            "scopes": account.scopes,
            "created_at": account.created_at,
            "updated_at": account.updated_at,
        }
        for account in result.scalars().all()
    ]
