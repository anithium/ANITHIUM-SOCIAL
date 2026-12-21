from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, require_workspace_member
from app.db.models import MediaAsset, Post, PostMedia, User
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


class PostMediaAttachRequest(BaseModel):
    media_asset_id: UUID
    position: int = Field(default=0, ge=0, le=100)


def serialize_post_media(workspace_id: UUID, link: PostMedia, asset: MediaAsset) -> dict[str, object]:
    return {
        "id": link.id,
        "media_asset_id": asset.id,
        "original_filename": asset.original_filename,
        "content_type": asset.content_type,
        "size_bytes": asset.size_bytes,
        "position": link.position,
        "content_url": f"/api/v1/workspaces/{workspace_id}/media/{asset.id}/content",
    }


@router.get("/{post_id}/media")
async def list_post_media(
    workspace_id: UUID,
    post_id: UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, object]]:
    await require_workspace_member(workspace_id, user, db)
    await get_workspace_post(workspace_id, post_id, db)
    result = await db.execute(
        select(PostMedia, MediaAsset)
        .join(MediaAsset, MediaAsset.id == PostMedia.media_asset_id)
        .where(PostMedia.post_id == post_id, MediaAsset.workspace_id == workspace_id)
        .order_by(PostMedia.position.asc(), PostMedia.created_at.asc())
    )
    return [serialize_post_media(workspace_id, link, asset) for link, asset in result.all()]


@router.post("/{post_id}/media", status_code=status.HTTP_201_CREATED)
async def attach_post_media(
    workspace_id: UUID,
    post_id: UUID,
    payload: PostMediaAttachRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    await require_workspace_member(workspace_id, user, db)
    post = await get_workspace_post(workspace_id, post_id, db)
    if post.status != "draft":
        raise HTTPException(status_code=409, detail="Only draft posts can be edited")
    result = await db.execute(
        select(MediaAsset).where(
            MediaAsset.id == payload.media_asset_id,
            MediaAsset.workspace_id == workspace_id,
        )
    )
    asset = result.scalar_one_or_none()
    if asset is None:
        raise HTTPException(status_code=404, detail="Media file not found in this workspace")
    existing = await db.execute(
        select(PostMedia).where(
            PostMedia.post_id == post_id,
            PostMedia.media_asset_id == asset.id,
        )
    )
    link = existing.scalar_one_or_none()
    if link is None:
        link = PostMedia(post_id=post_id, media_asset_id=asset.id, position=payload.position)
        db.add(link)
    else:
        link.position = payload.position
    await db.commit()
    await db.refresh(link)
    return serialize_post_media(workspace_id, link, asset)


@router.delete("/{post_id}/media/{asset_id}", status_code=status.HTTP_204_NO_CONTENT)
async def detach_post_media(
    workspace_id: UUID,
    post_id: UUID,
    asset_id: UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Response:
    await require_workspace_member(workspace_id, user, db)
    post = await get_workspace_post(workspace_id, post_id, db)
    if post.status != "draft":
        raise HTTPException(status_code=409, detail="Only draft posts can be edited")
    result = await db.execute(
        select(PostMedia).where(
            PostMedia.post_id == post_id,
            PostMedia.media_asset_id == asset_id,
        )
    )
    link = result.scalar_one_or_none()
    if link is None:
        raise HTTPException(status_code=404, detail="Post attachment not found")
    await db.delete(link)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
