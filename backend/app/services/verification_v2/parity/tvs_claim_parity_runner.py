from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping


from app.services.verification.verification_engine import (
    compute_verification_certificate,
)
from app.services.verification.context.context_builder import (
    build_verification_context,
)
from app.services.verification_v2 import (
    compute_verification_certificate as compute_v2_verification_certificate,
)

from .context_adapter import (
    build_v2_claim_context_from_v1,
)


@dataclass(slots=True, frozen=True)
class TVSComponentParity:
    name: str
    v1_score: float | None
    v1_maximum: float | None
    v2_score: float | None
    v2_maximum: float | None
    score_match: bool
    maximum_match: bool
    status_v1: str | None
    status_v2: str | None
    v1_details: Mapping[str, Any] | None
    v2_details: Mapping[str, Any] | None


@dataclass(slots=True, frozen=True)
class TVSCertificateParity:
    claim_schema_id: int
    workspace_id: int
    component_results: tuple[TVSComponentParity, ...]
    v1_total_score: float | None
    v2_total_score: float | None
    score_match: bool
    v1_band: str | None
    v2_band: str | None
    band_match: bool
    v1_certificate_present: bool
    v2_certificate_present: bool
    unexpected_differences: tuple[str, ...]

    @property
    def passed(self) -> bool:
        return (
            self.score_match
            and self.band_match
            and self.v1_certificate_present
            and self.v2_certificate_present
            and not self.unexpected_differences
        )


def run_real_tvs_claim_parity(
    *,
    db: Any,
    claim: Any,
) -> TVSCertificateParity:
    v1_context = build_verification_context(
        db=db,
        claim_schema=claim,
    )

    v1_certificate = (
        compute_verification_certificate(
            v1_context
        )
    )

    v2_context = build_v2_claim_context_from_v1(
        v1_context=v1_context
    )

    v2_certificate = (
        compute_v2_verification_certificate(
            v2_context
        )
    )

    v1_components = _extract_components(
        v1_certificate
    )
    v2_components = _extract_components(
        v2_certificate
    )

    component_results = []
    unexpected = []

    for name in (
        "evidence",
        "integrity",
        "governance",
        "transparency",
        "stability",
        "network",
        "reviews",
        "disputes",
    ):
        v1 = v1_components.get(name)
        v2 = v2_components.get(name)

        v1_score = _number(
            v1,
            "earned_points",
        )
        v1_max = _number(
            v1,
            "maximum_points",
        )
        v2_score = _number(
            v2,
            "earned_points",
        )
        v2_max = _number(
            v2,
            "maximum_points",
        )

        score_match = _close(
            v1_score,
            v2_score,
        )

        maximum_match = _close(
            v1_max,
            v2_max,
        )

        if not score_match:
            unexpected.append(
                f"{name}.earned_points"
            )

        if not maximum_match:
            unexpected.append(
                f"{name}.maximum_points"
            )

        component_results.append(
            TVSComponentParity(
                name=name,
                v1_score=v1_score,
                v1_maximum=v1_max,
                v2_score=v2_score,
                v2_maximum=v2_max,
                score_match=score_match,
                maximum_match=maximum_match,
                status_v1=_field(
                    v1,
                    "status",
                ),
                status_v2=_field(
                    v2,
                    "status",
                ),
                v1_details=_mapping(
                    _field(
                        v1,
                        "details",
                    )
                ),
                v2_details=_mapping(
                    _field(
                        v2,
                        "details",
                    )
                ),
            )
        )

    v1_result = _field(
        v1_certificate,
        "result",
    )

    v2_result = _field(
        v2_certificate,
        "result",
    )

    v1_score = _first_not_none(
        _field(
            v1_certificate,
            "verification_score",
        ),
        _field(
            v1_result,
            "verification_score",
        ),
    )

    v2_score = _first_not_none(
        _field(
            v2_certificate,
            "verification_score",
        ),
        _field(
            v2_result,
            "verification_score",
        ),
    )

    v1_band = _first_not_none(
        _field(
            v1_certificate,
            "verification_band",
        ),
        _field(
            v1_result,
            "verification_band",
        ),
    )

    v2_band = _first_not_none(
        _field(
            v2_certificate,
            "verification_band",
        ),
        _field(
            v2_result,
            "verification_band",
        ),
    )

    score_match = _close(
        v1_score,
        v2_score,
    )

    band_match = (
        str(v1_band)
        == str(v2_band)
    )

    if not score_match:
        unexpected.append(
            "verification_score"
        )

    if not band_match:
        unexpected.append(
            "verification_band"
        )

    return TVSCertificateParity(
        claim_schema_id=int(
            claim.id
        ),
        workspace_id=int(
            claim.workspace_id
        ),
        component_results=tuple(
            component_results
        ),
        v1_total_score=v1_score,
        v2_total_score=v2_score,
        score_match=score_match,
        v1_band=(
            str(v1_band)
            if v1_band is not None
            else None
        ),
        v2_band=(
            str(v2_band)
            if v2_band is not None
            else None
        ),
        band_match=band_match,
        v1_certificate_present=(
            v1_certificate is not None
        ),
        v2_certificate_present=(
            v2_certificate is not None
        ),
        unexpected_differences=tuple(
            unexpected
        ),
    )


def format_parity_report(
    report: TVSCertificateParity,
) -> str:
    lines = [
        "",
        "=" * 110,
        "TVS V1 <-> V2 REAL CLAIM PARITY",
        "=" * 110,
        f"Claim ID:             {report.claim_schema_id}",
        f"Workspace ID:         {report.workspace_id}",
        f"V1 certificate:       {report.v1_certificate_present}",
        f"V2 certificate:       {report.v2_certificate_present}",
        f"V1 total score:       {report.v1_total_score}",
        f"V2 total score:       {report.v2_total_score}",
        f"Score parity:         {report.score_match}",
        f"V1 verification band: {report.v1_band}",
        f"V2 verification band: {report.v2_band}",
        f"Band parity:          {report.band_match}",
        f"Parity passed:        {report.passed}",
        "",
        "COMPONENT COMPARISON:",
        "-" * 110,
    ]

    for item in report.component_results:
        score = (
            "MATCH"
            if item.score_match
            else "DIFF"
        )
        maximum = (
            "MATCH"
            if item.maximum_match
            else "DIFF"
        )

        lines.extend(
            [
                f"{item.name:20} "
                f"score={score:5} "
                f"max={maximum:5} "
                f"V1={item.v1_score!r}/{item.v1_maximum!r} "
                f"V2={item.v2_score!r}/{item.v2_maximum!r} "
                f"status={item.status_v1!r}->{item.status_v2!r}",
            ]
        )

        if item.name in {
            "evidence",
            "integrity",
            "network",
            "transparency",
        }:
            details = item.v2_details or {}

            relevant = {
                key: details[key]
                for key in (
                    "tier_quality_score",
                    "consistency_score",
                    "integrity_score",
                    "sample_confidence_score",
                    "scan_score",
                    "status_score",
                    "alert_score",
                    "coverage_score",
                    "registry_score",
                    "broker_score",
                    "public_score",
                    "primary_tier",
                    "observed_artifact_count",
                )
                if key in details
            }

            if relevant:
                lines.append(
                    f"  V2 sub-scores: {relevant}"
                )

    lines.extend(
        [
            "",
            "UNEXPECTED DIFFERENCES:",
        ]
    )

    if report.unexpected_differences:
        lines.extend(
            f"  - {difference}"
            for difference in report.unexpected_differences
        )
    else:
        lines.append(
            "  None"
        )

    lines.append(
        "=" * 110
    )

    return "\n".join(lines)


def _extract_components(
    certificate: Any,
) -> dict[str, Any]:
    result = _field(
        certificate,
        "result",
    )

    components = _field(
        result,
        "components",
    )

    if components is None:
        components = _field(
            certificate,
            "components",
        )

    if components is None:
        return {}

    names = (
        "evidence",
        "integrity",
        "governance",
        "transparency",
        "stability",
        "network",
        "reviews",
        "disputes",
    )

    if isinstance(
        components,
        Mapping,
    ):
        return {
            name: components.get(
                name
            )
            for name in names
        }

    return {
        name: _field(
            components,
            name,
        )
        for name in names
    }


def _mapping(
    value: Any,
) -> Mapping[str, Any] | None:
    return (
        value
        if isinstance(
            value,
            Mapping,
        )
        else None
    )


def _field(
    obj: Any,
    name: str,
    default: Any = None,
) -> Any:
    if obj is None:
        return default

    if isinstance(
        obj,
        Mapping,
    ):
        return obj.get(
            name,
            default,
        )

    return getattr(
        obj,
        name,
        default,
    )


def _number(
    obj: Any,
    name: str,
) -> float | None:
    value = _field(
        obj,
        name,
    )

    if value is None:
        return None

    try:
        return float(
            value
        )
    except (
        TypeError,
        ValueError,
    ):
        return None


def _first_not_none(
    *values: Any,
) -> Any:
    for value in values:
        if value is not None:
            return value

    return None


def _close(
    left: Any,
    right: Any,
    tolerance: float = 1e-4,
) -> bool:
    if left is None or right is None:
        return left is right

    try:
        import math

        return math.isclose(
            float(left),
            float(right),
            rel_tol=tolerance,
            abs_tol=tolerance,
        )
    except (
        TypeError,
        ValueError,
    ):
        return left == right
