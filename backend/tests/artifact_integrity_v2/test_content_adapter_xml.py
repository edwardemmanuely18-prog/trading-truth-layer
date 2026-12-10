from __future__ import annotations

import pytest

from app.services.artifact_integrity_v2.content_adapters import (
    AdapterLimits, ContentSecurityError, XmlAdapter,
)


def test_xml_adapter_preserves_hierarchy_attributes_text_and_components():
    payload = b'<claim id="CLM-01"><status>VERIFIED</status><amount currency="USD">125.50</amount></claim>'
    result = XmlAdapter().inspect(payload, "application/xml", "claim.xml")
    assert result.format_family == "XML"
    assert b"CLM-01" in result.canonical_snapshot_bytes
    assert b"VERIFIED" in result.canonical_snapshot_bytes
    assert b"125.50" in result.canonical_snapshot_bytes
    assert len(result.components) == 3
    assert all(c.component_type == "XML_ELEMENT" for c in result.components)


def test_xml_adapter_rejects_dtd_and_entity_declarations():
    payload = b'<!DOCTYPE claim [<!ENTITY x "expanded">]><claim>&x;</claim>'
    with pytest.raises(ContentSecurityError, match="DTD or entity"):
        XmlAdapter().inspect(payload, "application/xml", "claim.xml")


def test_xml_adapter_enforces_depth_and_element_limits():
    with pytest.raises(ContentSecurityError, match="nesting depth"):
        XmlAdapter(AdapterLimits(max_json_depth=1)).inspect(b'<a><b><c/></b></a>', "application/xml", "deep.xml")
    with pytest.raises(ContentSecurityError, match="element count"):
        XmlAdapter(AdapterLimits(max_components=2)).inspect(b'<a><b/><c/></a>', "application/xml", "many.xml")
