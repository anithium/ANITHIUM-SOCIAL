from app.services.platform_registry import (
    PLATFORMS,
    get_platform_definition,
    is_platform_integration_available,
    list_platform_definitions,
)


def test_platform_registry_has_unique_stable_keys() -> None:
    keys = [platform.key for platform in PLATFORMS]
    assert len(keys) == len(set(keys))
    assert keys == ["instagram", "facebook", "linkedin", "x"]


def test_only_instagram_is_advertised_as_available_until_adapters_exist() -> None:
    available = [platform.key for platform in PLATFORMS if platform.status == "available"]
    assert available == ["instagram"]
    assert is_platform_integration_available("instagram") is True
    assert is_platform_integration_available("facebook") is False
    assert is_platform_integration_available("linkedin") is False
    assert is_platform_integration_available("x") is False


def test_platform_lookup_is_case_insensitive_and_handles_unknown_values() -> None:
    assert get_platform_definition("FACEBOOK").key == "facebook"
    assert get_platform_definition(" unknown ") is None


def test_facebook_is_modelled_as_pages_not_personal_profiles() -> None:
    facebook = get_platform_definition("facebook")
    assert facebook is not None
    assert facebook.account_targets == ("page",)
    assert "personal-profile publishing is not included" in facebook.notes


def test_linkedin_support_discloses_provider_access_dependency() -> None:
    linkedin = get_platform_definition("linkedin")
    assert linkedin is not None
    assert linkedin.account_targets == ("person", "organization")
    assert linkedin.supports_analytics is True
    assert "product access" in linkedin.notes


def test_x_oauth_setup_is_separate_from_paid_publishing_capabilities() -> None:
    platform = get_platform_definition("x")
    assert platform is not None
    assert platform.status == "setup"
    assert platform.publishing_formats == ("text", "image", "gif", "video")
    assert platform.supports_scheduling is True
    assert platform.supports_analytics is True
    assert "On-demand analytics" in platform.notes
    assert "no background polling" in platform.notes
    assert "X_PUBLISHING_ENABLED=false" in platform.notes
    assert "higher per-post price" in platform.notes


def test_public_platform_catalogue_contains_no_credentials() -> None:
    payload = list_platform_definitions()
    assert len(payload) == 4
    assert all("access_token" not in item for item in payload)
    assert all("client_secret" not in item for item in payload)
    assert payload[0]["status"] == "available"
    assert payload[1]["status"] == "setup"
    assert payload[3]["status"] == "setup"
    assert payload[3]["publishing_formats"] == ["text", "image", "gif", "video"]
