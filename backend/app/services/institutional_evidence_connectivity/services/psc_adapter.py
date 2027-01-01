"""Projection adapters from existing PSC objects into IEC request-time read models.

This module does not create a second PSC identity store or durable capability catalogue.
When different existing engines require different adapter bindings, callers should use
``capability_profiles_from_psc`` so each route candidate has an explicit engine/adapter pair.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Callable

from ..contracts.capability import CapabilityProfile, SourceMetricCapability
from ..contracts.common import AcquisitionDispatchFamily, CapabilityEvidenceBasis, HistoryCoverageState, EXISTING_ACQUISITION_ENGINES
from ..contracts.topology import SourceNode


def _enum_value(value: Any) -> str:
    return str(getattr(value, "value", value))


def _date_value(value: Any) -> datetime | None:
    if value is None or isinstance(value, datetime):
        return value
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
            return parsed if parsed.tzinfo is not None and parsed.utcoffset() is not None else None
        except ValueError:
            return None
    return None


def _source_profile_validity_date(value: Any, *, field_name: str) -> datetime | None:
    """Validate an explicit ProviderEvidenceProfile validity bound without fail-open coercion.

    Null means no configured bound. Any supplied value must be a timezone-aware
    datetime or ISO-8601 timestamp; malformed, blank, naive and non-date values
    invalidate the profile instead of being silently treated as unbounded.
    """
    if value is None:
        return None
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str) and value.strip():
        try:
            parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError(f"ProviderEvidenceProfile {field_name} is malformed") from exc
    else:
        raise ValueError(
            f"ProviderEvidenceProfile {field_name} must be a timezone-aware timestamp or null"
        )
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"ProviderEvidenceProfile {field_name} must be timezone-aware")
    return parsed.astimezone(timezone.utc)


def family_scoped_metric_declarations(
    family_source_metrics: tuple[dict[str, Any], ...] | list[dict[str, Any]],
    workspace_declared_metric_keys: set[str] | tuple[str, ...] | list[str],
) -> tuple[tuple[dict[str, Any], ...], tuple[str, ...], tuple[str, ...]]:
    """Project source-metric metadata without crossing evidence-family boundaries.

    Returns ``(declared_metric_metadata, discovered_keys, declared_keys)`` for one
    family. Workspace permission to use a metric key does not make that key a
    capability of every family declared by the same source system.
    """
    metrics = tuple(family_source_metrics or ())
    discovered = tuple(sorted({
        str(item.get("metric_key")).strip()
        for item in metrics
        if isinstance(item, dict) and str(item.get("metric_key") or "").strip()
    }))
    allowed_keys = {str(value).strip() for value in (workspace_declared_metric_keys or ()) if str(value).strip()}
    declared = tuple(sorted(set(discovered) & allowed_keys))
    declared_set = set(declared)
    metadata = tuple(
        dict(item)
        for item in metrics
        if isinstance(item, dict) and str(item.get("metric_key") or "").strip() in declared_set
    )
    return metadata, discovered, declared


def source_node_from_psc(
    psc: Any,
    *,
    institutional_profile_id: str,
    provider_connection_id: str | None = None,
) -> SourceNode:
    """Build one stable topology projection for an existing PSC identity."""
    psc_id = str(getattr(psc, "psc_id", "") or "").strip()
    if not psc_id:
        raise ValueError("PSC projection requires a canonical psc_id")
    workspace_id = int(getattr(psc, "workspace_id", 0) or 0)
    identity = getattr(psc, "source_identity", None)
    role = getattr(psc, "source_role", "UNKNOWN")
    system_name = getattr(identity, "system_name", None) or getattr(identity, "provider_name", None) or psc_id
    provider_connection_id = (
        provider_connection_id
        or getattr(psc, "provider_connection_id", None)
        or getattr(identity, "external_source_reference", None)
    )
    return SourceNode(
        source_node_id=f"source-node:{psc_id}",
        workspace_id=workspace_id,
        institutional_profile_id=institutional_profile_id,
        psc_id=psc_id,
        source_label=str(system_name),
        source_category=_enum_value(role),
        connection_id=str(provider_connection_id) if provider_connection_id else None,
        state=_enum_value(getattr(psc, "state", "UNKNOWN")),
        metadata={
            "projection_source": "provider_source_context",
            "psc_version": getattr(psc, "current_version", None),
            "source_type": getattr(identity, "source_type", None),
        },
    )


def capability_profiles_from_psc(
    capability: Any,
    *,
    source_node: SourceNode,
    adapter_ref_resolver: Callable[[str], str | None],
    source_evidence_profile: Any | None = None,
) -> tuple[CapabilityProfile, ...]:
    """Project a PSC capability into explicit engine/adapter-specific IEC candidates.

    PSC remains authoritative for durable capability facts. The returned profiles are
    transient route-planning projections. Unsupported engines and engines without an
    adapter binding are omitted rather than silently routed through an assumed adapter.
    A proof alternative is source-qualified only from a persisted ProviderEvidenceProfile
    that belongs to this exact workspace and PSC.
    """
    source_profile_metadata: dict[str, Any] = {}
    if source_evidence_profile is not None:
        if (
            getattr(source_evidence_profile, "workspace_id", None) != source_node.workspace_id
            or str(getattr(source_evidence_profile, "psc_id", "") or "") != source_node.psc_id
        ):
            raise ValueError("ProviderEvidenceProfile must belong to the same workspace and PSC as the capability")
        if getattr(source_evidence_profile, "active", False) is not True:
            raise ValueError("inactive ProviderEvidenceProfile cannot qualify a proof alternative")
        profile_version = getattr(source_evidence_profile, "version", None)
        if isinstance(profile_version, bool) or not isinstance(profile_version, int) or profile_version < 1:
            raise ValueError("ProviderEvidenceProfile version must be a positive integer")
        effective_from = _source_profile_validity_date(
            getattr(source_evidence_profile, "effective_from", None), field_name="effective_from"
        )
        effective_to = _source_profile_validity_date(
            getattr(source_evidence_profile, "effective_to", None), field_name="effective_to"
        )
        now = datetime.now(timezone.utc)
        if effective_from is not None and effective_to is not None and effective_from >= effective_to:
            raise ValueError("ProviderEvidenceProfile validity interval is empty or inverted")
        if effective_from is not None and effective_from > now:
            raise ValueError("ProviderEvidenceProfile is not yet effective")
        if effective_to is not None and effective_to <= now:
            raise ValueError("ProviderEvidenceProfile has expired")
        profile_id = str(getattr(source_evidence_profile, "profile_id", "") or "").strip()
        schema_identity = str(getattr(source_evidence_profile, "schema_identity", "") or "").strip()
        if not profile_id or not schema_identity:
            raise ValueError("ProviderEvidenceProfile must declare profile_id and schema_identity")
        source_profile_metadata = {
            "source_profile_id": profile_id,
            "source_evidence_profile_version": profile_version,
            "source_schema_version": schema_identity,
        }

    basis_value = str(_enum_value(getattr(capability, "evidence_basis", None) or "UNKNOWN")).upper()
    # The PSC declaration vocabulary predates IEC's enum spelling. Normalize this
    # explicit institutional discovery label to the canonical evidence-basis enum.
    if basis_value == "SOURCE_DECLARED_CAPABILITY_DOCUMENT":
        basis_value = CapabilityEvidenceBasis.SOURCE_DOCUMENTED.value
    try:
        basis = CapabilityEvidenceBasis(basis_value)
    except ValueError:
        basis = CapabilityEvidenceBasis.UNKNOWN

    historical = getattr(capability, "historical_coverage", None) or {}
    if not isinstance(historical, dict):
        historical = {}
    metrics: list[SourceMetricCapability] = []
    for item in historical.get("source_metrics", ()) or ():
        if not isinstance(item, dict) or not item.get("metric_key"):
            continue
        metric_history_state = str(item.get("history_coverage_state", "UNKNOWN")).upper()
        try:
            metric_history_state_enum = HistoryCoverageState(metric_history_state)
        except ValueError:
            metric_history_state_enum = HistoryCoverageState.UNKNOWN
        metrics.append(SourceMetricCapability(
            metric_key=str(item["metric_key"]),
            unit=item.get("unit"),
            methodology_name=item.get("methodology_name"),
            methodology_version=item.get("methodology_version"),
            granularity=item.get("granularity"),
            history_start=_date_value(item.get("history_start")),
            history_end=_date_value(item.get("history_end")),
            history_coverage_state=metric_history_state_enum,
            input_basis=item.get("input_basis"),
        ))

    declared_engines = {_enum_value(engine) for engine in (getattr(capability, "acquisition_engines", ()) or ())}
    supported_engines = sorted(declared_engines & EXISTING_ACQUISITION_ENGINES)
    adapter_groups: dict[str, list[str]] = {}
    for engine_name in supported_engines:
        adapter_ref = adapter_ref_resolver(engine_name)
        if adapter_ref and str(adapter_ref).strip():
            adapter_groups.setdefault(str(adapter_ref).strip(), []).append(engine_name)

    # Institutional capability v1.1 stores history bounds and state inside the
    # family-scoped ``history`` object. Keep accepting the earlier flattened PSC
    # shape, but prefer explicit top-level values when both are present.
    nested_history = historical.get("history")
    if not isinstance(nested_history, dict):
        nested_history = {}
    capability_start = _date_value(
        historical.get("start")
        or historical.get("historical_start")
        or nested_history.get("start")
        or nested_history.get("history_start")
    )
    capability_end = _date_value(
        historical.get("end")
        or historical.get("historical_end")
        or nested_history.get("end")
        or nested_history.get("history_end")
    )
    history_state_raw = (
        historical.get("history_coverage_state")
        or nested_history.get("history_coverage_state")
        or nested_history.get("coverage_state")
        or "UNKNOWN"
    )
    history_state_value = str(_enum_value(history_state_raw)).upper()
    if history_state_value == "UNKNOWN" and (capability_start or capability_end):
        history_state_value = "BOUNDED"
    elif history_state_value == "UNKNOWN" and (
        historical.get("full_history") is True or nested_history.get("full_history") is True
    ):
        history_state_value = "FULL_HISTORY"
    elif history_state_value == "UNKNOWN" and (
        historical.get("current_only") is True
        or historical.get("historical_support") is False
        or nested_history.get("current_only") is True
        or nested_history.get("historical_support") is False
    ):
        history_state_value = "CURRENT_ONLY"
    try:
        capability_history_state = HistoryCoverageState(history_state_value)
    except ValueError:
        capability_history_state = HistoryCoverageState.UNKNOWN

    base_id = str(getattr(capability, "capability_key", "") or "").strip()
    if not base_id:
        raise ValueError("PSC capability projection requires a canonical capability_key")

    # Institutional source API capabilities are adapter-dispatch bindings, not
    # engine bindings. They must be declared explicitly in PSC capability metadata
    # and cannot be inferred from transport type or source role alone.
    dispatch_family_value = str(historical.get("dispatch_family", "EXISTING_ENGINE")).upper()
    if dispatch_family_value == AcquisitionDispatchFamily.INSTITUTIONAL_SOURCE_ADAPTER.value:
        adapter_ref = str(historical.get("adapter_ref") or "").strip()
        if not adapter_ref:
            return ()
        source_state = _enum_value(getattr(capability, "state", "UNKNOWN")).upper()
        projection_state = (
            "SUPPORTED"
            if historical.get("capability_discovery_completed") is True and source_state == "NOT_REQUESTED"
            else source_state
        )
        return (CapabilityProfile(
            capability_id=base_id,
            workspace_id=int(getattr(capability, "workspace_id", 0) or 0),
            institutional_profile_id=source_node.institutional_profile_id,
            source_node_id=source_node.source_node_id,
            psc_id=source_node.psc_id,
            evidence_families=(_enum_value(getattr(capability, "evidence_domain", "UNKNOWN")),),
            record_types=tuple(str(x) for x in (getattr(capability, "record_types", ()) or ())),
            fields=tuple(str(x) for x in (getattr(capability, "fields", ()) or ())),
            granularities=tuple(str(x) for x in (historical.get("granularities", ()) or ())),
            historical_start=capability_start,
            historical_end=capability_end,
            history_coverage_state=capability_history_state,
            source_metrics=tuple(metrics),
            acquisition_engines=(),
            dispatch_family=AcquisitionDispatchFamily.INSTITUTIONAL_SOURCE_ADAPTER,
            transport_methods=tuple(str(x) for x in (historical.get("transport_methods", ()) or ())),
            authentication_methods=tuple(str(x) for x in (historical.get("authentication_methods", ()) or ())),
            license_state=str(historical.get("license_state", "UNKNOWN")),
            license_reference=historical.get("license_reference"),
            requires_license=bool(historical.get("requires_license", False)),
            state=projection_state,
            evidence_basis=basis,
            discovered_at=_date_value(getattr(capability, "discovered_at", None)),
            last_tested_at=_date_value(historical.get("last_tested_at")),
            effective_from=_date_value(getattr(capability, "effective_from", None)),
            effective_to=_date_value(getattr(capability, "effective_to", None)),
            limitations=tuple(str(x) for x in (historical.get("limitations", ()) or ())),
            metadata={
                "projection_source": "provider_source_context",
                "adapter_ref": adapter_ref,
                "source_capability_key": base_id,
                "dispatch_family": AcquisitionDispatchFamily.INSTITUTIONAL_SOURCE_ADAPTER.value,
                "supported_operations": tuple(str(x) for x in (getattr(capability, "supported_operations", ()) or ())),
                **source_profile_metadata,
            },
        ),)

    projected: list[CapabilityProfile] = []
    multi_binding = len(adapter_groups) > 1
    for adapter_ref, engine_names in sorted(adapter_groups.items(), key=lambda item: (tuple(item[1]), item[0])):
        profile_suffix = ":" + "+".join(sorted(engine_names)) if multi_binding else ""
        projected.append(CapabilityProfile(
            capability_id=f"{base_id}{profile_suffix}",
            workspace_id=int(getattr(capability, "workspace_id", 0) or 0),
            institutional_profile_id=source_node.institutional_profile_id,
            source_node_id=source_node.source_node_id,
            psc_id=source_node.psc_id,
            evidence_families=(_enum_value(getattr(capability, "evidence_domain", "UNKNOWN")),),
            record_types=tuple(str(x) for x in (getattr(capability, "record_types", ()) or ())),
            fields=tuple(str(x) for x in (getattr(capability, "fields", ()) or ())),
            granularities=tuple(str(x) for x in (historical.get("granularities", ()) or ())),
            historical_start=capability_start,
            historical_end=capability_end,
            history_coverage_state=capability_history_state,
            source_metrics=tuple(metrics),
            acquisition_engines=tuple(sorted(engine_names)),
            transport_methods=tuple(str(x) for x in (historical.get("transport_methods", ()) or ())),
            authentication_methods=tuple(str(x) for x in (historical.get("authentication_methods", ()) or ())),
            license_state=str(historical.get("license_state", "UNKNOWN")),
            license_reference=historical.get("license_reference"),
            requires_license=bool(historical.get("requires_license", False)),
            state=_enum_value(getattr(capability, "state", "UNKNOWN")),
            evidence_basis=basis,
            discovered_at=_date_value(getattr(capability, "discovered_at", None)),
            last_tested_at=_date_value(historical.get("last_tested_at")),
            effective_from=_date_value(getattr(capability, "effective_from", None)),
            effective_to=_date_value(getattr(capability, "effective_to", None)),
            limitations=tuple(str(x) for x in (historical.get("limitations", ()) or ())),
            metadata={
                "projection_source": "provider_source_context",
                "adapter_ref": adapter_ref,
                "source_capability_key": base_id,
                "supported_operations": tuple(str(x) for x in (getattr(capability, "supported_operations", ()) or ())),
                "engine_adapter_binding": {engine: adapter_ref for engine in sorted(engine_names)},
                **source_profile_metadata,
            },
        ))
    return tuple(projected)


def capability_profile_from_psc(
    capability: Any,
    *,
    source_node: SourceNode,
    adapter_ref_resolver: Callable[[str], str | None],
    source_evidence_profile: Any | None = None,
) -> CapabilityProfile:
    """Single-profile convenience API; fails closed if PSC needs multiple adapters."""
    profiles = capability_profiles_from_psc(
        capability, source_node=source_node, adapter_ref_resolver=adapter_ref_resolver,
        source_evidence_profile=source_evidence_profile,
    )
    if len(profiles) != 1:
        if not profiles:
            raise ValueError("PSC capability has no explicitly bound supported acquisition-engine adapter")
        raise ValueError(
            "PSC capability maps to multiple adapter bindings; call capability_profiles_from_psc instead"
        )
    return profiles[0]
