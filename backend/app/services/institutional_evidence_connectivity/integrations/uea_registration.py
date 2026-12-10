"""Validated UEA -> durable Evidence Registry registration port for IEC."""
from __future__ import annotations

import json
import re
import time
from collections.abc import Mapping
from dataclasses import replace
from datetime import datetime, timezone
from typing import Any, Callable

from ..performance_diagnostics import get_performance_logger
from ..contracts.common import AuthorizationDenied, MetricPolicy, RegistrationOutcome, ContractValidationError
from ..contracts.request import EvidenceAcquisitionRequest, EvidenceRequirement
from ..contracts.metrics import SourceInputReference
from ..contracts.route import AcquisitionRoute
from .source_metric_expectations import metric_input_contract_is_dynamic
from ..services.engine_dispatch import EngineAcquisitionPayload, EvidenceRegistrationPort, RegistrationReceipt, SourceMetricRegistrationReceipt


perf_logger = get_performance_logger(__name__)

RecordScopeValidator = Callable[[EvidenceAcquisitionRequest, EvidenceRequirement, Any], None]


def _read_registry_receipts_by_hashes(
    registry_persistence: Any,
    evidence_hashes: Any,
    *,
    workspace_id: int,
) -> dict[str, Any]:
    """Read durable Registry receipts in bulk when supported.

    Production persistence exposes a narrow batched projection. Older test doubles
    and external persistence adapters retain the previous scalar protocol.
    A failed bulk receipt read is fail-closed instead of triggering an N+1 retry.
    """
    hashes = tuple(sorted({str(value).strip() for value in evidence_hashes if str(value).strip()}))
    if not hashes:
        return {}
    bulk_reader = getattr(registry_persistence, "get_receipts_by_evidence_hashes", None)
    if callable(bulk_reader):
        try:
            result = bulk_reader(hashes, workspace_id=workspace_id)
        except Exception:
            return {}
        return dict(result) if isinstance(result, Mapping) else {}

    output: dict[str, Any] = {}
    for evidence_hash in hashes:
        try:
            record = registry_persistence.get_by_evidence_hash(
                evidence_hash, workspace_id=workspace_id,
            )
        except Exception:
            continue
        if record is not None:
            output[evidence_hash] = record
    return output


def _receipt_value(record: Any, name: str) -> Any:
    return record.get(name) if isinstance(record, Mapping) else getattr(record, name, None)


def _scope_subset_matches(expected: Mapping[str, Any], actual: Any) -> bool:
    if not expected:
        return True
    if not isinstance(actual, Mapping):
        return False
    for key, expected_value in expected.items():
        if key not in actual:
            return False
        try:
            expected_json = json.dumps(expected_value, sort_keys=True, separators=(",", ":"), allow_nan=False)
            actual_json = json.dumps(actual[key], sort_keys=True, separators=(",", ":"), allow_nan=False)
        except (TypeError, ValueError):
            return False
        if expected_json != actual_json:
            return False
    return True


def _build_source_input_lineage_index(
    lineage_rows: tuple[dict[str, Any], ...] | list[dict[str, Any]],
) -> tuple[dict[str, list[dict[str, Any]]], dict[tuple[str, str, str, str], list[dict[str, Any]]]]:
    """Index current-acquisition lineage by native ID and typed native identity."""
    by_native_id: dict[str, list[dict[str, Any]]] = {}
    by_typed_identity: dict[tuple[str, str, str, str], list[dict[str, Any]]] = {}
    for row in lineage_rows:
        native_id = str(row.get("source_native_id") or "")
        by_native_id.setdefault(native_id, []).append(row)
        typed_key = (
            native_id,
            str(row.get("source_system_id") or ""),
            str(row.get("source_record_type") or "").upper(),
            str(row.get("source_schema_version") or ""),
        )
        by_typed_identity.setdefault(typed_key, []).append(row)
    return by_native_id, by_typed_identity


def _resolve_source_input_reference(
    reference: SourceInputReference | str,
    lineage_rows: tuple[dict[str, Any], ...] | list[dict[str, Any]],
    *,
    lineage_index: tuple[dict[str, list[dict[str, Any]]], dict[tuple[str, str, str, str], list[dict[str, Any]]]] | None = None,
) -> tuple[str | None, str | None]:
    """Resolve only a unique native observation with enough identity proof.

    Legacy strings are retained for compatibility but are resolvable only when
    the source-native ID matches exactly one row in the current raw receipt. Typed
    references additionally bind source system, record type, schema and optional
    scope. Ambiguity and absence are returned as explicit reason codes, never as
    a best-effort link.
    """
    if isinstance(reference, str):
        native_id = reference.strip()
        if not native_id:
            return None, "UNRESOLVED"
        candidates = (
            lineage_index[0].get(native_id, [])
            if lineage_index is not None
            else lineage_rows
        )
        matches = [row for row in candidates if row.get("source_native_id") == native_id]
    elif isinstance(reference, SourceInputReference):
        if lineage_index is not None:
            key = (
                reference.source_record_id,
                reference.source_system_id,
                reference.record_type,
                reference.schema_version,
            )
            candidates = lineage_index[1].get(key, [])
        else:
            candidates = lineage_rows
        matches = [
            row for row in candidates
            if row.get("source_native_id") == reference.source_record_id
            and row.get("source_system_id") == reference.source_system_id
            and str(row.get("source_record_type") or "").upper() == reference.record_type
            and row.get("source_schema_version") == reference.schema_version
            and _scope_subset_matches(reference.scope, row.get("source_scope"))
        ]
    else:
        return None, "UNRESOLVED"
    canonical_ids = {str(row.get("canonical_evidence_id")) for row in matches if row.get("canonical_evidence_id")}
    # More than one matching row is ambiguous even if the rows happen to share
    # a canonical reference; native identity itself has not been proven unique.
    if len(matches) > 1:
        return None, "AMBIGUOUS"
    if len(matches) == 1 and len(canonical_ids) == 1:
        return next(iter(canonical_ids)), None
    return None, "UNRESOLVED"


class UEARegistryRegistrationPort(EvidenceRegistrationPort):
    """Submit scoped RawEvidence to existing UEA and verify durable registry receipts.

    A UEA call returning without raising is not proof of durable registration.
    This port checks each unique content hash in the Evidence Registry using
    the request's workspace, and never equates a sync metric with a receipt.
    """

    def __init__(
        self,
        *,
        synchronizer_factory: Callable[[], Any] | None = None,
        registry_persistence: Any | None = None,
        scope_validator: RecordScopeValidator | None = None,
        source_metric_registry: Any | None = None,
    ) -> None:
        if synchronizer_factory is None:
            def synchronizer_factory() -> Any:
                from app.services.universal_evidence_adapter.synchronization.synchronizer import (
                    UniversalEvidenceSynchronizer,
                )
                return UniversalEvidenceSynchronizer()
        if registry_persistence is None:
            from app.services.evidence_registry_v2.persistence.database import (
                database_evidence_registry_persistence,
            )
            registry_persistence = database_evidence_registry_persistence
        if not callable(synchronizer_factory):
            raise TypeError("synchronizer_factory must be callable")
        if not callable(getattr(registry_persistence, "get_by_evidence_hash", None)):
            raise TypeError("registry persistence must expose workspace-scoped get_by_evidence_hash")
        if scope_validator is not None and not callable(scope_validator):
            raise TypeError("scope_validator must be callable")
        if source_metric_registry is not None and not callable(getattr(source_metric_registry, "register_source_metrics", None)):
            raise TypeError("source_metric_registry must expose register_source_metrics(request=, route=, metrics=, registered_evidence_lineage=) and return a durable workspace-scoped readback receipt")
        self.synchronizer_factory = synchronizer_factory
        self.registry_persistence = registry_persistence
        self.scope_validator = scope_validator or self._validate_record_scope
        self.source_metric_registry = source_metric_registry

    def register(
        self,
        *,
        request: EvidenceAcquisitionRequest,
        route: AcquisitionRoute,
        payload: EngineAcquisitionPayload,
    ) -> RegistrationReceipt:
        """Register raw evidence through UEA and metrics through the canonical metric store.

        The metric store is an injected binding to the existing Registry/canonical
        metric owner, never an IEC-owned replacement. Without that binding, metric
        registration fails closed and the combined outcome is PARTIAL/FAILED.
        """
        registration_perf_started = time.perf_counter()
        matched_requirements = [item for item in request.requirements if item.requirement_id == route.requirement_id]
        if len(matched_requirements) != 1:
            raise ContractValidationError("route must map to exactly one UEC requirement")
        requirement = matched_requirements[0]
        raw_required = requirement.source_metric_policy != MetricPolicy.SOURCE_METRIC_ACCEPTABLE
        metrics_required = requirement.source_metric_policy in {
            MetricPolicy.SOURCE_METRIC_ACCEPTABLE,
            MetricPolicy.RAW_AND_SOURCE_METRIC,
        }
        # Source-native page contracts declare which selected metric keys depend
        # on which record types. Metric observations may legitimately be emitted on
        # a later page; overall completion validates applicable keys at the terminal
        # page, while every metric that is actually returned is registered now.
        dependency_aware_metrics = metric_input_contract_is_dynamic(requirement)

        raw_payload_value = payload.registration_payload
        has_raw = raw_payload_value is not None and not (
            isinstance(raw_payload_value, (tuple, list)) and len(raw_payload_value) == 0
        )
        has_metrics = bool(payload.source_metrics)
        requested_metric_keys = set(route.requested_metric_keys)
        returned_metric_keys = {metric.metric_key for metric in payload.source_metrics}
        if returned_metric_keys - requested_metric_keys:
            raise AuthorizationDenied("acquisition payload contains source metrics outside the selected route")
        if has_raw and not raw_required:
            raise AuthorizationDenied("acquisition payload contains raw records when the claim requirement permits source metrics only")
        if not has_raw and raw_required:
            raw_missing_error = ({
                "stage": "RAW_EVIDENCE_REGISTRATION",
                "reason": "REQUIRED_RAW_EVIDENCE_NOT_RETURNED",
            },)
            raw_missing_receipt = RegistrationReceipt(
                outcome=RegistrationOutcome.FAILED,
                errors=raw_missing_error,
            )
        else:
            raw_missing_receipt = RegistrationReceipt(outcome=RegistrationOutcome.NOT_ATTEMPTED)
        if not has_metrics and metrics_required and not dependency_aware_metrics:
            metric_missing_receipt = SourceMetricRegistrationReceipt(
                outcome=RegistrationOutcome.FAILED,
                errors=({"stage": "SOURCE_METRIC_REGISTRATION", "reason": "REQUIRED_SOURCE_METRICS_NOT_RETURNED"},),
            )
        else:
            metric_missing_receipt = SourceMetricRegistrationReceipt(outcome=RegistrationOutcome.NOT_ATTEMPTED)
        if not has_raw and not has_metrics:
            required_errors = tuple(raw_missing_receipt.errors) + tuple(metric_missing_receipt.errors)
            return RegistrationReceipt(
                outcome=RegistrationOutcome.FAILED if (raw_required or metrics_required) else RegistrationOutcome.NOT_ATTEMPTED,
                source_metric_registration_outcome=metric_missing_receipt.outcome,
                errors=required_errors or ({"stage": "REGISTRATION", "reason": "NO_REGISTERABLE_EVIDENCE_PAYLOAD"},),
            )

        raw_receipt = raw_missing_receipt
        if has_raw:
            raw_payload = replace(payload, source_metrics=())
            raw_registration_perf_started = time.perf_counter()
            try:
                raw_receipt = self._register_raw_evidence(request=request, route=route, payload=raw_payload)
            except Exception as exc:
                perf_logger.warning(
                    "TTL_PERF event=raw_registration_failed request_id=%s route_id=%s elapsed_ms=%.3f raw_count=%d error_type=%s",
                    request.request_id, route.route_id,
                    (time.perf_counter() - raw_registration_perf_started) * 1000.0,
                    (len(raw_payload.registration_payload) if isinstance(raw_payload.registration_payload, (tuple, list)) else 0), type(exc).__name__,
                )
                raise
            perf_logger.info(
                "TTL_PERF event=raw_registration_complete request_id=%s route_id=%s elapsed_ms=%.3f raw_count=%d registered_count=%d outcome=%s",
                request.request_id, route.route_id,
                (time.perf_counter() - raw_registration_perf_started) * 1000.0,
                len(raw_payload.registration_payload or ()), len(raw_receipt.registered_evidence_refs),
                getattr(raw_receipt.outcome, "value", raw_receipt.outcome),
            )

        metric_receipt = metric_missing_receipt
        if has_metrics:
            if self.source_metric_registry is None:
                metric_receipt = SourceMetricRegistrationReceipt(
                    outcome=RegistrationOutcome.FAILED,
                    errors=({
                        "stage": "SOURCE_METRIC_REGISTRATION",
                        "reason": "CANONICAL_SOURCE_METRIC_REGISTRY_BINDING_NOT_CONFIGURED",
                    },),
                )
            else:
                try:
                    # Preserve all source-native input references. Resolve only
                    # references proved by this acquisition's durable raw receipt;
                    # references to prior acquisitions remain unresolved until an
                    # explicit canonical lineage resolver is wired and tested.
                    lineage_rows = tuple(raw_receipt.registered_evidence_lineage) if raw_receipt.outcome == RegistrationOutcome.REGISTERED else ()
                    lineage_index = _build_source_input_lineage_index(lineage_rows)
                    metrics_for_registry = []
                    for metric in payload.source_metrics:
                        resolved_refs: set[str] = set()
                        unresolved_count = 0
                        ambiguous_count = 0
                        for native_ref in metric.source_input_refs:
                            canonical_id, resolution_error = _resolve_source_input_reference(
                                native_ref, lineage_rows, lineage_index=lineage_index,
                            )
                            if canonical_id:
                                resolved_refs.add(canonical_id)
                            else:
                                unresolved_count += 1
                                if resolution_error == "AMBIGUOUS":
                                    ambiguous_count += 1
                        limitations = list(metric.limitations)
                        if unresolved_count and metric.input_basis.value in {"SOURCE_RECORDS", "MIXED_INPUTS"}:
                            limitations.append("SOURCE_INPUT_REFERENCES_NOT_ALL_RESOLVED_IN_CURRENT_ACQUISITION")
                        if ambiguous_count:
                            limitations.append("SOURCE_INPUT_REFERENCES_AMBIGUOUS")
                        metrics_for_registry.append(replace(
                            metric,
                            input_evidence_refs=tuple(sorted(set(metric.input_evidence_refs) | resolved_refs)),
                            limitations=tuple(dict.fromkeys(limitations)),
                        ))
                    metric_registration_perf_started = time.perf_counter()
                    candidate = self.source_metric_registry.register_source_metrics(
                        request=request,
                        route=route,
                        metrics=tuple(metrics_for_registry),
                        registered_evidence_lineage=tuple(raw_receipt.registered_evidence_lineage),
                    )
                    perf_logger.info(
                        "TTL_PERF event=metric_registration_port_complete request_id=%s route_id=%s elapsed_ms=%.3f metric_count=%d",
                        request.request_id, route.route_id,
                        (time.perf_counter() - metric_registration_perf_started) * 1000.0, len(metrics_for_registry),
                    )
                    if isinstance(candidate, SourceMetricRegistrationReceipt):
                        metric_receipt = candidate
                    elif isinstance(candidate, dict):
                        metric_receipt = SourceMetricRegistrationReceipt(
                            outcome=RegistrationOutcome(str(candidate.get("outcome", "FAILED")).upper()),
                            registered_source_metric_refs=tuple(candidate.get("registered_source_metric_refs", ()) or ()),
                            errors=tuple(candidate.get("errors", ()) or ()),
                            durable_verified=candidate.get("durable_verified") is True,
                            metadata=dict(candidate.get("metadata", {}) or {}),
                        )
                    else:
                        raise ContractValidationError("canonical metric registry returned an unsupported receipt type")
                    if metric_receipt.outcome in {RegistrationOutcome.REGISTERED, RegistrationOutcome.PARTIAL} and not metric_receipt.durable_verified:
                        metric_receipt = SourceMetricRegistrationReceipt(
                            outcome=RegistrationOutcome.FAILED,
                            errors=metric_receipt.errors + ({
                                "stage": "SOURCE_METRIC_DURABLE_READBACK",
                                "reason": "SOURCE_METRIC_RECEIPT_NOT_DURABLY_VERIFIED",
                            },),
                            metadata={"candidate_reference_count": len(metric_receipt.registered_source_metric_refs)},
                        )
                    elif metric_receipt.outcome == RegistrationOutcome.REGISTERED and len(metric_receipt.registered_source_metric_refs) != len(payload.source_metrics):
                        metric_receipt = SourceMetricRegistrationReceipt(
                            outcome=RegistrationOutcome.PARTIAL if metric_receipt.registered_source_metric_refs else RegistrationOutcome.FAILED,
                            registered_source_metric_refs=metric_receipt.registered_source_metric_refs,
                            errors=metric_receipt.errors + ({
                                "stage": "SOURCE_METRIC_DURABLE_READBACK",
                                "reason": "REGISTERED_METRIC_REFERENCE_COUNT_MISMATCH",
                                "expected_count": len(payload.source_metrics),
                                "reference_count": len(metric_receipt.registered_source_metric_refs),
                            },),
                            durable_verified=bool(metric_receipt.registered_source_metric_refs) and metric_receipt.durable_verified,
                            metadata=dict(metric_receipt.metadata),
                        )
                except Exception as exc:
                    # Do not echo the repository exception, SQL values or source data.
                    metric_receipt = SourceMetricRegistrationReceipt(
                        outcome=RegistrationOutcome.FAILED,
                        errors=({
                            "stage": "SOURCE_METRIC_REGISTRATION",
                            "reason": "CANONICAL_SOURCE_METRIC_REGISTRATION_FAILED",
                            "error_type": type(exc).__name__,
                        },),
                    )

        evidence_refs = tuple(raw_receipt.registered_evidence_refs)
        metric_refs = tuple(metric_receipt.registered_source_metric_refs)
        errors = tuple(raw_receipt.errors) + tuple(metric_receipt.errors)
        raw_ok = not raw_required or (has_raw and raw_receipt.outcome == RegistrationOutcome.REGISTERED)
        metric_ok = not metrics_required or (
            dependency_aware_metrics and not has_metrics
        ) or (
            has_metrics
            and metric_receipt.outcome == RegistrationOutcome.REGISTERED
            and metric_receipt.durable_verified
        )
        all_refs = evidence_refs + metric_refs
        if raw_ok and metric_ok and all_refs:
            combined_outcome = RegistrationOutcome.REGISTERED
        elif all_refs:
            combined_outcome = RegistrationOutcome.PARTIAL
        elif not has_raw and not has_metrics:
            combined_outcome = RegistrationOutcome.NOT_ATTEMPTED
        else:
            combined_outcome = RegistrationOutcome.FAILED
        perf_logger.info(
            "TTL_PERF event=uea_registration_complete request_id=%s route_id=%s elapsed_ms=%.3f raw_input_count=%d metric_input_count=%d registered_evidence_count=%d registered_metric_count=%d raw_outcome=%s metric_outcome=%s combined_outcome=%s",
            request.request_id, route.route_id,
            (time.perf_counter() - registration_perf_started) * 1000.0,
            len(raw_payload_value) if isinstance(raw_payload_value, (tuple, list)) else 0, len(payload.source_metrics or ()),
            len(evidence_refs), len(metric_refs), getattr(raw_receipt.outcome, "value", raw_receipt.outcome),
            getattr(metric_receipt.outcome, "value", metric_receipt.outcome), getattr(combined_outcome, "value", combined_outcome),
        )
        return RegistrationReceipt(
            outcome=combined_outcome,
            registered_evidence_refs=evidence_refs,
            registered_source_metric_refs=metric_refs,
            source_metric_registration_outcome=metric_receipt.outcome,
            source_metric_registration_durable_verified=metric_receipt.durable_verified,
            errors=errors,
            uea_synchronization_id=raw_receipt.uea_synchronization_id,
            metadata={
                "raw_evidence_registration_outcome": raw_receipt.outcome.value,
                "source_metric_registration_outcome": metric_receipt.outcome.value,
                "raw_evidence_reference_count": len(evidence_refs),
                "source_metric_reference_count": len(metric_refs),
                "metric_durable_receipt_verified": metric_receipt.durable_verified,
            },
        )

    def _register_raw_evidence(
        self,
        *,
        request: EvidenceAcquisitionRequest,
        route: AcquisitionRoute,
        payload: EngineAcquisitionPayload,
    ) -> RegistrationReceipt:
        evidences = payload.registration_payload
        if evidences is None:
            return RegistrationReceipt(
                outcome=RegistrationOutcome.NOT_ATTEMPTED,
                errors=({"stage": "UEA_REGISTRATION", "reason": "NO_REGISTRATION_PAYLOAD"},),
            )
        if not isinstance(evidences, (tuple, list)):
            raise ContractValidationError("scoped UEA registration payload must be a sequence of RawEvidence")
        if not evidences:
            return RegistrationReceipt(
                outcome=RegistrationOutcome.NOT_ATTEMPTED,
                errors=({"stage": "UEA_REGISTRATION", "reason": "NO_RECORDS_TO_REGISTER"},),
            )
        if route.workspace_id != request.workspace_id or route.request_id != request.request_id:
            raise ContractValidationError("route does not match the UEC request scope")
        if route.institutional_profile_id != request.institutional_profile_id:
            raise ContractValidationError("route does not match the UEC institutional profile")
        if not route.psc_id or not route.source_node_id:
            raise ContractValidationError("registration requires canonical PSC and source-node lineage")

        matched_requirements = [item for item in request.requirements if item.requirement_id == route.requirement_id]
        if len(matched_requirements) != 1:
            raise ContractValidationError("route must map to exactly one UEC requirement")
        requirement = matched_requirements[0]
        required_types = {str(value).strip().upper() for value in requirement.record_types}
        route_types = {str(value).strip().upper() for value in route.requested_record_types}
        if not required_types or route_types != required_types:
            raise ContractValidationError("route record types do not match the UEC requirement")
        route_fields = set(route.requested_fields)
        requirement_fields = set(requirement.required_fields) | set(requirement.optional_fields)
        if not set(requirement.required_fields).issubset(route_fields) or not route_fields.issubset(requirement_fields):
            raise ContractValidationError("route fields do not match the UEC requirement")
        if route.requested_time_scope != requirement.time_scope:
            raise ContractValidationError("route time scope does not match the UEC requirement")

        raw_prepare_perf_started = time.perf_counter()
        hash_to_evidence: dict[str, Any] = {}
        evidence_native_refs_by_hash: dict[str, list[dict[str, Any]]] = {}
        for evidence in evidences:
            workspace_id = getattr(getattr(getattr(evidence, "metadata", None), "workspace", None), "workspace_id", None)
            if workspace_id != request.workspace_id:
                raise AuthorizationDenied("UEA payload contains evidence outside the requested workspace")
            custom_fields = getattr(evidence, "custom_fields", None) or {}
            if custom_fields.get("provider_source_context_id") != route.psc_id:
                raise AuthorizationDenied("UEA payload PSC lineage differs from the selected route")
            evidence_type = str(getattr(getattr(evidence, "evidence_type", None), "value", getattr(evidence, "evidence_type", None))).upper()
            if route.dispatch_family.value == "INSTITUTIONAL_SOURCE_ADAPTER":
                native_record_type = str(custom_fields.get("institutional_source_record_type", "")).upper()
                if evidence_type != "INSTITUTIONAL_SOURCE_RECORD" or native_record_type not in route_types:
                    raise AuthorizationDenied("UEA payload contains an institutional native record type not authorized by the selected route")
                if str(custom_fields.get("institutional_source_connection_id", "")) != str(route.connection_id or ""):
                    raise AuthorizationDenied("UEA payload connection lineage differs from the selected institutional route")
                if str(custom_fields.get("source_node_id", "")) != route.source_node_id:
                    raise AuthorizationDenied("UEA payload source-node lineage differs from the selected route")
                schema = custom_fields.get("institutional_source_schema_version")
                if not isinstance(schema, str) or not schema.strip():
                    raise ContractValidationError("institutional UEA payload is missing source schema version")
            elif evidence_type not in route_types:
                raise AuthorizationDenied("UEA payload contains a record type not authorized by the selected route")
            self.scope_validator(request, requirement, evidence)
            evidence_hash = getattr(evidence, "evidence_hash", None)
            if not isinstance(evidence_hash, str) or re.fullmatch(r"[0-9a-fA-F]{64}", evidence_hash) is None:
                raise ContractValidationError("UEA payload record is missing a valid SHA-256 evidence hash")
            # One receipt query per unique payload hash; identical same-workspace
            # observations are allowed to resolve to one canonical record. Keep a
            # separate native-ID map so source metrics can be linked to durable
            # canonical observations after Registry readback.
            hash_to_evidence.setdefault(evidence_hash, evidence)
            native_id = custom_fields.get("institutional_source_record_id") or custom_fields.get("source_record_id")
            if native_id is not None and str(native_id).strip():
                source_scope = custom_fields.get("institutional_source_scope")
                evidence_native_refs_by_hash.setdefault(evidence_hash, []).append({
                    "source_native_id": str(native_id).strip(),
                    "source_system_id": custom_fields.get("institutional_source_system_id") or custom_fields.get("source_system_id"),
                    "source_record_type": str(custom_fields.get("institutional_source_record_type") or "").upper() or None,
                    "source_schema_version": custom_fields.get("institutional_source_schema_version") or custom_fields.get("source_schema_version"),
                    "source_scope": dict(source_scope) if isinstance(source_scope, Mapping) else {},
                })

        perf_logger.info(
            "TTL_PERF event=raw_registration_prepare_complete request_id=%s route_id=%s elapsed_ms=%.3f input_count=%d unique_hash_count=%d",
            request.request_id, route.route_id,
            (time.perf_counter() - raw_prepare_perf_started) * 1000.0, len(evidences), len(hash_to_evidence),
        )
        synchronizer = self.synchronizer_factory()
        raw_sync_perf_started = time.perf_counter()
        try:
            sync_result = synchronizer.synchronize_batch(tuple(evidences))
        except Exception as exc:
            perf_logger.warning(
                "TTL_PERF event=raw_uea_batch_failed request_id=%s route_id=%s elapsed_ms=%.3f input_count=%d error_type=%s",
                request.request_id, route.route_id,
                (time.perf_counter() - raw_sync_perf_started) * 1000.0, len(evidences), type(exc).__name__,
            )
            return RegistrationReceipt(
                outcome=RegistrationOutcome.FAILED,
                errors=({"stage": "UEA_SYNCHRONIZATION", "reason": "UEA_BATCH_FAILED", "error_type": type(exc).__name__},),
                metadata={"expected_unique_hash_count": len(hash_to_evidence), "durable_receipt_count": 0},
            )
        perf_logger.info(
            "TTL_PERF event=raw_uea_batch_complete request_id=%s route_id=%s elapsed_ms=%.3f input_count=%d unique_hash_count=%d failed_count=%d",
            request.request_id, route.route_id,
            (time.perf_counter() - raw_sync_perf_started) * 1000.0, len(evidences), len(hash_to_evidence),
            int(getattr(getattr(sync_result, "metrics", None), "failed", 0) or 0),
        )

        refs: list[str] = []
        canonical_id_by_hash: dict[str, str] = {}
        missing_hashes = 0
        receipt_readback_perf_started = time.perf_counter()
        expected_hashes = set(hash_to_evidence)
        commit_receipts = getattr(sync_result, "durable_registry_receipts", {})
        durable_receipts: dict[str, Any] = {}
        if isinstance(commit_receipts, Mapping):
            durable_receipts.update({
                evidence_hash: receipt
                for evidence_hash, receipt in commit_receipts.items()
                if evidence_hash in expected_hashes
            })
        fallback_hashes = expected_hashes - set(durable_receipts)
        if fallback_hashes:
            durable_receipts.update(_read_registry_receipts_by_hashes(
                self.registry_persistence,
                fallback_hashes,
                workspace_id=request.workspace_id,
            ))
        perf_logger.info(
            "TTL_PERF event=raw_registry_receipt_readback_complete request_id=%s route_id=%s elapsed_ms=%.3f requested_hash_count=%d commit_receipt_count=%d fallback_hash_count=%d returned_receipt_count=%d",
            request.request_id, route.route_id,
            (time.perf_counter() - receipt_readback_perf_started) * 1000.0,
            len(hash_to_evidence), len(commit_receipts) if isinstance(commit_receipts, Mapping) else 0,
            len(fallback_hashes), len(durable_receipts),
        )
        for evidence_hash in sorted(hash_to_evidence):
            record = durable_receipts.get(evidence_hash)
            if record is None:
                missing_hashes += 1
                continue
            if _receipt_value(record, "workspace_id") != request.workspace_id:
                missing_hashes += 1
                continue
            if str(_receipt_value(record, "evidence_hash") or "") != evidence_hash:
                missing_hashes += 1
                continue
            canonical_id = _receipt_value(record, "canonical_evidence_id")
            if not canonical_id:
                missing_hashes += 1
                continue
            canonical_id_by_hash[evidence_hash] = str(canonical_id)
            refs.append(str(canonical_id))

        refs = sorted(set(refs))
        registered_evidence_lineage = tuple(sorted(
            (
                {
                    **native_ref,
                    "canonical_evidence_id": canonical_id_by_hash[evidence_hash],
                    "evidence_hash": evidence_hash,
                }
                for evidence_hash, native_refs in evidence_native_refs_by_hash.items()
                if evidence_hash in canonical_id_by_hash
                for native_ref in native_refs
            ),
            key=lambda row: (
                str(row["source_native_id"]),
                str(row.get("source_record_type") or ""),
                str(row.get("source_schema_version") or ""),
                str(row["canonical_evidence_id"]),
            ),
        ))
        sync_errors = tuple(getattr(sync_result, "errors", ()) or ())
        failed_count = int(getattr(getattr(sync_result, "metrics", None), "failed", 0) or 0)
        expected_count = len(hash_to_evidence)
        receipts_count = len(refs)

        if receipts_count == expected_count and not sync_errors and failed_count == 0:
            outcome = RegistrationOutcome.REGISTERED
        elif refs:
            outcome = RegistrationOutcome.PARTIAL
        else:
            outcome = RegistrationOutcome.FAILED

        errors: list[dict[str, Any]] = []
        if missing_hashes:
            errors.append({
                "stage": "EVIDENCE_REGISTRY_RECEIPT",
                "reason": "DURABLE_REGISTRY_RECEIPT_MISSING",
                "count": missing_hashes,
            })
        if sync_errors or failed_count:
            errors.append({
                "stage": "UEA_SYNCHRONIZATION",
                "reason": "UEA_REPORTED_ERRORS",
                "error_count": len(sync_errors),
                "failed_item_count": failed_count,
            })

        return RegistrationReceipt(
            outcome=outcome,
            registered_evidence_refs=tuple(refs),
            errors=tuple(errors),
            uea_synchronization_id=getattr(sync_result, "synchronization_id", None),
            metadata={
                "expected_unique_hash_count": expected_count,
                "durable_receipt_count": receipts_count,
                "workspace_scoped_receipts": True,
                "source_native_lineage_count": len(registered_evidence_lineage),
            },
            registered_evidence_lineage=registered_evidence_lineage,
        )

    @classmethod
    def _validate_record_scope(
        cls,
        request: EvidenceAcquisitionRequest,
        requirement: EvidenceRequirement,
        evidence: Any,
    ) -> None:
        """Defense-in-depth for the common population and time dimensions."""
        custom_fields = getattr(evidence, "custom_fields", None) or {}
        evidence_type = str(
            getattr(
                getattr(evidence, "evidence_type", None),
                "value",
                getattr(evidence, "evidence_type", ""),
            )
        ).upper()
        is_institutional_record = evidence_type == "INSTITUTIONAL_SOURCE_RECORD"
        institutional_scope = None
        if is_institutional_record:
            candidate_scope = custom_fields.get("institutional_source_scope")
            if candidate_scope is not None and not isinstance(candidate_scope, Mapping):
                raise ContractValidationError(
                    "Institutional UEA payload source scope must be an object"
                )
            institutional_scope = candidate_scope

        account_ids = cls._effective_ids(
            request.scope.account_ids, requirement.scope.account_ids, "account"
        )
        if account_ids:
            if is_institutional_record:
                # An institutional account is source-reported scope, not a broker
                # account identity. Never accept broker_account_id as a substitute.
                actual_account = (
                    institutional_scope.get("account_id")
                    if isinstance(institutional_scope, Mapping)
                    else None
                )
            else:
                actual_account = getattr(
                    getattr(getattr(evidence, "metadata", None), "account", None),
                    "broker_account_id", None,
                )
            if actual_account is None or str(actual_account) not in account_ids:
                raise AuthorizationDenied("UEA payload record does not prove membership in the requested account scope")

        # Institutional scope dimensions must remain in the source namespace.
        # A requested portfolio boundary cannot be proven by an account ID or by
        # unrelated broker metadata. Existing non-institutional behavior is unchanged.
        if is_institutional_record:
            portfolio_ids = cls._effective_ids(
                request.scope.portfolio_ids, requirement.scope.portfolio_ids, "portfolio"
            )
            if portfolio_ids:
                actual_portfolio = (
                    institutional_scope.get("portfolio_id")
                    if isinstance(institutional_scope, Mapping)
                    else None
                )
                if actual_portfolio is None or str(actual_portfolio) not in portfolio_ids:
                    raise AuthorizationDenied("Institutional UEA payload record does not prove membership in the requested portfolio scope")

        instruments = cls._effective_ids(
            request.scope.instrument_ids, requirement.scope.instrument_ids, "instrument"
        )
        if instruments:
            actual_symbol = getattr(getattr(evidence, "instrument", None), "symbol", None)
            if actual_symbol is None or str(actual_symbol) not in instruments:
                raise AuthorizationDenied("UEA payload record falls outside the requested instrument scope")

        time_scope = requirement.time_scope
        if time_scope.start is None and time_scope.end is None and time_scope.as_of is None:
            return
        timing = getattr(evidence, "timing", None)
        event_time = None
        for name in ("executed_at", "observed_at", "created_at", "modified_at", "closed_at"):
            candidate = getattr(timing, name, None) if timing is not None else None
            if isinstance(candidate, datetime) and candidate.tzinfo is not None and candidate.utcoffset() is not None:
                event_time = candidate.astimezone(timezone.utc)
                break
        if event_time is None:
            raw_payload = getattr(evidence, "raw_payload", None) or {}
            for name in ("deal_time", "execution_time", "event_time", "observed_at", "created_at", "timestamp"):
                candidate = raw_payload.get(name)
                if isinstance(candidate, datetime) and candidate.tzinfo is not None and candidate.utcoffset() is not None:
                    event_time = candidate.astimezone(timezone.utc)
                    break
                if isinstance(candidate, str):
                    try:
                        parsed = datetime.fromisoformat(candidate.replace("Z", "+00:00"))
                    except ValueError:
                        continue
                    if parsed.tzinfo is not None and parsed.utcoffset() is not None:
                        event_time = parsed.astimezone(timezone.utc)
                        break
        if event_time is None:
            raise AuthorizationDenied("UEA payload record has no timezone-aware event time for the requested period")
        if time_scope.start and event_time < time_scope.start.astimezone(timezone.utc):
            raise AuthorizationDenied("UEA payload record predates the requested time scope")
        if time_scope.end and event_time > time_scope.end.astimezone(timezone.utc):
            raise AuthorizationDenied("UEA payload record is later than the requested time scope")
        if time_scope.as_of and event_time > time_scope.as_of.astimezone(timezone.utc):
            raise AuthorizationDenied("UEA payload record is later than the requested as-of timestamp")

    @staticmethod
    def _effective_ids(request_ids, requirement_ids, dimension: str) -> tuple[str, ...]:
        request_values = {str(value).strip() for value in (request_ids or ()) if str(value).strip()}
        requirement_values = {str(value).strip() for value in (requirement_ids or ()) if str(value).strip()}
        if request_values and requirement_values and not requirement_values.issubset(request_values):
            raise ContractValidationError(f"UEC requirement {dimension} scope expands beyond request scope")
        return tuple(sorted(requirement_values or request_values))
