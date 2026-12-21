from app.db.base import Base
from app.db import models  # noqa: F401 - register metadata


def test_post_media_has_unique_post_asset_pair() -> None:
    constraints = Base.metadata.tables["post_media"].constraints
    assert any(
        getattr(constraint, "name", None) == "uq_post_media_asset"
        for constraint in constraints
    )


def test_post_media_is_workspace_asset_linked_by_foreign_keys() -> None:
    table = Base.metadata.tables["post_media"]
    assert {"post_id", "media_asset_id", "position"}.issubset(table.columns.keys())
    assert {foreign_key.target_fullname for foreign_key in table.foreign_keys} == {
        "posts.id",
        "media_assets.id",
    }
