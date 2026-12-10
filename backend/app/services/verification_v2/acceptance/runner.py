from __future__ import annotations

from time import perf_counter

from app.services.verification_v2.verification_context import (
    build_verification_context,
)
from app.services.verification_v2.verification_models import (
    VerificationScope,
)
from app.services.verification_v2.verification_engine import (
    compute_verification_certificate,
)

from .models import (
    AcceptanceCase,
    AcceptanceResult,
    AcceptanceSuiteResult,
    PerformanceMeasurement,
)


COMPONENT_NAMES = (
    "evidence",
    "integrity",
    "governance",
    "transparency",
    "stability",
    "network",
    "reviews",
    "disputes",
)


def run_acceptance_case(
    *,
    case: AcceptanceCase,
) -> AcceptanceResult:
    started = perf_counter()

    scope = VerificationScope(
        claim_schema_id=1,
        workspace_id=1,
        purpose="TVS V2 multi-evidence acceptance",
    )

    context = build_verification_context(
        scope=scope,
        registry_context=case.registry_context,
        claim=case.claim,
    )

    context_ready = perf_counter()

    certificate = compute_verification_certificate(
        context
    )

    compute_finished = perf_counter()

    result = certificate.result
    components = result.components

    statuses = {
        name: getattr(
            getattr(
                components,
                name,
            ),
            "status",
            None,
        )
        for name in COMPONENT_NAMES
    }

    failures: list[str] = []
    observations: list[str] = []

    if (
        case.expected_verification_state
        and result.verification_state
        != case.expected_verification_state
    ):
        failures.append(
            "verification_state="
            f"{result.verification_state!r}, expected "
            f"{case.expected_verification_state!r}"
        )

    if (
        case.expected_score is not None
        and not _close(
            result.verification_score,
            case.expected_score,
        )
    ):
        failures.append(
            f"verification_score={result.verification_score!r}, expected "
            f"{case.expected_score!r}"
        )

    if (
        case.expected_band is not None
        and result.verification_band
        != case.expected_band
    ):
        failures.append(
            f"verification_band={result.verification_band!r}, expected "
            f"{case.expected_band!r}"
        )

    for name, expected in case.expected_statuses.items():
        actual = statuses.get(name)

        if actual != expected:
            failures.append(
                f"{name}.status={actual!r}, expected {expected!r}"
            )

    evidence_count = (
        result.evidence_assessment.evidence_count
    )

    if evidence_count == 0:
        observations.append(
            "No canonical evidence objects were available."
        )

    total_seconds = (
        compute_finished - started
    )

    measurement = PerformanceMeasurement(
        name=case.name,
        total_seconds=total_seconds,
        passed_latency_gate=(
            total_seconds < case.max_total_seconds
        ),
        stage_seconds={
            "context_build": (
                context_ready - started
            ),
            "tvs_compute": (
                compute_finished - context_ready
            ),
        },
    )

    if not measurement.passed_latency_gate:
        failures.append(
            f"latency={total_seconds:.4f}s exceeded "
            f"{case.max_total_seconds:.4f}s gate"
        )

    return AcceptanceResult(
        case_name=case.name,
        passed=not failures,
        score=result.verification_score,
        band=result.verification_band,
        verification_state=result.verification_state,
        component_statuses=statuses,
        measurement=measurement,
        failures=tuple(failures),
        observations=tuple(observations),
    )


def run_acceptance_suite(
    *,
    cases: tuple[AcceptanceCase, ...],
) -> AcceptanceSuiteResult:
    return AcceptanceSuiteResult(
        results=tuple(
            run_acceptance_case(
                case=case
            )
            for case in cases
        )
    )


def format_suite_report(
    suite: AcceptanceSuiteResult,
) -> str:
    lines = [
        "",
        "=" * 100,
        "TVS V2 MULTI-EVIDENCE ACCEPTANCE SUITE",
        "=" * 100,
        f"Suite passed: {suite.passed}",
        "",
    ]

    for result in suite.results:
        lines.extend(
            [
                f"CASE: {result.case_name}",
                f"  passed:              {result.passed}",
                f"  score:               {result.score}",
                f"  band:                {result.band}",
                f"  verification_state:  {result.verification_state}",
                f"  total latency:       "
                f"{result.measurement.total_seconds:.6f}s",
                f"  context build:       "
                f"{result.measurement.stage_seconds.get('context_build', 0):.6f}s",
                f"  TVS compute:         "
                f"{result.measurement.stage_seconds.get('tvs_compute', 0):.6f}s",
                f"  latency gate:        "
                f"{result.measurement.passed_latency_gate}",
                "  component statuses:",
            ]
        )

        for name, status in result.component_statuses.items():
            lines.append(
                f"    {name:18} {status}"
            )

        if result.failures:
            lines.append("  failures:")
            lines.extend(
                f"    - {failure}"
                for failure in result.failures
            )

        if result.observations:
            lines.append("  observations:")
            lines.extend(
                f"    - {observation}"
                for observation in result.observations
            )

        lines.append("-" * 100)

    return "\n".join(lines)


def _close(
    left: float | None,
    right: float | None,
    tolerance: float = 1e-4,
) -> bool:
    if left is None or right is None:
        return left is right

    return abs(
        left - right
    ) <= tolerance
