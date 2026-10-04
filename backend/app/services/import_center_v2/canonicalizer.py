from __future__ import annotations

import hashlib
import json
from typing import Any, Mapping


def _get(row: Mapping[str, Any], field_name: str) -> Any:
    if field_name in row:
        return row[field_name]
    lower = {str(key).strip().lower(): value for key, value in row.items()}
    return lower.get(field_name.strip().lower())


def canonicalize_row(
    *,
    row: Mapping[str, Any],
    row_index: int,
    artifact_id: str,
    workspace_id: int,
    psc: Mapping[str, Any],
    profile: Mapping[str, Any],
) -> dict[str, Any]:
    rules = profile.get("coverage_rules_json") or {}
    mapping = rules.get("field_mapping") if isinstance(rules, Mapping) else {}
    if not isinstance(mapping, Mapping):
        mapping = {}

    evidence_type = str(
        rules.get("evidence_type")
        or profile.get("report_family")
        or "IMPORTED_REPORT"
    ).upper()

    canonical: dict[str, Any] = {
        "identity": {
            "canonical_evidence_id": f"import:{artifact_id}:{row_index}",
            "evidence_id": f"import:{artifact_id}:{row_index}",
            "workspace_id": workspace_id,
            "provider_source_context_id": psc["psc_id"],
            "provider_id": psc["provider_id"],
        },
        "provider": {
            "provider_id": psc["provider_id"],
            "provider_name": psc["provider_name"],
            "vendor": psc["vendor"],
            "system_name": psc["system_name"],
            "environment": psc["environment"],
        },
        "evidence_type": evidence_type,
        "provenance": {
            "origin": "CONTROLLED_IMPORT",
            "provider_source_context_id": psc["psc_id"],
            "profile_id": profile["profile_id"],
            "artifact_id": artifact_id,
            "acquisition_method": "IMPORT_CENTER_V2",
        },
    }

    for semantic_path, source_field in mapping.items():
        value = _get(row, str(source_field))
        if value is None:
            continue
        parts = [part for part in str(semantic_path).split(".") if part]
        if not parts:
            continue
        cursor = canonical
        for part in parts[:-1]:
            cursor = cursor.setdefault(part, {})
        cursor[parts[-1]] = value

    mapped_fields = {str(value).strip().lower() for value in mapping.values()}
    canonical["custom_fields"] = {
        key: value
        for key, value in row.items()
        if str(key).strip().lower() not in mapped_fields
    }
    payload = json.dumps(canonical, sort_keys=True, separators=(",", ":"), default=str).encode()
    canonical["integrity"] = {
        "payload_hash": hashlib.sha256(payload).hexdigest(),
        "row_index": row_index,
    }
    return canonical
