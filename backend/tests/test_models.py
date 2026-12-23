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
