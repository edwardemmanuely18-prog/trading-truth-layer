"""Pure, deterministic extraction rules for PTL institution-linked entity discovery.

The engine accepts already-registered Evidence Registry projections only. It
never calls an IEC provider, copies raw payloads, or creates PTL subjects or
relationships. Vehicles remain distinct and are never inferred to be Funds.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import re
import unicodedata
from typing import Any, Mapping


@dataclass(frozen=True, slots=True)
class FieldObservation:
    observation_kind: str
    field_path: str
    value: str


@dataclass(frozen=True, slots=True)
class EntityObservation:
    entity_kind: str
    native_entity_id: str | None
    display_name: str | None
    legal_name: str | None
    identity_basis: str
    identity_label: str | None
    field_observations: tuple[FieldObservation, ...]


@dataclass(frozen=True, slots=True)
class RelationshipObservation:
    relationship_id: str | None
    relationship_type: str | None
    parent_entity_ref: str | None
    child_entity_ref: str | None
    relationship_id_field_path: str | None
    relationship_type_field_path: str | None
    parent_ref_field_path: str | None
    child_ref_field_path: str | None


def _mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _text(value: Any) -> str | None:
    if value is None or isinstance(value, (dict, list, tuple, set, bool)):
        return None
    result = str(value).strip()
    return result or None


def _first_field(
    sources: tuple[tuple[str, Mapping[str, Any]], ...],
    keys: tuple[str, ...],
) -> tuple[str, str] | None:
    for source_name, source in sources:
        for key in keys:
            value = _text(source.get(key))
            if value is not None and len(value) <= 512:
                return f"{source_name}.{key}", value
    return None


def _all_fields(
    sources: tuple[tuple[str, Mapping[str, Any]], ...],
    keys: tuple[str, ...],
    kind: str,
) -> list[FieldObservation]:
    result: list[FieldObservation] = []
    seen: set[tuple[str, str]] = set()
    for source_name, source in sources:
        for key in keys:
            value = _text(source.get(key))
            if value is None or len(value) > 512:
                continue
            identity = (f"{source_name}.{key}", value)
            if identity in seen:
                continue
            seen.add(identity)
            result.append(FieldObservation(kind, identity[0], value))
    return result


def _json_payload(value: Any) -> Mapping[str, Any]:
    if isinstance(value, Mapping):
        return value
    if isinstance(value, str):
        try:
            decoded = json.loads(value)
        except (TypeError, ValueError):
            return {}
        return decoded if isinstance(decoded, Mapping) else {}
    return {}


def extract_entity_observations(
    *,
    metadata: Any,
    canonical_payload: Any,
) -> tuple[EntityObservation, ...]:
    """Extract explicitly typed Fund and Strategy identities from Registry data.

    Precedence matches the established PTL read-only diagnostics:
    source_fields -> source_scope -> metadata root -> canonical custom_fields,
    with canonical trading.strategy_id as a final Strategy fallback.
    Generic entity_id/entity_name are accepted only when entity_type explicitly
    says FUND or STRATEGY. VEHICLE is intentionally excluded.
    """
    meta = _json_payload(metadata)
    canonical = _json_payload(canonical_payload)
    source_fields = _mapping(meta.get("institutional_source_fields"))
    source_scope = _mapping(meta.get("institutional_source_scope"))
    custom_fields = _mapping(canonical.get("custom_fields"))
    trading = _mapping(canonical.get("trading"))
    common_sources: tuple[tuple[str, Mapping[str, Any]], ...] = (
        ("metadata.institutional_source_fields", source_fields),
        ("metadata.institutional_source_scope", source_scope),
        ("metadata", meta),
        ("canonical_payload.custom_fields", custom_fields),
    )
    strategy_sources = common_sources + (("canonical_payload.trading", trading),)

    explicit_entity_type = (_text(source_fields.get("entity_type"))
                            or _text(source_scope.get("entity_type"))
                            or _text(custom_fields.get("entity_type"))
                            or _text(meta.get("entity_type")) or "").upper()

    definitions = (
        {
            "kind": "FUND",
            "id_keys": ("fund_id",),
            "name_keys": ("fund_name", "fund_display_name"),
            "legal_keys": ("fund_legal_name",),
            "generic_type": "FUND",
            "generic_id_key": "entity_id",
            "generic_name_key": "entity_name",
        },
        {
            "kind": "STRATEGY",
            "id_keys": ("strategy_id",),
            "name_keys": ("strategy_name", "strategy_label", "strategy_code"),
            "legal_keys": (),
            "generic_type": "STRATEGY",
            "generic_id_key": "entity_id",
            "generic_name_key": "entity_name",
        },
    )

    result: list[EntityObservation] = []
    for definition in definitions:
        kind = definition["kind"]
        id_keys = definition["id_keys"]
        name_keys = definition["name_keys"]
        legal_keys = definition["legal_keys"]

        entity_sources = strategy_sources if kind == "STRATEGY" else common_sources
        native_field = _first_field(entity_sources, id_keys)
        display_field = _first_field(entity_sources, name_keys)
        legal_field = _first_field(entity_sources, legal_keys) if legal_keys else None

        if explicit_entity_type == definition["generic_type"]:
            if native_field is None:
                native_field = _first_field(
                    entity_sources,
                    (definition["generic_id_key"],),
                )
            if display_field is None:
                display_field = _first_field(
                    common_sources,
                    (definition["generic_name_key"],),
                )
            if legal_field is None:
                legal_field = _first_field(
                    common_sources,
                    ("legal_name",),
                )

        native_id = native_field[1] if native_field else None
        if native_id is not None and len(native_id) > 512:
            # The B1 identifier column is 512 characters. If the source-native
            # value cannot be represented, retain only an explicit name-only
            # candidate when a display/legal label exists.
            native_id = None
        display_name = display_field[1] if display_field else None
        legal_name = legal_field[1] if legal_field else None
        identity_label = display_name or legal_name
        if native_id is None and identity_label is None:
            continue

        fields: list[FieldObservation] = []
        fields.extend(_all_fields(entity_sources, id_keys, "IDENTIFIER"))
        fields.extend(_all_fields(entity_sources, name_keys, "DISPLAY_NAME"))
        if legal_keys:
            fields.extend(_all_fields(entity_sources, legal_keys, "LEGAL_NAME"))
        if explicit_entity_type == definition["generic_type"]:
            fields.extend(_all_fields(
                entity_sources,
                ("entity_id",),
                "IDENTIFIER",
            ))
            fields.extend(_all_fields(
                common_sources,
                ("entity_name",),
                "DISPLAY_NAME",
            ))
            fields.extend(_all_fields(
                common_sources,
                ("legal_name",),
                "LEGAL_NAME",
            ))

        # A name-only observation is intentionally unresolved; it is not given
        # a synthetic provider identifier and cannot be auto-linked.
        result.append(EntityObservation(
            entity_kind=kind,
            native_entity_id=native_id,
            display_name=display_name,
            legal_name=legal_name,
            identity_basis="SOURCE_NATIVE_ID" if native_id else "NAME_ONLY",
            identity_label=identity_label,
            field_observations=tuple(fields),
        ))
    return tuple(result)


def extract_relationship_observation(*, metadata: Any, canonical_payload: Any) -> RelationshipObservation | None:
    """Extract explicit source relationship markers without assigning semantics."""
    meta = _json_payload(metadata)
    _ = canonical_payload  # no canonical payload relationship inference in B2
    source_fields = _mapping(meta.get("institutional_source_fields"))
    # The existing IEC/PTL source diagnostics identify explicit relationship
    # assertions from institutional_source_fields. Do not infer relationship
    # semantics from generic scope or canonical custom fields.
    sources: tuple[tuple[str, Mapping[str, Any]], ...] = (
        ("metadata.institutional_source_fields", source_fields),
    )
    specs = (
        ("relationship_id", "relationship_id_field_path"),
        ("relationship_type", "relationship_type_field_path"),
        ("parent_entity_ref", "parent_ref_field_path"),
        ("child_entity_ref", "child_ref_field_path"),
    )
    found: dict[str, tuple[str, str] | None] = {
        key: _first_field(sources, (key,)) for key, _ in specs
    }
    if not any(found.values()):
        return None
    return RelationshipObservation(
        relationship_id=found["relationship_id"][1] if found["relationship_id"] else None,
        relationship_type=found["relationship_type"][1] if found["relationship_type"] else None,
        parent_entity_ref=found["parent_entity_ref"][1] if found["parent_entity_ref"] else None,
        child_entity_ref=found["child_entity_ref"][1] if found["child_entity_ref"] else None,
        relationship_id_field_path=found["relationship_id"][0] if found["relationship_id"] else None,
        relationship_type_field_path=found["relationship_type"][0] if found["relationship_type"] else None,
        parent_ref_field_path=found["parent_entity_ref"][0] if found["parent_entity_ref"] else None,
        child_ref_field_path=found["child_entity_ref"][0] if found["child_entity_ref"] else None,
    )


def normalize_name(value: str) -> str:
    normalized = unicodedata.normalize("NFKC", str(value or ""))
    return re.sub(r"\s+", " ", normalized).strip().casefold()


def sha256_text(value: str) -> str:
    return hashlib.sha256(str(value).encode("utf-8")).hexdigest()


def identity_key_sha256(
    *, workspace_id: int, institutional_profile_id: str, entity_kind: str,
    source_namespace_key: str, native_entity_id: str | None, identity_label: str | None,
) -> str:
    """Stable per-institution identity key; source namespace is not connection ID."""
    if native_entity_id:
        identity = {
            "basis": "SOURCE_NATIVE_ID",
            "entity_kind": entity_kind.upper(),
            "institutional_profile_id": institutional_profile_id,
            "native_entity_id": native_entity_id.strip(),
            "source_namespace_key": source_namespace_key,
            "workspace_id": int(workspace_id),
        }
    else:
        identity = {
            "basis": "NAME_ONLY",
            "entity_kind": entity_kind.upper(),
            "institutional_profile_id": institutional_profile_id,
            "normalized_name": normalize_name(identity_label or ""),
            "source_namespace_key": source_namespace_key,
            "workspace_id": int(workspace_id),
        }
    encoded = json.dumps(identity, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return sha256_text(encoded)


def value_fingerprint(value: str) -> str:
    return sha256_text(str(value))


def evidence_observation_fingerprint(
    *, workspace_id: int, institutional_profile_id: str, candidate_id: str,
    canonical_evidence_id: str, evidence_version: int, observation_kind: str,
    field_path: str, value_hash: str,
) -> str:
    payload = {
        "candidate_id": str(candidate_id),
        "canonical_evidence_id": canonical_evidence_id,
        "evidence_version": int(evidence_version),
        "field_path": field_path,
        "institutional_profile_id": institutional_profile_id,
        "observation_kind": observation_kind,
        "value_hash": value_hash,
        "workspace_id": int(workspace_id),
    }
    return sha256_text(json.dumps(payload, sort_keys=True, separators=(",", ":")))


def relationship_observation_fingerprint(
    *, workspace_id: int, institutional_profile_id: str, canonical_evidence_id: str,
    evidence_version: int, source_system_key: str, relationship: RelationshipObservation,
) -> str:
    payload = {
        "canonical_evidence_id": canonical_evidence_id,
        "child_entity_ref": relationship.child_entity_ref,
        "evidence_version": int(evidence_version),
        "institutional_profile_id": institutional_profile_id,
        "parent_entity_ref": relationship.parent_entity_ref,
        "relationship_id": relationship.relationship_id,
        "relationship_type": relationship.relationship_type,
        "source_system_key": source_system_key,
        "workspace_id": int(workspace_id),
    }
    return sha256_text(json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False))
