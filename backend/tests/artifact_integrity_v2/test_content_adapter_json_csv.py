from __future__ import annotations

import json

import pytest

from app.services.artifact_integrity_v2.content_adapters import (
    AdapterLimits,
    ContentAdapterError,
    ContentSecurityError,
    CsvAdapter,
    JsonAdapter,
)


def test_json_adapter_preserves_canonical_structure_and_node_fingerprints():
    content = b'{"account":{"id":7,"name":"Aurum"},"active":true,"items":["x","y"]}'
    result = JsonAdapter().inspect(content, "application/json", "claim.json")
    assert result.format_family == "JSON"
    assert result.canonical_snapshot_bytes.startswith(b'{"adapter_id":"TTL_JSON_ADAPTER"')
    assert any(c.component_type == "JSON_OBJECT" for c in result.components)
    assert any(c.component_type == "JSON_ARRAY" for c in result.components)
    assert any(c.component_type == "JSON_SCALAR" for c in result.components)


def test_json_adapter_normalizes_decimal_tokens_without_binary_float():
    result = JsonAdapter().inspect(b'{"amount":12.3400}', "application/json", "amount.json")
    assert b'"value":"12.3400"' in result.canonical_snapshot_bytes


def test_json_adapter_rejects_duplicate_keys_and_nonstandard_constants():
    with pytest.raises(ContentAdapterError, match="duplicate"):
        JsonAdapter().inspect(b'{"a":1,"a":2}', "application/json", "dup.json")
    with pytest.raises(ContentAdapterError, match="non-standard"):
        JsonAdapter().inspect(b'{"a":NaN}', "application/json", "nan.json")


def test_json_adapter_enforces_depth_and_node_limits():
    limits = AdapterLimits(max_json_depth=2, max_json_nodes=100, max_components=100)
    with pytest.raises(ContentSecurityError, match="depth"):
        JsonAdapter(limits).inspect(b'{"a":{"b":{"c":1}}}', "application/json", "deep.json")


def test_csv_adapter_preserves_rows_and_cells_as_strings():
    result = CsvAdapter().inspect(b"id,amount\r\n001,12.50\r\n002,13.00\r\n", "text/csv", "ledger.csv")
    assert result.format_family == "CSV"
    assert result.extracted_text_characters > 0
    assert len([c for c in result.components if c.component_type == "CSV_ROW"]) == 3
    assert b'"001"' in result.canonical_snapshot_bytes


def test_csv_adapter_rejects_invalid_utf8_and_row_limit():
    with pytest.raises(ContentAdapterError, match="UTF-8"):
        CsvAdapter().inspect(b"\xff", "text/csv", "bad.csv")
    with pytest.raises(ContentSecurityError, match="row count"):
        CsvAdapter(AdapterLimits(max_components=1)).inspect(b"a\nb\n", "text/csv", "rows.csv")


def test_json_adapter_preserves_arbitrary_unicode_source_keys():
    result = JsonAdapter().inspect('{"clé avec espace":"valeur","路径":{"✓":1}}'.encode("utf-8"),
                                  "application/json", "unicode.json")
    assert "clé avec espace".encode("utf-8") in result.canonical_snapshot_bytes
    assert "路径".encode("utf-8") in result.canonical_snapshot_bytes
