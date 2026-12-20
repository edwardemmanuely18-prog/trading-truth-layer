from pathlib import Path

from msix.startup_launcher import build_background_command, launch_background


def test_msix_startup_launcher_starts_agent_in_background_mode(tmp_path: Path):
    launcher = tmp_path / "TTLWindowsAgentStartup.exe"
    agent = tmp_path / "TTLWindowsAgent.exe"
    launcher.write_bytes(b"launcher")
    agent.write_bytes(b"agent")

    calls = []
    status = launch_background(
        launcher_path=launcher,
        platform_name="Windows",
        popen=lambda command, **kwargs: calls.append((command, kwargs)),
    )

    assert status == 0
    assert calls == [
        (
            [str(agent.resolve()), "run", "--tray", "--background"],
            {"cwd": str(tmp_path.resolve()), "close_fds": True},
        )
    ]


def test_msix_startup_launcher_fails_closed_when_agent_binary_is_missing(tmp_path: Path):
    launcher = tmp_path / "TTLWindowsAgentStartup.exe"
    launcher.write_bytes(b"launcher")

    calls = []
    status = launch_background(
        launcher_path=launcher,
        platform_name="Windows",
        popen=lambda command, **kwargs: calls.append(command),
    )

    assert status == 3
    assert calls == []


def test_msix_startup_launcher_is_windows_only(tmp_path: Path):
    status = launch_background(
        launcher_path=tmp_path / "TTLWindowsAgentStartup.exe",
        platform_name="Linux",
        popen=lambda command, **kwargs: None,
    )

    assert status == 2
