from types import SimpleNamespace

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
