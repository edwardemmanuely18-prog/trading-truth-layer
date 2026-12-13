import json
import zipfile

from ttl_windows_agent.paths import AgentPaths
from ttl_windows_agent.state import AgentStateStore
from ttl_windows_agent.support import create_support_bundle


def test_support_bundle_uses_allowlisted_state_fields_only(tmp_path):
    paths = AgentPaths(tmp_path / "agent")
    paths.ensure_directories()
    store = AgentStateStore(paths.state_file)
    store.initialize(pid=321)
    store.update(
        last_scan_summary={"provider_count": 10},
        customer_secret="should-not-be-exported",
        local_path=r"C:\Users\Alice\Desktop",
    )
    paths.log_file.write_text("Agent started\n", encoding="utf-8")

    bundle = create_support_bundle(paths)
    with zipfile.ZipFile(bundle) as archive:
        names = set(archive.namelist())
        assert "diagnostics.json" in names
        assert "logs/agent.log" in names
        payload = json.loads(archive.read("diagnostics.json"))

    assert payload["state"]["status"] == "starting"
    assert "customer_secret" not in payload["state"]
    assert "local_path" not in payload["state"]
    assert "pid" not in payload["state"]
    assert "Alice" not in str(payload)
