from ttl_windows_agent.catalogue import DESKTOP_PROVIDER_SPECS, desktop_provider_keys
from ttl_windows_agent.models import ProviderFamily


EXPECTED_DESKTOP_PROVIDERS = {
    "mt4",
    "mt5",
    "ctrader",
    "motivewave",
    "multicharts",
    "ninjatrader",
    "quantower",
    "sierra-chart",
    "tradestation",
    "trading-technologies",
}


def test_desktop_catalogue_contains_exactly_the_ten_desktop_providers():
    assert set(desktop_provider_keys()) == EXPECTED_DESKTOP_PROVIDERS
    assert len(DESKTOP_PROVIDER_SPECS) == 10


def test_ibkr_is_not_registered_as_a_desktop_provider():
    assert "ibkr" not in desktop_provider_keys()
    assert "interactive-brokers" not in desktop_provider_keys()


def test_every_initial_plugin_is_desktop_family_only():
    assert {spec.family for spec in DESKTOP_PROVIDER_SPECS} == {ProviderFamily.DESKTOP}


def test_provider_keys_are_unique():
    keys = [spec.key for spec in DESKTOP_PROVIDER_SPECS]
    assert len(keys) == len(set(keys))
