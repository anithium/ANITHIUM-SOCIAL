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



def test_require_workspace_role_rejects_viewer_for_owner_actions() -> None:
    import asyncio
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, Mock
    from uuid import uuid4

    from fastapi import HTTPException
    from app.api.deps import require_workspace_role

    user = SimpleNamespace(id=uuid4())
    membership = SimpleNamespace(role="viewer")
    result = Mock()
    result.scalar_one_or_none.return_value = membership
    db = Mock()
    db.execute = AsyncMock(return_value=result)

    try:
        asyncio.run(require_workspace_role(uuid4(), user, db, {"owner"}))
    except HTTPException as exc:
        assert exc.status_code == 403
    else:
        raise AssertionError("A viewer must not pass an owner-only authorization check")


def test_require_workspace_role_allows_owner_for_owner_actions() -> None:
    import asyncio
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, Mock
    from uuid import uuid4

    from app.api.deps import require_workspace_role

    user = SimpleNamespace(id=uuid4())
    membership = SimpleNamespace(role="owner")
    result = Mock()
    result.scalar_one_or_none.return_value = membership
    db = Mock()
    db.execute = AsyncMock(return_value=result)

    actual = asyncio.run(require_workspace_role(uuid4(), user, db, {"owner"}))

    assert actual is membership


def test_workspace_membership_lookup_is_scoped_to_workspace_and_user() -> None:
    import asyncio
    from unittest.mock import AsyncMock, Mock
    from uuid import uuid4
    from types import SimpleNamespace

    from sqlalchemy.dialects import postgresql
    from app.api.deps import require_workspace_member

    workspace_id = uuid4()
    user_id = uuid4()
    result = Mock()
    result.scalar_one_or_none.return_value = object()
    db = Mock()
    db.execute = AsyncMock(return_value=result)

    asyncio.run(require_workspace_member(workspace_id, SimpleNamespace(id=user_id), db))

    statement = db.execute.await_args.args[0]
    compiled = statement.compile(dialect=postgresql.dialect())
    sql = str(compiled)
    assert "workspace_members.workspace_id" in sql
    assert "workspace_members.user_id" in sql
    assert workspace_id in compiled.params.values()
    assert user_id in compiled.params.values()



def test_viewer_cannot_start_instagram_oauth_for_workspace() -> None:
    import asyncio
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, Mock
    from uuid import uuid4

    from fastapi import HTTPException
    from app.api.routes.instagram import connect_instagram

    workspace_id = uuid4()
    user = SimpleNamespace(id=uuid4())
    result = Mock()
    result.scalar_one_or_none.return_value = SimpleNamespace(role="viewer")
    db = Mock()
    db.execute = AsyncMock(return_value=result)

    try:
        asyncio.run(connect_instagram(workspace_id, user, db))
    except HTTPException as exc:
        assert exc.status_code == 403
    else:
        raise AssertionError("Only workspace owners may initiate Instagram OAuth")
