import asyncio
from datetime import datetime, timezone
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, require_workspace_member, require_workspace_role
from app.db.models import ActivityLog, MediaAsset, Notification, Post, PostMedia, PostVariant, PublishingJob, SocialAccount, User, Workspace
from app.db.session import get_db
from app.core.config import settings
from app.core.security import decrypt_secret
from app.api.routes.media import create_public_media_url, storage_path
from app.schemas.posts import PostCreateRequest, PostResponse, PostUpdateRequest
from app.services.facebook_publishing import publish_facebook_page_post
from app.services.x_publishing import publish_x_text_post, upload_x_image, upload_x_video, validate_x_media, validate_x_text
from app.services.linkedin_publishing import (
    publish_linkedin_member_image_post,
    publish_linkedin_member_text_post,
    publish_linkedin_member_video_post,
    upload_linkedin_member_image,
    upload_linkedin_member_video,
)

router = APIRouter(prefix="/workspaces/{workspace_id}/posts", tags=["posts"])


def instagram_container_processing_error(status_data: dict[str, object]) -> HTTPException:
    """Return a definite client-side failure when Meta says a Reel container failed."""
    container_status = str(status_data.get("status_code") or "ERROR").upper()
    provider_message = str(status_data.get("status") or "Instagram could not process this video.")
    # Meta has explicitly marked this container unusable. This is not an
    # ambiguous publish outcome because media_publish has not been called.
    return HTTPException(
        status_code=422,
        detail=(
            f"Instagram Reel processing failed ({container_status}). "
            f"Meta reported: {provider_message[:1000]}"
        ),
    )


async def _meta_response_json(response: httpx.Response, operation: str) -> dict[str, object]:
    if response.status_code == 429:
        retry_after = response.headers.get("Retry-After")
        raise HTTPException(
            status_code=429,
            detail=f"Meta rate limit reached during {operation}. The request was rejected; it can be retried safely.",
            headers={"Retry-After": retry_after} if retry_after else None,
        )

    try:
        payload = response.json()
    except ValueError:
        if response.is_error:
            raise HTTPException(
                status_code=502,
                detail=f"Meta {operation} failed with HTTP {response.status_code} and returned a non-JSON response.",
            ) from None
        raise HTTPException(
            status_code=502,
            detail=f"Meta returned an invalid response during {operation}.",
        ) from None

    if not isinstance(payload, dict):
        raise HTTPException(status_code=502, detail=f"Meta returned an unexpected response during {operation}.")

    error = payload.get("error")
    if response.status_code == 429:
        retry_after = response.headers.get("Retry-After")
        raise HTTPException(
            status_code=429,
            detail=f"Meta rate limit reached during {operation}. The request was rejected; it can be retried safely.",
            headers={"Retry-After": retry_after} if retry_after else None,
        )

    if response.is_error or isinstance(error, dict):
        if isinstance(error, dict):
            code = error.get("code")
            subcode = error.get("error_subcode")
            message = error.get("message")
            error_type = error.get("type")
            details = []
            if error_type:
                details.append(str(error_type)[:100])
            if code is not None:
                details.append(f"code={str(code)[:30]}")
            if subcode is not None:
                details.append(f"subcode={str(subcode)[:30]}")
            if message:
                details.append(str(message)[:1000])
            reason = "; ".join(details) or "Meta returned an unspecified API error"
        else:
            reason = f"HTTP {response.status_code}"
        raise HTTPException(status_code=502, detail=f"Meta {operation} failed: {reason}")
    return payload


async def commit_active_publishing_job(db: AsyncSession) -> None:
    """Commit a schedule/retry transition and translate the DB uniqueness race."""
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(
            status_code=409,
            detail="Another active publishing job already exists for this post. Refresh and try again.",
        ) from None


async def get_workspace_post(
    workspace_id: UUID,
    post_id: UUID,
    db: AsyncSession,
    *,
    for_update: bool = False,
) -> Post:
    statement = select(Post).where(
        Post.id == post_id,
        Post.workspace_id == workspace_id,
    )
    if for_update:
        # Serialize state transitions without making read-only GET requests
        # acquire row locks that can delay edits, approvals, or publishing.
        statement = statement.with_for_update()
    result = await db.execute(statement)
    post = result.scalar_one_or_none()
    if post is None:
        raise HTTPException(status_code=404, detail="Post not found")
    return post


class ReviewDecisionRequest(BaseModel):
    comment: str = Field(default="", max_length=500)


def validate_instagram_caption(caption: str) -> str:
    """Reject Instagram captions above the provider's 2,200-character limit."""
    if len(caption) > 2200:
        raise HTTPException(status_code=422, detail="Instagram captions cannot exceed 2,200 characters.")
    return caption


def post_approval_allows_publish(required: bool, approval_status: str) -> bool:
    """Return whether workspace policy and the current review state allow publishing."""
    if approval_status in {"pending", "rejected"}:
        return False
    return not required or approval_status == "approved"


def invalidate_post_approval(post: Post) -> bool:
    """Clear any review decision when draft content or publishing targets change."""
    if post.approval_status == "not_required":
        return False
    post.approval_status = "not_required"
    post.submitted_at = None
    post.reviewed_by = None
    post.reviewed_at = None
    post.review_comment = None
    return True


async def claim_post_for_publishing(
    workspace_id: UUID, post_id: UUID, db: AsyncSession
) -> bool:
    """Atomically transition one publishable post so only one request can claim it."""
    result = await db.execute(
        update(Post)
        .where(
            Post.id == post_id,
            Post.workspace_id == workspace_id,
            Post.status.in_({"draft", "scheduled"}),
        )
        .values(status="publishing")
        .returning(Post.id)
    )
    return result.scalar_one_or_none() is not None


@router.post("/{post_id}/submit-for-approval")
async def submit_post_for_approval(
    workspace_id: UUID, post_id: UUID,
    user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    await require_workspace_role(workspace_id, user, db, {"owner", "editor"})
    post = await get_workspace_post(workspace_id, post_id, db, for_update=True)
    if post.status != "draft":
        raise HTTPException(status_code=409, detail="Only draft posts can be submitted for approval")
    if post.approval_status == "pending":
        raise HTTPException(status_code=409, detail="This post is already awaiting approval")
    post.approval_status = "pending"
    db.add(ActivityLog(workspace_id=workspace_id, actor_id=user.id, action="post.submitted_for_approval", entity_type="post", entity_id=str(post.id), summary="Submitted a post for approval"))
    post.submitted_at = datetime.now(timezone.utc)
    post.reviewed_by = None
    post.reviewed_at = None
    post.review_comment = None
    db.add(Notification(user_id=post.created_by, workspace_id=workspace_id, post_id=post.id, event_type="approval_pending", title="Post submitted for approval", message="Your post is waiting for a workspace approver."))
    await db.commit()
    return {"status": "pending", "post_id": str(post.id)}


async def decide_post_review(
    workspace_id: UUID, post_id: UUID, user: User, db: AsyncSession,
    approved: bool, comment: str = "",
) -> dict[str, str]:
    membership = await require_workspace_member(workspace_id, user, db)
    if membership.role not in {"owner", "approver"}:
        raise HTTPException(status_code=403, detail="Only workspace owners and approvers can review posts")
    post = await get_workspace_post(workspace_id, post_id, db, for_update=True)
    if post.status != "draft" or post.approval_status != "pending":
        raise HTTPException(status_code=409, detail="Only pending draft submissions can be reviewed")
    post.approval_status = "approved" if approved else "rejected"
    post.reviewed_by = user.id
    post.reviewed_at = datetime.now(timezone.utc)
    post.review_comment = comment.strip() or None
    message = comment.strip() or ("Your post is approved and ready to schedule." if approved else "Your post was rejected. Please review and update it.")
    db.add(ActivityLog(workspace_id=workspace_id, actor_id=user.id, action="post." + post.approval_status, entity_type="post", entity_id=str(post.id), summary="Post " + post.approval_status, details={"comment": comment.strip()}))
    db.add(Notification(user_id=post.created_by, workspace_id=workspace_id, post_id=post.id, event_type=post.approval_status, title="Post approved" if approved else "Post needs changes", message=message[:500]))
    await db.commit()
    return {"status": post.approval_status, "post_id": str(post.id)}


@router.post("/{post_id}/approve")
async def approve_post(
    workspace_id: UUID, post_id: UUID, payload: ReviewDecisionRequest,
    user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    return await decide_post_review(workspace_id, post_id, user, db, True, payload.comment)


@router.post("/{post_id}/reject")
async def reject_post(
    workspace_id: UUID, post_id: UUID, payload: ReviewDecisionRequest,
    user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    return await decide_post_review(workspace_id, post_id, user, db, False, payload.comment)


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
    posts = result.scalars().all()
    if not posts:
        return []

    target_result = await db.execute(
        select(PostVariant, SocialAccount)
        .join(SocialAccount, SocialAccount.id == PostVariant.social_account_id)
        .where(
            PostVariant.post_id.in_([post.id for post in posts]),
            SocialAccount.workspace_id == workspace_id,
        )
        .order_by(PostVariant.created_at.asc(), PostVariant.id.asc())
    )
    targets_by_post: dict[UUID, list[dict[str, object]]] = {}
    for variant, account in target_result.all():
        targets_by_post.setdefault(variant.post_id, []).append({
            "social_account_id": account.id,
            "platform": account.platform,
            "account_name": account.account_name,
        })

    return [
        PostResponse.model_validate(post).model_copy(
            update={"targets": targets_by_post.get(post.id, [])}
        )
        for post in posts
    ]


@router.post("", response_model=PostResponse, status_code=status.HTTP_201_CREATED)
async def create_post(
    workspace_id: UUID,
    payload: PostCreateRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> PostResponse:
    await require_workspace_role(workspace_id, user, db, {"owner", "editor"})
    post = Post(
        workspace_id=workspace_id,
        created_by=user.id,
        caption=payload.caption,
        timezone=payload.timezone,
        status="draft",
    )
    db.add(post)
    await db.flush()
    db.add(ActivityLog(workspace_id=workspace_id, actor_id=user.id, action="post.created", entity_type="post", entity_id=str(post.id), summary="Created a draft post"))
    await db.commit()
    await db.refresh(post)
    return PostResponse.model_validate(post)


@router.get("/publishing-history")
async def list_publishing_history(
    workspace_id: UUID,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=100_000),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, object]]:
    """Return workspace-scoped publishing job history without exposing provider credentials."""
    await require_workspace_member(workspace_id, user, db)
    result = await db.execute(
        select(PublishingJob, PostVariant, Post, SocialAccount)
        .join(PostVariant, PostVariant.id == PublishingJob.post_variant_id)
        .join(Post, Post.id == PostVariant.post_id)
        .join(SocialAccount, SocialAccount.id == PostVariant.social_account_id)
        .where(Post.workspace_id == workspace_id)
        .order_by(PublishingJob.created_at.desc(), PublishingJob.id.desc())
        .limit(limit)
        .offset(offset)
    )
    return [
        {
            "id": str(job.id),
            "post_id": str(post.id),
            "caption": variant.caption or post.caption,
            "platform": account.platform,
            "account_name": account.account_name,
            "status": job.status,
            "scheduled_at": job.scheduled_at.isoformat(),
            "attempts": job.attempts,
            "max_attempts": job.max_attempts,
            "provider_post_id": job.provider_post_id,
            "last_error": job.last_error,
            "attempt_history": job.attempt_history or [],
            "started_at": job.started_at.isoformat() if job.started_at else None,
            "finished_at": job.finished_at.isoformat() if job.finished_at else None,
            "created_at": job.created_at.isoformat(),
        }
        for job, variant, post, account in result.all()
    ]

@router.post("/publishing-history/{job_id}/retry")
async def retry_failed_publishing_job(
    workspace_id: UUID,
    job_id: UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    """Queue a definite failed job for one manual retry; unknown outcomes stay blocked."""
    await require_workspace_role(workspace_id, user, db, {"owner", "editor"})
    # Use the same Post -> PublishingJob lock order as post state transitions.
    # This prevents retry from validating stale approval/status while an edit or
    # review operation is changing the post, and avoids lock-order inversions.
    post_lock = await db.execute(
        select(Post.id)
        .join(PostVariant, PostVariant.post_id == Post.id)
        .join(PublishingJob, PublishingJob.post_variant_id == PostVariant.id)
        .where(
            PublishingJob.id == job_id,
            Post.workspace_id == workspace_id,
        )
        .with_for_update(of=Post)
    )
    if post_lock.scalar_one_or_none() is None:
        raise HTTPException(status_code=404, detail="Publishing job not found")

    result = await db.execute(
        select(PublishingJob, PostVariant, Post, SocialAccount)
        .join(PostVariant, PostVariant.id == PublishingJob.post_variant_id)
        .join(Post, Post.id == PostVariant.post_id)
        .join(SocialAccount, SocialAccount.id == PostVariant.social_account_id)
        .where(
            PublishingJob.id == job_id,
            Post.workspace_id == workspace_id,
            SocialAccount.workspace_id == workspace_id,
        )
        .with_for_update(of=PublishingJob)
    )
    row = result.one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Publishing job not found")
    job, variant, post, account = row
    approval_setting = await db.execute(
        select(Workspace.require_post_approval).where(Workspace.id == workspace_id)
    )
    approval_required = bool(approval_setting.scalar_one())
    if not post_approval_allows_publish(approval_required, post.approval_status):
        raise HTTPException(status_code=409, detail="This workspace requires the post to be approved before retrying")
    if job.status != "failed" or post.status != "failed" or variant.status != "failed":
        raise HTTPException(status_code=409, detail="Only confirmed failed jobs can be retried. Unknown publishing outcomes must be checked on the destination platform first.")
    if account.status != "active" or account.platform not in {"instagram", "facebook", "linkedin", "x"}:
        raise HTTPException(status_code=409, detail="Reconnect a supported social account before retrying")
    active_result = await db.execute(
        select(PublishingJob.id).where(
            PublishingJob.post_variant_id == variant.id,
            PublishingJob.id != job.id,
            PublishingJob.status.in_({"scheduled", "processing"}),
        ).limit(1)
    )
    if active_result.scalar_one_or_none() is not None:
        raise HTTPException(status_code=409, detail="Another publishing job is already active for this post")

    retry_at = datetime.now(timezone.utc)
    job.status = "scheduled"
    job.scheduled_at = retry_at
    job.started_at = None
    job.finished_at = None
    job.attempts = 0
    job.last_error = None
    job.provider_post_id = None
    job.max_attempts = max(job.max_attempts, 3)
    post.status = "scheduled"
    post.scheduled_at = retry_at
    variant.status = "scheduled"
    db.add(ActivityLog(workspace_id=workspace_id, actor_id=user.id, action="post.retry_queued", entity_type="post", entity_id=str(post.id), summary="Queued a failed post for manual retry", details={"job_id": str(job.id)}))
    await commit_active_publishing_job(db)
    return {"status": "scheduled", "job_id": str(job.id), "post_id": str(post.id), "scheduled_at": retry_at.isoformat()}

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
    await require_workspace_role(workspace_id, user, db, {"owner", "editor"})
    post = await get_workspace_post(workspace_id, post_id, db, for_update=True)
    if post.status != "draft":
        raise HTTPException(status_code=409, detail="Only draft posts can be edited")
    post.caption = payload.caption
    invalidate_post_approval(post)
    db.add(ActivityLog(workspace_id=workspace_id, actor_id=user.id, action="post.updated", entity_type="post", entity_id=str(post.id), summary="Updated a draft post"))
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
    await require_workspace_role(workspace_id, user, db, {"owner", "editor"})
    post = await get_workspace_post(workspace_id, post_id, db, for_update=True)
    if post.status != "draft":
        raise HTTPException(status_code=409, detail="Only draft posts can be deleted")
    db.add(ActivityLog(workspace_id=workspace_id, actor_id=user.id, action="post.deleted", entity_type="post", entity_id=str(post.id), summary="Deleted a draft post"))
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
    await require_workspace_role(workspace_id, user, db, {"owner", "editor"})
    post = await get_workspace_post(workspace_id, post_id, db, for_update=True)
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
    invalidate_post_approval(post)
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
    await require_workspace_role(workspace_id, user, db, {"owner", "editor"})
    post = await get_workspace_post(workspace_id, post_id, db, for_update=True)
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
    invalidate_post_approval(post)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


class PostVariantCreateRequest(BaseModel):
    social_account_id: UUID
    caption: str = Field(default="", max_length=20_000)


class PostVariantUpdateRequest(BaseModel):
    caption: str = Field(max_length=20_000)


def serialize_post_variant(variant: PostVariant, account: SocialAccount) -> dict[str, object]:
    return {
        "id": variant.id,
        "post_id": variant.post_id,
        "social_account_id": account.id,
        "platform": account.platform,
        "account_name": account.account_name,
        "caption": variant.caption,
        "status": variant.status,
        "created_at": variant.created_at,
        "updated_at": variant.updated_at,
    }


@router.get("/{post_id}/variants")
async def list_post_variants(
    workspace_id: UUID,
    post_id: UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, object]]:
    await require_workspace_member(workspace_id, user, db)
    await get_workspace_post(workspace_id, post_id, db)
    result = await db.execute(
        select(PostVariant, SocialAccount)
        .join(SocialAccount, SocialAccount.id == PostVariant.social_account_id)
        .where(PostVariant.post_id == post_id, SocialAccount.workspace_id == workspace_id)
        .order_by(PostVariant.created_at.asc())
    )
    return [serialize_post_variant(variant, account) for variant, account in result.all()]


@router.post("/{post_id}/variants", status_code=status.HTTP_201_CREATED)
async def create_post_variant(
    workspace_id: UUID,
    post_id: UUID,
    payload: PostVariantCreateRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    await require_workspace_role(workspace_id, user, db, {"owner", "editor"})
    post = await get_workspace_post(workspace_id, post_id, db, for_update=True)
    if post.status != "draft":
        raise HTTPException(status_code=409, detail="Only draft posts can be edited")
    result = await db.execute(
        select(SocialAccount).where(
            SocialAccount.id == payload.social_account_id,
            SocialAccount.workspace_id == workspace_id,
            SocialAccount.status == "active",
        )
    )
    account = result.scalar_one_or_none()
    if account is None:
        raise HTTPException(status_code=404, detail="Active social account not found in this workspace")
    existing = await db.execute(
        select(PostVariant).where(
            PostVariant.post_id == post_id,
            PostVariant.social_account_id == account.id,
        )
    )
    variant = existing.scalar_one_or_none()
    if variant is not None:
        raise HTTPException(status_code=409, detail="A variant for this social account already exists")
    invalidate_post_approval(post)
    variant = PostVariant(
        post_id=post_id,
        social_account_id=account.id,
        caption=payload.caption,
        status="draft",
    )
    db.add(variant)
    await db.commit()
    await db.refresh(variant)
    return serialize_post_variant(variant, account)


@router.patch("/{post_id}/variants/{variant_id}")
async def update_post_variant(
    workspace_id: UUID,
    post_id: UUID,
    variant_id: UUID,
    payload: PostVariantUpdateRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    await require_workspace_role(workspace_id, user, db, {"owner", "editor"})
    post = await get_workspace_post(workspace_id, post_id, db, for_update=True)
    if post.status != "draft":
        raise HTTPException(status_code=409, detail="Only draft posts can be edited")
    result = await db.execute(
        select(PostVariant, SocialAccount)
        .join(SocialAccount, SocialAccount.id == PostVariant.social_account_id)
        .where(
            PostVariant.id == variant_id,
            PostVariant.post_id == post_id,
            SocialAccount.workspace_id == workspace_id,
        )
    )
    row = result.one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Post variant not found")
    variant, account = row
    variant.caption = payload.caption
    invalidate_post_approval(post)
    await db.commit()
    await db.refresh(variant)
    return serialize_post_variant(variant, account)


@router.delete("/{post_id}/variants/{variant_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_post_variant(
    workspace_id: UUID,
    post_id: UUID,
    variant_id: UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Response:
    await require_workspace_role(workspace_id, user, db, {"owner", "editor"})
    post = await get_workspace_post(workspace_id, post_id, db, for_update=True)
    if post.status != "draft":
        raise HTTPException(status_code=409, detail="Only draft posts can be edited")
    result = await db.execute(
        select(PostVariant)
        .join(SocialAccount, SocialAccount.id == PostVariant.social_account_id)
        .where(
            PostVariant.id == variant_id,
            PostVariant.post_id == post_id,
            SocialAccount.workspace_id == workspace_id,
        )
    )
    variant = result.scalar_one_or_none()
    if variant is None:
        raise HTTPException(status_code=404, detail="Post variant not found")
    await db.delete(variant)
    invalidate_post_approval(post)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{post_id}/publish")
async def publish_post_now(
    workspace_id: UUID,
    post_id: UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    """Publish one supported post to a connected social account."""
    await require_workspace_role(workspace_id, user, db, {"owner", "editor"})
    post = await get_workspace_post(workspace_id, post_id, db, for_update=True)
    if post.status not in {"draft", "scheduled"}:
        raise HTTPException(status_code=409, detail="Only draft or scheduled posts can be published")
    approval_setting = await db.execute(
        select(Workspace.require_post_approval).where(Workspace.id == workspace_id)
    )
    approval_required = bool(approval_setting.scalar_one())
    if not post_approval_allows_publish(approval_required, post.approval_status):
        raise HTTPException(status_code=409, detail="This workspace requires the post to be approved before publishing")

    variants_result = await db.execute(
        select(PostVariant, SocialAccount)
        .join(SocialAccount, SocialAccount.id == PostVariant.social_account_id)
        .where(
            PostVariant.post_id == post_id,
            SocialAccount.workspace_id == workspace_id,
            SocialAccount.status == "active",
        )
    )
    targets = variants_result.all()
    if len(targets) != 1:
        raise HTTPException(
            status_code=422,
            detail="Add exactly one active social account variant before publishing.",
        )
    variant, account = targets[0]
    if account.platform not in {"instagram", "facebook", "linkedin", "x"}:
        raise HTTPException(status_code=422, detail="This platform is not yet supported by the publishing engine.")
    if account.platform == "x" and not settings.x_publishing_enabled:
        raise HTTPException(status_code=503, detail="X publishing is disabled. Enable it only after configuring API credits and reviewing usage costs.")

    media_result = await db.execute(
        select(PostMedia, MediaAsset)
        .join(MediaAsset, MediaAsset.id == PostMedia.media_asset_id)
        .where(
            PostMedia.post_id == post_id,
            MediaAsset.workspace_id == workspace_id,
        )
        .order_by(PostMedia.position.asc(), PostMedia.created_at.asc())
    )
    media_items = media_result.all()
    if account.platform == "instagram":
        validate_instagram_caption(variant.caption or post.caption)
        if len(media_items) != 1:
            raise HTTPException(status_code=422, detail="Instagram publishing requires exactly one image or video.")
        _, asset = media_items[0]
        if asset.content_type not in {"image/jpeg", "video/mp4"}:
            raise HTTPException(status_code=422, detail="Instagram supports JPEG images and MP4 videos (Reels).")
    elif account.platform == "facebook":
        if len(media_items) > 1:
            raise HTTPException(status_code=422, detail="Facebook Page publishing currently supports one media asset per post.")
        asset = media_items[0][1] if media_items else None
        if asset and asset.content_type not in {"image/jpeg", "image/png", "video/mp4"}:
            raise HTTPException(status_code=422, detail="Facebook Pages support JPEG/PNG images, MP4 videos, or text-only posts.")
    elif account.platform == "x":
        x_assets = [item[1] for item in media_items]
        validate_x_media([(item.content_type, item.size_bytes) for item in x_assets])
        asset = x_assets[0] if x_assets else None
        if account.token_type != "USER" or not {"tweet.write", "media"}.issubset(set(account.scopes or [])):
            raise HTTPException(status_code=409, detail="Reconnect X and grant Post and Media permissions before publishing.")
        validate_x_text(variant.caption or post.caption, allow_url_posts=settings.x_allow_url_posts, allow_empty=bool(x_assets))
    else:
        if len(media_items) > 1:
            raise HTTPException(status_code=422, detail="LinkedIn member posts support at most one media asset.")
        asset = media_items[0][1] if media_items else None
        if asset is not None and asset.content_type not in {"image/jpeg", "image/png", "image/gif", "video/mp4"}:
            raise HTTPException(status_code=422, detail="LinkedIn member posts support JPEG/PNG/GIF images or MP4 videos.")
        if asset is not None and asset.content_type.startswith("image/") and asset.size_bytes > 20 * 1024 * 1024:
            raise HTTPException(status_code=413, detail="LinkedIn images must be 20 MiB or smaller.")
        if asset is not None and asset.content_type == "video/mp4" and not 75 * 1024 <= asset.size_bytes <= 500 * 1024 * 1024:
            raise HTTPException(status_code=413, detail="LinkedIn MP4 videos must be between 75 KiB and 500 MiB.")
        if account.token_type not in {"MEMBER", "ORGANIZATION"}:
            raise HTTPException(status_code=409, detail="Reconnect LinkedIn to restore the publishing account.")
        required_linkedin_scope = "w_organization_social" if account.token_type == "ORGANIZATION" else "w_member_social"
        if required_linkedin_scope not in (account.scopes or []):
            raise HTTPException(status_code=409, detail="Reconnect LinkedIn and grant the required publishing permission.")
        if not (variant.caption or post.caption).strip():
            raise HTTPException(status_code=422, detail="A LinkedIn post needs text.")
        if len(variant.caption or post.caption) > 3000:
            raise HTTPException(status_code=422, detail="LinkedIn text posts cannot exceed 3,000 characters.")

    if asset is not None and account.platform in {"instagram", "facebook"} and not settings.public_api_base_url.startswith("https://"):
        raise HTTPException(status_code=503, detail="Public HTTPS media delivery is not configured.")

    try:
        access_token = decrypt_secret(account.access_token_encrypted)
    except (ValueError, RuntimeError):
        raise HTTPException(status_code=503, detail="The connected social account credential cannot be read. Reconnect the account.") from None

    # Atomically claim the post. A conditional UPDATE is the concurrency
    # boundary: only one manual request/worker can move draft or scheduled
    # into publishing, even if both loaded the post before either committed.
    if not await claim_post_for_publishing(workspace_id, post_id, db):
        await db.rollback()
        raise HTTPException(
            status_code=409,
            detail="This post is already being published or is no longer publishable.",
        )
    post.status = "publishing"
    variant.status = "publishing"
    await db.commit()

    media_url = (
        create_public_media_url(workspace_id, asset.id)
        if asset is not None and account.platform in {"instagram", "facebook"}
        else None
    )
    base = f"https://graph.facebook.com/{settings.meta_graph_api_version}"
    timeout = httpx.Timeout(60.0, connect=10.0)
    try:
        async with httpx.AsyncClient(timeout=timeout, follow_redirects=False) as client:
            if account.platform == "facebook":
                provider_post_id = await publish_facebook_page_post(
                    client,
                    graph_base_url=base,
                    page_id=account.provider_account_id,
                    access_token=access_token,
                    caption=variant.caption or post.caption,
                    media_url=media_url,
                    media_content_type=asset.content_type if asset is not None else None,
                )
            elif account.platform == "x":
                x_media_ids = []
                if x_assets and x_assets[0].content_type == "video/mp4":
                    video_asset = x_assets[0]
                    x_media_ids.append(await upload_x_video(
                        client,
                        access_token=access_token,
                        file_path=storage_path(video_asset.storage_key),
                        total_bytes=video_asset.size_bytes,
                    ))
                else:
                    for image_asset in x_assets:
                        x_media_ids.append(await upload_x_image(
                            client,
                            access_token=access_token,
                            file_path=storage_path(image_asset.storage_key),
                            content_type=image_asset.content_type,
                        ))
                provider_post_id = await publish_x_text_post(
                    client,
                    access_token=access_token,
                    text=variant.caption or post.caption,
                    allow_url_posts=settings.x_allow_url_posts,
                    media_ids=x_media_ids,
                )
            elif account.platform == "linkedin":
                commentary = variant.caption or post.caption
                if asset is None:
                    provider_post_id = await publish_linkedin_member_text_post(
                        client,
                        access_token=access_token,
                        member_id=account.provider_account_id.rsplit(":", 1)[-1],
                        organization=account.token_type == "ORGANIZATION",
                        commentary=commentary,
                        api_version=settings.linkedin_api_version,
                    )
                elif asset.content_type == "video/mp4":
                    video_bytes = await asyncio.to_thread(storage_path(asset.storage_key).read_bytes)
                    video_urn = await upload_linkedin_member_video(
                        client,
                        access_token=access_token,
                        member_id=account.provider_account_id.rsplit(":", 1)[-1],
                        organization=account.token_type == "ORGANIZATION",
                        video_bytes=video_bytes,
                        api_version=settings.linkedin_api_version,
                    )
                    provider_post_id = await publish_linkedin_member_video_post(
                        client,
                        access_token=access_token,
                        member_id=account.provider_account_id.rsplit(":", 1)[-1],
                        organization=account.token_type == "ORGANIZATION",
                        commentary=commentary,
                        video_urn=video_urn,
                        api_version=settings.linkedin_api_version,
                    )
                else:
                    image_bytes = await asyncio.to_thread(storage_path(asset.storage_key).read_bytes)
                    image_urn = await upload_linkedin_member_image(
                        client,
                        access_token=access_token,
                        member_id=account.provider_account_id.rsplit(":", 1)[-1],
                        organization=account.token_type == "ORGANIZATION",
                        image_bytes=image_bytes,
                        content_type=asset.content_type,
                        api_version=settings.linkedin_api_version,
                    )
                    provider_post_id = await publish_linkedin_member_image_post(
                        client,
                        access_token=access_token,
                        member_id=account.provider_account_id.rsplit(":", 1)[-1],
                        organization=account.token_type == "ORGANIZATION",
                        commentary=commentary,
                        image_urn=image_urn,
                        image_title=asset.original_filename,
                        api_version=settings.linkedin_api_version,
                    )
            else:
                if asset.content_type == "image/jpeg":
                    container_response = await client.post(
                        f"{base}/{account.provider_account_id}/media",
                        data={
                            "image_url": media_url,
                            "caption": variant.caption or post.caption,
                            "access_token": access_token,
                        },
                    )
                else:
                    container_response = await client.post(
                        f"{base}/{account.provider_account_id}/media",
                        data={
                            "media_type": "REELS",
                            "video_url": media_url,
                            "caption": variant.caption or post.caption,
                            "share_to_feed": "true",
                            "access_token": access_token,
                        },
                    )
                container_data = await _meta_response_json(container_response, "media container creation")
                creation_id = container_data.get("id")
                if not isinstance(creation_id, str) or not creation_id:
                    raise HTTPException(status_code=502, detail="Meta did not return a media container ID.")
    
                if asset.content_type == "video/mp4":
                    container_status = "IN_PROGRESS"
                    # Check immediately, then poll at a bounded interval. The
                    # previous implementation waited a full minute before the
                    # first check, which made failed uploads unnecessarily slow.
                    for attempt in range(30):
                        if attempt:
                            await asyncio.sleep(10)
                        status_response = await client.get(
                            f"{base}/{creation_id}",
                            params={"fields": "status_code,status", "access_token": access_token},
                        )
                        status_data = await _meta_response_json(status_response, "Reel processing status")
                        container_status = str(status_data.get("status_code") or "").upper()
                        if container_status == "FINISHED":
                            break
                        if container_status in {"ERROR", "EXPIRED"}:
                            raise instagram_container_processing_error(status_data)
                        if container_status == "PUBLISHED":
                            post.status = "unknown"
                            variant.status = "unknown"
                            await db.commit()
                            raise HTTPException(
                                status_code=504,
                                detail="Instagram reports this Reel container as published, but Anithium has no confirmed media ID. Check the destination account before retrying.",
                            )
                        if container_status not in {"IN_PROGRESS", "PENDING", ""}:
                            raise HTTPException(
                                status_code=502,
                                detail=f"Instagram returned an unrecognized Reel processing status: {container_status[:80]}",
                            )
                    if container_status != "FINISHED":
                        post.status = "unknown"
                        variant.status = "unknown"
                        await db.commit()
                        raise HTTPException(
                            status_code=504,
                            detail="Instagram is still processing this Reel after five minutes. Its status is unknown; check Instagram before retrying.",
                        )
    
                publish_response = await client.post(
                    f"{base}/{account.provider_account_id}/media_publish",
                    data={
                        "creation_id": creation_id,
                        "access_token": access_token,
                    },
                )
                publish_data = await _meta_response_json(publish_response, "media publishing")
                provider_post_id = publish_data.get("id")
                if not isinstance(provider_post_id, str) or not provider_post_id:
                    raise HTTPException(status_code=502, detail="Meta did not confirm the published media ID.")
    except httpx.TimeoutException:
        post.status = "unknown"
        variant.status = "unknown"
        await db.commit()
        raise HTTPException(
            status_code=504,
            detail="The provider timed out. Publishing status is unknown; check the destination account before retrying to avoid duplicate posts.",
        ) from None
    except httpx.RequestError:
        post.status = "unknown"
        variant.status = "unknown"
        await db.commit()
        raise HTTPException(
            status_code=502,
            detail="The provider connection was interrupted. Publishing status is unknown; check the destination account before retrying.",
        ) from None
    except HTTPException:
        if post.status != "unknown":
            post.status = "failed"
            variant.status = "failed"
            await db.commit()
        raise

    post.status = "published"
    post.published_at = datetime.now(timezone.utc)
    variant.status = "published"
    await db.commit()
    return {
        "status": "published",
        "post_id": str(post.id),
        "social_account": account.account_name,
        "provider_post_id": provider_post_id,
        "published_at": post.published_at,
    }



class PostScheduleRequest(BaseModel):
    scheduled_at: datetime = Field(description="Timezone-aware ISO-8601 date and time")


@router.post("/{post_id}/schedule")
async def schedule_post(
    workspace_id: UUID,
    post_id: UUID,
    payload: PostScheduleRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    await require_workspace_role(workspace_id, user, db, {"owner", "editor"})
    post = await get_workspace_post(workspace_id, post_id, db, for_update=True)
    if post.status not in {"draft", "failed"}:
        raise HTTPException(
            status_code=409,
            detail="Only draft posts or posts with a confirmed publishing failure can be scheduled. Unknown outcomes must be checked on the destination platform first.",
        )
    approval_setting = await db.execute(
        select(Workspace.require_post_approval).where(Workspace.id == workspace_id)
    )
    approval_required = bool(approval_setting.scalar_one())
    if not post_approval_allows_publish(approval_required, post.approval_status):
        raise HTTPException(status_code=409, detail="This workspace requires the post to be approved before scheduling")
    if payload.scheduled_at.tzinfo is None or payload.scheduled_at.utcoffset() is None:
        raise HTTPException(status_code=422, detail="scheduled_at must include a timezone offset")
    scheduled_at = payload.scheduled_at.astimezone(timezone.utc)
    if scheduled_at <= datetime.now(timezone.utc):
        raise HTTPException(status_code=422, detail="Scheduled time must be in the future")

    variants_result = await db.execute(
        select(PostVariant, SocialAccount)
        .join(SocialAccount, SocialAccount.id == PostVariant.social_account_id)
        .where(
            PostVariant.post_id == post_id,
            SocialAccount.workspace_id == workspace_id,
            SocialAccount.status == "active",
        )
    )
    targets = variants_result.all()
    if len(targets) != 1 or targets[0][1].platform not in {"instagram", "facebook", "linkedin", "x"}:
        raise HTTPException(status_code=422, detail="Select exactly one active supported social account before scheduling")

    variant, account = targets[0]
    if account.platform == "x":
        if not settings.x_publishing_enabled:
            raise HTTPException(status_code=503, detail="X publishing is disabled. Enable it only after configuring API credits and reviewing usage costs.")
        if account.token_type != "USER" or not {"tweet.write", "media"}.issubset(set(account.scopes or [])):
            raise HTTPException(status_code=409, detail="Reconnect X and grant Post and Media permissions before scheduling.")
        validate_x_text(variant.caption or post.caption, allow_url_posts=settings.x_allow_url_posts, allow_empty=bool(media_items))
    media_result = await db.execute(
        select(PostMedia, MediaAsset)
        .join(MediaAsset, MediaAsset.id == PostMedia.media_asset_id)
        .where(PostMedia.post_id == post_id, MediaAsset.workspace_id == workspace_id)
    )
    media_items = media_result.all()
    if account.platform == "x":
        validate_x_media([(item[1].content_type, item[1].size_bytes) for item in media_items])
    if account.platform == "instagram":
        if len(media_items) != 1 or media_items[0][1].content_type not in {"image/jpeg", "video/mp4"}:
            raise HTTPException(status_code=422, detail="Instagram scheduling requires one JPEG image or MP4 video")
    elif account.platform == "facebook" and (len(media_items) > 1 or (
        media_items and media_items[0][1].content_type not in {"image/jpeg", "image/png", "video/mp4"}
    )):
        raise HTTPException(status_code=422, detail="Facebook scheduling supports text-only posts or one JPEG/PNG image or MP4 video")
    elif account.platform == "linkedin":
        if len(media_items) > 1 or (media_items and media_items[0][1].content_type not in {"image/jpeg", "image/png", "image/gif", "video/mp4"}):
            raise HTTPException(status_code=422, detail="LinkedIn member scheduling supports text-only posts or one JPEG/PNG/GIF image or MP4 video")
        if media_items and media_items[0][1].content_type.startswith("image/") and media_items[0][1].size_bytes > 20 * 1024 * 1024:
            raise HTTPException(status_code=413, detail="LinkedIn images must be 20 MiB or smaller.")
        if media_items and media_items[0][1].content_type == "video/mp4" and not 75 * 1024 <= media_items[0][1].size_bytes <= 500 * 1024 * 1024:
            raise HTTPException(status_code=413, detail="LinkedIn MP4 videos must be between 75 KiB and 500 MiB.")
        if account.token_type not in {"MEMBER", "ORGANIZATION"}:
            raise HTTPException(status_code=409, detail="Reconnect LinkedIn to restore the publishing account before scheduling.")
        required_linkedin_scope = "w_organization_social" if account.token_type == "ORGANIZATION" else "w_member_social"
        if required_linkedin_scope not in (account.scopes or []):
            raise HTTPException(status_code=409, detail="Reconnect LinkedIn and grant the required publishing permission before scheduling.")
        if not (variant.caption or post.caption).strip() or len(variant.caption or post.caption) > 3000:
            raise HTTPException(status_code=422, detail="LinkedIn scheduled posts need text between 1 and 3,000 characters.")

    existing_result = await db.execute(
        select(PublishingJob).where(
            PublishingJob.post_variant_id == targets[0][0].id,
            PublishingJob.status.in_({"scheduled", "processing"}),
        )
    )
    if existing_result.scalar_one_or_none() is not None:
        raise HTTPException(status_code=409, detail="This post already has an active publishing job")

    job = PublishingJob(
        post_variant_id=variant.id,
        idempotency_key=f"{account.platform}:{post.id}:{scheduled_at.isoformat()}",
        status="scheduled",
        scheduled_at=scheduled_at,
        attempts=0,
        max_attempts=3,
    )
    post.status = "scheduled"
    post.scheduled_at = scheduled_at
    variant.status = "scheduled"
    db.add(job)
    db.add(ActivityLog(workspace_id=workspace_id, actor_id=user.id, action="post.scheduled", entity_type="post", entity_id=str(post.id), summary="Scheduled a post", details={"scheduled_at": scheduled_at.isoformat()}))
    await commit_active_publishing_job(db)
    await db.refresh(job)
    return {
        "status": "scheduled",
        "post_id": str(post.id),
        "job_id": str(job.id),
        "scheduled_at": scheduled_at.isoformat(),
        "timezone": post.timezone,
    }


async def cancel_scheduled_publishing_jobs(
    db: AsyncSession,
    variant_ids: list[UUID],
    cancelled_at: datetime,
) -> list[UUID]:
    """Atomically cancel only jobs the worker has not claimed yet."""
    if not variant_ids:
        return []
    result = await db.execute(
        update(PublishingJob)
        .where(
            PublishingJob.post_variant_id.in_(variant_ids),
            PublishingJob.status == "scheduled",
        )
        .values(status="cancelled", finished_at=cancelled_at)
        .returning(PublishingJob.post_variant_id)
    )
    return list(result.scalars().all())


@router.delete("/{post_id}/schedule")
async def cancel_scheduled_post(
    workspace_id: UUID,
    post_id: UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    await require_workspace_role(workspace_id, user, db, {"owner", "editor"})
    post = await get_workspace_post(workspace_id, post_id, db, for_update=True)
    if post.status != "scheduled":
        raise HTTPException(status_code=409, detail="Only scheduled posts can be cancelled")
    variant_result = await db.execute(select(PostVariant).where(PostVariant.post_id == post_id))
    variants = variant_result.scalars().all()
    variant_ids = [variant.id for variant in variants]
    if not variant_ids:
        raise HTTPException(status_code=409, detail="The scheduled post has no publishing target.")

    # Cancellation and worker claiming race on the same job row. A conditional
    # UPDATE makes the database decide the winner: only a still-scheduled job
    # can be cancelled. If the worker already changed it to processing, this
    # update returns no rows and cancellation must not reset the post to draft.
    cancelled_at = datetime.now(timezone.utc)
    cancelled_variant_ids = await cancel_scheduled_publishing_jobs(
        db, variant_ids, cancelled_at
    )
    if not cancelled_variant_ids:
        raise HTTPException(
            status_code=409,
            detail="Publishing has already started or the scheduled job is unavailable.",
        )

    await db.execute(
        update(PostVariant)
        .where(PostVariant.id.in_(cancelled_variant_ids))
        .values(status="draft")
    )
    post_update = await db.execute(
        update(Post)
        .where(Post.id == post_id, Post.status == "scheduled")
        .values(status="draft", scheduled_at=None)
        .returning(Post.id)
    )
    if post_update.scalar_one_or_none() is None:
        await db.rollback()
        raise HTTPException(
            status_code=409,
            detail="The post changed while cancellation was being processed. Refresh and try again.",
        )

    db.add(ActivityLog(workspace_id=workspace_id, actor_id=user.id, action="post.schedule_cancelled", entity_type="post", entity_id=str(post.id), summary="Cancelled a scheduled post"))
    await db.commit()
    return {"status": "cancelled", "post_id": str(post.id)}
