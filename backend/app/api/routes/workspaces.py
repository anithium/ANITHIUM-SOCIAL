import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.db.models import ActivityLog, User, Workspace, WorkspaceInvitation, WorkspaceMember
from app.db.session import get_db
from app.schemas.auth import WorkspaceCreateRequest, WorkspaceResponse, WorkspaceUpdateRequest

router = APIRouter(prefix="/workspaces", tags=["workspaces"])


async def get_membership(
    workspace_id: UUID,
    user_id: UUID,
    db: AsyncSession,
) -> WorkspaceMember:
    result = await db.execute(
        select(WorkspaceMember).where(
            WorkspaceMember.workspace_id == workspace_id,
            WorkspaceMember.user_id == user_id,
        )
    )
    membership = result.scalar_one_or_none()
    if membership is None:
        # Do not reveal whether a workspace owned by another user exists.
        raise HTTPException(status_code=404, detail="Workspace not found")
    return membership


async def lock_workspace_membership_writes(workspace_id: UUID, db: AsyncSession) -> None:
    """Serialize membership creation/removal across direct adds and invitation acceptance."""
    await db.execute(
        select(Workspace.id).where(Workspace.id == workspace_id).with_for_update()
    )


class WorkspaceMemberAddRequest(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    role: str = Field(default="editor", pattern="^(editor|approver|viewer)$")

class WorkspaceMemberRoleUpdateRequest(BaseModel):
    role: str = Field(pattern="^(editor|approver|viewer)$")


class WorkspaceApprovalSettingsRequest(BaseModel):
    require_post_approval: bool


@router.get("/{workspace_id}/members")
async def list_workspace_members(
    workspace_id: UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, str]]:
    await get_membership(workspace_id, user.id, db)
    result = await db.execute(
        select(WorkspaceMember, User)
        .join(User, User.id == WorkspaceMember.user_id)
        .where(WorkspaceMember.workspace_id == workspace_id)
        .order_by(WorkspaceMember.created_at.asc())
    )
    return [
        {"id": str(member.id), "user_id": str(member.user_id), "email": member_user.email,
         "full_name": member_user.full_name or "", "role": member.role}
        for member, member_user in result.all()
    ]


@router.post("/{workspace_id}/members", status_code=status.HTTP_201_CREATED)
async def add_workspace_member(
    workspace_id: UUID,
    payload: WorkspaceMemberAddRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    membership = await get_membership(workspace_id, user.id, db)
    if membership.role != "owner":
        raise HTTPException(status_code=403, detail="Only workspace owners can manage members")
    # Serialize membership writes for this workspace; the unique constraint remains the final guard.
    await lock_workspace_membership_writes(workspace_id, db)
    target_result = await db.execute(select(User).where(User.email == payload.email.strip().lower()))
    target = target_result.scalar_one_or_none()
    if target is None:
        raise HTTPException(status_code=404, detail="This user must create an Anithium Social account before being added")
    existing = await db.execute(select(WorkspaceMember).where(
        WorkspaceMember.workspace_id == workspace_id, WorkspaceMember.user_id == target.id
    ))
    if existing.scalar_one_or_none() is not None:
        raise HTTPException(status_code=409, detail="This user is already a workspace member")
    member = WorkspaceMember(workspace_id=workspace_id, user_id=target.id, role=payload.role)
    db.add(member)
    db.add(ActivityLog(workspace_id=workspace_id, actor_id=user.id, action="team.member_added", entity_type="workspace_member", entity_id=str(member.id), summary=f"Added {target.email} as {payload.role}", details={"email": target.email, "role": payload.role}))
    await db.commit()
    await db.refresh(member)
    return {"id": str(member.id), "user_id": str(target.id), "email": target.email, "role": member.role}




@router.patch("/{workspace_id}/members/{member_id}")
async def update_workspace_member_role(
    workspace_id: UUID,
    member_id: UUID,
    payload: WorkspaceMemberRoleUpdateRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    membership = await get_membership(workspace_id, user.id, db)
    if membership.role != "owner":
        raise HTTPException(status_code=403, detail="Only workspace owners can manage member roles")
    await lock_workspace_membership_writes(workspace_id, db)
    result = await db.execute(
        select(WorkspaceMember).where(
            WorkspaceMember.id == member_id,
            WorkspaceMember.workspace_id == workspace_id,
        ).with_for_update()
    )
    target = result.scalar_one_or_none()
    if target is None:
        raise HTTPException(status_code=404, detail="Workspace member not found")
    if target.role == "owner":
        raise HTTPException(status_code=409, detail="The workspace owner role cannot be changed")
    previous_role = target.role
    target.role = payload.role
    db.add(ActivityLog(workspace_id=workspace_id, actor_id=user.id, action="team.role_changed", entity_type="workspace_member", entity_id=str(target.id), summary=f"Changed member role from {previous_role} to {payload.role}", details={"previous_role": previous_role, "role": payload.role}))
    await db.commit()
    return {"id": str(target.id), "user_id": str(target.user_id), "role": target.role}

@router.patch("/{workspace_id}/approval-settings")
async def update_workspace_approval_settings(
    workspace_id: UUID,
    payload: WorkspaceApprovalSettingsRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    membership = await get_membership(workspace_id, user.id, db)
    if membership.role != "owner":
        raise HTTPException(status_code=403, detail="Only workspace owners can update approval settings")
    result = await db.execute(
        select(Workspace).where(Workspace.id == workspace_id).with_for_update()
    )
    workspace = result.scalar_one_or_none()
    if workspace is None:
        raise HTTPException(status_code=404, detail="Workspace not found")
    previous_value = workspace.require_post_approval
    workspace.require_post_approval = payload.require_post_approval
    if previous_value != payload.require_post_approval:
        db.add(ActivityLog(workspace_id=workspace_id, actor_id=user.id, action="workspace.approval_policy_changed", entity_type="workspace", entity_id=str(workspace.id), summary="Mandatory post approval " + ("enabled" if payload.require_post_approval else "disabled"), details={"previous_value": previous_value, "value": payload.require_post_approval}))
    await db.commit()
    return {"workspace_id": str(workspace.id), "require_post_approval": workspace.require_post_approval}


@router.delete("/{workspace_id}/members/{member_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_workspace_member(
    workspace_id: UUID,
    member_id: UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    membership = await get_membership(workspace_id, user.id, db)
    if membership.role != "owner":
        raise HTTPException(status_code=403, detail="Only workspace owners can manage members")
    await lock_workspace_membership_writes(workspace_id, db)
    result = await db.execute(select(WorkspaceMember).where(
        WorkspaceMember.id == member_id, WorkspaceMember.workspace_id == workspace_id
    ).with_for_update())
    target = result.scalar_one_or_none()
    if target is None:
        raise HTTPException(status_code=404, detail="Workspace member not found")
    if target.role == "owner":
        raise HTTPException(status_code=409, detail="The workspace owner cannot be removed")
    removed_user_id = target.user_id
    await db.delete(target)
    db.add(ActivityLog(workspace_id=workspace_id, actor_id=user.id, action="team.member_removed", entity_type="workspace_member", entity_id=str(member_id), summary=f"Removed workspace member {removed_user_id}", details={"user_id": str(removed_user_id)}))
    await db.commit()
    return None


class WorkspaceInvitationCreateRequest(BaseModel):
    email: EmailStr
    role: str = Field(default="editor", pattern="^(editor|approver|viewer)$")
    expires_in_days: int = Field(default=7, ge=1, le=30)


class WorkspaceInvitationAcceptRequest(BaseModel):
    token: str = Field(min_length=32, max_length=256)


@router.post("/{workspace_id}/invitations", status_code=status.HTTP_201_CREATED)
async def create_workspace_invitation(
    workspace_id: UUID,
    payload: WorkspaceInvitationCreateRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    membership = await get_membership(workspace_id, user.id, db)
    if membership.role != "owner":
        raise HTTPException(status_code=403, detail="Only workspace owners can invite members")
    # Serialize invitation creation per workspace to prevent concurrent duplicate invites.
    await db.execute(select(Workspace.id).where(Workspace.id == workspace_id).with_for_update())

    email = str(payload.email).strip().lower()
    existing_member = await db.execute(
        select(WorkspaceMember.id).join(User, User.id == WorkspaceMember.user_id).where(
            WorkspaceMember.workspace_id == workspace_id, User.email == email
        )
    )
    if existing_member.scalar_one_or_none() is not None:
        raise HTTPException(status_code=409, detail="This user is already a workspace member")

    now = datetime.now(timezone.utc)
    pending = await db.execute(
        select(WorkspaceInvitation.id).where(
            WorkspaceInvitation.workspace_id == workspace_id,
            WorkspaceInvitation.email == email,
            WorkspaceInvitation.accepted_at.is_(None),
            WorkspaceInvitation.revoked_at.is_(None),
            WorkspaceInvitation.expires_at > now,
        )
    )
    if pending.scalar_one_or_none() is not None:
        raise HTTPException(status_code=409, detail="An active invitation already exists for this email")

    raw_token = secrets.token_urlsafe(36)
    invitation = WorkspaceInvitation(
        workspace_id=workspace_id,
        invited_by=user.id,
        email=email,
        role=payload.role,
        token_hash=hashlib.sha256(raw_token.encode("utf-8")).hexdigest(),
        expires_at=now + timedelta(days=payload.expires_in_days),
    )
    db.add(invitation)
    await db.flush()
    db.add(ActivityLog(
        workspace_id=workspace_id,
        actor_id=user.id,
        action="team.invitation_created",
        entity_type="workspace_invitation",
        entity_id=str(invitation.id),
        summary=f"Invited {email} as {payload.role}",
        details={"email": email, "role": payload.role, "expires_at": invitation.expires_at.isoformat()},
    ))
    await db.commit()
    return {
        "id": str(invitation.id),
        "email": invitation.email,
        "role": invitation.role,
        "expires_at": invitation.expires_at.isoformat(),
        "token": raw_token,
    }


@router.get("/{workspace_id}/invitations")
async def list_workspace_invitations(
    workspace_id: UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, object]]:
    membership = await get_membership(workspace_id, user.id, db)
    if membership.role != "owner":
        raise HTTPException(status_code=403, detail="Only workspace owners can view invitations")
    result = await db.execute(
        select(WorkspaceInvitation).where(WorkspaceInvitation.workspace_id == workspace_id)
        .order_by(WorkspaceInvitation.created_at.desc()).limit(100)
    )
    now = datetime.now(timezone.utc)
    return [
        {
            "id": str(invitation.id),
            "email": invitation.email,
            "role": invitation.role,
            "expires_at": invitation.expires_at.isoformat(),
            "accepted_at": invitation.accepted_at.isoformat() if invitation.accepted_at else None,
            "revoked_at": invitation.revoked_at.isoformat() if invitation.revoked_at else None,
            "status": "accepted" if invitation.accepted_at else "revoked" if invitation.revoked_at else "expired" if invitation.expires_at <= now else "pending",
        }
        for invitation in result.scalars().all()
    ]


@router.delete("/{workspace_id}/invitations/{invitation_id}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_workspace_invitation(
    workspace_id: UUID,
    invitation_id: UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    membership = await get_membership(workspace_id, user.id, db)
    if membership.role != "owner":
        raise HTTPException(status_code=403, detail="Only workspace owners can revoke invitations")
    result = await db.execute(
        select(WorkspaceInvitation).where(
            WorkspaceInvitation.id == invitation_id,
            WorkspaceInvitation.workspace_id == workspace_id,
        ).with_for_update()
    )
    invitation = result.scalar_one_or_none()
    if invitation is None:
        raise HTTPException(status_code=404, detail="Invitation not found")
    if invitation.accepted_at is not None:
        raise HTTPException(status_code=409, detail="An accepted invitation cannot be revoked")
    if invitation.revoked_at is None:
        invitation.revoked_at = datetime.now(timezone.utc)
        db.add(ActivityLog(
            workspace_id=workspace_id,
            actor_id=user.id,
            action="team.invitation_revoked",
            entity_type="workspace_invitation",
            entity_id=str(invitation.id),
            summary=f"Revoked invitation for {invitation.email}",
            details={"email": invitation.email},
        ))
        await db.commit()
    return None


@router.post("/invitations/accept")
async def accept_workspace_invitation(
    payload: WorkspaceInvitationAcceptRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    token_hash = hashlib.sha256(payload.token.encode("utf-8")).hexdigest()
    result = await db.execute(
        select(WorkspaceInvitation).where(
            WorkspaceInvitation.token_hash == token_hash
        ).with_for_update()
    )
    invitation = result.scalar_one_or_none()
    if invitation is None:
        raise HTTPException(status_code=404, detail="Invitation is invalid")
    now = datetime.now(timezone.utc)
    if invitation.revoked_at is not None:
        raise HTTPException(status_code=410, detail="This invitation has been revoked")
    if invitation.accepted_at is not None:
        raise HTTPException(status_code=409, detail="This invitation has already been used")
    if invitation.expires_at <= now:
        raise HTTPException(status_code=410, detail="This invitation has expired")
    if user.email.strip().lower() != invitation.email:
        raise HTTPException(status_code=403, detail="Sign in with the email address this invitation was sent to")

    # Use the same workspace-first membership serialization as direct member additions.
    await lock_workspace_membership_writes(invitation.workspace_id, db)
    existing = await db.execute(
        select(WorkspaceMember.id).where(
            WorkspaceMember.workspace_id == invitation.workspace_id,
            WorkspaceMember.user_id == user.id,
        )
    )
    if existing.scalar_one_or_none() is not None:
        raise HTTPException(status_code=409, detail="You are already a member of this workspace")

    member = WorkspaceMember(
        workspace_id=invitation.workspace_id,
        user_id=user.id,
        role=invitation.role,
    )
    invitation.accepted_at = now
    db.add(member)
    db.add(ActivityLog(
        workspace_id=invitation.workspace_id,
        actor_id=user.id,
        action="team.invitation_accepted",
        entity_type="workspace_invitation",
        entity_id=str(invitation.id),
        summary=f"{user.email} accepted a workspace invitation",
        details={"email": user.email, "role": invitation.role},
    ))
    await db.commit()
    return {"workspace_id": str(invitation.workspace_id), "role": invitation.role}


@router.get("", response_model=list[WorkspaceResponse])
async def list_workspaces(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[WorkspaceResponse]:
    result = await db.execute(
        select(Workspace)
        .join(WorkspaceMember, WorkspaceMember.workspace_id == Workspace.id)
        .where(WorkspaceMember.user_id == user.id)
        .order_by(Workspace.created_at.asc())
    )
    return [WorkspaceResponse.model_validate(workspace) for workspace in result.scalars().all()]


@router.post("", response_model=WorkspaceResponse, status_code=status.HTTP_201_CREATED)
async def create_workspace(
    payload: WorkspaceCreateRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> WorkspaceResponse:
    workspace = Workspace(
        name=payload.name,
        slug=f"workspace-{uuid4().hex[:12]}",
        owner_id=user.id,
    )
    db.add(workspace)
    await db.flush()
    db.add(WorkspaceMember(workspace_id=workspace.id, user_id=user.id, role="owner"))
    await db.commit()
    await db.refresh(workspace)
    return WorkspaceResponse.model_validate(workspace)


@router.get("/{workspace_id}", response_model=WorkspaceResponse)
async def get_workspace(
    workspace_id: UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> WorkspaceResponse:
    await get_membership(workspace_id, user.id, db)
    workspace = await db.get(Workspace, workspace_id)
    if workspace is None:
        raise HTTPException(status_code=404, detail="Workspace not found")
    return WorkspaceResponse.model_validate(workspace)


@router.patch("/{workspace_id}", response_model=WorkspaceResponse)
async def update_workspace(
    workspace_id: UUID,
    payload: WorkspaceUpdateRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> WorkspaceResponse:
    membership = await get_membership(workspace_id, user.id, db)
    if membership.role != "owner":
        raise HTTPException(status_code=403, detail="Only workspace owners can update workspace settings")

    workspace = await db.get(Workspace, workspace_id)
    if workspace is None:
        raise HTTPException(status_code=404, detail="Workspace not found")
    previous_name = workspace.name
    workspace.name = payload.name
    if previous_name != payload.name:
        db.add(ActivityLog(workspace_id=workspace_id, actor_id=user.id, action="workspace.renamed", entity_type="workspace", entity_id=str(workspace.id), summary=f"Renamed workspace to {payload.name}", details={"previous_name": previous_name, "name": payload.name}))
    await db.commit()
    await db.refresh(workspace)
    return WorkspaceResponse.model_validate(workspace)
