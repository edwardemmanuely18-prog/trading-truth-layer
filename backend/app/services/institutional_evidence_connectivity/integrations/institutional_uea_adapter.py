"""Translate validated institutional-source objects into canonical UEA RawEvidence.

This adapter contains no transport, acquisition routing, claim decision or persistence
logic. It translates one validated native record at a time into TTL's existing UEA
transport contract and preserves the source-native payload and lineage metadata.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any, Mapping, Sequence
from uuid import uuid4

from app.services.universal_evidence_adapter.domain.transport.raw_evidence import (
    EvidenceTiming,
    EvidenceType,
    ProviderIdentifiers,
    RawEvidence,
)
from app.services.universal_evidence_adapter.domain.transport.raw_metadata_builder import (
    RawMetadataBuilder,
)
from ..contracts.common import ContractValidationError, assert_no_secret_material
from ..contracts.source_environment import (
    SOURCE_ENVIRONMENT_CLASSIFICATION_VERSION,
    normalize_source_environment,
)


def _iso(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        if value.tzinfo is None or value.utcoffset() is None:
            raise ContractValidationError("institutional source timestamps must be timezone-aware")
        return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    return str(value)


def _json(value: Any) -> str:
    try:
        return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise ContractValidationError("institutional source payload must be finite JSON data") from exc


class InstitutionalRawEvidenceAdapter:
    """Build typed RawEvidence objects for the existing UEA pipeline."""

    ADAPTER_FAMILY = "INSTITUTIONAL_SOURCE_ADAPTER"
    TRANSPORT = "INSTITUTIONAL_SOURCE_HTTPS_JSON"

    def __init__(self, *, metadata_builder: RawMetadataBuilder | None = None) -> None:
        self.metadata_builder = metadata_builder or RawMetadataBuilder()

    def adapt_records(
        self,
        *,
        records: Sequence[Mapping[str, Any]],
        workspace_id: int,
        institutional_profile_id: str,
        source_node_id: str,
        psc_id: str,
        connection_id: str,
        source_system_id: str,
        source_schema_version: str,
        acquired_at: datetime,
        source_environment: str = "UNKNOWN",
        source_environment_label: str | None = None,
        source_native_family: str | None = None,
        semantic_mapping_status: str | None = None,
        capability_snapshot_sha256: str | None = None,
        source_profile_id: str | None = None,
        source_evidence_profile_version: int | None = None,
        source_adapter_ref: str | None = None,
        proof_alternative_group_id: str | None = None,
        proof_alternative_id: str | None = None,
        proof_alternative_contract: Mapping[str, Any] | None = None,
        proof_alternative_registry_contracts: Sequence[Mapping[str, Any]] = (),
    ) -> tuple[RawEvidence, ...]:
        if workspace_id <= 0:
            raise ContractValidationError("institutional evidence requires a positive workspace_id")
        if not all(str(value).strip() for value in (institutional_profile_id, source_node_id, psc_id, connection_id, source_system_id, source_schema_version)):
            raise ContractValidationError("institutional evidence requires complete source/profile/connection lineage")
        if acquired_at.tzinfo is None or acquired_at.utcoffset() is None:
            raise ContractValidationError("acquired_at must be timezone-aware")
        proof_fields = (
            source_profile_id,
            source_evidence_profile_version,
            source_adapter_ref,
            proof_alternative_group_id,
            proof_alternative_id,
        )
        if any(value is not None for value in proof_fields):
            if (
                not isinstance(source_profile_id, str) or not source_profile_id.strip()
                or isinstance(source_evidence_profile_version, bool)
                or not isinstance(source_evidence_profile_version, int)
                or source_evidence_profile_version < 1
                or not isinstance(source_adapter_ref, str) or not source_adapter_ref.strip()
                or not isinstance(proof_alternative_group_id, str) or not proof_alternative_group_id.strip()
                or not isinstance(proof_alternative_id, str) or not proof_alternative_id.strip()
            ):
                raise ContractValidationError(
                    "source-qualified raw evidence requires a complete approved profile, adapter and alternative identity"
                )
        if proof_alternative_id is not None:
            from app.services.claim_operations_v2.proof_alternative_registry import ProofAlternative
            try:
                proof_contract = ProofAlternative.from_payload(proof_alternative_contract or {})
            except Exception as exc:
                raise ContractValidationError("institutional raw evidence proof contract is missing or invalid") from exc
            if (
                proof_contract.alternative_id != proof_alternative_id
                or proof_contract.group_id != proof_alternative_group_id
                or proof_contract.source_profile_id != source_profile_id
                or proof_contract.source_evidence_profile_version != source_evidence_profile_version
                or proof_contract.source_adapter_ref != source_adapter_ref
                or proof_contract.source_adapter_family != self.ADAPTER_FAMILY
            ):
                raise ContractValidationError("institutional raw evidence proof contract does not match selected source qualification")
            proof_contract_payload = proof_contract.to_payload()
        else:
            if proof_alternative_contract is not None:
                raise ContractValidationError("proof contract cannot be supplied without a selected proof alternative")
            proof_contract_payload = None
        registry_payloads = tuple(proof_alternative_registry_contracts or ())
        if len(registry_payloads) > 500:
            raise ContractValidationError("institutional proof registry cannot exceed 500 alternatives")
        if registry_payloads:
            if proof_contract_payload is None:
                raise ContractValidationError("institutional proof registry requires a selected proof alternative")
            from app.services.claim_operations_v2.proof_alternative_registry import ProofAlternative
            try:
                registry_alternatives = tuple(
                    ProofAlternative.from_payload(payload)
                    for payload in registry_payloads
                )
                selected_contract = ProofAlternative.from_payload(proof_contract_payload)
            except Exception as exc:
                raise ContractValidationError("institutional proof registry contains an invalid contract") from exc
            ids = [item.alternative_id for item in registry_alternatives]
            if len(ids) != len(set(ids)):
                raise ContractValidationError("institutional proof registry contains duplicate alternative IDs")
            if len({item.registry_version for item in registry_alternatives}) != 1 or len({item.claim_type for item in registry_alternatives}) != 1:
                raise ContractValidationError("institutional proof registry must contain one claim type and one registry version")
            if not any(
                item.alternative_id == selected_contract.alternative_id
                and item.fingerprint == selected_contract.fingerprint
                for item in registry_alternatives
            ):
                raise ContractValidationError("selected institutional proof contract is missing from the approved proof registry")
            registry_payloads = tuple(dict(payload) for payload in registry_payloads)
        acquired_at = acquired_at.astimezone(timezone.utc)
        canonical_environment, preserved_environment_label = normalize_source_environment(
            source_environment,
            label=source_environment_label,
        )

        synchronization_id = f"iec-sync:{uuid4().hex}"
        synchronization_session = f"iec-connection:{connection_id}"
        synchronization_batch = f"iec-batch:{uuid4().hex}"
        output: list[RawEvidence] = []
        for index, record in enumerate(records):
            if not isinstance(record, Mapping):
                raise ContractValidationError("institutional source record must be an object")
            record_type = str(record.get("record_type") or "").strip().upper()
            native_id = str(record.get("source_record_id") or "").strip()
            observed_at = record.get("observed_at")
            effective_at = record.get("effective_at")
            scope = record.get("scope") or {}
            fields = record.get("fields") or {}
            raw_payload = record.get("raw_payload") or {}
            if not record_type or not native_id:
                raise ContractValidationError("institutional source record requires its native type and identifier")
            if not isinstance(scope, Mapping) or not isinstance(fields, Mapping) or not isinstance(raw_payload, Mapping):
                raise ContractValidationError("institutional record scope, fields and raw_payload must be objects")
            if not isinstance(observed_at, datetime):
                raise ContractValidationError("institutional source record observed_at must be normalized to datetime")
            if observed_at.tzinfo is None or observed_at.utcoffset() is None:
                raise ContractValidationError("institutional source record observed_at must be timezone-aware")
            if effective_at is not None and (not isinstance(effective_at, datetime) or effective_at.tzinfo is None or effective_at.utcoffset() is None):
                raise ContractValidationError("institutional source record effective_at must be a timezone-aware datetime")

            scope_doc = dict(scope)
            fields_doc = dict(fields)
            raw_doc = dict(raw_payload)
            assert_no_secret_material(scope_doc, field_name="institutional_source_record.scope")
            assert_no_secret_material(fields_doc, field_name="institutional_source_record.fields")
            assert_no_secret_material(raw_doc, field_name="institutional_source_record.raw_payload")
            source_raw_text = _json(raw_doc)
            source_raw_hash = hashlib.sha256(source_raw_text.encode("utf-8")).hexdigest()
            identity_material = {
                "workspace_id": workspace_id,
                "institutional_profile_id": institutional_profile_id,
                "source_node_id": source_node_id,
                "psc_id": psc_id,
                # Connection identity is acquisition provenance, not source-record
                # identity. Rotating connection credentials must not duplicate the
                # same native source observation in the Evidence Registry.
                "source_system_id": source_system_id,
                "source_schema_version": source_schema_version,
                # Canonical environment is part of evidence identity. Preserve the
                # source's free-form environment label in lineage only so label
                # spelling changes do not create duplicate observations.
                "institutional_source_environment": canonical_environment,
                "record_type": record_type,
                "source_record_id": native_id,
                "observed_at": _iso(observed_at),
                "effective_at": _iso(effective_at),
                "scope": scope_doc,
                "fields": fields_doc,
                "raw_payload_hash": source_raw_hash,
            }
            evidence_hash = hashlib.sha256(_json(identity_material).encode("utf-8")).hexdigest()
            payload_size = len(source_raw_text.encode("utf-8"))
            lineage = {
                "acquisition_type": "INSTITUTIONAL_SOURCE",
                "evidence_kind": "RAW_EVIDENCE",
                "dispatch_family": self.ADAPTER_FAMILY,
                "source_adapter_family": self.ADAPTER_FAMILY,
                "institutional_profile_id": institutional_profile_id,
                "source_node_id": source_node_id,
                "psc_id": psc_id,
                "provider_source_context_id": psc_id,
                "institutional_source_connection_id": connection_id,
                "institutional_source_system_id": source_system_id,
                "institutional_source_record_id": native_id,
                "institutional_source_record_type": record_type,
                "institutional_source_schema_version": source_schema_version,
                "source_schema_version": source_schema_version,
                "institutional_source_scope": scope_doc,
                "institutional_source_fields": fields_doc,
                # The original source payload is recoverable after UEA canonicalization.
                "institutional_source_raw_payload": raw_doc,
                "source_native_payload_hash": source_raw_hash,
                "raw_payload_hash": source_raw_hash,
                # This flag is written only after TTL canonicalizes and hashes the
                # exact source payload above. It records intake integrity, not
                # source authority or independence.
                "proof_integrity_valid": True,
                "proof_integrity_basis": "TTL_CANONICAL_SOURCE_PAYLOAD_SHA256_V1",
                "source_native_observed_at": _iso(observed_at),
                "source_native_effective_at": _iso(effective_at),
                "institutional_source_environment": canonical_environment,
                "institutional_source_environment_label": preserved_environment_label,
                "institutional_source_environment_classification_version": SOURCE_ENVIRONMENT_CLASSIFICATION_VERSION,
                "origin": "ACQUISITION",
                "source_system_label": source_system_id,
            }
            if proof_alternative_id is not None:
                lineage.update({
                    "source_profile_id": source_profile_id.strip(),
                    "source_evidence_profile_version": source_evidence_profile_version,
                    "source_adapter_ref": source_adapter_ref.strip(),
                    "proof_alternative_group_id": proof_alternative_group_id.strip(),
                    "proof_alternative_id": proof_alternative_id.strip(),
                    "proof_alternative_contract": proof_contract_payload,
                    "proof_alternative_registry_contracts": registry_payloads,
                })
            if source_native_family:
                lineage["source_native_family"] = str(source_native_family).strip().upper()
            if semantic_mapping_status:
                lineage["semantic_mapping_status"] = str(semantic_mapping_status).strip().upper()
            if capability_snapshot_sha256:
                lineage["source_capability_snapshot_sha256"] = str(capability_snapshot_sha256).strip().lower()
            metadata = self.metadata_builder.build(
                provider_name=source_system_id,
                provider_platform=self.TRANSPORT,
                provider_version=source_schema_version,
                broker_company=None,
                broker_server=None,
                broker_account_id=None,
                broker_account_name=None,
                broker_account_type="INSTITUTIONAL_SYSTEM",
                account_state="INSTITUTIONAL",
                account_currency=str(scope_doc.get("currency")) if scope_doc.get("currency") is not None else None,
                leverage=None,
                workspace_id=workspace_id,
                workspace_name=None,
                organization_id=institutional_profile_id,
                provider_id=source_system_id,
                synchronization_id=synchronization_id,
                synchronization_session=synchronization_session,
                synchronization_batch=synchronization_batch,
                synchronization_sequence=index,
                synchronization_method=self.ADAPTER_FAMILY,
                desktop_engine_version=None,
                acquisition_type="INSTITUTIONAL_SOURCE",
                payload_hash=source_raw_hash,
                evidence_hash=evidence_hash,
                payload_size=payload_size,
                additional_metadata=lineage,
            )
            evidence = RawEvidence(
                evidence_type=EvidenceType.INSTITUTIONAL_SOURCE_RECORD,
                metadata=metadata,
                provider_ids=ProviderIdentifiers(external_id=native_id),
                timing=EvidenceTiming(
                    created_at=effective_at,
                    observed_at=observed_at.astimezone(timezone.utc),
                    synchronized_at=acquired_at,
                ),
                # Source-native payload stays intact; scoped/normalized fields are separate.
                raw_payload=raw_doc,
                custom_fields=dict(lineage),
                tags=["institutional-source", record_type.lower()],
            )
            issues = evidence.validate()
            if issues:
                raise ContractValidationError("institutional RawEvidence validation failed: " + "; ".join(issues))
            output.append(evidence)
        return tuple(output)


__all__ = ["InstitutionalRawEvidenceAdapter"]
