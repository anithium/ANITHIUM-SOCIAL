from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, require_workspace_member
from app.db.models import Notification, User
from app.db.session import get_db

router = APIRouter(prefix="/workspaces/{workspace_id}/notifications", tags=["notifications"])


def serialize_notification(item: Notification) -> dict[str, object]:
    return {
        "id": str(item.id),
        "event_type": item.event_type,
        "title": item.title,
        "message": item.message,
        "post_id": str(item.post_id) if item.post_id else None,
        "read_at": item.read_at.isoformat() if item.read_at else None,
        "created_at": item.created_at.isoformat(),
    }


@router.get("")
async def list_notifications(
    workspace_id: UUID,
    limit: int = Query(default=30, ge=1, le=100),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    await require_workspace_member(workspace_id, user, db)
    result = await db.execute(
        select(Notification)
        .where(Notification.workspace_id == workspace_id, Notification.user_id == user.id)
        .order_by(Notification.created_at.desc(), Notification.id.desc())
        .limit(limit)
    )
    items = result.scalars().all()
    unread_result = await db.execute(
        select(Notification.id).where(
            Notification.workspace_id == workspace_id,
            Notification.user_id == user.id,
            Notification.read_at.is_(None),
        )
    )
    unread_count = len(unread_result.scalars().all())
    return {"items": [serialize_notification(item) for item in items], "unread_count": unread_count}


@router.post("/{notification_id}/read")
async def mark_notification_read(
    workspace_id: UUID,
    notification_id: UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    await require_workspace_member(workspace_id, user, db)
    result = await db.execute(
        select(Notification).where(
            Notification.id == notification_id,
            Notification.workspace_id == workspace_id,
            Notification.user_id == user.id,
        )
    )
    item = result.scalar_one_or_none()
    if item is None:
        raise HTTPException(status_code=404, detail="Notification not found")
    if item.read_at is None:
        item.read_at = datetime.now(timezone.utc)
        await db.commit()
    return {"status": "read", "notification_id": str(item.id)}


@router.post("/read-all")
async def mark_all_notifications_read(
    workspace_id: UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, int]:
    await require_workspace_member(workspace_id, user, db)
    result = await db.execute(
        update(Notification)
        .where(
            Notification.workspace_id == workspace_id,
            Notification.user_id == user.id,
            Notification.read_at.is_(None),
        )
        .values(read_at=datetime.now(timezone.utc))
    )
    await db.commit()
    return {"updated": result.rowcount or 0}
