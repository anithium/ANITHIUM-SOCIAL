from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, require_workspace_member
from app.db.models import ActivityLog, User
from app.db.session import get_db

router = APIRouter(prefix="/workspaces/{workspace_id}/activity", tags=["activity"])


@router.get("")
async def list_activity(
    workspace_id: UUID,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=100_000),
    action: str | None = Query(default=None, min_length=2, max_length=80),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    await require_workspace_member(workspace_id, user, db)
    query = select(ActivityLog, User).outerjoin(User, User.id == ActivityLog.actor_id).where(
        ActivityLog.workspace_id == workspace_id
    )
    if action:
        query = query.where(ActivityLog.action == action)
    result = await db.execute(
        query.order_by(ActivityLog.created_at.desc(), ActivityLog.id.desc()).limit(limit).offset(offset)
    )
    items = [
        {
            "id": str(item.id),
            "action": item.action,
            "entity_type": item.entity_type,
            "entity_id": item.entity_id,
            "summary": item.summary,
            "details": item.details,
            "actor": {"id": str(item.actor_id), "email": actor.email, "full_name": actor.full_name}
                if actor and item.actor_id else None,
            "created_at": item.created_at.isoformat(),
        }
        for item, actor in result.all()
    ]
    return {"items": items, "limit": limit, "offset": offset}
