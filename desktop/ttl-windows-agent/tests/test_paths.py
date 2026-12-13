from pathlib import Path

from ttl_windows_agent.paths import AgentPaths


def test_windows_paths_use_local_appdata():
    paths = AgentPaths.from_environment(
        {"LOCALAPPDATA": r"C:\Users\Example\AppData\Local"},
        system="Windows",
    )
    assert paths.root == Path(r"C:\Users\Example\AppData\Local") / "Trading Truth Layer" / "Windows Agent"


def test_non_windows_paths_use_xdg_state_home():
    paths = AgentPaths.from_environment(
        {"XDG_STATE_HOME": "/tmp/state"},
        system="Linux",
    )
    assert paths.root == Path("/tmp/state") / "Trading Truth Layer" / "Windows Agent"
