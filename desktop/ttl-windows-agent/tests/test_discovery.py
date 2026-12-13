from ttl_windows_agent.discovery import DiscoveryRegistry, DiscoveryService, ManifestDiscoveryPlugin
from ttl_windows_agent.models import (
    DiscoveryStatus,
    HostInventory,
    InstalledApplication,
    ProviderFamily,
    RunningProcess,
)
from ttl_windows_agent.catalogue import get_desktop_provider_spec


def test_mt5_multiple_installations_and_running_instances_are_preserved():
    inventory = HostInventory(
        platform_name="Windows",
        architecture="AMD64",
        platform_supported=True,
        installed_applications=(
            InstalledApplication("MetaTrader 5", "MetaQuotes", "5.0", r"C:\Apps\BrokerA\MetaTrader 5"),
            InstalledApplication("MetaTrader 5 Terminal", "MetaQuotes", "5.0", r"D:\Trading\BrokerB\MetaTrader 5"),
        ),
        running_processes=(
            RunningProcess(101, "terminal64.exe", r"C:\Apps\BrokerA\MetaTrader 5\terminal64.exe"),
            RunningProcess(202, "terminal64.exe", r"D:\Trading\BrokerB\MetaTrader 5\terminal64.exe"),
        ),
    )

    report = DiscoveryService().scan(inventory)
    mt5 = next(item for item in report.providers if item.provider_key == "mt5")

    assert mt5.status is DiscoveryStatus.RUNNING
    assert len(mt5.installed_applications) == 2
    assert len(mt5.running_instances) == 2


def test_mt4_terminal_name_requires_an_mt4_specific_path_marker():
    spec = get_desktop_provider_spec("mt4")
    assert spec.matches_process("terminal.exe", r"C:\Program Files\MetaTrader 4\terminal.exe")
    assert not spec.matches_process("terminal.exe", r"C:\Unrelated\App\terminal.exe")


def test_installed_provider_is_reported_when_not_running():
    inventory = HostInventory(
        platform_name="Windows",
        architecture="AMD64",
        platform_supported=True,
        installed_applications=(InstalledApplication("NinjaTrader 8", "NinjaTrader", "8.1"),),
        running_processes=(),
    )
    report = DiscoveryService().scan(inventory)
    ninja = next(item for item in report.providers if item.provider_key == "ninjatrader")
    assert ninja.status is DiscoveryStatus.INSTALLED
    assert len(ninja.running_instances) == 0


def test_default_report_contains_all_ten_plugins_even_when_none_are_detected():
    inventory = HostInventory(
        platform_name="Windows",
        architecture="AMD64",
        platform_supported=True,
    )
    report = DiscoveryService().scan(inventory)
    assert len(report.providers) == 10
    assert all(item.status is DiscoveryStatus.NOT_DETECTED for item in report.providers)


def test_public_projection_omits_windows_paths_and_process_ids():
    inventory = HostInventory(
        platform_name="Windows",
        architecture="AMD64",
        platform_supported=True,
        installed_applications=(
            InstalledApplication("MetaTrader 5", install_location=r"C:\Users\Alice\Broker\MetaTrader 5"),
        ),
        running_processes=(
            RunningProcess(9001, "terminal64.exe", r"C:\Users\Alice\Broker\MetaTrader 5\terminal64.exe"),
        ),
    )
    report = DiscoveryService().scan(inventory)
    payload = report.to_dict()

    mt5_public = next(item for item in payload["providers"] if item["provider_key"] == "mt5")
    assert "install_location" not in mt5_public["installed_applications"][0]
    assert "process_id" not in mt5_public["running_instances"][0]
    assert "executable_path" not in mt5_public["running_instances"][0]
    assert mt5_public["installation_count"] == 1
    assert mt5_public["running_instance_count"] == 1

    local_payload = report.to_dict(include_local_paths=True)
    mt5_local = next(item for item in local_payload["providers"] if item["provider_key"] == "mt5")
    assert mt5_local["installed_applications"][0]["install_location"] == r"C:\Users\Alice\Broker\MetaTrader 5"
    assert mt5_local["running_instances"][0]["process_id"] == 9001
    assert mt5_local["running_instances"][0]["executable_path"] == r"C:\Users\Alice\Broker\MetaTrader 5\terminal64.exe"


def test_discovery_registry_rejects_gateway_family_plugins():
    class GatewayPlugin:
        spec = get_desktop_provider_spec("mt5")

        def discover(self, inventory):
            raise AssertionError("must not be called")

    plugin = GatewayPlugin()
    plugin.spec = type(plugin.spec)(
        key="ibkr",
        display_name="Interactive Brokers",
        family=ProviderFamily.GATEWAY,
        integration_kind=plugin.spec.integration_kind,
        registry_match_terms=("Interactive Brokers",),
        process_names=("tws.exe",),
    )

    try:
        DiscoveryRegistry((plugin,))
    except ValueError as exc:
        assert "Gateway providers" in str(exc)
    else:
        raise AssertionError("Gateway plugin was accepted into the Desktop catalogue")


def test_host_inventory_collection_timestamp_uses_a_per_instance_factory():
    first = HostInventory(platform_name="Windows", architecture="AMD64", platform_supported=True)
    second = HostInventory(platform_name="Windows", architecture="AMD64", platform_supported=True)
    assert first.collected_at is not second.collected_at
