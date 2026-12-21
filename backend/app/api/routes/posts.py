from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, require_workspace_member
from app.db.models import Post, User
from app.db.session import get_db
from app.schemas.posts import PostCreateRequest, PostResponse, PostUpdateRequest

router = APIRouter(prefix="/workspaces/{workspace_id}/posts", tags=["posts"])


async def get_workspace_post(
    workspace_id: UUID,
    post_id: UUID,
    db: AsyncSession,
) -> Post:
    result = await db.execute(
        select(Post).where(
            Post.id == post_id,
            Post.workspace_id == workspace_id,
        )
    )
    post = result.scalar_one_or_none()
    if post is None:
        raise HTTPException(status_code=404, detail="Post not found")
    return post


@router.get("", response_model=list[PostResponse])
async def list_posts(
    workspace_id: UUID,
    limit: int = Query(default=30, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=100_000),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[PostResponse]:
    await require_workspace_member(workspace_id, user, db)
    result = await db.execute(
        select(Post)
        .where(Post.workspace_id == workspace_id)
        .order_by(Post.updated_at.desc(), Post.id.desc())
        .limit(limit)
        .offset(offset)
    )
    return [PostResponse.model_validate(post) for post in result.scalars().all()]


@router.post("", response_model=PostResponse, status_code=status.HTTP_201_CREATED)
async def create_post(
    workspace_id: UUID,
    payload: PostCreateRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> PostResponse:
    await require_workspace_member(workspace_id, user, db)
    post = Post(
        workspace_id=workspace_id,
        created_by=user.id,
        caption=payload.caption,
        timezone=payload.timezone,
        status="draft",
    )
    db.add(post)
    await db.commit()
    await db.refresh(post)
    return PostResponse.model_validate(post)


@router.get("/{post_id}", response_model=PostResponse)
async def get_post(
    workspace_id: UUID,
    post_id: UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> PostResponse:
    await require_workspace_member(workspace_id, user, db)
    post = await get_workspace_post(workspace_id, post_id, db)
    return PostResponse.model_validate(post)


@router.patch("/{post_id}", response_model=PostResponse)
async def update_post(
    workspace_id: UUID,
    post_id: UUID,
    payload: PostUpdateRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> PostResponse:
    await require_workspace_member(workspace_id, user, db)
    post = await get_workspace_post(workspace_id, post_id, db)
    if post.status != "draft":
        raise HTTPException(status_code=409, detail="Only draft posts can be edited")
    post.caption = payload.caption
    await db.commit()
    await db.refresh(post)
    return PostResponse.model_validate(post)


@router.delete("/{post_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_post(
    workspace_id: UUID,
    post_id: UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Response:
    await require_workspace_member(workspace_id, user, db)
    post = await get_workspace_post(workspace_id, post_id, db)
    if post.status != "draft":
        raise HTTPException(status_code=409, detail="Only draft posts can be deleted")
    await db.delete(post)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
