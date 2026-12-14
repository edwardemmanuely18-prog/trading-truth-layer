from datetime import datetime, timezone

from ttl_windows_agent.catalogue import DESKTOP_PROVIDER_SPECS
from ttl_windows_agent.inventory_projection import build_inventory_projection
from ttl_windows_agent.models import AgentDiscoveryReport, DiscoveryStatus, InstalledApplication, ProviderDiscoveryResult
from ttl_windows_agent.provider_plugins import ProviderAccountSnapshot
from ttl_windows_agent.state import AgentStateStore


def _report_with_installations(version: str = "5.0"):
    providers = []
    for spec in DESKTOP_PROVIDER_SPECS:
        applications = ()
        if spec.key == "mt5":
            applications = tuple(
                InstalledApplication(
                    display_name=f"MetaTrader 5 - Broker {index}",
                    publisher="MetaQuotes",
                    display_version=version,
                    install_location=fr"C:\Private\Broker{index}\MetaTrader",
                )
                for index in range(8)
            )
        providers.append(
            ProviderDiscoveryResult(
                provider_key=spec.key,
                display_name=spec.display_name,
                family=spec.family,
                integration_kind=spec.integration_kind,
                status=DiscoveryStatus.INSTALLED if applications else DiscoveryStatus.NOT_DETECTED,
                installed_applications=applications,
            )
        )
    return AgentDiscoveryReport(
        agent_version="0.4.0",
        platform_name="Windows",
        architecture="AMD64",
        platform_supported=True,
        discovered_at=datetime.now(timezone.utc),
        providers=tuple(providers),
    )


def test_inventory_projection_reports_all_installations_but_limits_details(tmp_path):
    store = AgentStateStore(tmp_path / "state.json")
    projection = build_inventory_projection(_report_with_installations(), store)
    assert len(projection["providers"]) == 10
    serialized = str(projection).lower()
    assert "install_location" not in serialized
    assert "executable_path" not in serialized
    assert "process_id" not in serialized
    mt5 = next(item for item in projection["providers"] if item["provider_key"] == "mt5")
    assert mt5["installation_count"] == 8
    assert len(mt5["installations"]) == 5


def test_duplicate_native_logins_are_scoped_to_their_distinct_terminal_installations(tmp_path):
    store = AgentStateStore(tmp_path / "state.json")
    providers = []
    for spec in DESKTOP_PROVIDER_SPECS:
        applications = ()
        accounts = ()
        if spec.key == "mt5":
            applications = (
                InstalledApplication("MetaTrader 5 Broker A", "MetaQuotes", "5.0", r"C:\\BrokerA\\MetaTrader 5"),
                InstalledApplication("MetaTrader 5 Broker B", "MetaQuotes", "5.0", r"D:\\BrokerB\\MetaTrader 5"),
            )
            accounts = (
                ProviderAccountSnapshot(
                    account_id="12345678",
                    account_label="Account ••••5678",
                    broker_name="Broker A",
                    environment="demo",
                    connection_state="connected",
                    source="MetaTrader5.account_info",
                    installation_identity=r"C:\\BrokerA\\MetaTrader 5\\terminal64.exe",
                ),
                ProviderAccountSnapshot(
                    account_id="12345678",
                    account_label="Account ••••5678",
                    broker_name="Broker B",
                    environment="live",
                    connection_state="connected",
                    source="MetaTrader5.account_info",
                    installation_identity=r"D:\\BrokerB\\MetaTrader 5\\terminal64.exe",
                ),
            )
        providers.append(
            ProviderDiscoveryResult(
                provider_key=spec.key,
                display_name=spec.display_name,
                family=spec.family,
                integration_kind=spec.integration_kind,
                status=DiscoveryStatus.INSTALLED if applications else DiscoveryStatus.NOT_DETECTED,
                installed_applications=applications,
                provider_accounts=accounts,
            )
        )
    report = AgentDiscoveryReport(
        agent_version="0.4.0",
        platform_name="Windows",
        architecture="AMD64",
        platform_supported=True,
        discovered_at=datetime.now(timezone.utc),
        providers=tuple(providers),
    )

    projection = build_inventory_projection(report, store)
    mt5 = next(item for item in projection["providers"] if item["provider_key"] == "mt5")
    assert len(mt5["accounts"]) == 2
    assert mt5["accounts"][0]["account_ref"] != mt5["accounts"][1]["account_ref"]
    assert mt5["accounts"][0]["installation_ref"] != mt5["accounts"][1]["installation_ref"]
    serialized = str(mt5).lower()
    assert "c:\\\\brokera" not in serialized
    assert "d:\\\\brokerb" not in serialized
    assert "12345678" not in serialized


def test_installation_identifiers_are_stable_across_version_updates_and_paths_remain_local(tmp_path):
    store = AgentStateStore(tmp_path / "state.json")
    first = build_inventory_projection(_report_with_installations("5.0"), store)
    second = build_inventory_projection(_report_with_installations("5.1"), store)
    first_mt5 = next(item for item in first["providers"] if item["provider_key"] == "mt5")
    second_mt5 = next(item for item in second["providers"] if item["provider_key"] == "mt5")
    assert first_mt5["installations"][0]["installation_id"] == second_mt5["installations"][0]["installation_id"]
    assert "Private" not in str(first)
