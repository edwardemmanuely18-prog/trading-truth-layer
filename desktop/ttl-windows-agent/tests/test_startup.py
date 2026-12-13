import pytest

from ttl_windows_agent.startup import (
    StartupRegistrationError,
    install_startup,
    remove_startup,
)


class FakeWinReg:
    HKEY_CURRENT_USER = object()
    KEY_SET_VALUE = 2
    REG_SZ = 1

    def __init__(self):
        self.values = {}
        self.closed = 0

    def CreateKeyEx(self, root, path, reserved, access):
        assert root is self.HKEY_CURRENT_USER
        self.key_path = path
        return "fake-key"

    def SetValueEx(self, key, name, reserved, value_type, value):
        self.values[name] = value

    def OpenKey(self, root, path, reserved, access):
        if not self.values:
            raise FileNotFoundError
        return "fake-key"

    def DeleteValue(self, key, name):
        if name not in self.values:
            raise FileNotFoundError
        del self.values[name]

    def CloseKey(self, key):
        self.closed += 1


def test_startup_registration_is_per_user_and_uses_packaged_binary(tmp_path):
    executable = tmp_path / "TTLWindowsAgent.exe"
    executable.write_bytes(b"test-binary")
    fake = FakeWinReg()
    command = install_startup(executable=executable, platform_name="Windows", winreg_module=fake)
    assert fake.key_path == r"Software\Microsoft\Windows\CurrentVersion\Run"
    assert "TTLWindowsAgent.exe" in command
    assert "run" in command and "--tray" in command and "--background" in command
    assert fake.closed == 1


def test_console_companion_startup_registration_targets_windowed_tray_binary(tmp_path, monkeypatch):
    tray_exe = tmp_path / "TTLWindowsAgent.exe"
    cli_exe = tmp_path / "TTLWindowsAgentCLI.exe"
    tray_exe.write_bytes(b"tray")
    cli_exe.write_bytes(b"cli")
    monkeypatch.setattr("ttl_windows_agent.startup.sys.frozen", True, raising=False)
    monkeypatch.setattr("ttl_windows_agent.startup.sys.executable", str(cli_exe))
    fake = FakeWinReg()
    command = install_startup(platform_name="Windows", winreg_module=fake)
    assert "TTLWindowsAgent.exe" in command
    assert "TTLWindowsAgentCLI.exe" not in command


def test_startup_refuses_source_run_without_packaged_executable(monkeypatch):
    monkeypatch.setattr("ttl_windows_agent.startup.sys.frozen", False, raising=False)
    with pytest.raises(StartupRegistrationError, match="source/development"):
        install_startup(platform_name="Windows", winreg_module=FakeWinReg())


def test_startup_is_not_supported_on_non_windows():
    with pytest.raises(StartupRegistrationError, match="only on Windows"):
        install_startup(platform_name="Linux", winreg_module=FakeWinReg())


def test_remove_startup_is_idempotent_when_missing():
    assert remove_startup(platform_name="Windows", winreg_module=FakeWinReg()) is False
