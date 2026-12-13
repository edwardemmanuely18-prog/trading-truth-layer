"""Read-only Windows application and process inventory."""

from __future__ import annotations

import platform
from typing import Any

import psutil

from .models import HostInventory, InstalledApplication, RunningProcess


_UNINSTALL_KEY = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"


def _read_registry_value(winreg: Any, key: Any, name: str) -> str | None:
    try:
        value, _ = winreg.QueryValueEx(key, name)
    except OSError:
        return None
    if value is None:
        return None
    return str(value).strip() or None


def _collect_installed_applications() -> tuple[InstalledApplication, ...]:
    """Read standard uninstall metadata; never executes uninstall commands."""
    try:
        import winreg
    except ImportError:
        return ()

    roots = (
        ("HKLM", winreg.HKEY_LOCAL_MACHINE),
        ("HKCU", winreg.HKEY_CURRENT_USER),
    )
    views = (
        getattr(winreg, "KEY_WOW64_64KEY", 0),
        getattr(winreg, "KEY_WOW64_32KEY", 0),
    )
    records: dict[tuple[str, str | None], InstalledApplication] = {}

    for root_name, root in roots:
        for view in set(views):
            try:
                parent = winreg.OpenKey(
                    root,
                    _UNINSTALL_KEY,
                    0,
                    winreg.KEY_READ | view,
                )
            except OSError:
                continue

            with parent:
                index = 0
                while True:
                    try:
                        subkey_name = winreg.EnumKey(parent, index)
                    except OSError:
                        break
                    index += 1

                    try:
                        subkey = winreg.OpenKey(parent, subkey_name, 0, winreg.KEY_READ)
                    except OSError:
                        continue

                    with subkey:
                        display_name = _read_registry_value(winreg, subkey, "DisplayName")
                        if not display_name:
                            continue
                        publisher = _read_registry_value(winreg, subkey, "Publisher")
                        version = _read_registry_value(winreg, subkey, "DisplayVersion")
                        install_location = _read_registry_value(winreg, subkey, "InstallLocation")
                        record = InstalledApplication(
                            display_name=display_name,
                            publisher=publisher,
                            display_version=version,
                            install_location=install_location,
                            source=f"windows_uninstall_registry:{root_name}",
                        )
                        records[(display_name.casefold(), install_location)] = record

    return tuple(sorted(records.values(), key=lambda item: item.display_name.casefold()))


def _collect_running_processes() -> tuple[RunningProcess, ...]:
    records: list[RunningProcess] = []
    for process in psutil.process_iter(attrs=["pid", "name", "exe"]):
        try:
            info = process.info
            name = str(info.get("name") or "").strip()
            if not name:
                continue
            records.append(
                RunningProcess(
                    process_id=int(info["pid"]),
                    name=name,
                    executable_path=info.get("exe"),
                )
            )
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess, KeyError, TypeError, ValueError):
            continue
    return tuple(sorted(records, key=lambda item: (item.name.casefold(), item.process_id)))


def collect_host_inventory() -> HostInventory:
    """Collect the minimum local inventory needed for provider discovery.

    The scanner is intentionally read-only. It does not inspect process
    command lines, environment variables, memory, browser profiles, cookies,
    credential stores, or terminal/account secrets.
    """
    platform_name = platform.system()
    supported = platform_name.casefold() == "windows"
    if not supported:
        return HostInventory(
            platform_name=platform_name,
            architecture=platform.machine(),
            platform_supported=False,
        )

    return HostInventory(
        platform_name=platform_name,
        architecture=platform.machine(),
        platform_supported=True,
        installed_applications=_collect_installed_applications(),
        running_processes=_collect_running_processes(),
    )
