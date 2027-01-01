"""Canonical UEA/Registry binding for institutional source-produced metrics.

Source metrics are stored as typed SOURCE_METRIC records in TTL's existing V2
Evidence Registry via UEA. This is not a parallel metric store, analytics engine,
or verification service. Each successful reference is confirmed through a
workspace-scoped durable Registry readback.
"""
from __future__ import annotations

import hashlib
import json
import re
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from collections.abc import Mapping as ABCMapping
from typing import Any, Callable, Mapping, Sequence

from ..performance_diagnostics import get_performance_logger
from ..contracts.common import (
    AcquisitionDispatchFamily,
    ContractValidationError,
    MetricInputBasis,
    RegistrationOutcome,
    assert_no_secret_material,
)
from ..contracts.metrics import (
    SourceInputReference,
    SourceMetric,
    serialize_source_input_reference,
)
from ..contracts.source_environment import SOURCE_ENVIRONMENT_CLASSIFICATION_VERSION
from ..contracts.request import EvidenceAcquisitionRequest
from ..contracts.route import AcquisitionRoute
from ..services.engine_dispatch import SourceMetricRegistrationReceipt
from app.services.universal_evidence_adapter.domain.transport.raw_evidence import (
    EvidenceTiming,
    EvidenceType,
    ProviderIdentifiers,
    RawEvidence,
)
from app.services.universal_evidence_adapter.domain.transport.raw_metadata_builder import (
    RawMetadataBuilder,
)

perf_logger = get_performance_logger(__name__)


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None or value.utcoffset() is None:
        raise ContractValidationError("source metric datetime fields must be timezone-aware")
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _json_value(value: Any) -> Any:
    if isinstance(value, datetime):
        return _iso(value)
    if hasattr(value, "value"):
        return value.value
    if isinstance(value, dict):
        return {str(key): _json_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_value(item) for item in value]
    return value


def _stable_json(value: Any) -> str:
    try:
        return json.dumps(_json_value(value), sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise ContractValidationError("source metric record must be finite JSON data") from exc


@dataclass(frozen=True, slots=True)
class InstitutionalRawEvidenceRecord:
    """Strict readback of an institutional raw record from the canonical Registry.

    This is a read model, not a second evidence store. Its payload is returned
    only to the internal IEC service result; the staging HTTP response continues
    to expose canonical references rather than raw institutional content.
    """

    canonical_evidence_id: str
    workspace_id: int
    evidence_hash: str
    payload_hash: str
    raw_payload_hash: str
    source_system_id: str
    source_record_id: str
    record_type: str
    schema_version: str
    source_environment: str
    source_environment_label: str | None
    institutional_profile_id: str
    source_node_id: str
    psc_id: str
    connection_id: str
    observed_at: datetime | None
    effective_at: datetime | None
    registered_at: datetime | None
    scope: Mapping[str, Any]
    fields: Mapping[str, Any]
    raw_payload: Mapping[str, Any]
    provenance_payload: Mapping[str, Any] | None = None

    def __post_init__(self) -> None:
        if isinstance(self.workspace_id, bool) or not isinstance(self.workspace_id, int) or self.workspace_id <= 0:
            raise ContractValidationError("canonical raw-evidence workspace identity is invalid")
        for name in (
            "canonical_evidence_id", "source_system_id", "source_record_id", "record_type",
            "schema_version", "source_environment", "institutional_profile_id", "source_node_id",
            "psc_id", "connection_id",
        ):
            if not str(getattr(self, name) or "").strip():
                raise ContractValidationError(f"canonical raw-evidence {name} is missing")
        for name in ("evidence_hash", "payload_hash", "raw_payload_hash"):
            if re.fullmatch(r"[0-9a-f]{64}", str(getattr(self, name) or "")) is None:
                raise ContractValidationError(f"canonical raw-evidence {name} is not a SHA-256 hash")
        if self.scope is None or not isinstance(self.scope, Mapping):
            raise ContractValidationError("canonical raw-evidence scope is invalid")
        if self.fields is None or not isinstance(self.fields, Mapping):
            raise ContractValidationError("canonical raw-evidence fields are invalid")
        if self.raw_payload is None or not isinstance(self.raw_payload, Mapping):
            raise ContractValidationError("canonical raw-evidence payload is invalid")
        for name in ("observed_at", "effective_at", "registered_at"):
            value = getattr(self, name)
            if value is not None and (value.tzinfo is None or value.utcoffset() is None):
                raise ContractValidationError(f"canonical raw-evidence {name} timestamp is not timezone-aware")


class UEASourceMetricRegistry:
    """Register and rehydrate SourceMetric objects through the existing UEA/Registry."""

    ADAPTER_FAMILY = "INSTITUTIONAL_SOURCE_ADAPTER"
    ACQUISITION_TYPE = "INSTITUTIONAL_SOURCE"

    def __init__(
        self,
        *,
        synchronizer_factory: Callable[[], Any] | None = None,
        registry_persistence: Any | None = None,
        metadata_builder: RawMetadataBuilder | None = None,
    ) -> None:
        if synchronizer_factory is None:
            def synchronizer_factory() -> Any:
                from app.services.universal_evidence_adapter.synchronization.synchronizer import UniversalEvidenceSynchronizer
                return UniversalEvidenceSynchronizer()
        if registry_persistence is None:
            from app.services.evidence_registry_v2.persistence.database import database_evidence_registry_persistence
            registry_persistence = database_evidence_registry_persistence
        if not callable(synchronizer_factory):
            raise TypeError("synchronizer_factory must be callable")
        if not callable(getattr(registry_persistence, "get_by_evidence_hash", None)):
            raise TypeError("registry persistence must expose workspace-scoped get_by_evidence_hash")
        self.synchronizer_factory = synchronizer_factory
        self.registry_persistence = registry_persistence
        self.metadata_builder = metadata_builder or RawMetadataBuilder()

    @staticmethod
    def _read_datetime(value: Any, *, field_name: str) -> datetime | None:
        """Parse a persisted UTC timestamp without inventing a timezone."""
        if value is None:
            return None
        if isinstance(value, datetime):
            parsed = value
        elif isinstance(value, str):
            text = value.strip()
            if not text:
                return None
            if text.endswith("Z"):
                text = text[:-1] + "+00:00"
            try:
                parsed = datetime.fromisoformat(text)
            except ValueError as exc:
                raise ContractValidationError(
                    f"canonical source metric has an invalid {field_name} timestamp"
                ) from exc
        else:
            raise ContractValidationError(
                f"canonical source metric has an invalid {field_name} timestamp type"
            )
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            raise ContractValidationError(
                f"canonical source metric {field_name} timestamp is not timezone-aware"
            )
        return parsed.astimezone(timezone.utc)

    @staticmethod
    def _source_input_reference(value: Any) -> SourceInputReference | str:
        if isinstance(value, str):
            return value
        if not isinstance(value, dict):
            raise ContractValidationError(
                "canonical source metric contains an invalid source-input reference"
            )
        allowed = {
            "source_system_id", "record_type", "schema_version", "source_record_id", "scope",
        }
        if set(value) - allowed or not {
            "source_system_id", "record_type", "schema_version", "source_record_id",
        }.issubset(value):
            raise ContractValidationError(
                "canonical source metric contains an invalid typed source-input reference"
            )
        return SourceInputReference(
            source_system_id=value["source_system_id"],
            record_type=value["record_type"],
            schema_version=value["schema_version"],
            source_record_id=value["source_record_id"],
            scope=value.get("scope") or {},
        )

    @classmethod
    def _source_metric_from_detail(cls, detail: dict[str, Any], *, canonical_ref: str) -> SourceMetric:
        """Rehydrate a typed metric only from a complete canonical Registry payload."""
        canonical_id = str(detail.get("canonical_evidence_id") or "").strip()
        evidence_type = getattr(detail.get("evidence_type"), "value", detail.get("evidence_type"))
        if canonical_id != canonical_ref or str(evidence_type or "").strip().upper() != EvidenceType.SOURCE_METRIC.value:
            raise ContractValidationError(
                "canonical Registry reference does not identify the requested source-metric record"
            )
        canonical_payload = detail.get("canonical_payload")
        if not isinstance(canonical_payload, dict):
            raise ContractValidationError(
                "canonical source metric payload is unavailable for rehydration"
            )
        identity = canonical_payload.get("identity")
        if not isinstance(identity, dict) or str(identity.get("canonical_evidence_id") or "").strip() != canonical_ref:
            raise ContractValidationError(
                "canonical source metric payload identity does not match its Registry reference"
            )
        metadata = canonical_payload.get("metadata")
        if not isinstance(metadata, dict):
            raise ContractValidationError(
                "canonical source metric metadata is unavailable for rehydration"
            )
        document = metadata.get("source_metric")
        if not isinstance(document, dict):
            raise ContractValidationError(
                "canonical source metric typed document is unavailable for rehydration"
            )

        try:
            input_basis = MetricInputBasis(str(document.get("input_basis") or "UNKNOWN").strip().upper())
        except ValueError as exc:
            raise ContractValidationError(
                "canonical source metric contains an unsupported input-basis value"
            ) from exc

        source_inputs = document.get("source_input_refs") or ()
        if not isinstance(source_inputs, (list, tuple)):
            raise ContractValidationError(
                "canonical source metric source-input references are not a sequence"
            )
        input_refs = document.get("input_evidence_refs") or ()
        if not isinstance(input_refs, (list, tuple)) or any(
            not isinstance(item, str) or not item.strip() for item in input_refs
        ):
            raise ContractValidationError(
                "canonical source metric canonical input references are invalid"
            )
        scope = document.get("scope") or {}
        native_payload = document.get("source_native_payload") or {}
        limitations = document.get("limitations") or ()
        if not isinstance(scope, dict) or not isinstance(native_payload, dict):
            raise ContractValidationError(
                "canonical source metric scope or native payload is invalid"
            )
        if not isinstance(limitations, (tuple, list)) or any(not isinstance(v, str) for v in limitations):
            raise ContractValidationError("canonical source metric limitations are invalid")
        assert_no_secret_material(native_payload, field_name="canonical_source_metric.source_native_payload")

        return SourceMetric(
            metric_id=str(document.get("metric_id") or ""),
            metric_key=str(document.get("metric_key") or ""),
            value=document.get("value"),
            unit=document.get("unit"),
            currency=document.get("currency"),
            period_start=cls._read_datetime(document.get("period_start"), field_name="period_start"),
            period_end=cls._read_datetime(document.get("period_end"), field_name="period_end"),
            granularity=document.get("granularity"),
            producer=str(document.get("producer") or ""),
            producer_version=document.get("producer_version"),
            source_metric_id=document.get("source_metric_id"),
            methodology_name=document.get("methodology_name"),
            methodology_version=document.get("methodology_version"),
            methodology_reference=document.get("methodology_reference"),
            input_basis=input_basis,
            input_evidence_refs=tuple(input_refs),
            reported_at=cls._read_datetime(document.get("reported_at"), field_name="reported_at"),
            scope=dict(scope),
            precision=document.get("precision"),
            limitations=tuple(limitations),
            provenance_ref=document.get("provenance_ref"),
            source_input_refs=tuple(cls._source_input_reference(item) for item in source_inputs),
            source_schema_version=document.get("source_schema_version"),
            source_system_id=document.get("source_system_id"),
            source_adapter_family=metadata.get("source_adapter_family"),
            source_profile_id=metadata.get("source_profile_id"),
            source_evidence_profile_version=metadata.get("source_evidence_profile_version"),
            source_adapter_ref=metadata.get("source_adapter_ref"),
            proof_alternative_group_id=metadata.get("proof_alternative_group_id"),
            proof_alternative_id=metadata.get("proof_alternative_id"),
            proof_alternative_contract=metadata.get("proof_alternative_contract"),
            source_native_payload=dict(native_payload),
            proof_alternative_registry_contracts=tuple(
                metadata.get("proof_alternative_registry_contracts") or ()
            ),
            source_environment=str(document.get("source_environment") or "UNKNOWN"),
            source_environment_label=document.get("source_environment_label"),
            metric_definition_id=document.get("metric_definition_id"),
            period_semantics=document.get("period_semantics"),
            quantity_dimension=document.get("quantity_dimension"),
        )

    def read_source_metrics_by_canonical_refs(
        self,
        *,
        workspace_id: int,
        canonical_refs: Sequence[str],
    ) -> tuple[SourceMetric, ...]:
        """Read source metric values by canonical refs with strict workspace/type checks.

        A checkpoint stores canonical references, not source payloads. Rehydration
        uses the existing Registry detail-read surface; it never queries a parallel
        IEC store, and it fails closed if the persistence binding cannot prove each
        record's workspace, identity, evidence type and preserved typed payload.
        """
        if isinstance(workspace_id, bool) or not isinstance(workspace_id, int) or workspace_id <= 0:
            raise ContractValidationError("source metric Registry readback requires a positive workspace ID")
        if not isinstance(canonical_refs, (list, tuple)) or len(canonical_refs) > 10_000:
            raise ContractValidationError("source metric Registry readback references exceed the contract limit")
        refs = tuple(canonical_refs)
        if any(not isinstance(ref, str) or not ref.strip() or len(ref) > 512 for ref in refs):
            raise ContractValidationError("source metric Registry readback contains an invalid canonical reference")
        if len(set(refs)) != len(refs):
            raise ContractValidationError("source metric Registry readback contains duplicate canonical references")
        if not refs:
            return ()
        get_detail = getattr(self.registry_persistence, "get_detail", None)
        if not callable(get_detail):
            raise ContractValidationError("canonical source metric detail readback is not configured")

        output: list[SourceMetric] = []
        for canonical_ref in refs:
            try:
                detail = get_detail(workspace_id, canonical_ref)
            except Exception as exc:
                raise ContractValidationError(
                    "canonical source metric Registry readback failed"
                ) from exc
            if not isinstance(detail, dict):
                raise ContractValidationError(
                    "canonical source metric Registry reference was not found in the requested workspace"
                )
            if detail.get("workspace_id") != workspace_id:
                raise ContractValidationError(
                    "canonical source metric Registry readback crossed workspace scope"
                )
            output.append(self._source_metric_from_detail(detail, canonical_ref=canonical_ref))
        return tuple(output)

    def read_institutional_raw_evidence_by_canonical_refs(
        self,
        *,
        workspace_id: int,
        canonical_refs: Sequence[str],
    ) -> tuple[InstitutionalRawEvidenceRecord, ...]:
        """Rehydrate preserved institutional raw payloads from canonical Registry rows.

        The canonical Evidence Registry remains the sole source of truth. Every
        reference is read by (workspace, canonical ID), then checked for record
        type, canonical identity, source lineage, original payload and hashes.
        Missing or incomplete records fail closed; no checkpoint/source payload
        cache is treated as a substitute for the persisted canonical record.
        """
        if isinstance(workspace_id, bool) or not isinstance(workspace_id, int) or workspace_id <= 0:
            raise ContractValidationError("raw-evidence Registry readback requires a positive workspace ID")
        if not isinstance(canonical_refs, (list, tuple)) or len(canonical_refs) > 100_000:
            raise ContractValidationError("raw-evidence Registry readback references exceed the contract limit")
        refs = tuple(canonical_refs)
        if any(not isinstance(ref, str) or not ref.strip() or len(ref) > 512 for ref in refs):
            raise ContractValidationError("raw-evidence Registry readback contains an invalid canonical reference")
        if len(set(refs)) != len(refs):
            raise ContractValidationError("raw-evidence Registry readback contains duplicate canonical references")
        if not refs:
            return ()
        get_detail = getattr(self.registry_persistence, "get_detail", None)
        if not callable(get_detail):
            raise ContractValidationError("canonical raw-evidence detail readback is not configured")

        output: list[InstitutionalRawEvidenceRecord] = []
        for canonical_ref in refs:
            try:
                detail = get_detail(workspace_id, canonical_ref)
            except Exception as exc:
                raise ContractValidationError("canonical raw-evidence Registry readback failed") from exc
            if not isinstance(detail, dict):
                raise ContractValidationError(
                    "canonical raw-evidence reference was not found in the requested workspace"
                )
            if detail.get("workspace_id") != workspace_id:
                raise ContractValidationError("canonical raw-evidence Registry readback crossed workspace scope")
            if str(detail.get("canonical_evidence_id") or "").strip() != canonical_ref:
                raise ContractValidationError("canonical raw-evidence identity does not match its Registry reference")
            evidence_type = getattr(detail.get("evidence_type"), "value", detail.get("evidence_type"))
            if str(evidence_type or "").strip().upper() != EvidenceType.INSTITUTIONAL_SOURCE_RECORD.value:
                raise ContractValidationError("canonical raw-evidence reference is not an institutional source record")

            canonical_payload = detail.get("canonical_payload")
            if not isinstance(canonical_payload, dict):
                raise ContractValidationError("canonical raw-evidence payload is unavailable")
            identity = canonical_payload.get("identity")
            if not isinstance(identity, dict) or str(identity.get("canonical_evidence_id") or "").strip() != canonical_ref:
                raise ContractValidationError("canonical raw-evidence payload identity does not match its Registry reference")
            metadata = canonical_payload.get("metadata")
            if not isinstance(metadata, dict):
                raise ContractValidationError("canonical raw-evidence metadata is unavailable")

            raw_payload = metadata.get("institutional_source_raw_payload")
            fields = metadata.get("institutional_source_fields")
            scope = metadata.get("institutional_source_scope")
            if not isinstance(raw_payload, dict):
                raise ContractValidationError("canonical raw-evidence source-native payload is unavailable")
            if not isinstance(fields, dict) or not isinstance(scope, dict):
                raise ContractValidationError("canonical raw-evidence fields or scope are unavailable")
            assert_no_secret_material(raw_payload, field_name="canonical_raw_evidence.raw_payload")
            assert_no_secret_material(fields, field_name="canonical_raw_evidence.fields")
            assert_no_secret_material(scope, field_name="canonical_raw_evidence.scope")
            try:
                observed_payload_hash = hashlib.sha256(_stable_json(raw_payload).encode("utf-8")).hexdigest()
            except ContractValidationError as exc:
                raise ContractValidationError("canonical raw-evidence payload is not finite JSON data") from exc
            declared_raw_hash = str(
                metadata.get("raw_payload_hash")
                or metadata.get("source_native_payload_hash")
                or ""
            ).strip().lower()
            registry_payload_hash = str(detail.get("payload_hash") or "").strip().lower()
            evidence_hash = str(detail.get("evidence_hash") or "").strip().lower()
            if re.fullmatch(r"[0-9a-f]{64}", declared_raw_hash) is None:
                raise ContractValidationError("canonical raw-evidence native payload hash is unavailable or invalid")
            if observed_payload_hash != declared_raw_hash:
                raise ContractValidationError("canonical raw-evidence native payload hash does not match its preserved payload")
            if registry_payload_hash != declared_raw_hash:
                raise ContractValidationError("canonical raw-evidence Registry payload hash does not match its preserved payload")
            if re.fullmatch(r"[0-9a-f]{64}", evidence_hash) is None:
                raise ContractValidationError("canonical raw-evidence identity hash is unavailable or invalid")

            def required_text(key: str, *, alternate: str | None = None) -> str:
                raw_value = metadata.get(key)
                if raw_value is None and alternate:
                    raw_value = metadata.get(alternate)
                value = str(raw_value or "").strip()
                if not value:
                    raise ContractValidationError(f"canonical raw-evidence {key} is missing")
                return value

            source_system_id = required_text("institutional_source_system_id")
            source_record_id = required_text("institutional_source_record_id")
            record_type = required_text("institutional_source_record_type").upper()
            schema_version = required_text("institutional_source_schema_version", alternate="source_schema_version")
            source_environment = required_text("institutional_source_environment")
            profile_id = required_text("institutional_profile_id")
            source_node_id = required_text("source_node_id")
            psc_id = required_text("psc_id")
            connection_id = required_text("institutional_source_connection_id")
            if metadata.get("institutional_source_system_id") != source_system_id:
                raise ContractValidationError("canonical raw-evidence source-system identity is inconsistent")
            if metadata.get("institutional_source_record_id") != source_record_id:
                raise ContractValidationError("canonical raw-evidence source-record identity is inconsistent")
            if metadata.get("institutional_source_record_type") != record_type:
                raise ContractValidationError("canonical raw-evidence source-record type is inconsistent")

            registered_at_value = detail.get("registered_at_utc") or detail.get("registered_at")
            # The canonical detail API explicitly labels this field as UTC. SQLite
            # test databases may return a naive datetime despite that persisted
            # label; only in that explicitly-labelled case may UTC be restored.
            if detail.get("registered_at_timezone") == "UTC":
                if isinstance(registered_at_value, datetime) and registered_at_value.tzinfo is None:
                    registered_at_value = registered_at_value.replace(tzinfo=timezone.utc)
                elif isinstance(registered_at_value, str):
                    stamp = registered_at_value.strip()
                    if stamp and not stamp.endswith("Z") and "+" not in stamp[10:] and not re.search(r"-\d\d:\d\d$", stamp):
                        registered_at_value = stamp + "Z"
            try:
                observed_at = self._read_datetime(metadata.get("source_native_observed_at"), field_name="observed_at")
                effective_at = self._read_datetime(metadata.get("source_native_effective_at"), field_name="effective_at")
                registered_at = self._read_datetime(registered_at_value, field_name="registered_at")
            except ContractValidationError as exc:
                raise ContractValidationError("canonical raw-evidence source timing is invalid") from exc

            # Recompute the canonical identity digest from the persisted lineage
            # and source-native content. A valid-looking SHA-256 string is not
            # sufficient proof that the detail row still represents the record
            # originally registered by InstitutionalRawEvidenceAdapter.
            identity_material = {
                "workspace_id": workspace_id,
                "institutional_profile_id": profile_id,
                "source_node_id": source_node_id,
                "psc_id": psc_id,
                "source_system_id": source_system_id,
                "source_schema_version": schema_version,
                "institutional_source_environment": source_environment,
                "record_type": record_type,
                "source_record_id": source_record_id,
                "observed_at": _iso(observed_at),
                "effective_at": _iso(effective_at),
                "scope": dict(scope),
                "fields": dict(fields),
                "raw_payload_hash": declared_raw_hash,
            }
            expected_evidence_hash = hashlib.sha256(
                _stable_json(identity_material).encode("utf-8")
            ).hexdigest()
            if evidence_hash != expected_evidence_hash:
                raise ContractValidationError(
                    "canonical raw-evidence identity hash does not match preserved lineage and payload"
                )

            provenance_payload = detail.get("provenance_payload")
            if provenance_payload is not None and not isinstance(provenance_payload, dict):
                raise ContractValidationError("canonical raw-evidence provenance payload is invalid")

            output.append(InstitutionalRawEvidenceRecord(
                canonical_evidence_id=canonical_ref,
                workspace_id=workspace_id,
                evidence_hash=evidence_hash,
                payload_hash=registry_payload_hash,
                raw_payload_hash=declared_raw_hash,
                source_system_id=source_system_id,
                source_record_id=source_record_id,
                record_type=record_type,
                schema_version=schema_version,
                source_environment=source_environment,
                source_environment_label=(
                    str(metadata["institutional_source_environment_label"])
                    if metadata.get("institutional_source_environment_label") is not None
                    else None
                ),
                institutional_profile_id=profile_id,
                source_node_id=source_node_id,
                psc_id=psc_id,
                connection_id=connection_id,
                observed_at=observed_at,
                effective_at=effective_at,
                registered_at=registered_at,
                scope=dict(scope),
                fields=dict(fields),
                raw_payload=dict(raw_payload),
                provenance_payload=dict(provenance_payload) if provenance_payload is not None else None,
            ))
        return tuple(output)

    def verify_registered_raw_evidence_refs(
        self,
        *,
        workspace_id: int,
        canonical_refs: Sequence[str],
    ) -> None:
        """Verify checkpointed raw institutional references still exist in this workspace."""
        self.read_institutional_raw_evidence_by_canonical_refs(
            workspace_id=workspace_id,
            canonical_refs=canonical_refs,
        )

    def _read_metric_registry_receipts(
        self,
        evidence_hashes: Sequence[str],
        *,
        workspace_id: int,
    ) -> dict[str, Any]:
        hashes = tuple(sorted({str(value).strip() for value in evidence_hashes if str(value).strip()}))
        if not hashes:
            return {}
        bulk_reader = getattr(self.registry_persistence, "get_receipts_by_evidence_hashes", None)
        if callable(bulk_reader):
            try:
                result = bulk_reader(hashes, workspace_id=workspace_id)
            except Exception:
                return {}
            return dict(result) if isinstance(result, ABCMapping) else {}
        output: dict[str, Any] = {}
        for evidence_hash in hashes:
            try:
                record = self.registry_persistence.get_by_evidence_hash(
                    evidence_hash, workspace_id=workspace_id,
                )
            except Exception:
                continue
            if record is not None:
                output[evidence_hash] = record
        return output

    @staticmethod
    def _metric_receipt_value(record: Any, name: str) -> Any:
        return record.get(name) if isinstance(record, ABCMapping) else getattr(record, name, None)

    def register_source_metrics(
        self,
        *,
        request: EvidenceAcquisitionRequest,
        route: AcquisitionRoute,
        metrics: Sequence[SourceMetric],
        registered_evidence_lineage: Sequence[dict[str, Any]],
    ) -> SourceMetricRegistrationReceipt:
        if route.dispatch_family != AcquisitionDispatchFamily.INSTITUTIONAL_SOURCE_ADAPTER:
            raise ContractValidationError("source metrics require an institutional-source dispatch route")
        if route.workspace_id != request.workspace_id or route.request_id != request.request_id:
            raise ContractValidationError("metric registration route does not match request workspace/request")
        if route.institutional_profile_id != request.institutional_profile_id or not route.connection_id:
            raise ContractValidationError("metric registration requires exact profile and connection scope")
        if not route.psc_id or not route.source_node_id:
            raise ContractValidationError("metric registration requires PSC and source-node lineage")
        allowed_keys = set(route.requested_metric_keys)
        if not metrics:
            return SourceMetricRegistrationReceipt(outcome=RegistrationOutcome.NOT_ATTEMPTED)
        metric_registration_perf_started = time.perf_counter()
        metric_build_perf_started = time.perf_counter()
        metric_records: list[RawEvidence] = []
        hash_by_metric_key: dict[str, str] = {}
        for sequence, metric in enumerate(metrics):
            if not isinstance(metric, SourceMetric):
                raise ContractValidationError("source metric registry accepts only typed SourceMetric values")
            if metric.metric_key not in allowed_keys:
                raise ContractValidationError("source metric key exceeds the selected route")
            if metric.source_native_payload:
                assert_no_secret_material(metric.source_native_payload, field_name="source_metric.source_native_payload")
            source_metric_doc = {
                "metric_id": metric.metric_id,
                "metric_key": metric.metric_key,
                "value": metric.value,
                "unit": metric.unit,
                "currency": metric.currency,
                "period_start": _iso(metric.period_start),
                "period_end": _iso(metric.period_end),
                "granularity": metric.granularity,
                "producer": metric.producer,
                "producer_version": metric.producer_version,
                "source_metric_id": metric.source_metric_id,
                "source_schema_version": metric.source_schema_version,
                "source_system_id": metric.source_system_id,
                "source_environment": metric.source_environment,
                "source_environment_label": metric.source_environment_label,
                "metric_definition_id": metric.metric_definition_id,
                "period_semantics": metric.period_semantics,
                "quantity_dimension": metric.quantity_dimension,
                "methodology_name": metric.methodology_name,
                "methodology_version": metric.methodology_version,
                "methodology_reference": metric.methodology_reference,
                "input_basis": metric.input_basis.value,
                "input_evidence_refs": list(metric.input_evidence_refs),
                "source_input_refs": [serialize_source_input_reference(ref) for ref in metric.source_input_refs],
                "reported_at": _iso(metric.reported_at),
                "scope": dict(metric.scope),
                "precision": metric.precision,
                "limitations": list(metric.limitations),
                "provenance_ref": metric.provenance_ref,
                "source_native_payload": dict(metric.source_native_payload),
            }
            # The RawEvidence raw_payload must be byte-for-byte represented by
            # raw_payload_hash. A source-native payload hash is kept separately;
            # when the source omitted that payload, preserve a deterministic metric
            # snapshot that excludes TTL-resolved input references.
            has_native_payload = bool(metric.source_native_payload)
            if has_native_payload:
                preserved_payload = dict(metric.source_native_payload)
            else:
                preserved_payload = {
                    key: value
                    for key, value in source_metric_doc.items()
                    if key != "input_evidence_refs"
                }
            preserved_payload_json = _stable_json(preserved_payload)
            raw_payload_hash = hashlib.sha256(preserved_payload_json.encode("utf-8")).hexdigest()
            source_native_payload_hash = raw_payload_hash if has_native_payload else None

            # Stable identity represents the source observation, not the connection
            # used to read it or the claim that first requested it. In particular,
            # canonical input refs may be resolved after acquisition and must not
            # fork the identity of an otherwise identical source-produced metric.
            identity_material = {
                "workspace_id": request.workspace_id,
                "psc_id": route.psc_id,
                "source_node_id": route.source_node_id,
                "source_system_id": metric.source_system_id,
                "metric_id": metric.metric_id,
                "metric_key": metric.metric_key,
                "source_metric_id": metric.source_metric_id,
                "metric_value": metric.value,
                "unit": metric.unit,
                "currency": metric.currency,
                "period_start": _iso(metric.period_start),
                "period_end": _iso(metric.period_end),
                "reported_at": _iso(metric.reported_at),
                "scope": dict(metric.scope),
                "metric_definition_id": metric.metric_definition_id,
                "period_semantics": metric.period_semantics,
                "quantity_dimension": metric.quantity_dimension,
                "source_schema_version": metric.source_schema_version,
                # Keep canonical environment in idempotency identity; preserve the
                # original source label in metadata but not in the stable hash.
                "source_environment": metric.source_environment,
                "source_native_payload_hash": source_native_payload_hash,
                "source_input_refs": [serialize_source_input_reference(ref) for ref in metric.source_input_refs],
                "methodology_name": metric.methodology_name,
                "methodology_version": metric.methodology_version,
            }
            evidence_hash = hashlib.sha256(_stable_json(identity_material).encode("utf-8")).hexdigest()
            additional = {
                "acquisition_type": self.ACQUISITION_TYPE,
                "evidence_kind": "SOURCE_METRIC",
                "dispatch_family": self.ADAPTER_FAMILY,
                "source_adapter_family": self.ADAPTER_FAMILY,
                "institutional_profile_id": request.institutional_profile_id,
                "source_node_id": route.source_node_id,
                "psc_id": route.psc_id,
                "provider_source_context_id": route.psc_id,
                "institutional_source_connection_id": route.connection_id,
                "institutional_source_system_id": metric.source_system_id or route.connection_id,
                "source_schema_version": metric.source_schema_version,
                "institutional_source_schema_version": metric.source_schema_version,
                "institutional_source_environment": metric.source_environment,
                "institutional_source_environment_label": metric.source_environment_label,
                "institutional_source_environment_classification_version": SOURCE_ENVIRONMENT_CLASSIFICATION_VERSION,
                "institutional_source_scope": dict(metric.scope),
                "source_metric_definition_id": metric.metric_definition_id,
                "source_metric_period_semantics": metric.period_semantics,
                "source_metric_quantity_dimension": metric.quantity_dimension,
                "source_metric_key": metric.metric_key,
                "source_metric_id": metric.source_metric_id or metric.metric_id,
                "source_metric_producer": metric.producer,
                "source_metric_producer_version": metric.producer_version,
                "source_metric_value": metric.value,
                "source_metric_unit": metric.unit,
                "source_metric_currency": metric.currency,
                "source_metric_period_start": _iso(metric.period_start),
                "source_metric_period_end": _iso(metric.period_end),
                "source_metric_granularity": metric.granularity,
                "source_metric_reported_at": _iso(metric.reported_at),
                "source_metric_methodology_name": metric.methodology_name,
                "source_metric_methodology_version": metric.methodology_version,
                "source_metric_methodology_reference": metric.methodology_reference,
                "source_metric_scope": dict(metric.scope),
                "source_metric_input_basis": metric.input_basis.value,
                "source_metric_input_evidence_refs": list(metric.input_evidence_refs),
                "source_metric_source_input_refs": [serialize_source_input_reference(ref) for ref in metric.source_input_refs],
                "source_metric_precision": metric.precision,
                "source_metric_limitations": list(metric.limitations),
                "source_metric_provenance_ref": metric.provenance_ref,
                "source_native_payload_hash": source_native_payload_hash,
                "raw_payload_hash": raw_payload_hash,
                # TTL-approved proof metadata is stored outside source_metric_doc
                # and source-native payload hashes. It is trusted registry context,
                # not part of the source's observation identity.
                "proof_alternative_registry_contracts": tuple(
                    dict(item) for item in metric.proof_alternative_registry_contracts
                ),
                "proof_alternative_contract": (
                    dict(metric.proof_alternative_contract)
                    if metric.proof_alternative_contract is not None else None
                ),
                "proof_alternative_group_id": metric.proof_alternative_group_id,
                "proof_alternative_id": metric.proof_alternative_id,
                "source_profile_id": metric.source_profile_id,
                "source_evidence_profile_version": metric.source_evidence_profile_version,
                "source_adapter_ref": metric.source_adapter_ref,
                "origin": "ACQUISITION",
            }
            metadata = self.metadata_builder.build(
                provider_name=metric.producer,
                provider_platform="INSTITUTIONAL_SOURCE_METRIC",
                provider_version=metric.producer_version or metric.source_schema_version,
                broker_company=None,
                broker_server=None,
                broker_account_id=None,
                broker_account_name=None,
                broker_account_type="INSTITUTIONAL_SYSTEM",
                account_state="INSTITUTIONAL",
                account_currency=metric.currency,
                leverage=None,
                workspace_id=request.workspace_id,
                workspace_name=None,
                organization_id=request.institutional_profile_id,
                provider_id=metric.source_system_id or route.psc_id,
                synchronization_id=f"iec-metric-sync:{request.request_id}",
                synchronization_session=f"iec-connection:{route.connection_id}",
                synchronization_batch=f"iec-metric-batch:{request.idempotency_key}",
                synchronization_sequence=sequence,
                synchronization_method=self.ADAPTER_FAMILY,
                desktop_engine_version=None,
                acquisition_type=self.ACQUISITION_TYPE,
                payload_hash=raw_payload_hash,
                evidence_hash=evidence_hash,
                payload_size=len(preserved_payload_json.encode("utf-8")),
                additional_metadata=additional,
            )
            observed_at = metric.reported_at or metric.period_end or metric.period_start or datetime.now(timezone.utc)
            evidence = RawEvidence(
                evidence_type=EvidenceType.SOURCE_METRIC,
                metadata=metadata,
                provider_ids=ProviderIdentifiers(external_id=metric.source_metric_id or metric.metric_id),
                timing=EvidenceTiming(
                    created_at=metric.period_start,
                    observed_at=observed_at,
                    synchronized_at=datetime.now(timezone.utc),
                ),
                raw_payload=preserved_payload,
                custom_fields={
                    **additional,
                    "source_metric": source_metric_doc,
                },
                tags=["institutional-source", "source-metric", metric.metric_key.lower()],
            )
            issues = evidence.validate()
            if issues:
                raise ContractValidationError("source metric RawEvidence validation failed: " + "; ".join(issues))
            metric_records.append(evidence)
            hash_by_metric_key[f"{sequence}:{metric.metric_id}"] = evidence_hash

        perf_logger.info(
            "TTL_PERF event=source_metric_prepare_complete request_id=%s route_id=%s metric_count=%d elapsed_ms=%.3f",
            request.request_id, route.route_id, len(metrics), (time.perf_counter() - metric_build_perf_started) * 1000.0,
        )
        metric_sync_perf_started = time.perf_counter()
        try:
            sync_result = self.synchronizer_factory().synchronize_batch(tuple(metric_records))
        except Exception as exc:
            perf_logger.warning(
                "TTL_PERF event=source_metric_uea_batch_failed request_id=%s route_id=%s metric_count=%d elapsed_ms=%.3f error_type=%s",
                request.request_id, route.route_id, len(metric_records), (time.perf_counter() - metric_sync_perf_started) * 1000.0, type(exc).__name__,
            )
            return SourceMetricRegistrationReceipt(
                outcome=RegistrationOutcome.FAILED,
                errors=({"stage": "SOURCE_METRIC_UEA_SYNCHRONIZATION", "reason": "METRIC_UEA_BATCH_FAILED", "error_type": type(exc).__name__},),
                metadata={"expected_metric_count": len(metric_records), "durable_reference_count": 0},
            )
        perf_logger.info(
            "TTL_PERF event=source_metric_uea_batch_complete request_id=%s route_id=%s metric_count=%d elapsed_ms=%.3f failed_count=%d",
            request.request_id, route.route_id, len(metric_records), (time.perf_counter() - metric_sync_perf_started) * 1000.0,
            int(getattr(getattr(sync_result, "metrics", None), "failed", 0) or 0),
        )

        refs: list[str] = []
        missing = 0
        unique_hashes = sorted(set(hash_by_metric_key.values()))
        metric_receipt_readback_perf_started = time.perf_counter()
        expected_hashes = set(unique_hashes)
        commit_receipts = getattr(sync_result, "durable_registry_receipts", {})
        durable_receipts: dict[str, Any] = {}
        if isinstance(commit_receipts, ABCMapping):
            durable_receipts.update({
                evidence_hash: receipt
                for evidence_hash, receipt in commit_receipts.items()
                if evidence_hash in expected_hashes
            })
        fallback_hashes = expected_hashes - set(durable_receipts)
        if fallback_hashes:
            durable_receipts.update(self._read_metric_registry_receipts(
                sorted(fallback_hashes), workspace_id=request.workspace_id,
            ))
        perf_logger.info(
            "TTL_PERF event=source_metric_receipt_readback_complete request_id=%s route_id=%s requested_hash_count=%d commit_receipt_count=%d fallback_hash_count=%d returned_receipt_count=%d elapsed_ms=%.3f",
            request.request_id, route.route_id, len(unique_hashes),
            len(commit_receipts) if isinstance(commit_receipts, ABCMapping) else 0,
            len(fallback_hashes), len(durable_receipts),
            (time.perf_counter() - metric_receipt_readback_perf_started) * 1000.0,
        )
        for evidence_hash in unique_hashes:
            record = durable_receipts.get(evidence_hash)
            record_evidence_type = self._metric_receipt_value(record, "evidence_type") if record is not None else ""
            record_evidence_type = getattr(record_evidence_type, "value", record_evidence_type)
            if (
                record is None
                or self._metric_receipt_value(record, "workspace_id") != request.workspace_id
                or str(self._metric_receipt_value(record, "evidence_hash") or "") != evidence_hash
                or str(record_evidence_type or "").strip().upper() != EvidenceType.SOURCE_METRIC.value
                or not self._metric_receipt_value(record, "canonical_evidence_id")
            ):
                missing += 1
                continue
            refs.append(str(self._metric_receipt_value(record, "canonical_evidence_id")))
        refs = sorted(set(refs))
        sync_errors = tuple(getattr(sync_result, "errors", ()) or ())
        failed_count = int(getattr(getattr(sync_result, "metrics", None), "failed", 0) or 0)
        expected_count = len(set(hash_by_metric_key.values()))
        if len(refs) == expected_count and not missing and not sync_errors and failed_count == 0:
            outcome = RegistrationOutcome.REGISTERED
        elif refs:
            outcome = RegistrationOutcome.PARTIAL
        else:
            outcome = RegistrationOutcome.FAILED
        errors: list[dict[str, Any]] = []
        if missing:
            errors.append({"stage": "SOURCE_METRIC_REGISTRY_READBACK", "reason": "DURABLE_METRIC_RECEIPT_MISSING", "count": missing})
        if sync_errors or failed_count:
            errors.append({"stage": "SOURCE_METRIC_UEA_SYNCHRONIZATION", "reason": "UEA_REPORTED_METRIC_FAILURE", "failed_count": failed_count})
        perf_logger.info(
            "TTL_PERF event=source_metric_registration_complete request_id=%s route_id=%s elapsed_ms=%.3f input_metric_count=%d unique_hash_count=%d registered_count=%d outcome=%s",
            request.request_id, route.route_id, (time.perf_counter() - metric_registration_perf_started) * 1000.0,
            len(metrics), expected_count, len(refs), getattr(outcome, "value", outcome),
        )
        return SourceMetricRegistrationReceipt(
            outcome=outcome,
            registered_source_metric_refs=tuple(refs),
            errors=tuple(errors),
            durable_verified=bool(refs),
            metadata={
                "expected_metric_count": expected_count,
                "durable_reference_count": len(refs),
                "workspace_id": request.workspace_id,
                "psc_id": route.psc_id,
                "registry": "TTL_V2_EVIDENCE_REGISTRY",
            },
        )


__all__ = ["UEASourceMetricRegistry"]
