"""Canonical platform catalogue and capability metadata.

This registry deliberately distinguishes implemented integrations from planned
ones. A platform must not be treated as publishable until its adapter and
provider-specific tests are implemented.
"""

from dataclasses import asdict, dataclass
from typing import Literal


PlatformStatus = Literal["available", "setup", "planned"]


@dataclass(frozen=True, slots=True)
class PlatformDefinition:
    key: str
    name: str
    status: PlatformStatus
    auth_provider: str
    account_targets: tuple[str, ...]
    publishing_formats: tuple[str, ...]
    supports_scheduling: bool
    supports_analytics: bool
    supports_media: bool
    notes: str

    def to_public_dict(self) -> dict[str, object]:
        payload = asdict(self)
        payload["account_targets"] = list(self.account_targets)
        payload["publishing_formats"] = list(self.publishing_formats)
        return payload


PLATFORMS: tuple[PlatformDefinition, ...] = (
    PlatformDefinition(
        key="instagram",
        name="Instagram",
        status="available",
        auth_provider="meta",
        account_targets=("professional_account",),
        publishing_formats=("image", "video", "reel"),
        supports_scheduling=True,
        supports_analytics=True,
        supports_media=True,
        notes="Existing Instagram professional-account integration.",
    ),
    PlatformDefinition(
        key="facebook",
        name="Facebook",
        status="setup",
        auth_provider="meta",
        account_targets=("page",),
        publishing_formats=("text", "image", "video"),
        supports_scheduling=True,
        supports_analytics=True,
        supports_media=True,
        notes="Facebook Page connection, text/image/video publishing and Page-level insights are implemented. Insights require read_insights, the ANALYZE Page task and at least 100 Page likes; personal-profile publishing is not included.",
    ),
    PlatformDefinition(
        key="linkedin",
        name="LinkedIn",
        status="setup",
        auth_provider="linkedin",
        account_targets=("person", "organization"),
        publishing_formats=("text", "image", "video"),
        supports_scheduling=True,
        supports_analytics=True,
        supports_media=True,
        notes="LinkedIn member and administered organization Page text/image/video publishing and scheduling are implemented. Organization Page share analytics are available through the Community Management API for approved administrator accounts; Community Management API product access and approval are required. Personal member analytics are not enabled.",
    ),
    PlatformDefinition(
        key="x",
        name="X",
        status="setup",
        auth_provider="x",
        account_targets=("user",),
        publishing_formats=("text", "image", "gif", "video"),
        supports_scheduling=True,
        supports_analytics=True,
        supports_media=False,
        notes="X OAuth 2.0 PKCE plus text, image, GIF and MP4 publishing are implemented behind X_PUBLISHING_ENABLED=false by default. On-demand analytics are available for this workspace's published posts using tweet.read and user-context metrics; no background polling is enabled because API reads may be billable. URL posts are separately blocked by default because they have a higher per-post price. X API credits and budget must be configured before publishing activation.",
    ),
)

_PLATFORM_BY_KEY = {platform.key: platform for platform in PLATFORMS}


def get_platform_definition(platform_key: str) -> PlatformDefinition | None:
    """Return one known platform definition without implying integration support."""
    return _PLATFORM_BY_KEY.get(platform_key.strip().lower())


def list_platform_definitions() -> list[dict[str, object]]:
    """Return public-safe platform metadata for the connection UI."""
    return [platform.to_public_dict() for platform in PLATFORMS]


def is_platform_integration_available(platform_key: str) -> bool:
    platform = get_platform_definition(platform_key)
    return platform is not None and platform.status == "available"
