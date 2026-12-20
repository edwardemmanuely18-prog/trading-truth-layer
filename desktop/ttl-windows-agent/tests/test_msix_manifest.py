from __future__ import annotations

from pathlib import Path
from xml.etree import ElementTree as ET


MANIFEST_PATH = (
    Path(__file__).resolve().parents[1]
    / "msix"
    / "Package.appxmanifest.template.xml"
)


def test_msix_manifest_declares_x64_packaged_full_trust_agent():
    root = ET.parse(MANIFEST_PATH).getroot()

    identity = next(node for node in root if node.tag.endswith("Identity"))
    assert identity.attrib["Name"] == "__PACKAGE_NAME__"
    assert identity.attrib["Publisher"] == "__PUBLISHER__"
    assert identity.attrib["ProcessorArchitecture"] == "x64"

    application = next(
        node for node in root.iter()
        if node.tag.endswith("Application")
    )
    assert application.attrib["Id"] == "TTLWindowsAgent"
    assert application.attrib["Executable"] == "TTLWindowsAgent.exe"

    runtime = next(
        value for node in application.iter()
        for key, value in node.attrib.items()
        if key.endswith("RuntimeBehavior")
    )
    trust = next(
        value for node in application.iter()
        for key, value in node.attrib.items()
        if key.endswith("TrustLevel")
    )
    assert runtime == "packagedClassicApp"
    assert trust == "mediumIL"


def test_msix_startup_task_is_registered_but_disabled_by_default():
    root = ET.parse(MANIFEST_PATH).getroot()

    extension = next(
        node for node in root.iter()
        if node.tag.endswith("Extension")
        and node.attrib.get("Category") == "windows.startupTask"
    )
    task = next(
        node for node in extension
        if node.tag.endswith("StartupTask")
    )

    assert extension.attrib["Executable"] == "TTLWindowsAgentStartup.exe"
    assert task.attrib["TaskId"] == "TTLWindowsAgentStartup"
    assert task.attrib["Enabled"].casefold() == "false"
    assert task.attrib["DisplayName"] == "TTL Windows Agent"


def test_msix_manifest_uses_only_documented_full_trust_capability():
    root = ET.parse(MANIFEST_PATH).getroot()
    capabilities = [
        node.attrib.get("Name")
        for node in root.iter()
        if node.tag.endswith("Capability")
    ]

    assert capabilities == ["runFullTrust"]
    assert "broadFileSystemAccess" not in capabilities
