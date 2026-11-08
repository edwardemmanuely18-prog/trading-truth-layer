from __future__ import annotations

from time import perf_counter
from typing import Any, Mapping, Callable

from .cache import (
    CNS_CONTEXT_METADATA_KEY,
    DAS_RESULT_METADATA_KEY,
    REASONING_CONTEXT_METADATA_KEY,
    TPS_PERFORMANCE_METADATA_KEY,
    VerificationSnapshotCache,
)
from .models import (
    RuntimeMeasurement,
    RuntimeVerificationResult,
    VerificationSnapshot,
)
from ..verification_context import build_verification_context
from app.services.source_native_contract_v2 import (
    DEFAULT_SOURCE_NATIVE_MAPPING_CATALOG,
    SourceNativeMappingCatalog,
)
from ..verification_engine import (
    TradingVerificationEngine,
)
from ..verification_models import VerificationScope


class TVSRuntime:
    """
    Request-facing TVS V2 runtime boundary.

    Hot path:

        request-ready snapshot
            ↓
        VerificationContext
            + already-computed TPS result
            ↓
        canonical TVS engine
            ↓
        certificate

    No provider acquisition or TPS calculation occurs here.
    """

    def __init__(
        self,
        *,
        cache: VerificationSnapshotCache | None = None,
        engine: TradingVerificationEngine | None = None,
        max_seconds: float = 1.0,
        source_native_mapping_catalog: SourceNativeMappingCatalog | None = None,
    ) -> None:
        self.cache = (
            cache
            or VerificationSnapshotCache()
        )

        self.engine = (
            engine
            or TradingVerificationEngine()
        )

        self.max_seconds = float(
            max_seconds
        )
        self.source_native_mapping_catalog = source_native_mapping_catalog or DEFAULT_SOURCE_NATIVE_MAPPING_CATALOG

    def verify_snapshot(
        self,
        snapshot: VerificationSnapshot,
    ) -> RuntimeVerificationResult:
        started = perf_counter()

        metadata = (
            snapshot.metadata
            if isinstance(
                snapshot.metadata,
                Mapping,
            )
            else {}
        )

        tps_performance = metadata.get(TPS_PERFORMANCE_METADATA_KEY, snapshot.tps_performance)
        das_result = metadata.get(DAS_RESULT_METADATA_KEY, snapshot.das_result)
        normalized_calculation_context = metadata.get(
            CNS_CONTEXT_METADATA_KEY, snapshot.normalized_calculation_context
        )
        evidence_reasoning_context = metadata.get(
            REASONING_CONTEXT_METADATA_KEY, snapshot.evidence_reasoning_context
        )

        context = build_verification_context(
            scope=VerificationScope(
                claim_schema_id=snapshot.claim_schema_id,
                workspace_id=snapshot.workspace_id,
                purpose=(
                    metadata.get(
                        "purpose"
                    )
                    if isinstance(
                        metadata,
                        Mapping,
                    )
                    else None
                ),
                period_start=(
                    metadata.get("period_start")
                    if isinstance(
                        metadata,
                        Mapping,
                    )
                    else None
                ),
                period_end=(
                    metadata.get("period_end")
                    if isinstance(
                        metadata,
                        Mapping,
                    )
                    else None
                ),
                metadata=dict(
                    metadata
                ),
            ),
            registry_context=dict(
                snapshot.registry_context
            ),
            claim=snapshot.claim,
            workspace=snapshot.workspace,
            tps_performance=tps_performance,
            das_result=das_result,
            normalized_calculation_context=normalized_calculation_context,
            evidence_reasoning_context=evidence_reasoning_context,
            source_native_mapping_catalog=self.source_native_mapping_catalog,
        )

        context_ready = perf_counter()

        certificate = (
            self.engine.compute_verification_certificate(
                context
            )
        )

        finished = perf_counter()

        context_build_seconds = (
            context_ready - started
        )
        tvs_compute_seconds = (
            finished - context_ready
        )
        total_seconds = (
            finished - started
        )

        measurement = RuntimeMeasurement(
            context_build_seconds=context_build_seconds,
            tvs_compute_seconds=tvs_compute_seconds,
            total_seconds=total_seconds,
            passed_subsecond_gate=(
                total_seconds < self.max_seconds
            ),
            cache_hit=False,
        )

        return RuntimeVerificationResult(
            certificate=certificate,
            measurement=measurement,
        )

    @staticmethod
    def _snapshot_version(snapshot: VerificationSnapshot) -> int | None:
        metadata = snapshot.metadata if isinstance(snapshot.metadata, Mapping) else {}
        for value in (metadata.get("version_number"), metadata.get("claim_version")):
            if value is None:
                continue
            try:
                return int(value)
            except (TypeError, ValueError):
                pass

        claim = snapshot.claim
        identity = getattr(getattr(claim, "specification", None), "identity", None)
        value = getattr(identity, "version_number", None)
        if value is None:
            value = getattr(claim, "version_number", None)
        try:
            return int(value) if value is not None else None
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _snapshot_metadata_value(snapshot: VerificationSnapshot, *names: str) -> str | None:
        metadata = snapshot.metadata if isinstance(snapshot.metadata, Mapping) else {}
        for name in names:
            value = metadata.get(name)
            if value is not None and str(value).strip():
                return str(value)
        return None

    @classmethod
    def _snapshot_matches_request(
        cls,
        snapshot: VerificationSnapshot,
        *,
        version_number: int | None,
        source_snapshot_id: str | None,
        calculation_run_id: str | None,
        scope_fingerprint: str | None,
    ) -> bool:
        if version_number is not None and cls._snapshot_version(snapshot) != int(version_number):
            return False

        cached_source_snapshot_id = snapshot.source_snapshot_id or cls._snapshot_metadata_value(
            snapshot,
            "source_snapshot_id",
            "registry_snapshot_id",
            "materialization_snapshot_id",
        )
        if source_snapshot_id is not None and cached_source_snapshot_id != str(source_snapshot_id):
            return False

        cached_run_id = cls._snapshot_metadata_value(
            snapshot,
            "calculation_run_id",
            "tps_calculation_run_id",
            "run_id",
        )
        if calculation_run_id is not None and cached_run_id != str(calculation_run_id):
            return False

        cached_scope_fingerprint = cls._snapshot_metadata_value(
            snapshot,
            "scope_fingerprint",
            "claim_scope_fingerprint",
        )
        if scope_fingerprint is not None and cached_scope_fingerprint != str(scope_fingerprint):
            return False

        return True

    def verify_claim(
        self,
        *,
        workspace_id: int,
        claim_schema_id: int,
        snapshot_loader: Callable[[], VerificationSnapshot],
        version_number: int | None = None,
        source_snapshot_id: str | None = None,
        calculation_run_id: str | None = None,
        scope_fingerprint: str | None = None,
    ) -> RuntimeVerificationResult:
        """
        Request-facing helper.

        `snapshot_loader` is the Evidence Registry/application integration
        point. It performs acquisition only on a cache miss. Cache reuse is
        intentionally disabled unless the caller supplies a freshness identity
        (version plus source snapshot, calculation run, or scope fingerprint),
        because workspace+claim alone cannot prove canonical state identity.
        """
        started = perf_counter()

        snapshot = self.cache.get(
            workspace_id=workspace_id,
            claim_schema_id=claim_schema_id,
            version_number=version_number,
            source_snapshot_id=source_snapshot_id,
            calculation_run_id=calculation_run_id,
            scope_fingerprint=scope_fingerprint,
        )

        if snapshot is not None and not self._snapshot_matches_request(
            snapshot,
            version_number=version_number,
            source_snapshot_id=source_snapshot_id,
            calculation_run_id=calculation_run_id,
            scope_fingerprint=scope_fingerprint,
        ):
            snapshot = None

        cache_hit = snapshot is not None

        if snapshot is None:
            snapshot = snapshot_loader()

            if not isinstance(
                snapshot,
                VerificationSnapshot,
            ):
                raise TypeError(
                    "snapshot_loader must return VerificationSnapshot."
                )

            if not self._snapshot_matches_request(
                snapshot,
                version_number=version_number,
                source_snapshot_id=source_snapshot_id,
                calculation_run_id=calculation_run_id,
                scope_fingerprint=scope_fingerprint,
            ) and any((
                version_number is not None,
                source_snapshot_id is not None,
                calculation_run_id is not None,
                scope_fingerprint is not None,
            )):
                raise ValueError(
                    "snapshot_loader returned a VerificationSnapshot that does not match the requested canonical cache identity."
                )

            self.cache.set(snapshot)

        result = self.verify_snapshot(
            snapshot
        )

        elapsed = (
            perf_counter() - started
        )

        measurement = RuntimeMeasurement(
            context_build_seconds=result.measurement.context_build_seconds,
            tvs_compute_seconds=result.measurement.tvs_compute_seconds,
            total_seconds=elapsed,
            passed_subsecond_gate=(
                elapsed < self.max_seconds
            ),
            cache_hit=cache_hit,
        )

        return RuntimeVerificationResult(
            certificate=result.certificate,
            measurement=measurement,
        )


__all__ = [
    "TVSRuntime",
]
