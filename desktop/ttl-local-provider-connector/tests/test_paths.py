from pathlib import Path

import pytest

from ttl_local_provider_connector.platform.paths import (
    UnsupportedPlatformError,
    application_data_dir,
)


def test_windows_uses_local_app_data():
    result = application_data_dir(
        system="Windows",
        home=Path("C:/Users/test"),
        environ={"LOCALAPPDATA": "C:/Users/test/AppData/Local"},
    )
    assert result == Path(
        "C:/Users/test/AppData/Local/Trading Truth Layer/Local Provider Connector"
    )


def test_windows_uses_per_user_fallback_without_local_app_data():
    result = application_data_dir(
        system="Windows",
        home=Path("C:/Users/test"),
        environ={},
    )
    assert result == Path(
        "C:/Users/test/AppData/Local/Trading Truth Layer/Local Provider Connector"
    )


def test_macos_uses_application_support():
    result = application_data_dir(
        system="Darwin",
        home=Path("/Users/test"),
        environ={},
    )
    assert result == Path(
        "/Users/test/Library/Application Support/Trading Truth Layer/Local Provider Connector"
    )


@pytest.mark.parametrize("system", ["Linux", "FreeBSD", ""])
def test_unsupported_platforms_are_rejected(system):
    with pytest.raises(UnsupportedPlatformError):
        application_data_dir(system=system, home=Path("/tmp/test"), environ={})
