import pytest

from app.api.routes.posts import post_approval_allows_publish


@pytest.mark.parametrize(
    ("approval_required", "approval_status", "expected"),
    [
        (False, "not_required", True),
        (False, "approved", True),
        (False, "pending", False),
        (False, "rejected", False),
        (True, "approved", True),
        (True, "not_required", False),
        (True, "pending", False),
        (True, "rejected", False),
    ],
)
def test_publishing_requires_approval_only_when_workspace_policy_allows(
    approval_required, approval_status, expected
):
    assert post_approval_allows_publish(approval_required, approval_status) is expected


@pytest.mark.parametrize("approval_status", ["pending", "rejected"])
def test_pending_or_rejected_review_never_allows_publishing(approval_status):
    assert not post_approval_allows_publish(False, approval_status)
    assert not post_approval_allows_publish(True, approval_status)
