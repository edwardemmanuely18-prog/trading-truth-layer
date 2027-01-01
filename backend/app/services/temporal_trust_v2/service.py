from __future__ import annotations

import hashlib
import json
from dataclasses import asdict
from datetime import datetime, timezone
from time import perf_counter
from typing import Any, Callable, Iterable, Mapping
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.orm import Session
from sqlalchemy.exc import OperationalError

from .models import (
    RevalidationPlan,
    RevalidationRequest,
    TemporalChangeEvent,
    TemporalClaimState,
    TemporalDependency,
    TemporalEventResult,
    TemporalStateTransition,
    TemporalTrustSnapshot,
)


class TemporalTrustError(RuntimeError):
    """Raised when temporal trust/revalidation state cannot be maintained safely."""


_MATERIALITIES_REQUIRING_REVALIDATION = {"MATERIAL", "UNKNOWN"}
_ALLOWED_MATERIALITIES = {"MATERIAL", "NON_MATERIAL", "UNKNOWN"}

# PostgreSQL set-based dependency upsert batch size. This keeps each statement
# bounded while avoiding the per-row / per-100-row executemany overhead that made
# Temporal Trust finalization disproportionately expensive for large evidence sets.
TEMPORAL_DEPENDENCY_BATCH_SIZE = 1000


def _jsonable(value: Any) -> Any:
    if value is None:
        return None
    if hasattr(value, "value") and not isinstance(value, (dict, list, tuple, set)):
        try:
            return value.value
        except Exception:
            pass
    if isinstance(value, Mapping):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_jsonable(v) for v in value]
    if hasattr(value, "isoformat"):
        try:
            return value.isoformat()
        except Exception:
            pass
    return value


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(value: Any | None) -> str:
    if value is None:
        return _utc_now().isoformat()
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc).isoformat()
    text_value = str(value).strip()
    if not text_value:
        return _utc_now().isoformat()
    return text_value


def _payload_hash(payload: Mapping[str, Any]) -> str:
    canonical = json.dumps(_jsonable(payload), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _read(obj: Any, *names: str, default: Any = None) -> Any:
    if obj is None:
        return default
    if isinstance(obj, Mapping):
        for name in names:
            if name in obj:
                return obj[name]
        return default
    for name in names:
        value = getattr(obj, name, None)
        if value is not None:
            return value
    return default


def _text_value(value: Any) -> str | None:
    if value is None:
        return None
    value = getattr(value, "value", value)
    rendered = str(value).strip()
    return rendered or None


class TemporalTrustService:
    """
    V2 temporal trust control plane.

    It records source/analytical change events, maintains a dependency index for
    materialized claim versions, and produces targeted revalidation requests.
    Historical claim snapshots remain immutable; current-state revalidation lives
    in this temporal state domain.
    """

    VERSION = "2.0"

    def __init__(self, db) -> None:
        self.db = db

    # ------------------------------------------------------------------
    # Dependency extraction / registration
    # ------------------------------------------------------------------
    @classmethod
    def dependency_keys_for_bundle(
        cls,
        *,
        workspace_id: int,
        claim_id: int,
        version_number: int,
        bundle: Any,
    ) -> tuple[TemporalDependency, ...]:
        dependencies: dict[tuple[str, str], TemporalDependency] = {}

        def add(kind: str, key: str | None, *, metadata: Mapping[str, Any] | None = None) -> None:
            if not key:
                return
            key_text = str(key).strip()
            if not key_text:
                return
            dependencies[(kind, key_text)] = TemporalDependency(
                workspace_id=int(workspace_id),
                claim_id=int(claim_id),
                version_number=int(version_number),
                dependency_type=kind,
                dependency_key=key_text,
                calculation_run_id=_text_value(_read(bundle, "calculation_run_id")),
                snapshot_id=_text_value(_read(bundle, "composite_snapshot_id")),
                metadata=dict(metadata or {}),
            )

        calculation_run_id = _text_value(_read(bundle, "calculation_run_id"))
        snapshot_id = _text_value(_read(bundle, "composite_snapshot_id"))
        normalized = _read(bundle, "normalized_calculation_context")
        registry = _read(bundle, "evidence")
        reasoning = _read(bundle, "evidence_reasoning_context")

        add("CALCULATION_RUN", f"calc:{calculation_run_id}" if calculation_run_id else None)
        add("SNAPSHOT", f"snapshot:{snapshot_id}" if snapshot_id else None)

        registry_snapshot_id = _text_value(_read(normalized, "registry_snapshot_id"))
        add("REGISTRY_SNAPSHOT", f"registry:{registry_snapshot_id}" if registry_snapshot_id else None)

        normalization_id = _text_value(_read(normalized, "normalization_id"))
        add("NORMALIZATION_CONTEXT", f"cns:{normalization_id}" if normalization_id else None)

        for psc_id in tuple(_read(normalized, "provider_source_context_ids", default=()) or ()):
            add("PSC", f"psc:{psc_id}")

        engine_versions = _read(normalized, "engine_versions", default={}) or {}
        if isinstance(engine_versions, Mapping):
            for name, version in engine_versions.items():
                if name and version:
                    add(
                        "ENGINE_VERSION",
                        f"engine:{str(name).upper()}:{version}",
                        metadata={"engine": str(name), "version": str(version)},
                    )

        entries = tuple(_read(normalized, "entries", default=()) or ())
        for entry in entries:
            provider = _text_value(_read(entry, "rate_provider"))
            source = _text_value(_read(entry, "rate_source"))
            rate_date = _text_value(_read(entry, "rate_date"))
            rate_timestamp = _text_value(_read(entry, "rate_timestamp"))
            if provider or source or rate_date or rate_timestamp:
                fingerprint = ":".join(
                    part or "-"
                    for part in (provider, source, rate_date, rate_timestamp)
                )
                add(
                    "FX_INPUT",
                    f"fx:{fingerprint}",
                    metadata={
                        "provider": provider,
                        "source": source,
                        "rate_date": rate_date,
                        "rate_timestamp": rate_timestamp,
                        "source_currency": _text_value(_read(entry, "source_currency")),
                        "normalized_currency": _text_value(_read(entry, "normalized_currency")),
                    },
                )

        # Canonical evidence IDs and PSC bindings are dependency anchors.
        if isinstance(registry, Mapping):
            for collection_key, collection in registry.items():
                if isinstance(collection, (list, tuple, set)):
                    records = collection
                elif collection is None:
                    continue
                else:
                    records = (collection,)
                collection_token = str(collection_key or "").strip().upper().replace("-", "_").replace(" ", "_")
                for record in records:
                    evidence_id = _text_value(
                        _read(record, "canonical_evidence_id", "evidence_id", "id", "external_id")
                    )
                    if evidence_id:
                        add("EVIDENCE", f"evidence:{evidence_id}")
                    psc = _text_value(_read(record, "provider_source_context_id"))
                    if psc:
                        add("PSC", f"psc:{psc}")
                    integrity = _text_value(
                        _read(record, "source_integrity_hash", "payload_hash", "hash")
                    )
                    if integrity and evidence_id:
                        add(
                            "EVIDENCE_INTEGRITY",
                            f"evidence-hash:{evidence_id}:{integrity}",
                            metadata={"evidence_id": evidence_id, "hash": integrity},
                        )

                    record_metadata = _read(record, "metadata", default={}) or {}
                    if not isinstance(record_metadata, Mapping):
                        record_metadata = {}
                    metric_descriptor = (
                        record_metadata.get("source_native_metric_descriptor")
                        or record_metadata.get("source_native_descriptor")
                        or {}
                    )
                    if not isinstance(metric_descriptor, Mapping):
                        metric_descriptor = {}
                    metric_psc = _text_value(
                        _read(record, "provider_source_context_id", "psc_id")
                        or record_metadata.get("provider_source_context_id")
                        or record_metadata.get("psc_id")
                        or metric_descriptor.get("provider_source_context_id")
                        or metric_descriptor.get("psc_id")
                    )
                    if metric_psc:
                        add("PSC", f"psc:{metric_psc}")
                    native_key = _text_value(
                        _read(record, "source_metric_key", "metric_key", "source_metric_id", "metric_id")
                        or metric_descriptor.get("native_key")
                        or record_metadata.get("source_metric_key")
                    )
                    evidence_kind = _text_value(_read(record, "evidence_type", "type", "evidence_kind"))
                    if not native_key and collection_token not in {"SOURCE_METRIC", "SOURCE_METRICS"} and str(evidence_kind or "").upper() not in {"SOURCE_METRIC", "SOURCE_METRICS"}:
                        continue
                    source_system = _text_value(
                        _read(record, "institutional_source_system_id", "source_system_id", "source_system")
                        or metric_descriptor.get("source_system_id")
                    ) or "UNKNOWN_SOURCE"
                    schema = _text_value(
                        _read(record, "source_schema_version", "institutional_source_schema_version")
                        or metric_descriptor.get("source_schema_version")
                    ) or "UNKNOWN_SCHEMA"
                    definition_id = _text_value(
                        _read(record, "source_metric_definition_id", "metric_definition_id", "definition_id")
                        or metric_descriptor.get("metric_definition_id")
                    ) or native_key or "UNKNOWN_METRIC"
                    period_start = _text_value(
                        _read(record, "source_metric_period_start", "period_start")
                        or metric_descriptor.get("period_start")
                    ) or "NO_START"
                    period_end = _text_value(
                        _read(record, "source_metric_period_end", "period_end")
                        or metric_descriptor.get("period_end")
                    ) or "NO_END"
                    metric_scope = (
                        _read(record, "institutional_source_scope", "source_scope", "scope")
                        or metric_descriptor.get("scope")
                        or {}
                    )
                    scope_fingerprint = _payload_hash(metric_scope if isinstance(metric_scope, Mapping) else {"scope": str(metric_scope)})[:24]
                    identity = evidence_id or _payload_hash({
                        "source_system": source_system,
                        "schema": schema,
                        "native_key": native_key,
                        "definition": definition_id,
                        "period_start": period_start,
                        "period_end": period_end,
                        "scope_fingerprint": scope_fingerprint,
                    })[:32]
                    observed_value = (
                        _read(record, "source_metric_value", "metric_value", "value")
                        if _read(record, "source_metric_value", "metric_value", "value") is not None
                        else metric_descriptor.get("source_reported_value")
                    )
                    unit = _text_value(_read(record, "source_metric_unit", "unit") or metric_descriptor.get("source_reported_unit"))
                    currency = _text_value(_read(record, "source_metric_currency", "currency") or metric_descriptor.get("source_reported_currency"))
                    method = _text_value(_read(record, "source_metric_methodology_name", "methodology_name", "method") or metric_descriptor.get("methodology_name"))
                    method_version = _text_value(_read(record, "source_metric_methodology_version", "methodology_version") or metric_descriptor.get("methodology_version"))
                    reported_at = _text_value(_read(record, "source_metric_reported_at", "reported_at") or metric_descriptor.get("reported_at"))
                    scope_fingerprint = _payload_hash(
                        metric_scope if isinstance(metric_scope, Mapping) else {"scope": str(metric_scope)}
                    )
                    adapter_family = _text_value(
                        _read(record, "source_adapter_family", "institutional_source_adapter_family")
                        or metric_descriptor.get("source_adapter_family")
                    )
                    producer = _text_value(_read(record, "producer") or metric_descriptor.get("producer"))
                    producer_version = _text_value(_read(record, "producer_version") or metric_descriptor.get("producer_version"))
                    input_basis = _text_value(_read(record, "input_basis") or metric_descriptor.get("input_basis"))
                    source_environment = _text_value(_read(record, "source_environment") or metric_descriptor.get("source_environment"))
                    mapping_version = _text_value(_read(record, "mapping_version") or metric_descriptor.get("mapping_version"))
                    mapping_fingerprint = _text_value(_read(record, "mapping_fingerprint") or metric_descriptor.get("mapping_fingerprint"))
                    mapping_status = _text_value(_read(record, "mapping_status") or metric_descriptor.get("mapping_status"))
                    target_semantic_type = _text_value(_read(record, "target_semantic_type") or metric_descriptor.get("target_semantic_type"))
                    mapped_claim_types = tuple(sorted(
                        str(value).strip().upper()
                        for value in (metric_descriptor.get("claim_types") or ())
                        if str(value).strip()
                    ))
                    observation_fingerprint = _payload_hash({
                        "value": observed_value,
                        "unit": unit,
                        "currency": currency,
                        "quantity_dimension": metric_descriptor.get("quantity_dimension"),
                        "period_start": period_start,
                        "period_end": period_end,
                        "period_semantics": metric_descriptor.get("period_semantics"),
                        "reported_at": reported_at,
                        "methodology": method,
                        "methodology_version": method_version,
                        "source_system": source_system,
                        "source_adapter_family": adapter_family,
                        "producer": producer,
                        "producer_version": producer_version,
                        "schema": schema,
                        "definition_id": definition_id,
                        "input_basis": input_basis,
                        "source_environment": source_environment,
                        "scope_fingerprint": scope_fingerprint,
                        "provider_source_context_id": metric_psc,
                        "mapping_status": mapping_status,
                        "mapping_version": mapping_version,
                        "mapping_fingerprint": mapping_fingerprint,
                        "target_semantic_type": target_semantic_type,
                        "claim_types": mapped_claim_types,
                    })
                    metric_metadata = {
                        "evidence_id": evidence_id,
                        "source_system_id": source_system,
                        "source_schema_version": schema,
                        "native_key": native_key,
                        "metric_definition_id": definition_id,
                        "period_start": period_start,
                        "period_end": period_end,
                        "unit": unit,
                        "currency": currency,
                        "methodology_name": method,
                        "methodology_version": method_version,
                        "reported_at": reported_at,
                        "observation_fingerprint": observation_fingerprint,
                        "fingerprint_semantics": "HASHED_VALUE_MEASUREMENT_SCOPE_PROVENANCE_AND_MAPPING_NO_RAW_VALUE_IN_DEPENDENCY_KEY",
                        "scope_fingerprint": scope_fingerprint,
                        "provider_source_context_id": metric_psc,
                        "mapping_version": mapping_version,
                        "mapping_status": mapping_status,
                    }
                    add("SOURCE_METRIC", f"source-metric:{identity}", metadata=metric_metadata)
                    add(
                        "SOURCE_METRIC_OBSERVATION",
                        f"source-metric-observation:{identity}",
                        metadata=metric_metadata,
                    )

        # Trust Intelligence cross-pillar anchors are first-class temporal
        # dependencies. They allow a lower-pillar snapshot change to identify
        # the TI claim without loading or recalculating lower-pillar bundles.
        trust_intelligence = _read(bundle, "trust_intelligence", default={})
        if isinstance(trust_intelligence, Mapping):
            manifest = _read(trust_intelligence, "dependency_manifest", default=())
            if isinstance(manifest, Mapping):
                manifest = tuple(manifest.values())
            for item in tuple(manifest or ()):
                if not isinstance(item, Mapping):
                    continue
                pillar = _text_value(_read(item, "pillar"))
                source_claim_id = _text_value(_read(item, "claim_id"))
                source_version = _text_value(_read(item, "version_number"))
                source_snapshot = _text_value(_read(item, "snapshot_id"))
                if not pillar or not source_claim_id or not source_version:
                    continue
                key = f"ti-pillar:{pillar}:{source_claim_id}:{source_version}:{source_snapshot or 'NONE'}"
                add(
                    "TI_PILLAR_SNAPSHOT",
                    key,
                    metadata={
                        "pillar": pillar,
                        "source_claim_id": source_claim_id,
                        "source_version": source_version,
                        "source_snapshot_id": source_snapshot,
                        "snapshot_state": _text_value(_read(item, "snapshot_state")),
                        "verification_state": _text_value(_read(item, "verification_state")),
                        "verification_band": _text_value(_read(item, "verification_band")),
                    },
                )
            ti_state = _read(trust_intelligence, "canonical_state", default={})
            ti_state_id = _text_value(_read(ti_state, "state_id"))
            if ti_state_id:
                add(
                    "TI_STATE",
                    ti_state_id,
                    metadata={
                        "current_state": _text_value(_read(ti_state, "current_state")),
                        "methodology_version": _text_value(_read(ti_state, "methodology_version")),
                    },
                )

        graph = _read(reasoning, "evidence_graph")
        nodes = tuple(_read(graph, "nodes", default=()) or ())
        for node in nodes:
            node_type = _text_value(_read(node, "node_type"))
            reference_id = _text_value(_read(node, "reference_id"))
            if node_type == "CANONICAL_EVIDENCE" and reference_id:
                add("EVIDENCE", f"evidence:{reference_id}")
            elif node_type == "PSC" and reference_id:
                add("PSC", f"psc:{reference_id}")

        return tuple(
            sorted(
                dependencies.values(),
                key=lambda item: (item.dependency_type, item.dependency_key),
            )
        )

    def register_snapshot_dependencies(
        self,
        *,
        workspace_id: int,
        claim_id: int,
        version_number: int,
        bundle: Any | None = None,
        prepared_dependencies: tuple[TemporalDependency, ...] | None = None,
        calculation_run_id: str | None = None,
        progress_callback: Callable[[Mapping[str, Any]], None] | None = None,
    ) -> tuple[TemporalDependency, ...]:
        """
        Register the exact dependency set for one materialized snapshot.

        Performance characteristics:
        - Dependency extraction remains deterministic and in-memory.
        - PostgreSQL receives bounded set-based upsert statements using
          ``jsonb_to_recordset`` instead of SQLAlchemy executemany.
        - Stale dependencies are reconciled by the current calculation run
          after current dependencies are activated, avoiding the old
          deactivate-everything-then-reactivate-everything write pattern.
        - Progress events are emitted from real dependency work units so the
          materialization operation no longer appears stuck at 96%.
        """
        started = _utc_now()
        dependencies_started = _utc_now()
        dependencies = (
            tuple(prepared_dependencies)
            if prepared_dependencies is not None
            else self.dependency_keys_for_bundle(
                workspace_id=workspace_id,
                claim_id=claim_id,
                version_number=version_number,
                bundle=bundle,
            )
        )
        extraction_elapsed_ms = (
            _utc_now() - dependencies_started
        ).total_seconds() * 1000.0

        total_dependencies = len(dependencies)

        if progress_callback is not None:
            try:
                progress_callback(
                    {
                        "status": "RUNNING",
                        "phase": "temporal_trust",
                        "progress_percent": 96,
                        "stage": (
                            "Preparing Temporal Trust dependency state"
                            f" · {total_dependencies:,} dependencies"
                        ),
                        "stage_index": 12,
                        "stage_count": 12,
                        "message": (
                            f"Prepared {total_dependencies:,} Temporal Trust "
                            f"dependencies in {extraction_elapsed_ms / 1000.0:.3f}s"
                        ),
                    }
                )
            except Exception:
                pass

        if not dependencies:
            if progress_callback is not None:
                try:
                    progress_callback(
                        {
                            "status": "RUNNING",
                            "phase": "temporal_trust",
                            "progress_percent": 99,
                            "stage": "Temporal Trust dependency state synchronized",
                            "stage_index": 12,
                            "stage_count": 12,
                            "message": "No temporal dependencies required for this snapshot",
                        }
                    )
                except Exception:
                    pass
            return ()

        # Snapshot persistence is already completed before this method is called.
        # Use a fresh SQLAlchemy Session bound to the same Engine for Temporal Trust
        # writes so a long-running snapshot transaction cannot leave this writer
        # holding a stale pooled connection. If the injected object is not a real
        # SQLAlchemy Session (e.g. unit-test double), fall back to it directly.
        if isinstance(self.db, Session):
            write_db = Session(bind=self.db.get_bind())
            owns_session = True
        else:
            write_db = self.db
            owns_session = False

        dependency_upsert_sql = text(
            """
            WITH incoming AS (
                SELECT *
                FROM jsonb_to_recordset(CAST(:dependencies AS JSONB))
                AS payload(
                    workspace_id BIGINT,
                    claim_id BIGINT,
                    version_number INTEGER,
                    dependency_type TEXT,
                    dependency_key TEXT,
                    calculation_run_id TEXT,
                    snapshot_id TEXT,
                    metadata JSONB
                )
            )
            INSERT INTO ttl_claim_temporal_dependency (
                workspace_id, claim_id, version_number,
                dependency_type, dependency_key,
                calculation_run_id, snapshot_id, active, metadata
            )
            SELECT
                workspace_id, claim_id, version_number,
                dependency_type, dependency_key,
                calculation_run_id, snapshot_id, TRUE, metadata
            FROM incoming
            ON CONFLICT (
                workspace_id, claim_id, version_number,
                dependency_type, dependency_key
            ) DO UPDATE SET
                calculation_run_id = EXCLUDED.calculation_run_id,
                snapshot_id = EXCLUDED.snapshot_id,
                active = TRUE,
                metadata = EXCLUDED.metadata
            """
        )

        stale_dependency_sql = text(
            """
            UPDATE ttl_claim_temporal_dependency
               SET active = FALSE
             WHERE workspace_id = :workspace_id
               AND claim_id = :claim_id
               AND version_number = :version_number
               AND active = TRUE
               AND calculation_run_id IS DISTINCT FROM :calculation_run_id
            """
        )

        legacy_deactivate_sql = text(
            """
            UPDATE ttl_claim_temporal_dependency
               SET active = FALSE
             WHERE workspace_id = :workspace_id
               AND claim_id = :claim_id
               AND version_number = :version_number
               AND active = TRUE
            """
        )

        temporal_state_sql = text(
            """
            INSERT INTO ttl_claim_temporal_state (
                workspace_id, claim_id, version_number, current_state,
                revalidation_required, updated_at
            ) VALUES (
                :workspace_id, :claim_id, :version_number, 'CURRENT', FALSE, NOW()
            )
            ON CONFLICT (workspace_id, claim_id, version_number) DO NOTHING
            """
        )

        current_calculation_run_id = _text_value(calculation_run_id)
        if current_calculation_run_id is None and bundle is not None:
            current_calculation_run_id = _text_value(
                _read(bundle, "calculation_run_id")
            )
        if current_calculation_run_id is None:
            # Preserve compatibility for direct callers/test bundles that do not
            # carry calculation-run lineage. The canonical materialization path
            # always supplies a unique calculation_run_id.
            current_calculation_run_id = next(
                (
                    dependency.calculation_run_id
                    for dependency in dependencies
                    if dependency.calculation_run_id
                ),
                None,
            )

        batch_size = TEMPORAL_DEPENDENCY_BATCH_SIZE
        total_batches = (
            (total_dependencies + batch_size - 1) // batch_size
        )

        def _emit(
            *,
            progress_percent: int,
            stage: str,
            message: str,
        ) -> None:
            if progress_callback is None:
                return
            try:
                progress_callback(
                    {
                        "status": "RUNNING",
                        "phase": "temporal_trust",
                        "progress_percent": max(
                            96, min(99, int(progress_percent))
                        ),
                        "stage": stage,
                        "stage_index": 12,
                        "stage_count": 12,
                        "message": message,
                    }
                )
            except Exception:
                pass

        def _build_batch_payload(
            batch: tuple[TemporalDependency, ...],
        ) -> str:
            return json.dumps(
                [
                    {
                        "workspace_id": dependency.workspace_id,
                        "claim_id": dependency.claim_id,
                        "version_number": dependency.version_number,
                        "dependency_type": dependency.dependency_type,
                        "dependency_key": dependency.dependency_key,
                        "calculation_run_id": dependency.calculation_run_id,
                        "snapshot_id": dependency.snapshot_id,
                        "metadata": _jsonable(dependency.metadata),
                    }
                    for dependency in batch
                ],
                separators=(",", ":"),
            )

        def _write() -> None:
            write_started = _utc_now()

            # The canonical materialization path has a unique calculation run id.
            # Current rows are activated by the set-based upsert below; only rows
            # belonging to an older run are then marked inactive. This avoids the
            # previous full deactivate + full reactivate write amplification.
            if current_calculation_run_id is None:
                write_db.execute(
                    legacy_deactivate_sql,
                    {
                        "workspace_id": workspace_id,
                        "claim_id": claim_id,
                        "version_number": version_number,
                    },
                )

            written = 0
            for batch_number, start_index in enumerate(
                range(0, total_dependencies, batch_size),
                start=1,
            ):
                end_index = min(
                    start_index + batch_size,
                    total_dependencies,
                )
                batch = dependencies[start_index:end_index]
                batch_started = _utc_now()

                write_db.execute(
                    dependency_upsert_sql,
                    {
                        "dependencies": _build_batch_payload(batch)
                    },
                )

                written = end_index
                batch_elapsed = (
                    _utc_now() - batch_started
                ).total_seconds()

                # Map the actual completed dependency work into the 96-99%
                # Temporal Trust window. No timer-driven/fabricated progress.
                percent = 96 + int(
                    (written / total_dependencies) * 3
                )
                _emit(
                    progress_percent=percent,
                    stage=(
                        "Persisting Temporal Trust dependencies"
                        f" · {written:,} / {total_dependencies:,}"
                    ),
                    message=(
                        f"Batch {batch_number}/{total_batches} complete "
                        f"in {batch_elapsed:.3f}s"
                    ),
                )

                if (
                    total_batches > 1
                    and (
                        batch_number == 1
                        or batch_number == total_batches
                        or batch_number % 5 == 0
                    )
                ):
                    print(
                        "[TTL DEBUG][TEMPORAL_TRUST][BATCH]",
                        {
                            "workspace_id": workspace_id,
                            "claim_id": claim_id,
                            "batch": batch_number,
                            "batches": total_batches,
                            "dependencies_written": written,
                            "dependencies_total": total_dependencies,
                            "elapsed_seconds": round(
                                batch_elapsed, 6
                            ),
                        },
                        flush=True,
                    )

            if current_calculation_run_id is not None:
                stale_started = _utc_now()
                write_db.execute(
                    stale_dependency_sql,
                    {
                        "workspace_id": workspace_id,
                        "claim_id": claim_id,
                        "version_number": version_number,
                        "calculation_run_id": current_calculation_run_id,
                    },
                )
                stale_elapsed = (
                    _utc_now() - stale_started
                ).total_seconds()
                _emit(
                    progress_percent=99,
                    stage="Reconciling stale Temporal Trust dependencies",
                    message=(
                        "Current calculation-run dependencies are active; "
                        f"stale reconciliation completed in {stale_elapsed:.3f}s"
                    ),
                )

            write_db.execute(
                temporal_state_sql,
                {
                    "workspace_id": workspace_id,
                    "claim_id": claim_id,
                    "version_number": version_number,
                },
            )

            _emit(
                progress_percent=99,
                stage="Committing Temporal Trust state",
                message="Temporal Trust claim state is ready to commit",
            )

            write_db.commit()

            total_write_elapsed = (
                _utc_now() - write_started
            ).total_seconds()
            print(
                "[TTL DEBUG][TEMPORAL_TRUST][COMMIT]",
                {
                    "workspace_id": workspace_id,
                    "claim_id": claim_id,
                    "version_number": version_number,
                    "dependencies": total_dependencies,
                    "batches": total_batches,
                    "calculation_run_id": current_calculation_run_id,
                    "write_seconds": round(total_write_elapsed, 6),
                    "operation_seconds": round(
                        (_utc_now() - started).total_seconds(), 6
                    ),
                },
                flush=True,
            )

            _emit(
                progress_percent=99,
                stage="Temporal Trust dependency state synchronized",
                message=(
                    f"Committed {total_dependencies:,} dependencies "
                    "and current claim temporal state"
                ),
            )

        try:
            _write()
        except OperationalError:
            # Snapshot persistence has already committed. Recover the Temporal
            # Trust writer exactly once through a fresh Session/connection.
            _emit(
                progress_percent=96,
                stage="Reconnecting Temporal Trust persistence",
                message=(
                    "The Temporal Trust database connection was interrupted; "
                    "retrying the idempotent dependency synchronization once."
                ),
            )
            try:
                write_db.rollback()
            except Exception:
                pass

            if owns_session:
                try:
                    write_db.close()
                except Exception:
                    pass
                write_db = Session(bind=self.db.get_bind())
                _write()
            else:
                raise
        finally:
            if owns_session:
                write_db.close()

        return dependencies

    # ------------------------------------------------------------------
    # Change events / targeted revalidation
    # ------------------------------------------------------------------
    def record_event(
        self,
        *,
        workspace_id: int,
        event_type: str,
        source_type: str,
        dependency_key: str,
        materiality: str,
        effective_at: str | datetime | None = None,
        source_reference: str | None = None,
        actor_id: str | None = None,
        before_state: Mapping[str, Any] | None = None,
        after_state: Mapping[str, Any] | None = None,
        metadata: Mapping[str, Any] | None = None,
        idempotency_key: str | None = None,
    ) -> TemporalEventResult:
        """Record one temporal change and create deterministic targeted revalidation.

        When ``idempotency_key`` is supplied by an upstream durable outbox, the
        event ID is stable and a replay returns the existing event rather than
        creating duplicate temporal events or revalidation requests.
        """
        materiality = str(materiality).upper().strip()
        if materiality not in _ALLOWED_MATERIALITIES:
            raise TemporalTrustError(
                f"Unsupported temporal event materiality {materiality!r}. "
                f"Expected one of {sorted(_ALLOWED_MATERIALITIES)}."
            )
        dependency_key = str(dependency_key).strip()
        if not dependency_key:
            raise TemporalTrustError("dependency_key is required.")

        normalized_event_type = str(event_type).strip().upper()
        normalized_source_type = str(source_type).strip().upper()
        effective = _iso(effective_at)
        observed_at = _iso(None)
        normalized_idempotency_key = str(idempotency_key or "").strip() or None
        event_id = (
            "tevt:iec:" + hashlib.sha256(normalized_idempotency_key.encode("utf-8")).hexdigest()[:48]
            if normalized_idempotency_key
            else f"tevt:{uuid4().hex}"
        )

        base_metadata = dict(metadata or {})
        if normalized_idempotency_key:
            existing_iec_event_id = str(base_metadata.get("iec_event_id") or "").strip()
            if existing_iec_event_id and existing_iec_event_id != normalized_idempotency_key:
                raise TemporalTrustError("idempotency key does not match IEC source event identity")
            base_metadata["iec_event_id"] = normalized_idempotency_key
        affected_bindings = self._find_affected_bindings(
            workspace_id=workspace_id,
            dependency_key=dependency_key,
            event_metadata=base_metadata,
            before_state=before_state or {},
            after_state=after_state or {},
        )

        resolution_records: list[dict[str, Any]] = []
        affected_pillars: set[str] = set()
        plans_by_scope: dict[tuple[str, str, str], Any] = {}
        for binding in affected_bindings:
            plan = self._plan_for_binding(
                event_type=normalized_event_type,
                materiality=materiality,
                dependency_type=str(binding.get("dependency_type") or ""),
                dependency_key=str(binding.get("dependency_key") or dependency_key),
                dependency_metadata=binding.get("metadata") or {},
                event_metadata=base_metadata,
                before_state=before_state or {},
                after_state=after_state or {},
            )
            plans_by_scope[(plan.trigger_family, plan.minimum_scope, ",".join(plan.affected_pillars))] = plan
            affected_pillars.update(plan.affected_pillars)
            resolved_dependency_type = str(binding.get("dependency_type") or "")
            resolved_dependency_key = str(binding.get("dependency_key") or dependency_key)
            # Preserve each dependency-specific resolution; a claim/version can
            # legitimately have more than one minimum scope for one event.
            scope_identity = "\0".join((resolved_dependency_type, resolved_dependency_key, str(plan.minimum_scope)))
            scope_key = hashlib.sha256(scope_identity.encode("utf-8")).hexdigest()
            resolution_records.append(
                {
                    "claim_id": int(binding["claim_id"]),
                    "version_number": int(binding["version_number"]),
                    "dependency_type": resolved_dependency_type,
                    "dependency_key": resolved_dependency_key,
                    "scope_key": scope_key,
                    "minimum_scope": plan.minimum_scope,
                    "trigger_family": plan.trigger_family,
                    "affected_pillars": list(plan.affected_pillars),
                }
            )

        enriched_metadata = dict(base_metadata)
        enriched_metadata["temporal_resolution"] = {
            "resolver_version": "TT-2.1",
            "affected_claim_ids": sorted({item["claim_id"] for item in resolution_records}),
            "affected_pillars": sorted(affected_pillars),
            "resolutions": resolution_records,
        }

        payload = {
            "event_type": normalized_event_type,
            "source_type": normalized_source_type,
            "dependency_key": dependency_key,
            "materiality": materiality,
            "effective_at": effective,
            "source_reference": source_reference,
            "before_state": before_state or {},
            "after_state": after_state or {},
            "metadata": enriched_metadata,
        }
        payload_hash = _payload_hash(payload)

        event = TemporalChangeEvent(
            event_id=event_id,
            workspace_id=int(workspace_id),
            event_type=normalized_event_type,
            source_type=normalized_source_type,
            dependency_key=dependency_key,
            materiality=materiality,
            effective_at=effective,
            observed_at=observed_at,
            source_reference=source_reference,
            actor_id=actor_id,
            before_state=dict(before_state or {}),
            after_state=dict(after_state or {}),
            payload_hash=payload_hash,
            metadata=enriched_metadata,
        )

        insert_result = self.db.execute(
            text(
                """
                INSERT INTO ttl_temporal_change_event (
                    event_id, workspace_id, event_type, source_type,
                    dependency_key, source_reference, materiality,
                    effective_at, observed_at, actor_id,
                    before_state, after_state, payload_hash, metadata
                ) VALUES (
                    :event_id, :workspace_id, :event_type, :source_type,
                    :dependency_key, :source_reference, :materiality,
                    CAST(:effective_at AS TIMESTAMPTZ), CAST(:observed_at AS TIMESTAMPTZ), :actor_id,
                    CAST(:before_state AS JSONB), CAST(:after_state AS JSONB),
                    :payload_hash, CAST(:metadata AS JSONB)
                )
                ON CONFLICT (event_id) DO NOTHING
                RETURNING event_id
                """
            ),
            {
                "event_id": event.event_id,
                "workspace_id": event.workspace_id,
                "event_type": event.event_type,
                "source_type": event.source_type,
                "dependency_key": event.dependency_key,
                "source_reference": event.source_reference,
                "materiality": event.materiality,
                "effective_at": event.effective_at,
                "observed_at": event.observed_at,
                "actor_id": event.actor_id,
                "before_state": json.dumps(_jsonable(event.before_state)),
                "after_state": json.dumps(_jsonable(event.after_state)),
                "payload_hash": event.payload_hash,
                "metadata": json.dumps(_jsonable(event.metadata)),
            },
        )

        inserted_event_id = insert_result.scalar_one_or_none()
        if inserted_event_id is None:
            if not normalized_idempotency_key:
                raise TemporalTrustError("Temporal event ID collision without idempotency key")
            existing = self.db.execute(
                text("""
                    SELECT workspace_id, event_type, source_type, dependency_key,
                           materiality, effective_at, source_reference, actor_id,
                           before_state, after_state, metadata
                      FROM ttl_temporal_change_event
                     WHERE event_id = :event_id
                """),
                {"event_id": event_id},
            ).first()
            if existing is None:
                raise TemporalTrustError("Idempotent temporal event conflict could not be read back")
            stored_metadata = existing[10] or {}
            if isinstance(stored_metadata, str):
                try:
                    stored_metadata = json.loads(stored_metadata)
                except Exception:
                    stored_metadata = {}
            comparison_metadata = dict(stored_metadata)
            comparison_metadata.pop("temporal_resolution", None)
            comparable = (
                int(existing[0]) == int(workspace_id)
                and str(existing[1]) == normalized_event_type
                and str(existing[2]) == normalized_source_type
                and str(existing[3]) == dependency_key
                and str(existing[4]).upper() == materiality
                and _iso(existing[5]) == effective
                and (existing[6] or None) == source_reference
                and (str(existing[7]) if existing[7] is not None else None) == (str(actor_id) if actor_id is not None else None)
                and _jsonable(existing[8] or {}) == _jsonable(before_state or {})
                and _jsonable(existing[9] or {}) == _jsonable(after_state or {})
                and _jsonable(comparison_metadata) == _jsonable(base_metadata)
            )
            if not comparable:
                raise TemporalTrustError("Idempotency key was reused with a different temporal event payload")
            persisted_event = TemporalChangeEvent(
                event_id=event_id,
                workspace_id=int(existing[0]),
                event_type=str(existing[1]),
                source_type=str(existing[2]),
                dependency_key=str(existing[3]),
                materiality=str(existing[4]),
                effective_at=effective,
                observed_at=observed_at,
                source_reference=existing[6],
                actor_id=existing[7],
                before_state=dict(existing[8] or {}),
                after_state=dict(existing[9] or {}),
                payload_hash=None,
                metadata=dict(stored_metadata),
            )
            self.db.commit()
            return TemporalEventResult(
                event=persisted_event,
                materiality_requires_revalidation=materiality in _MATERIALITIES_REQUIRING_REVALIDATION,
            )

        requests: list[RevalidationRequest] = []
        state_updates: list[TemporalClaimState] = []
        transitions: list[TemporalStateTransition] = []
        should_revalidate = materiality in _MATERIALITIES_REQUIRING_REVALIDATION

        if should_revalidate:
            for binding in affected_bindings:
                plan = self._plan_for_binding(
                    event_type=normalized_event_type,
                    materiality=materiality,
                    dependency_type=str(binding.get("dependency_type") or ""),
                    dependency_key=str(binding.get("dependency_key") or dependency_key),
                    dependency_metadata=binding.get("metadata") or {},
                    event_metadata=base_metadata,
                    before_state=before_state or {},
                    after_state=after_state or {},
                )
                workspace_value = int(binding["workspace_id"])
                claim_value = int(binding["claim_id"])
                version_value = int(binding["version_number"])
                reason = self._reason_for_event(event, plan=plan, binding=binding)
                previous_state = self._current_temporal_state_value(
                    workspace_id=workspace_value,
                    claim_id=claim_value,
                    version_number=version_value,
                )
                transition_changed = previous_state != "REVALIDATION_REQUIRED"

                request_id = f"reval:{uuid4().hex}"
                resolved_dependency_type = str(binding.get("dependency_type") or "")
                resolved_dependency_key = str(binding.get("dependency_key") or dependency_key)
                scope_identity = "\0".join((resolved_dependency_type, resolved_dependency_key, str(plan.minimum_scope)))
                scope_key = hashlib.sha256(scope_identity.encode("utf-8")).hexdigest()
                request_metadata = {
                    "dependency_key": resolved_dependency_key,
                    "dependency_type": resolved_dependency_type,
                    "scope_key": scope_key,
                    "source_type": event.source_type,
                    "event_type": event.event_type,
                    "trigger_family": plan.trigger_family,
                    "minimum_scope": plan.minimum_scope,
                    "affected_pillars": plan.affected_pillars,
                    "historical_state_preserved": True,
                    "resolver_version": "TT-2.2",
                }
                self.db.execute(
                    text(
                        """
                        INSERT INTO ttl_revalidation_request (
                            request_id, event_id, workspace_id, claim_id,
                            version_number, scope, status, reasons, metadata, scope_key
                        ) VALUES (
                            :request_id, :event_id, :workspace_id, :claim_id,
                            :version_number, :scope, 'OPEN', CAST(:reasons AS JSONB), CAST(:metadata AS JSONB), :scope_key
                        )
                        ON CONFLICT (event_id, claim_id, version_number, scope_key) DO NOTHING
                        """
                    ),
                    {
                        "request_id": request_id,
                        "event_id": event.event_id,
                        "workspace_id": workspace_value,
                        "claim_id": claim_value,
                        "version_number": version_value,
                        "scope": plan.minimum_scope,
                        "scope_key": scope_key,
                        "reasons": json.dumps([reason]),
                        "metadata": json.dumps(_jsonable(request_metadata)),
                    },
                )

                persisted_request = self.db.execute(
                    text(
                        """
                        SELECT request_id, status, reasons, created_at, metadata, scope_key
                          FROM ttl_revalidation_request
                         WHERE event_id = :event_id
                           AND workspace_id = :workspace_id
                           AND claim_id = :claim_id
                           AND version_number = :version_number
                           AND scope_key = :scope_key
                         LIMIT 1
                        """
                    ),
                    {
                        "event_id": event.event_id,
                        "workspace_id": workspace_value,
                        "claim_id": claim_value,
                        "version_number": version_value,
                        "scope_key": scope_key,
                    },
                ).first()
                if persisted_request is None:
                    raise TemporalTrustError(
                        "Temporal Trust could not confirm the persisted revalidation request. "
                        f"event={event.event_id} claim={claim_value} version={version_value}"
                    )
                reasons = persisted_request[2] or [reason]
                if isinstance(reasons, str):
                    try:
                        reasons = json.loads(reasons)
                    except Exception:
                        reasons = [reasons]
                persisted_metadata = persisted_request[4] or request_metadata
                if isinstance(persisted_metadata, str):
                    try:
                        persisted_metadata = json.loads(persisted_metadata)
                    except Exception:
                        persisted_metadata = request_metadata
                created_at = persisted_request[3].isoformat() if hasattr(persisted_request[3], "isoformat") else persisted_request[3]

                state_updates.append(
                    TemporalClaimState(
                        workspace_id=workspace_value,
                        claim_id=claim_value,
                        version_number=version_value,
                        current_state="REVALIDATION_REQUIRED",
                        revalidation_required=True,
                        stale_since=effective,
                        last_event_id=event.event_id,
                        reasons=tuple(str(v) for v in reasons),
                        updated_at=observed_at,
                    )
                )
                self.db.execute(
                    text(
                        """
                        INSERT INTO ttl_claim_temporal_state (
                            workspace_id, claim_id, version_number,
                            current_state, revalidation_required,
                            stale_since, last_event_id, reasons, updated_at
                        ) VALUES (
                            :workspace_id, :claim_id, :version_number,
                            'REVALIDATION_REQUIRED', TRUE,
                            CAST(:stale_since AS TIMESTAMPTZ), :last_event_id, CAST(:reasons AS JSONB), NOW()
                        )
                        ON CONFLICT (workspace_id, claim_id, version_number) DO UPDATE SET
                            current_state = 'REVALIDATION_REQUIRED',
                            revalidation_required = TRUE,
                            stale_since = COALESCE(ttl_claim_temporal_state.stale_since, EXCLUDED.stale_since),
                            last_event_id = EXCLUDED.last_event_id,
                            reasons = (
                                SELECT to_jsonb(ARRAY(
                                    SELECT DISTINCT value
                                    FROM jsonb_array_elements_text(
                                        COALESCE(ttl_claim_temporal_state.reasons, '[]'::jsonb) || EXCLUDED.reasons
                                    ) AS value
                                ))
                            ),
                            updated_at = NOW()
                        """
                    ),
                    {
                        "workspace_id": workspace_value,
                        "claim_id": claim_value,
                        "version_number": version_value,
                        "stale_since": effective,
                        "last_event_id": event.event_id,
                        "reasons": json.dumps([reason]),
                    },
                )
                if transition_changed:
                    transitions.append(
                        TemporalStateTransition(
                            workspace_id=workspace_value,
                            claim_id=claim_value,
                            version_number=version_value,
                            previous_state=previous_state,
                            current_state="REVALIDATION_REQUIRED",
                            event_id=event.event_id,
                            effective_at=effective,
                            changed=True,
                            revalidation_required=True,
                            reason=reason,
                            scope=plan.minimum_scope,
                            affected_pillars=plan.affected_pillars,
                        )
                    )
                requests.append(
                    RevalidationRequest(
                        request_id=str(persisted_request[0]),
                        event_id=event.event_id,
                        workspace_id=workspace_value,
                        claim_id=claim_value,
                        version_number=version_value,
                        scope=plan.minimum_scope,
                        status=str(persisted_request[1]),
                        reasons=tuple(str(v) for v in reasons),
                        created_at=created_at,
                        metadata=dict(persisted_metadata),
                    )
                )

        self.db.commit()
        return TemporalEventResult(
            event=event,
            affected_claims=tuple(requests),
            state_updates=tuple(state_updates),
            transitions=tuple(transitions),
            plans=tuple(sorted(plans_by_scope.values(), key=lambda item: (item.trigger_family, item.minimum_scope, item.affected_pillars))),
            materiality_requires_revalidation=should_revalidate,
        )

    @classmethod
    def _plan_for_binding(
        cls,
        *,
        event_type: str,
        materiality: str,
        dependency_type: str,
        dependency_key: str,
        dependency_metadata: Mapping[str, Any],
        event_metadata: Mapping[str, Any],
        before_state: Mapping[str, Any],
        after_state: Mapping[str, Any],
    ) -> "RevalidationPlan":
        trigger_family, scope, rationale = cls.classify_trigger(
            event_type=event_type,
            dependency_type=dependency_type,
            dependency_key=dependency_key,
        )
        affected_pillars = cls._affected_pillars(
            dependency_type=dependency_type,
            dependency_key=dependency_key,
            dependency_metadata=dependency_metadata,
            event_metadata=event_metadata,
            before_state=before_state,
            after_state=after_state,
        )
        if dependency_type == "TI_PILLAR_SNAPSHOT":
            trigger_family = trigger_family if trigger_family != "GENERIC_DEPENDENCY" else "CROSS_PILLAR_STATE"
            scope = "TI_DEPENDENCY_RECONSTRUCTION"
            rationale = (
                "Only the affected lower-pillar dependency projection and the dependent Trust Intelligence synthesis "
                "need revalidation; unrelated lower pillars remain historical/current as previously verified."
            )
        return RevalidationPlan(
            trigger_family=trigger_family,
            minimum_scope=scope,
            materiality=materiality,
            affected_pillars=affected_pillars,
            rationale=rationale,
        )

    @staticmethod
    def classify_trigger(
        *,
        event_type: str,
        dependency_type: str = "",
        dependency_key: str = "",
    ) -> tuple[str, str, str]:
        """Classify event family and minimum revalidation scope without scoring."""
        normalized = str(event_type or "").upper().strip().replace("-", "_")
        dep_type = str(dependency_type or "").upper().strip()
        if dep_type == "TI_PILLAR_SNAPSHOT" or normalized.startswith("TI_PILLAR_"):
            return (
                "CROSS_PILLAR_STATE",
                "TI_DEPENDENCY_RECONSTRUCTION",
                "A lower-pillar state consumed by Trust Intelligence changed; rebuild only the affected TI dependency path.",
            )
        if dep_type.startswith("SOURCE_METRIC") or normalized.startswith(("SOURCE_METRIC_", "METRIC_VALUE_")):
            return (
                "ANALYTICAL",
                "ANALYTICS_REBUILD",
                "An eligible source metric value or measurement context changed; rebuild the affected metric, claim analytics, findings and verification dependency before higher-assurance reliance.",
            )
        families = (
            ("SOURCE_CONTEXT", ("PSC_", "SOURCE_", "CONNECTION_", "PROVIDER_SOURCE_"), "DEPENDENCY_CONTEXT_REVIEW", "Source context changed; review the affected dependency context before full claim revalidation."),
            ("AUTHORIZATION", ("AUTHORIZATION_", "AUTH_", "GRANT_", "ACCESS_"), "AUTHORIZATION_REVALIDATION", "Authorization scope changed; revalidate the claims that relied on the changed authorization context."),
            ("EVIDENCE", ("EVIDENCE_", "PROVENANCE_", "CONFLICT_", "INTEGRITY_"), "EVIDENCE_REVALIDATION", "Evidence/provenance/conflict state changed; revalidate the affected evidence-backed claim path."),
            ("VERIFICATION", ("TVS_", "VERIFICATION_", "CERTIFICATE_"), "VERIFICATION_REVALIDATION", "Canonical verification context changed; rerun the affected verification path."),
            ("ANALYTICAL", ("ANALYTICAL_", "ANALYTICS_", "ENGINE_"), "ANALYTICS_REBUILD", "Analytical state or methodology changed; rebuild the affected analytical dependency before verification/reliance."),
            ("LIFECYCLE", ("LIFECYCLE_", "CLAIM_REOPEN", "CLAIM_LOCK", "CLAIM_VERIFY", "CLAIM_PUBLISH", "CLAIM_STATE_"), "LIFECYCLE_REVIEW", "Claim lifecycle changed; review current validity while preserving the historical issuance state."),
            ("INVESTIGATION", ("INVESTIGATION_", "IIS_", "FINDING_", "REMEDIATION_"), "INVESTIGATION_REVIEW", "Investigation/finding state changed; route only the affected claim context to investigation-aware revalidation."),
            ("FRESHNESS", ("FRESHNESS_", "STALE_"), "PILLAR_REVALIDATION", "Required state freshness changed; revalidate the affected pillar dependency."),
        )
        for family, prefixes, scope, rationale in families:
            if any(normalized.startswith(prefix) for prefix in prefixes):
                return family, scope, rationale
        if dependency_type in {"EVIDENCE", "EVIDENCE_INTEGRITY"}:
            return "EVIDENCE", "EVIDENCE_REVALIDATION", "Evidence dependency changed; revalidate the affected evidence-backed claim path."
        if dependency_type in {"ENGINE_VERSION", "FX_INPUT", "NORMALIZATION_CONTEXT"}:
            return "ANALYTICAL", "ANALYTICS_REBUILD", "A canonical analytical dependency changed; rebuild the affected analytical path."
        return "GENERIC_DEPENDENCY", "AFFECTED_CLAIM_REVIEW", "A material dependency changed; revalidate only claims registered against that dependency."

    @staticmethod
    def _affected_pillars(
        *,
        dependency_type: str,
        dependency_key: str,
        dependency_metadata: Mapping[str, Any],
        event_metadata: Mapping[str, Any],
        before_state: Mapping[str, Any],
        after_state: Mapping[str, Any],
    ) -> tuple[str, ...]:
        values: list[str] = []
        for container in (dependency_metadata, event_metadata, before_state, after_state):
            if not isinstance(container, Mapping):
                continue
            candidate = container.get("affected_pillars") or container.get("pillar")
            if isinstance(candidate, (list, tuple, set)):
                values.extend(str(item).strip().upper() for item in candidate if str(item).strip())
            elif candidate:
                values.append(str(candidate).strip().upper())
        key = str(dependency_key or "")
        if dependency_type == "TI_PILLAR_SNAPSHOT" and key.startswith("ti-pillar:"):
            parts = key.split(":", 4)
            if len(parts) >= 2 and parts[1].strip():
                values.append(parts[1].strip().upper())
        return tuple(dict.fromkeys(value for value in values if value))

    @staticmethod
    def _event_dependency_context(
        *,
        dependency_key: str,
        event_metadata: Mapping[str, Any],
        before_state: Mapping[str, Any],
        after_state: Mapping[str, Any],
    ) -> dict[str, str | None]:
        def pick(*containers: Mapping[str, Any], names: tuple[str, ...]) -> str | None:
            for container in containers:
                if not isinstance(container, Mapping):
                    continue
                for name in names:
                    value = container.get(name)
                    if value is not None and str(value).strip():
                        return str(value).strip()
            return None

        source_claim_id = pick(event_metadata, before_state, after_state, names=("source_claim_id", "claim_id", "lower_claim_id"))
        source_version = pick(event_metadata, before_state, after_state, names=("source_version_number", "version_number", "lower_version_number"))
        source_snapshot_id = pick(event_metadata, before_state, after_state, names=("source_snapshot_id", "snapshot_id", "lower_snapshot_id"))
        pillar = pick(event_metadata, before_state, after_state, names=("pillar", "claim_pillar"))
        key = str(dependency_key or "")
        if key.startswith("ti-pillar:"):
            parts = key.split(":", 4)
            if len(parts) >= 5:
                pillar = pillar or parts[1]
                source_claim_id = source_claim_id or parts[2]
                source_version = source_version or parts[3]
                source_snapshot_id = source_snapshot_id or (parts[4] if parts[4] != "NONE" else None)
        elif key.startswith("snapshot:") and not source_snapshot_id:
            source_snapshot_id = key.split(":", 1)[1].strip() or None
        return {
            "source_claim_id": source_claim_id,
            "source_version_number": source_version,
            "source_snapshot_id": source_snapshot_id,
            "pillar": pillar,
        }

    def _find_affected_bindings(
        self,
        *,
        workspace_id: int,
        dependency_key: str,
        event_metadata: Mapping[str, Any] | None = None,
        before_state: Mapping[str, Any] | None = None,
        after_state: Mapping[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        context = self._event_dependency_context(
            dependency_key=dependency_key,
            event_metadata=event_metadata or {},
            before_state=before_state or {},
            after_state=after_state or {},
        )
        result = self.db.execute(
            text(
                """
                SELECT workspace_id, claim_id, version_number,
                       dependency_type, dependency_key, metadata
                  FROM ttl_claim_temporal_dependency
                 WHERE workspace_id = :workspace_id
                   AND active = TRUE
                   AND (
                       dependency_key = :dependency_key
                       OR (
                           dependency_type = 'TI_PILLAR_SNAPSHOT'
                           AND (
                               (
                                   CAST(:source_claim_id AS TEXT) IS NOT NULL
                                   AND metadata->>'source_claim_id'
                                       = CAST(:source_claim_id AS TEXT)
                                   AND (
                                       CAST(:source_version_number AS TEXT) IS NULL
                                       OR metadata->>'source_version_number'
                                           = CAST(:source_version_number AS TEXT)
                                   )
                               )
                               OR (
                                   CAST(:source_snapshot_id AS TEXT) IS NOT NULL
                                   AND metadata->>'source_snapshot_id'
                                       = CAST(:source_snapshot_id AS TEXT)
                               )
                           )
                       )
                   )
                 ORDER BY claim_id, version_number, dependency_type, dependency_key
                """
            ),
            {
                "workspace_id": int(workspace_id),
                "dependency_key": dependency_key,
                "source_claim_id": context["source_claim_id"],
                "source_version_number": context["source_version_number"],
                "source_snapshot_id": context["source_snapshot_id"],
            },
        )
        rows = list(result.fetchall())
        output: list[dict[str, Any]] = []
        seen: set[tuple[int, int, int, str, str]] = set()
        for row in rows:
            metadata = row[5] or {}
            if isinstance(metadata, str):
                try:
                    metadata = json.loads(metadata)
                except Exception:
                    metadata = {}
            key = (int(row[0]), int(row[1]), int(row[2]), str(row[3]), str(row[4]))
            if key in seen:
                continue
            seen.add(key)
            output.append(
                {
                    "workspace_id": int(row[0]),
                    "claim_id": int(row[1]),
                    "version_number": int(row[2]),
                    "dependency_type": str(row[3]),
                    "dependency_key": str(row[4]),
                    "metadata": dict(metadata),
                }
            )
        return output

    def _find_affected_claims(
        self,
        *,
        workspace_id: int,
        dependency_key: str,
    ) -> list[tuple[Any, ...]]:
        """Compatibility adapter returning claim/version triples for exact dependency matching."""
        return [
            (item["workspace_id"], item["claim_id"], item["version_number"])
            for item in self._find_affected_bindings(
                workspace_id=workspace_id,
                dependency_key=dependency_key,
            )
        ]

    def _current_temporal_state_value(
        self,
        *,
        workspace_id: int,
        claim_id: int,
        version_number: int,
    ) -> str:
        row = self.db.execute(
            text(
                """
                SELECT current_state
                  FROM ttl_claim_temporal_state
                 WHERE workspace_id = :workspace_id
                   AND claim_id = :claim_id
                   AND version_number = :version_number
                """
            ),
            {
                "workspace_id": workspace_id,
                "claim_id": claim_id,
                "version_number": version_number,
            },
        ).first()
        return str(row[0]) if row and row[0] else "CURRENT"

    @classmethod
    def _reason_for_event(
        cls,
        event: TemporalChangeEvent,
        *,
        plan: "RevalidationPlan",
        binding: Mapping[str, Any],
    ) -> str:
        pillar_text = ", ".join(plan.affected_pillars) if plan.affected_pillars else "registered dependency"
        return (
            f"{event.event_type} changed {pillar_text} via dependency {binding.get('dependency_key') or event.dependency_key}; "
            f"minimum revalidation scope is {plan.minimum_scope}. Historical verification remains preserved "
            "while current claim state requires targeted revalidation."
        )

    @staticmethod
    def _scope_for_event(event_type: str) -> str:
        # Backward-compatible scope adapter. Phase 4 canonical planning uses
        # classify_trigger() and _plan_for_binding().
        return TemporalTrustService.classify_trigger(event_type=event_type)[1]

    def list_trust_intelligence_state_history(
        self,
        *,
        workspace_id: int,
        claim_id: int,
        version_number: int,
        limit: int = 50,
    ) -> tuple[Mapping[str, Any], ...]:
        """Read append-only TI state observations from the Temporal Trust ledger."""
        result = self.db.execute(
            text(
                """
                SELECT event_id, dependency_key, effective_at, observed_at,
                       before_state, after_state, metadata
                  FROM ttl_temporal_change_event
                 WHERE workspace_id = :workspace_id
                   AND dependency_key = :dependency_key
                   AND event_type = 'TI_STATE_OBSERVED'
                 ORDER BY effective_at DESC NULLS LAST, observed_at DESC
                 LIMIT :limit
                """
            ),
            {
                "workspace_id": int(workspace_id),
                "dependency_key": f"ti-state:{int(claim_id)}:{int(version_number)}",
                "limit": max(1, min(int(limit), 500)),
            },
        )
        rows = list(result.fetchall())
        rows.reverse()

        def decode(value: Any) -> Any:
            if value is None:
                return {}
            if isinstance(value, Mapping):
                return dict(value)
            if hasattr(value, "items"):
                try:
                    return dict(value)
                except Exception:
                    pass
            if isinstance(value, str):
                try:
                    return json.loads(value)
                except Exception:
                    return {}
            return {}

        history: list[Mapping[str, Any]] = []
        for row in rows:
            after = decode(row[5])
            metadata = decode(row[6])
            effective_at = row[2]
            ledger_recorded_at = row[3]
            history.append(
                {
                    "event_id": row[0],
                    "dependency_key": row[1],
                    # effective_at is the canonical TI snapshot generation/effective time.
                    # observed_at is when Temporal Trust recorded the event and is audit time only.
                    "timestamp": effective_at,
                    "timestamp_basis": "CANONICAL_TI_SNAPSHOT_EFFECTIVE_AT" if effective_at is not None else "NOT_SUPPLIED",
                    "generated_at": effective_at,
                    "snapshot_generated_at": effective_at,
                    "ledger_recorded_at": ledger_recorded_at,
                    "ledger_timestamp_basis": "TEMPORAL_TRUST_LEDGER_RECORDED_AT" if ledger_recorded_at is not None else "NOT_SUPPLIED",
                    "current_trust_state": after.get("current_trust_state"),
                    "trust_state": after.get("current_trust_state"),
                    "state": after.get("current_trust_state"),
                    "confidence": after.get("confidence"),
                    "readiness": after.get("readiness"),
                    "trend": after.get("trend"),
                    "stability": after.get("stability"),
                    "state_id": after.get("state_id"),
                    "claim_id": after.get("claim_id"),
                    "version_number": after.get("version_number"),
                    "methodology_version": after.get("methodology_version"),
                    "metadata": metadata,
                }
            )
        return tuple(history)

    def list_trust_intelligence_events(
        self,
        *,
        workspace_id: int,
        claim_id: int | None = None,
        version_number: int | None = None,
        limit: int = 100,
        offset: int = 0,
        scope: str = "claim",
        formal_only: bool = False,
    ) -> tuple[Mapping[str, Any], ...]:
        """Read recorded change events for a workspace or a specific TI claim.

        Workspace scope is appropriate for the workspace-level TI-06 change
        observatory: it returns the workspace's recorded change events without
        requiring each event to have been resolved against the aggregate TI
        claim. Claim scope preserves the narrower historical behaviour used by
        materialized TI projections.

        ``formal_only`` filters observation-only records in SQL, before the
        bounded ORDER BY/LIMIT. This prevents a large analytical-observation
        history from crowding older formal trigger events out of Revalidation's
        workspace register. It does not create events or infer materiality.
        """
        normalized_scope = str(scope or "claim").strip().lower()
        if normalized_scope not in {"workspace", "claim"}:
            raise ValueError("scope must be 'workspace' or 'claim'.")
        workspace_scope = normalized_scope == "workspace"
        if not workspace_scope and (claim_id is None or version_number is None):
            raise ValueError("claim scope requires claim_id and version_number.")

        # Canonical temporal_resolution.affected_claim_ids are stored as JSON
        # integers. Some legacy rows used string IDs, so match both forms while
        # keeping integer identity authoritative for current events.
        resolved_claim_id = int(claim_id) if claim_id is not None else None
        resolved_version = int(version_number) if version_number is not None else None
        claim_token = json.dumps([resolved_claim_id]) if resolved_claim_id is not None else "[]"
        claim_token_text = json.dumps([str(resolved_claim_id)]) if resolved_claim_id is not None else "[]"
        result = self.db.execute(
            text(
                """
                SELECT event_id, event_type, source_type, dependency_key,
                       source_reference, materiality, effective_at, observed_at,
                       actor_id, before_state, after_state, metadata
                  FROM ttl_temporal_change_event
                 WHERE workspace_id = :workspace_id
                   AND event_type <> 'TI_STATE_OBSERVED'
                   AND (
                       :workspace_scope = TRUE
                       OR dependency_key = :ti_state_key
                       OR (
                           metadata->'temporal_resolution'->'affected_claim_ids'
                           @> CAST(:claim_token AS JSONB)
                       )
                       OR (
                           metadata->'temporal_resolution'->'affected_claim_ids'
                           @> CAST(:claim_token_text AS JSONB)
                       )
                   )
                   AND (
                       :formal_only = FALSE
                       OR (
                           LOWER(COALESCE(metadata->>'observation_only', 'false')) <> 'true'
                           AND UPPER(COALESCE(metadata->>'event_mode', '')) <> 'OBSERVATION_ONLY'
                           AND UPPER(COALESCE(metadata->>'materiality_assessment', '')) <> 'NOT_ASSESSED'
                           AND UPPER(COALESCE(event_type, '')) <> 'SOURCE_METRIC_OBSERVATIONS_REGISTERED'
                       )
                   )
                 ORDER BY COALESCE(effective_at, observed_at) DESC, event_id DESC
                 LIMIT :limit OFFSET :offset
                """
            ),
            {
                "workspace_id": int(workspace_id),
                "workspace_scope": workspace_scope,
                "ti_state_key": (
                    f"ti-state:{resolved_claim_id}:{resolved_version}"
                    if resolved_claim_id is not None and resolved_version is not None
                    else "__no_claim_scope__"
                ),
                "claim_token": claim_token,
                "claim_token_text": claim_token_text,
                "formal_only": bool(formal_only),
                "limit": max(1, min(int(limit), 500)),
                "offset": max(0, int(offset)),
            },
        )

        def decode(value: Any) -> Any:
            if value is None:
                return {}
            if isinstance(value, Mapping):
                return dict(value)
            if hasattr(value, "items"):
                try:
                    return dict(value)
                except Exception:
                    pass
            if isinstance(value, str):
                try:
                    return json.loads(value)
                except Exception:
                    return {}
            return {}

        rows = list(result.fetchall())
        rows.reverse()
        output: list[Mapping[str, Any]] = []
        for row in rows:
            metadata = decode(row[11])
            resolution = metadata.get("temporal_resolution") if isinstance(metadata, Mapping) else {}
            if not isinstance(resolution, Mapping):
                resolution = {}
            output.append(
                {
                    "event_id": row[0],
                    "event_type": row[1],
                    "source_type": row[2],
                    "dependency_key": row[3],
                    "source_reference": row[4],
                    "materiality": row[5],
                    "effective_at": row[6],
                    "observed_at": row[7],
                    "actor_id": row[8],
                    "before_state": decode(row[9]),
                    "after_state": decode(row[10]),
                    "metadata": metadata,
                    "affected_pillars": tuple(str(v) for v in (resolution.get("affected_pillars") or ())),
                    "revalidation_resolutions": tuple(resolution.get("resolutions") or ()),
                }
            )
        return tuple(output)

    def list_claim_version_event_timeline(
        self,
        *,
        workspace_id: int,
        claim_id: int,
        version_number: int,
        limit: int = 100,
    ) -> tuple[Mapping[str, Any], ...]:
        """Return a bounded event timeline for one exact canonical claim version.

        Temporal Trust owns the event ledger. A record is included only when
        its canonical TI state dependency key matches this exact version, its
        temporal-resolution record contains this exact (claim_id,
        version_number) pair, or an exact-version revalidation request links it
        to the event. Claim-ID-only matches are deliberately not sufficient.

        The returned PTL projection omits actor identifiers, raw event state
        and arbitrary metadata. For TI state observations it exposes only the
        small, explicitly whitelisted state summary.
        """
        workspace_value = int(workspace_id)
        claim_value = int(claim_id)
        version_value = int(version_number)
        if workspace_value < 1 or claim_value < 1 or version_value < 1:
            raise ValueError("workspace_id, claim_id and version_number must be positive.")

        bounded_limit = max(1, min(int(limit), 100))
        exact_resolution = json.dumps(
            [{"claim_id": claim_value, "version_number": version_value}]
        )
        result = self.db.execute(
            text(
                """
                SELECT event_id, event_type, source_type, dependency_key,
                       source_reference, materiality, effective_at, observed_at,
                       metadata, after_state
                  FROM ttl_temporal_change_event AS event
                 WHERE event.workspace_id = :workspace_id
                   AND (
                       event.dependency_key = :ti_state_key
                       OR COALESCE(
                           event.metadata->'temporal_resolution'->'resolutions',
                           '[]'::JSONB
                       ) @> CAST(:exact_resolution AS JSONB)
                       OR EXISTS (
                           SELECT 1
                             FROM ttl_revalidation_request AS request
                            WHERE request.workspace_id = event.workspace_id
                              AND request.event_id = event.event_id
                              AND request.claim_id = :claim_id
                              AND request.version_number = :version_number
                       )
                   )
                 ORDER BY COALESCE(event.effective_at, event.observed_at) DESC,
                          event.event_id DESC
                 LIMIT :limit
                """
            ),
            {
                "workspace_id": workspace_value,
                "claim_id": claim_value,
                "version_number": version_value,
                "ti_state_key": f"ti-state:{claim_value}:{version_value}",
                "exact_resolution": exact_resolution,
                "limit": bounded_limit,
            },
        )

        def decode(value: Any) -> Any:
            if value is None:
                return {}
            if isinstance(value, Mapping):
                return dict(value)
            if hasattr(value, "items"):
                try:
                    return dict(value)
                except Exception:
                    pass
            if isinstance(value, str):
                try:
                    decoded = json.loads(value)
                    return decoded if isinstance(decoded, (Mapping, list, tuple)) else {}
                except Exception:
                    return {}
            return {}

        rows = list(result.fetchall())
        # SQL selects the newest bounded window; reverse it for a stable
        # oldest-to-newest timeline presentation.
        rows.reverse()
        output: list[Mapping[str, Any]] = []
        state_summary_keys = (
            "current_trust_state",
            "confidence",
            "readiness",
            "trend",
            "stability",
            "methodology_version",
        )

        for row in rows:
            metadata = decode(row[8])
            metadata = metadata if isinstance(metadata, Mapping) else {}
            temporal_resolution = metadata.get("temporal_resolution")
            temporal_resolution = (
                temporal_resolution if isinstance(temporal_resolution, Mapping) else {}
            )
            resolutions = temporal_resolution.get("resolutions")
            resolutions = resolutions if isinstance(resolutions, (list, tuple)) else ()
            exact_binding = next(
                (
                    item
                    for item in resolutions
                    if isinstance(item, Mapping)
                    and str(item.get("claim_id")) == str(claim_value)
                    and str(item.get("version_number")) == str(version_value)
                ),
                {},
            )
            after_state = decode(row[9])
            after_state = after_state if isinstance(after_state, Mapping) else {}
            is_ti_state_observation = (
                str(row[1] or "").strip().upper() == "TI_STATE_OBSERVED"
                and str(row[3] or "") == f"ti-state:{claim_value}:{version_value}"
            )
            state_summary = (
                {
                    key: after_state[key]
                    for key in state_summary_keys
                    if key in after_state
                }
                if is_ti_state_observation
                else {}
            )
            effective_at = row[6]
            observed_at = row[7]
            output.append(
                {
                    "event_id": str(row[0]),
                    "event_type": str(row[1] or ""),
                    "source_type": str(row[2] or ""),
                    "dependency_key": str(row[3] or ""),
                    "source_reference": row[4],
                    "materiality": str(row[5] or ""),
                    "effective_at": (
                        effective_at.isoformat()
                        if hasattr(effective_at, "isoformat")
                        else effective_at
                    ),
                    "observed_at": (
                        observed_at.isoformat()
                        if hasattr(observed_at, "isoformat")
                        else observed_at
                    ),
                    "timestamp_basis": (
                        "EFFECTIVE_AT" if effective_at is not None else "OBSERVED_AT"
                    ),
                    "affected_pillars": [
                        str(value)
                        for value in (exact_binding.get("affected_pillars") or ())
                    ],
                    "revalidation_scope": exact_binding.get("minimum_scope"),
                    "trigger_family": exact_binding.get("trigger_family"),
                    "state_observation": state_summary,
                }
            )
        return tuple(output)

    def get_workspace_event_diagnostics(self, *, workspace_id: int) -> Mapping[str, int]:
        """Count canonical ledger categories without hydrating event payloads.

        These counts support diagnosis of an empty formal trigger register:
        total rows, TI state observations, observation-only analytical events,
        and records eligible for the formal trigger register. The method reads
        aggregates only and never treats an observation as material.
        """
        row = self.db.execute(
            text(
                """
                SELECT
                    COUNT(*)::BIGINT AS total_event_count,
                    COUNT(*) FILTER (
                        WHERE event_type = 'TI_STATE_OBSERVED'
                    )::BIGINT AS state_observation_count,
                    COUNT(*) FILTER (
                        WHERE event_type <> 'TI_STATE_OBSERVED'
                          AND (
                              LOWER(COALESCE(metadata->>'observation_only', 'false')) = 'true'
                              OR UPPER(COALESCE(metadata->>'event_mode', '')) = 'OBSERVATION_ONLY'
                              OR UPPER(COALESCE(metadata->>'materiality_assessment', '')) = 'NOT_ASSESSED'
                              OR UPPER(COALESCE(event_type, '')) = 'SOURCE_METRIC_OBSERVATIONS_REGISTERED'
                          )
                    )::BIGINT AS analytical_observation_count,
                    COUNT(*) FILTER (
                        WHERE event_type <> 'TI_STATE_OBSERVED'
                          AND LOWER(COALESCE(metadata->>'observation_only', 'false')) <> 'true'
                          AND UPPER(COALESCE(metadata->>'event_mode', '')) <> 'OBSERVATION_ONLY'
                          AND UPPER(COALESCE(metadata->>'materiality_assessment', '')) <> 'NOT_ASSESSED'
                          AND UPPER(COALESCE(event_type, '')) <> 'SOURCE_METRIC_OBSERVATIONS_REGISTERED'
                    )::BIGINT AS formal_event_count,
                    COUNT(*) FILTER (
                        WHERE event_type <> 'TI_STATE_OBSERVED'
                          AND LOWER(COALESCE(metadata->>'observation_only', 'false')) <> 'true'
                          AND UPPER(COALESCE(metadata->>'event_mode', '')) <> 'OBSERVATION_ONLY'
                          AND UPPER(COALESCE(metadata->>'materiality_assessment', '')) <> 'NOT_ASSESSED'
                          AND UPPER(COALESCE(event_type, '')) <> 'SOURCE_METRIC_OBSERVATIONS_REGISTERED'
                          AND UPPER(materiality) = 'MATERIAL'
                    )::BIGINT AS material_event_count
                FROM ttl_temporal_change_event
                WHERE workspace_id = :workspace_id
                """
            ),
            {"workspace_id": int(workspace_id)},
        ).first()
        if row is None:
            return {
                "total_event_count": 0,
                "state_observation_count": 0,
                "analytical_observation_count": 0,
                "formal_event_count": 0,
                "material_event_count": 0,
            }
        return {
            "total_event_count": int(row[0] or 0),
            "state_observation_count": int(row[1] or 0),
            "analytical_observation_count": int(row[2] or 0),
            "formal_event_count": int(row[3] or 0),
            "material_event_count": int(row[4] or 0),
        }

    def record_observed_analytical_changes(
        self,
        *,
        workspace_id: int,
        observations: Iterable[Mapping[str, Any]],
    ) -> tuple[str, ...]:
        """Persist idempotent observation-only analytical changes efficiently.

        A snapshot may contain large native time series. Issuing one SQL request
        per point made even a snapshot-bounded reconciliation request appear to
        hang. Prepare rows in memory, then use bounded executemany inserts. Each
        committed batch is retry-safe because event IDs are deterministic and
        conflicts are ignored. This method never assigns materiality or requests
        revalidation.
        """
        method_started = perf_counter()
        preparation_started = perf_counter()
        prepared_rows: list[dict[str, Any]] = []
        written_ids: list[str] = []
        seen_event_ids: set[str] = set()
        event_id_hash_seconds = 0.0
        json_serialization_seconds = 0.0
        payload_hash_seconds = 0.0

        for observation in observations:
            if not isinstance(observation, Mapping):
                continue
            observation_key = str(observation.get("observation_key") or "").strip()
            event_type = str(observation.get("event_type") or "").strip().upper()
            source_type = str(observation.get("source_type") or "").strip().upper()
            dependency_key = str(observation.get("dependency_key") or "").strip()
            if not observation_key or not event_type.startswith("ANALYTICAL_") or source_type not in {"TPS", "DAS"} or not dependency_key:
                continue

            event_id_hash_started = perf_counter()
            event_id = "tevt:obs:" + hashlib.sha256(
                f"{int(workspace_id)}|{observation_key}".encode("utf-8")
            ).hexdigest()[:48]
            event_id_hash_seconds += perf_counter() - event_id_hash_started
            if event_id in seen_event_ids:
                continue
            seen_event_ids.add(event_id)

            effective = _iso(observation.get("effective_at"))
            observed_at = _iso(None)
            source_reference = _text_value(observation.get("source_reference"))
            actor_id = _text_value(observation.get("actor_id")) or "SYSTEM:CLAIM_MATERIALIZATION"
            before_state = observation.get("before_state")
            after_state = observation.get("after_state")
            before_state = dict(before_state) if isinstance(before_state, Mapping) else {}
            after_state = dict(after_state) if isinstance(after_state, Mapping) else {}
            metadata = dict(observation.get("metadata")) if isinstance(observation.get("metadata"), Mapping) else {}
            temporal_resolution = metadata.get("temporal_resolution")
            temporal_resolution = dict(temporal_resolution) if isinstance(temporal_resolution, Mapping) else {}
            temporal_resolution.setdefault("resolver_version", "OBSERVATION_ONLY")
            temporal_resolution.setdefault("affected_claim_ids", metadata.get("affected_claim_ids", []))
            temporal_resolution.setdefault("affected_pillars", metadata.get("affected_pillars", []))
            temporal_resolution.setdefault("resolutions", [])
            metadata.update({
                "observation_only": True,
                "event_mode": "OBSERVATION_ONLY",
                "materiality_assessment": "NOT_ASSESSED",
                "materiality_reason": "Source-observed difference recorded; no materiality policy was applied.",
                "revalidation_required": False,
                "temporal_resolution": temporal_resolution,
            })
            payload = {
                "event_type": event_type,
                "source_type": source_type,
                "dependency_key": dependency_key,
                "materiality": "UNKNOWN",
                "effective_at": effective,
                "source_reference": source_reference,
                "before_state": before_state,
                "after_state": after_state,
                "metadata": metadata,
            }
            json_started = perf_counter()
            before_state_json = json.dumps(_jsonable(before_state))
            after_state_json = json.dumps(_jsonable(after_state))
            json_serialization_seconds += perf_counter() - json_started

            payload_hash_started = perf_counter()
            observation_payload_hash = _payload_hash(payload)
            payload_hash_seconds += perf_counter() - payload_hash_started

            metadata_json_started = perf_counter()
            metadata_json = json.dumps(_jsonable(metadata))
            json_serialization_seconds += perf_counter() - metadata_json_started

            prepared_rows.append({
                "event_id": event_id,
                "workspace_id": int(workspace_id),
                "event_type": event_type,
                "source_type": source_type,
                "dependency_key": dependency_key,
                "source_reference": source_reference,
                "effective_at": effective,
                "observed_at": observed_at,
                "actor_id": actor_id,
                "before_state": before_state_json,
                "after_state": after_state_json,
                "payload_hash": observation_payload_hash,
                "metadata": metadata_json,
            })
            written_ids.append(event_id)

        preparation_seconds = perf_counter() - preparation_started
        if not prepared_rows:
            print(
                "[UCS DEBUG][TEMPORAL_TRUST][PERSISTENCE_TIMING]",
                {
                    "workspace_id": int(workspace_id),
                    "prepared_row_count": 0,
                    "batch_count": 0,
                    "preparation_seconds": round(preparation_seconds, 6),
                    "event_id_hash_seconds": round(event_id_hash_seconds, 6),
                    "json_serialization_seconds": round(json_serialization_seconds, 6),
                    "payload_hash_seconds": round(payload_hash_seconds, 6),
                    "total_seconds": round(perf_counter() - method_started, 6),
                },
                flush=True,
            )
            return ()

        statement_build_started = perf_counter()
        statement = text(
            """
            INSERT INTO ttl_temporal_change_event (
                event_id, workspace_id, event_type, source_type,
                dependency_key, source_reference, materiality,
                effective_at, observed_at, actor_id,
                before_state, after_state, payload_hash, metadata
            ) VALUES (
                :event_id, :workspace_id, :event_type, :source_type,
                :dependency_key, :source_reference, 'UNKNOWN',
                CAST(:effective_at AS TIMESTAMPTZ), CAST(:observed_at AS TIMESTAMPTZ), :actor_id,
                CAST(:before_state AS JSONB), CAST(:after_state AS JSONB),
                :payload_hash, CAST(:metadata AS JSONB)
            )
            ON CONFLICT (event_id) DO NOTHING
            """
        )
        statement_build_seconds = perf_counter() - statement_build_started
        batch_size = 250
        batch_execute_seconds_total = 0.0
        batch_commit_seconds_total = 0.0
        batch_count = 0
        for offset in range(0, len(prepared_rows), batch_size):
            rows = prepared_rows[offset:offset + batch_size]
            execute_started = perf_counter()
            self.db.execute(statement, rows)
            batch_execute_seconds_total += perf_counter() - execute_started
            # A later failed batch can safely retry; prior commits are idempotent.
            commit_started = perf_counter()
            self.db.commit()
            batch_commit_seconds_total += perf_counter() - commit_started
            batch_count += 1

        total_seconds = perf_counter() - method_started
        print(
            "[UCS DEBUG][TEMPORAL_TRUST][PERSISTENCE_TIMING]",
            {
                "workspace_id": int(workspace_id),
                "prepared_row_count": len(prepared_rows),
                "batch_count": batch_count,
                "batch_size_limit": batch_size,
                "preparation_seconds": round(preparation_seconds, 6),
                "event_id_hash_seconds": round(event_id_hash_seconds, 6),
                "json_serialization_seconds": round(json_serialization_seconds, 6),
                "payload_hash_seconds": round(payload_hash_seconds, 6),
                "row_assembly_seconds": round(max(0.0, preparation_seconds - event_id_hash_seconds - json_serialization_seconds - payload_hash_seconds), 6),
                "statement_build_seconds": round(statement_build_seconds, 6),
                "batch_execute_seconds_total": round(batch_execute_seconds_total, 6),
                "batch_commit_seconds_total": round(batch_commit_seconds_total, 6),
                "total_seconds": round(total_seconds, 6),
            },
            flush=True,
        )
        return tuple(written_ids)

    def record_trust_intelligence_state_observation(
        self,
        *,
        workspace_id: int,
        claim_id: int,
        version_number: int,
        state_id: str,
        current_trust_state: str,
        confidence: str,
        readiness: str,
        trend: str,
        stability: str,
        methodology_version: str,
        generated_at: str | datetime | None = None,
        prior_state: str | None = None,
        metadata: Mapping[str, Any] | None = None,
    ) -> str:
        """Append one canonical TI state observation without opening revalidation."""
        event_id = f"tevt:{uuid4().hex}"
        observed_at = _iso(None)
        effective = _iso(generated_at)
        dependency_key = f"ti-state:{int(claim_id)}:{int(version_number)}"
        after_state = {
            "state_id": state_id,
            "current_trust_state": current_trust_state,
            "confidence": confidence,
            "readiness": readiness,
            "trend": trend,
            "stability": stability,
            "methodology_version": methodology_version,
            "claim_id": int(claim_id),
            "version_number": int(version_number),
        }
        before_state = {
            "current_trust_state": prior_state,
        } if prior_state else {}
        payload = {
            "event_type": "TI_STATE_OBSERVED",
            "source_type": "TRUST_INTELLIGENCE",
            "dependency_key": dependency_key,
            "materiality": "NON_MATERIAL",
            "effective_at": effective,
            "before_state": before_state,
            "after_state": after_state,
            "metadata": metadata or {},
        }
        payload_hash = _payload_hash(payload)
        self.db.execute(
            text(
                """
                INSERT INTO ttl_temporal_change_event (
                    event_id, workspace_id, event_type, source_type,
                    dependency_key, source_reference, materiality,
                    effective_at, observed_at, actor_id,
                    before_state, after_state, payload_hash, metadata
                ) VALUES (
                    :event_id, :workspace_id, 'TI_STATE_OBSERVED', 'TRUST_INTELLIGENCE',
                    :dependency_key, NULL, 'NON_MATERIAL',
                    CAST(:effective_at AS TIMESTAMPTZ), CAST(:observed_at AS TIMESTAMPTZ), NULL,
                    CAST(:before_state AS JSONB), CAST(:after_state AS JSONB),
                    :payload_hash, CAST(:metadata AS JSONB)
                )
                """
            ),
            {
                "event_id": event_id,
                "workspace_id": int(workspace_id),
                "dependency_key": dependency_key,
                "effective_at": effective,
                "observed_at": observed_at,
                "before_state": json.dumps(_jsonable(before_state)),
                "after_state": json.dumps(_jsonable(after_state)),
                "payload_hash": payload_hash,
                "metadata": json.dumps(_jsonable(metadata or {})),
            },
        )
        self.db.commit()
        return event_id

    def _find_affected_claims(
        self,
        *,
        workspace_id: int,
        dependency_key: str,
    ) -> list[tuple[Any, ...]]:
        result = self.db.execute(
            text(
                """
                SELECT workspace_id, claim_id, version_number
                  FROM ttl_claim_temporal_dependency
                 WHERE workspace_id = :workspace_id
                   AND dependency_key = :dependency_key
                   AND active = TRUE
                 ORDER BY claim_id, version_number
                """
            ),
            {
                "workspace_id": workspace_id,
                "dependency_key": dependency_key,
            },
        )
        return list(result.fetchall())

    @staticmethod
    def _scope_for_event(event_type: str) -> str:
        normalized = str(event_type).upper()
        if normalized.startswith("PSC_") or normalized.startswith("EVIDENCE_"):
            return "affected_evidence"
        if normalized.startswith("FX_"):
            return "affected_claim"
        if normalized.startswith("ENGINE_"):
            return "affected_claim"
        if normalized.startswith("ANALYTICAL_"):
            return "affected_claim"
        return "affected_claim"

    @staticmethod
    def _reason_for_event(event: TemporalChangeEvent) -> str:
        return (
            f"{event.event_type} changed dependency {event.dependency_key}; "
            "historical verification remains preserved while current claim state requires targeted revalidation."
        )

    # ------------------------------------------------------------------
    # Read / operational state
    # ------------------------------------------------------------------
    def get_claim_temporal_state(
        self,
        *,
        workspace_id: int,
        claim_id: int,
        version_number: int,
    ) -> TemporalTrustSnapshot:
        state_row = self.db.execute(
            text(
                """
                SELECT current_state, revalidation_required,
                       stale_since, last_event_id, reasons
                  FROM ttl_claim_temporal_state
                 WHERE workspace_id = :workspace_id
                   AND claim_id = :claim_id
                   AND version_number = :version_number
                """
            ),
            {
                "workspace_id": workspace_id,
                "claim_id": claim_id,
                "version_number": version_number,
            },
        ).first()

        if state_row is None:
            # No persisted temporal row is absence of a determination, not an
            # authoritative negative result. Do not manufacture CURRENT / False.
            return TemporalTrustSnapshot(
                claim_id=claim_id,
                version_number=version_number,
                current_state="NOT_ESTABLISHED",
                revalidation_required=None,
                stale_since=None,
                last_event_id=None,
                reasons=(),
                open_requests=(),
            )

        reason_values = state_row[4] or []
        if isinstance(reason_values, str):
            try:
                reason_values = json.loads(reason_values)
            except Exception:
                reason_values = [reason_values]

        rows = self.db.execute(
            text(
                """
                SELECT request_id, event_id, workspace_id, claim_id,
                       version_number, scope, status, reasons,
                       created_at, metadata, completed_at, scope_key
                  FROM ttl_revalidation_request
                 WHERE workspace_id = :workspace_id
                   AND claim_id = :claim_id
                   AND version_number = :version_number
                   AND status = 'OPEN'
                 ORDER BY created_at DESC
                """
            ),
            {
                "workspace_id": workspace_id,
                "claim_id": claim_id,
                "version_number": version_number,
            },
        ).fetchall()

        requests = tuple(self._request_from_row(row) for row in rows)
        return TemporalTrustSnapshot(
            claim_id=claim_id,
            version_number=version_number,
            current_state=str(state_row[0]),
            # The dependency-registration path initializes CURRENT/FALSE. That
            # default records absence of an active flag, not an assessed negative
            # determination. Only an active flag is established by this row.
            revalidation_required=(
                True if bool(state_row[1]) or str(state_row[0]).upper() == "REVALIDATION_REQUIRED"
                else None
            ),
            stale_since=(state_row[2].isoformat() if hasattr(state_row[2], "isoformat") else state_row[2]),
            last_event_id=state_row[3],
            reasons=tuple(str(v) for v in reason_values),
            open_requests=requests,
        )

    def list_open_revalidation_requests(
        self,
        *,
        workspace_id: int,
        limit: int = 100,
        offset: int = 0,
    ) -> tuple[RevalidationRequest, ...]:
        limit = max(1, min(int(limit), 500))
        rows = self.db.execute(
            text(
                """
                SELECT request_id, event_id, workspace_id, claim_id,
                       version_number, scope, status, reasons,
                       created_at, metadata, completed_at, scope_key
                  FROM ttl_revalidation_request
                 WHERE workspace_id = :workspace_id
                   AND status = 'OPEN'
                 ORDER BY created_at DESC, request_id DESC
                 LIMIT :limit OFFSET :offset
                """
            ),
            {"workspace_id": workspace_id, "limit": limit, "offset": max(0, int(offset))},
        ).fetchall()
        return tuple(self._request_from_row(row) for row in rows)

    def list_revalidation_requests(
        self,
        *,
        workspace_id: int,
        limit: int = 200,
        offset: int = 0,
        status: str | None = None,
    ) -> tuple[RevalidationRequest, ...]:
        """Read persisted workspace revalidation requests without collapsing lifecycle states."""
        limit = max(1, min(int(limit), 500))
        normalized_status = str(status).strip().upper() if status else None
        if normalized_status and normalized_status not in {
            "OPEN", "COMPLETED", "CANCELLED", "FAILED", "EXPIRED", "SUPERSEDED"
        }:
            raise ValueError("Unsupported revalidation request status filter.")

        sql = """
            SELECT request_id, event_id, workspace_id, claim_id,
                   version_number, scope, status, reasons,
                   created_at, metadata, completed_at, scope_key
              FROM ttl_revalidation_request
             WHERE workspace_id = :workspace_id
        """
        params: dict[str, Any] = {
            "workspace_id": int(workspace_id),
            "limit": limit,
            "offset": max(0, int(offset)),
        }
        if normalized_status:
            sql += " AND status = :status"
            params["status"] = normalized_status
        sql += " ORDER BY created_at DESC, request_id DESC LIMIT :limit OFFSET :offset"
        rows = self.db.execute(text(sql), params).fetchall()
        return tuple(self._request_from_row(row) for row in rows)

    def get_workspace_revalidation_request_diagnostics(self, *, workspace_id: int) -> Mapping[str, Any]:
        """Return workspace-wide request totals independently of page limits."""
        row = self.db.execute(
            text(
                """
                SELECT COUNT(*)::BIGINT AS total_count,
                       COUNT(*) FILTER (WHERE status = 'OPEN')::BIGINT AS open_count,
                       COUNT(*) FILTER (WHERE status = 'COMPLETED')::BIGINT AS completed_count,
                       COUNT(*) FILTER (WHERE status = 'CANCELLED')::BIGINT AS cancelled_count,
                       COUNT(*) FILTER (WHERE status = 'FAILED')::BIGINT AS failed_count,
                       COUNT(*) FILTER (WHERE status = 'EXPIRED')::BIGINT AS expired_count,
                       COUNT(*) FILTER (WHERE status = 'SUPERSEDED')::BIGINT AS superseded_count
                  FROM ttl_revalidation_request
                 WHERE workspace_id = :workspace_id
                """
            ),
            {"workspace_id": int(workspace_id)},
        ).first()
        values = tuple(int(value or 0) for value in (row or (0, 0, 0, 0, 0, 0, 0)))
        return {
            "total_count": values[0],
            "status_counts": {
                "OPEN": values[1],
                "COMPLETED": values[2],
                "CANCELLED": values[3],
                "FAILED": values[4],
                "EXPIRED": values[5],
                "SUPERSEDED": values[6],
            },
        }

    def get_workspace_revalidation_state(self, *, workspace_id: int) -> Mapping[str, Any]:
        """Return only determinations established by persisted Temporal Trust state rows."""
        row = self.db.execute(
            text(
                """
                SELECT COUNT(*) AS temporal_state_count,
                       COUNT(*) FILTER (WHERE revalidation_required IS TRUE) AS required_count,
                       COUNT(*) FILTER (WHERE current_state = 'REVALIDATION_REQUIRED') AS flagged_count,
                       COUNT(*) FILTER (WHERE current_state IN ('NOT_REQUIRED', 'REVALIDATION_NOT_REQUIRED')
                                         AND revalidation_required IS FALSE) AS explicit_not_required_count,
                       MAX(updated_at) AS evaluated_at
                  FROM ttl_claim_temporal_state
                 WHERE workspace_id = :workspace_id
                """
            ),
            {"workspace_id": int(workspace_id)},
        ).first()
        if row is None:
            return {
                "state": "NOT_ESTABLISHED",
                "required": None,
                "determination_established": False,
                "temporal_state_count": 0,
                "required_state_count": 0,
                "flagged_state_count": 0,
                "explicit_not_required_count": 0,
                "evaluated_at": None,
                "basis": "NO_PERSISTED_TEMPORAL_STATE_ROWS",
            }
        state_count = int(row[0] or 0)
        required_count = int(row[1] or 0)
        flagged_count = int(row[2] or 0)
        explicit_not_required_count = int(row[3] or 0)
        evaluated_at = row[4].isoformat() if hasattr(row[4], "isoformat") else row[4]
        required = (
            True if required_count > 0 or flagged_count > 0
            else False if state_count > 0 and explicit_not_required_count == state_count
            else None
        )
        state = "REQUIRED" if required is True else ("NOT_REQUIRED" if required is False else "NOT_ESTABLISHED")
        return {
            "state": state,
            "required": required,
            "determination_established": required is not None,
            "temporal_state_count": state_count,
            "required_state_count": required_count,
            "flagged_state_count": flagged_count,
            "explicit_not_required_count": explicit_not_required_count,
            "evaluated_at": evaluated_at,
            "basis": (
                "PERSISTED_EXPLICIT_NOT_REQUIRED_STATE" if required is False
                else "PERSISTED_ACTIVE_REVALIDATION_STATE" if required is True
                else "NO_EXPLICIT_REVALIDATION_DETERMINATION"
            ),
        }

    def get_workspace_dashboard_state_summary(
        self,
        *,
        workspace_id: int,
    ) -> Mapping[str, Any]:
        """Return aggregate-only Temporal Trust state for Dashboard summaries.

        Unlike get_workspace_temporal_state_distribution(), this reader does not
        fetch or materialize claim/version rows. PostgreSQL groups the small state
        distribution and returns one row per state, alongside the counts needed
        to preserve the canonical workspace revalidation determination.
        """
        rows = self.db.execute(
            text(
                """
                SELECT
                    COALESCE(NULLIF(BTRIM(current_state), ''), 'NOT_SUPPLIED') AS normalized_state,
                    COUNT(*)::BIGINT AS state_count,
                    COUNT(*) FILTER (
                        WHERE revalidation_required IS TRUE
                    )::BIGINT AS required_count,
                    COUNT(*) FILTER (
                        WHERE current_state = 'REVALIDATION_REQUIRED'
                    )::BIGINT AS flagged_count,
                    COUNT(*) FILTER (
                        WHERE current_state IN ('NOT_REQUIRED', 'REVALIDATION_NOT_REQUIRED')
                          AND revalidation_required IS FALSE
                    )::BIGINT AS explicit_not_required_count,
                    MAX(updated_at) AS evaluated_at
                FROM ttl_claim_temporal_state
                WHERE workspace_id = :workspace_id
                GROUP BY COALESCE(NULLIF(BTRIM(current_state), ''), 'NOT_SUPPLIED')
                ORDER BY normalized_state
                """
            ),
            {"workspace_id": int(workspace_id)},
        ).fetchall()

        population_count = 0
        required_count = 0
        flagged_count = 0
        explicit_not_required_count = 0
        state_distribution: dict[str, int] = {}
        latest_updated_at = None
        latest_epoch = float("-inf")

        for row in rows:
            state_name = str(row[0] or "NOT_SUPPLIED").strip().upper()
            state_count = int(row[1] or 0)
            population_count += state_count
            required_count += int(row[2] or 0)
            flagged_count += int(row[3] or 0)
            explicit_not_required_count += int(row[4] or 0)
            state_distribution[state_name] = (
                state_distribution.get(state_name, 0) + state_count
            )

            timestamp = row[5]
            if timestamp is None:
                continue
            stamp = timestamp.isoformat() if hasattr(timestamp, "isoformat") else str(timestamp)
            try:
                parsed = (
                    timestamp
                    if isinstance(timestamp, datetime)
                    else datetime.fromisoformat(str(timestamp).replace("Z", "+00:00"))
                )
                timestamp_epoch = (
                    parsed.timestamp()
                    if parsed.tzinfo is not None and parsed.utcoffset() is not None
                    else float("-inf")
                )
            except (TypeError, ValueError, OverflowError):
                timestamp_epoch = float("-inf")
            if timestamp_epoch > latest_epoch:
                latest_updated_at = stamp
                latest_epoch = timestamp_epoch

        required = (
            True if required_count > 0 or flagged_count > 0
            else False
            if population_count > 0 and explicit_not_required_count == population_count
            else None
        )
        determination_state = (
            "REQUIRED"
            if required is True
            else "NOT_REQUIRED"
            if required is False
            else "NOT_ESTABLISHED"
        )
        determination_basis = (
            "PERSISTED_EXPLICIT_NOT_REQUIRED_STATE"
            if required is False
            else "PERSISTED_ACTIVE_REVALIDATION_STATE"
            if required is True
            else "NO_EXPLICIT_REVALIDATION_DETERMINATION"
        )

        determination = {
            "state": determination_state,
            "required": required,
            "determination_established": required is not None,
            "temporal_state_count": population_count,
            "required_state_count": required_count,
            "flagged_state_count": flagged_count,
            "explicit_not_required_count": explicit_not_required_count,
            "evaluated_at": latest_updated_at,
            "basis": determination_basis,
        }
        distribution = {
            "source": "TTL_CLAIM_TEMPORAL_STATE_CANONICAL_LEDGER",
            "owner": "TEMPORAL_TRUST",
            "population_count": population_count,
            "state_distribution": dict(sorted(state_distribution.items())),
            "latest_state_updated_at": latest_updated_at,
            "status": "AVAILABLE" if population_count else "NOT_ESTABLISHED",
            "basis": "AGGREGATE_PERSISTED_CURRENT_STATE_GROUP_COUNTS",
        }
        return {
            "determination": determination,
            "temporal_state_distribution": distribution,
        }

    def get_workspace_temporal_state_distribution(self, *, workspace_id: int) -> Mapping[str, Any]:
        """Return explicit workspace temporal states and claim/version lineage rows.

        The records are included so downstream institutional read models can
        reconcile state populations to exact current claim/version identities.
        No state is synthesized for claims absent from this Temporal Trust ledger.
        """
        rows = self.db.execute(
            text(
                """
                SELECT claim_id, version_number, current_state,
                       revalidation_required, updated_at
                  FROM ttl_claim_temporal_state
                 WHERE workspace_id = :workspace_id
                 ORDER BY updated_at DESC, claim_id, version_number
                 LIMIT 10001
                """
            ),
            {"workspace_id": int(workspace_id)},
        ).fetchall()
        distribution: dict[str, int] = {}
        latest = None
        latest_epoch = float("-inf")
        state_records: list[dict[str, Any]] = []
        for row in rows[:10000]:
            # A NULL state is disclosed as not supplied; do not synthesize a
            # persisted NOT_ESTABLISHED state from a missing database value.
            state = str(row[2]).strip().upper() if row[2] not in (None, "") else "NOT_SUPPLIED"
            distribution[state] = distribution.get(state, 0) + 1
            timestamp = row[4]
            stamp = timestamp.isoformat() if hasattr(timestamp, "isoformat") else (str(timestamp) if timestamp is not None else None)
            try:
                parsed_timestamp = timestamp if isinstance(timestamp, datetime) else datetime.fromisoformat(str(timestamp).replace("Z", "+00:00"))
                timestamp_epoch = parsed_timestamp.timestamp() if parsed_timestamp.tzinfo is not None and parsed_timestamp.utcoffset() is not None else float("-inf")
            except (TypeError, ValueError, OverflowError):
                timestamp_epoch = float("-inf")
            if stamp is not None and timestamp_epoch > latest_epoch:
                latest = stamp
                latest_epoch = timestamp_epoch
            state_records.append({
                "claim_id": int(row[0]) if row[0] is not None else None,
                "version_number": int(row[1]) if row[1] is not None else None,
                "current_state": state,
                "revalidation_required": row[3] if isinstance(row[3], bool) else None,
                "updated_at": stamp,
                "owner": "TEMPORAL_TRUST",
            })
        truncated = len(rows) > 10000
        population = sum(distribution.values())
        return {
            "source": "TTL_CLAIM_TEMPORAL_STATE_CANONICAL_LEDGER",
            "owner": "TEMPORAL_TRUST",
            "population_count": population,
            "state_distribution": dict(sorted(distribution.items())),
            "state_records": state_records,
            "state_records_returned": len(state_records),
            "state_records_truncated": truncated,
            "latest_state_updated_at": latest,
            "status": "AVAILABLE" if population else "NOT_ESTABLISHED",
            "basis": "EXPLICIT_PERSISTED_CURRENT_STATE_GROUP_COUNTS_AND_CLAIM_VERSION_ROWS",
        }

    def complete_revalidation(
        self,
        *,
        workspace_id: int,
        claim_id: int,
        version_number: int,
        actor_id: str | None = None,
    ) -> TemporalTrustSnapshot:
        """Reject legacy blind completion until canonical reassessment exists.

        The current Temporal Trust schema has no authoritative assessment and
        determination writer or resulting canonical snapshot reference. Closing
        requests and setting CURRENT here would manufacture a trusted state.
        This legacy operation therefore remains fail-closed. A future request-
        scoped resolver must require eligible evidence, an approved assessment
        and a resulting canonical snapshot before changing temporal state.
        """
        raise TemporalTrustError(
            "Revalidation completion is blocked. The current Temporal Trust "
            "workflow has no canonical reassessment determination and resulting "
            "snapshot reference to validate. No request or claim state was changed."
        )

    @staticmethod
    def _request_from_row(row: Any) -> RevalidationRequest:
        reasons = row[7] or []
        if isinstance(reasons, str):
            try:
                reasons = json.loads(reasons)
            except Exception:
                reasons = [reasons]
        metadata = row[9] or {}
        if isinstance(metadata, str):
            try:
                metadata = json.loads(metadata)
            except Exception:
                metadata = {}
        created_at = row[8].isoformat() if hasattr(row[8], "isoformat") else row[8]
        completed_at_value = row[10] if len(row) > 10 else None
        completed_at = completed_at_value.isoformat() if hasattr(completed_at_value, "isoformat") else completed_at_value
        return RevalidationRequest(
            request_id=str(row[0]),
            event_id=str(row[1]),
            workspace_id=int(row[2]),
            claim_id=int(row[3]),
            version_number=int(row[4]),
            scope=str(row[5]),
            status=str(row[6]),
            reasons=tuple(str(v) for v in reasons),
            created_at=created_at,
            metadata=dict(metadata),
            completed_at=completed_at,
            scope_key=str(row[11]) if len(row) > 11 and row[11] not in (None, "") else None,
        )


__all__ = ["TemporalTrustService", "TemporalTrustError"]
