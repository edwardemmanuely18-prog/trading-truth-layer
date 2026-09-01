from __future__ import annotations

from time import perf_counter
from typing import Any, Mapping, Callable

from .cache import (
    TPS_PERFORMANCE_METADATA_KEY,
    VerificationSnapshotCache,
)
from .models import (
    RuntimeMeasurement,
    RuntimeVerificationResult,
    VerificationSnapshot,
)
from ..verification_context import build_verification_context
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

        tps_performance = metadata.get(
            TPS_PERFORMANCE_METADATA_KEY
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

    def verify_claim(
        self,
        *,
        workspace_id: int,
        claim_schema_id: int,
        snapshot_loader: Callable[
            [],
            VerificationSnapshot,
        ],
    ) -> RuntimeVerificationResult:
        """
        Request-facing helper.

        `snapshot_loader` is the Evidence Registry/application integration
        point. It performs acquisition only on a cache miss.
        """
        started = perf_counter()

        snapshot = self.cache.get(
            workspace_id=workspace_id,
            claim_schema_id=claim_schema_id,
        )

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

            self.cache.set(
                snapshot
            )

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
