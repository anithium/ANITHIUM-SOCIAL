from types import SimpleNamespace

import asyncio

import pytest

from app.api.routes.posts import invalidate_post_approval


def make_post(approval_status: str) -> SimpleNamespace:
    return SimpleNamespace(
        approval_status=approval_status,
        submitted_at="submitted",
        reviewed_by="reviewer-id",
        reviewed_at="reviewed",
        review_comment="Looks good",
    )


def test_content_edit_invalidates_pending_approval() -> None:
    post = make_post("pending")

    assert invalidate_post_approval(post) is True
    assert post.approval_status == "not_required"
    assert post.submitted_at is None
    assert post.reviewed_by is None
    assert post.reviewed_at is None
    assert post.review_comment is None


def test_content_edit_invalidates_previous_approval() -> None:
    post = make_post("approved")

    assert invalidate_post_approval(post) is True
    assert post.approval_status == "not_required"
    assert post.reviewed_by is None


def test_content_edit_clears_rejection_so_post_can_be_resubmitted() -> None:
    post = make_post("rejected")

    assert invalidate_post_approval(post) is True
    assert post.approval_status == "not_required"
    assert post.review_comment is None


def test_edit_without_review_state_does_not_change_post() -> None:
    post = make_post("not_required")

    assert invalidate_post_approval(post) is False
    assert post.approval_status == "not_required"
    assert post.submitted_at == "submitted"


@pytest.mark.parametrize(
    "required,status,expected",
    [
        (False, "not_required", True),
        (False, "approved", True),
        (False, "pending", False),
        (False, "rejected", False),
        (True, "not_required", False),
        (True, "pending", False),
        (True, "rejected", False),
        (True, "approved", True),
    ],
)
def test_publish_requires_approval_when_workspace_policy_is_enabled(required, status, expected) -> None:
    from app.api.routes.posts import post_approval_allows_publish

    assert post_approval_allows_publish(required, status) is expected


def test_workspace_post_lookup_locks_row_for_state_transitions() -> None:
    async def run_test() -> None:
        from uuid import uuid4

        from sqlalchemy.dialects import postgresql

        from app.api.routes.posts import get_workspace_post

        class FakeResult:
            def scalar_one_or_none(self):
                return SimpleNamespace(id=post_id)

        class FakeSession:
            statement = None

            async def execute(self, statement):
                self.statement = statement
                return FakeResult()

        workspace_id = uuid4()
        post_id = uuid4()
        session = FakeSession()

        result = await get_workspace_post(workspace_id, post_id, session, for_update=True)
        sql = str(session.statement.compile(dialect=postgresql.dialect()))

        assert result.id == post_id
        assert "FOR UPDATE" in sql

    asyncio.run(run_test())


def test_workspace_post_lookup_does_not_lock_read_only_requests() -> None:
    async def run_test() -> None:
        from uuid import uuid4

        from sqlalchemy.dialects import postgresql

        from app.api.routes.posts import get_workspace_post

        class FakeResult:
            def scalar_one_or_none(self):
                return SimpleNamespace(id=post_id)

        class FakeSession:
            statement = None

            async def execute(self, statement):
                self.statement = statement
                return FakeResult()

        workspace_id = uuid4()
        post_id = uuid4()
        session = FakeSession()

        result = await get_workspace_post(workspace_id, post_id, session)
        sql = str(session.statement.compile(dialect=postgresql.dialect()))

        assert result.id == post_id
        assert "FOR UPDATE" not in sql

    asyncio.run(run_test())
