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



def test_membership_writes_lock_the_workspace_row() -> None:
    import asyncio
    from unittest.mock import AsyncMock, Mock
    from uuid import uuid4

    from sqlalchemy.dialects import postgresql

    from app.api.routes.workspaces import lock_workspace_membership_writes

    workspace_id = uuid4()
    db = Mock()
    db.execute = AsyncMock()

    asyncio.run(lock_workspace_membership_writes(workspace_id, db))

    db.execute.assert_awaited_once()
    statement = db.execute.await_args.args[0]
    compiled = statement.compile(dialect=postgresql.dialect())
    assert "FOR UPDATE" in str(compiled)
    assert workspace_id in compiled.params.values()
