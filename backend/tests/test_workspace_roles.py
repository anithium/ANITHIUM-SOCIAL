from app.api.deps import workspace_role_allowed


def test_workspace_role_permissions_for_content_mutations() -> None:
    allowed = {"owner", "editor"}
    assert workspace_role_allowed("owner", allowed)
    assert workspace_role_allowed("editor", allowed)
    assert not workspace_role_allowed("approver", allowed)
    assert not workspace_role_allowed("viewer", allowed)


def test_workspace_role_permissions_for_approvals() -> None:
    allowed = {"owner", "approver"}
    assert workspace_role_allowed("owner", allowed)
    assert workspace_role_allowed("approver", allowed)
    assert not workspace_role_allowed("editor", allowed)
    assert not workspace_role_allowed("viewer", allowed)


def test_unknown_workspace_roles_are_denied() -> None:
    assert not workspace_role_allowed("admin", {"owner", "editor"})
    assert not workspace_role_allowed("", {"owner", "approver"})
