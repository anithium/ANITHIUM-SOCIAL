from app.db.base import Base
from app.db import models  # noqa: F401 - register metadata


def test_core_tables_are_registered() -> None:
    expected = {
        "users",
        "workspaces",
        "workspace_members",
        "social_accounts",
        "posts",
        "post_variants",
        "publishing_jobs",
        "media_assets",
        "refresh_tokens",
        "post_media",
        "activity_logs",
        "workspace_invitations",
    }
    assert expected.issubset(set(Base.metadata.tables))


def test_workspace_membership_is_unique_per_user() -> None:
    constraints = Base.metadata.tables["workspace_members"].constraints
    assert any(
        getattr(constraint, "name", None) == "uq_workspace_member"
        for constraint in constraints
    )


def test_publishing_jobs_have_idempotency_constraint() -> None:
    constraints = Base.metadata.tables["publishing_jobs"].constraints
    assert any(
        getattr(constraint, "name", None) == "uq_publishing_job_idempotency"
        for constraint in constraints
    )


def test_post_variants_are_unique_per_social_account() -> None:
    constraints = Base.metadata.tables["post_variants"].constraints
    assert any(
        getattr(constraint, "name", None) == "uq_post_variant_target"
        for constraint in constraints
    )


def test_workspace_has_optional_approval_setting_disabled_by_default() -> None:
    from app.db.models import Workspace

    column = Workspace.__table__.c.require_post_approval
    assert column.nullable is False
    assert column.default.arg is False



def test_activity_logs_are_workspace_scoped_and_indexed() -> None:
    from app.db.models import ActivityLog

    table = ActivityLog.__table__
    assert table.c.workspace_id.nullable is False
    assert table.c.actor_id.nullable is True
    index_names = {index.name for index in table.indexes}
    assert "ix_activity_logs_workspace_created" in index_names
    assert "ix_activity_logs_workspace_action_created" in index_names



def test_workspace_invitations_store_only_hashed_tokens_and_expiry() -> None:
    from app.db.models import WorkspaceInvitation

    table = WorkspaceInvitation.__table__
    assert table.c.token_hash.type.length == 64
    assert table.c.expires_at.nullable is False
    assert table.c.accepted_at.nullable is True
    assert table.c.revoked_at.nullable is True
    assert any(
        getattr(constraint, "name", None) == "uq_workspace_invitation_token_hash"
        for constraint in table.constraints
    )
