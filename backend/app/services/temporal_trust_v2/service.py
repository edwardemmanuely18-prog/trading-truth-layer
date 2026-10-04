from __future__ import annotations

import hashlib
import json
from dataclasses import asdict
from datetime import datetime, timezone
from typing import Any, Callable, Iterable, Mapping
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.orm import Session
from sqlalchemy.exc import OperationalError

from .models import (
    RevalidationRequest,
    TemporalChangeEvent,
    TemporalClaimState,
    TemporalDependency,
    TemporalEventResult,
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
            for collection in registry.values():
                if isinstance(collection, (list, tuple, set)):
                    records = collection
                elif collection is None:
                    continue
                else:
                    records = (collection,)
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
        bundle: Any,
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
        dependencies = self.dependency_keys_for_bundle(
            workspace_id=workspace_id,
            claim_id=claim_id,
            version_number=version_number,
            bundle=bundle,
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
    ) -> TemporalEventResult:
        materiality = str(materiality).upper().strip()
        if materiality not in _ALLOWED_MATERIALITIES:
            raise TemporalTrustError(
                f"Unsupported temporal event materiality {materiality!r}. "
                f"Expected one of {sorted(_ALLOWED_MATERIALITIES)}."
            )
        dependency_key = str(dependency_key).strip()
        if not dependency_key:
            raise TemporalTrustError("dependency_key is required.")
        event_id = f"tevt:{uuid4().hex}"
        observed_at = _iso(None)
        effective = _iso(effective_at)
        payload = {
            "event_type": event_type,
            "source_type": source_type,
            "dependency_key": dependency_key,
            "materiality": materiality,
            "effective_at": effective,
            "source_reference": source_reference,
            "before_state": before_state or {},
            "after_state": after_state or {},
            "metadata": metadata or {},
        }
        payload_hash = _payload_hash(payload)

        event = TemporalChangeEvent(
            event_id=event_id,
            workspace_id=int(workspace_id),
            event_type=str(event_type).strip().upper(),
            source_type=str(source_type).strip().upper(),
            dependency_key=dependency_key,
            materiality=materiality,
            effective_at=effective,
            observed_at=observed_at,
            source_reference=source_reference,
            actor_id=actor_id,
            before_state=dict(before_state or {}),
            after_state=dict(after_state or {}),
            payload_hash=payload_hash,
            metadata=dict(metadata or {}),
        )

        self.db.execute(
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

        affected = self._find_affected_claims(
            workspace_id=workspace_id,
            dependency_key=dependency_key,
        )

        requests: list[RevalidationRequest] = []
        state_updates: list[TemporalClaimState] = []
        should_revalidate = materiality in _MATERIALITIES_REQUIRING_REVALIDATION

        if should_revalidate:
            for row in affected:
                request_id = f"reval:{uuid4().hex}"
                scope = self._scope_for_event(event.event_type)
                reason = self._reason_for_event(event)
                self.db.execute(
                    text(
                        """
                        INSERT INTO ttl_revalidation_request (
                            request_id, event_id, workspace_id, claim_id,
                            version_number, scope, status, reasons, metadata
                        ) VALUES (
                            :request_id, :event_id, :workspace_id, :claim_id,
                            :version_number, :scope, 'OPEN', CAST(:reasons AS JSONB), CAST(:metadata AS JSONB)
                        )
                        ON CONFLICT (event_id, claim_id, version_number) DO NOTHING
                        """
                    ),
                    {
                        "request_id": request_id,
                        "event_id": event.event_id,
                        "workspace_id": int(row[0]),
                        "claim_id": int(row[1]),
                        "version_number": int(row[2]),
                        "scope": scope,
                        "reasons": json.dumps([reason]),
                        "metadata": json.dumps({
                            "dependency_key": dependency_key,
                            "source_type": event.source_type,
                            "event_type": event.event_type,
                        }),
                    },
                )
                state_updates.append(
                    TemporalClaimState(
                        workspace_id=int(row[0]),
                        claim_id=int(row[1]),
                        version_number=int(row[2]),
                        current_state="REVALIDATION_REQUIRED",
                        revalidation_required=True,
                        stale_since=effective,
                        last_event_id=event.event_id,
                        reasons=(reason,),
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
                        "workspace_id": int(row[0]),
                        "claim_id": int(row[1]),
                        "version_number": int(row[2]),
                        "stale_since": effective,
                        "last_event_id": event.event_id,
                        "reasons": json.dumps([reason]),
                    },
                )
                requests.append(
                    RevalidationRequest(
                        request_id=request_id,
                        event_id=event.event_id,
                        workspace_id=int(row[0]),
                        claim_id=int(row[1]),
                        version_number=int(row[2]),
                        scope=scope,
                        status="OPEN",
                        reasons=(reason,),
                        created_at=observed_at,
                        metadata={
                            "dependency_key": dependency_key,
                            "event_type": event.event_type,
                        },
                    )
                )

        self.db.commit()
        return TemporalEventResult(
            event=event,
            affected_claims=tuple(requests),
            state_updates=tuple(state_updates),
            materiality_requires_revalidation=should_revalidate,
        )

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
            return TemporalTrustSnapshot(
                claim_id=claim_id,
                version_number=version_number,
                current_state="CURRENT",
                revalidation_required=False,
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
                       created_at, metadata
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
            revalidation_required=bool(state_row[1]),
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
    ) -> tuple[RevalidationRequest, ...]:
        limit = max(1, min(int(limit), 500))
        rows = self.db.execute(
            text(
                """
                SELECT request_id, event_id, workspace_id, claim_id,
                       version_number, scope, status, reasons,
                       created_at, metadata
                  FROM ttl_revalidation_request
                 WHERE workspace_id = :workspace_id
                   AND status = 'OPEN'
                 ORDER BY created_at DESC
                 LIMIT :limit
                """
            ),
            {"workspace_id": workspace_id, "limit": limit},
        ).fetchall()
        return tuple(self._request_from_row(row) for row in rows)

    def complete_revalidation(
        self,
        *,
        workspace_id: int,
        claim_id: int,
        version_number: int,
        actor_id: str | None = None,
    ) -> TemporalTrustSnapshot:
        now = _utc_now().isoformat()
        self.db.execute(
            text(
                """
                UPDATE ttl_revalidation_request
                   SET status = 'COMPLETED', completed_at = NOW(),
                       metadata = jsonb_set(
                           COALESCE(metadata, '{}'::jsonb),
                           '{completed_by}',
                           to_jsonb(CAST(:actor_id AS TEXT)),
                           TRUE
                       )
                 WHERE workspace_id = :workspace_id
                   AND claim_id = :claim_id
                   AND version_number = :version_number
                   AND status = 'OPEN'
                """
            ),
            {
                "workspace_id": workspace_id,
                "claim_id": claim_id,
                "version_number": version_number,
                "actor_id": actor_id or "SYSTEM",
            },
        )
        self.db.execute(
            text(
                """
                UPDATE ttl_claim_temporal_state
                   SET current_state = 'CURRENT',
                       revalidation_required = FALSE,
                       stale_since = NULL,
                       last_event_id = NULL,
                       reasons = '[]'::jsonb,
                       updated_at = NOW()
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
        )
        self.db.commit()
        return self.get_claim_temporal_state(
            workspace_id=workspace_id,
            claim_id=claim_id,
            version_number=version_number,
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
        )


__all__ = ["TemporalTrustService", "TemporalTrustError"]
