from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from ..verification_context import VerificationContext
from ..verification_models import ComponentResult


TRANSPARENCY_MAXIMUM = 8.0


class TransparencyAssessmentEngine:
    """Assess the eight canonical V2 transparency artifacts.

    The component consumes ``VerificationContext.transparency_context``, which
    is assembled at the TVS context boundary from canonical UCS V2 lifecycle,
    lineage, scope and Evidence Registry state. It intentionally does not read
    legacy flat claim fields or caller-provided boolean metadata.

    A PDF/report and the TVS certificate produced by this calculation are not
    prerequisites. Public disclosure is established from LOCKED + PUBLIC state;
    verification provenance is the claim's own verification event.
    """

    NAME = "Transparency"

    ARTIFACT_KEYS = (
        "public_disclosure",
        "verification_attestation",
        "claim_lineage",
        "source_snapshot_manifest",
        "evidence_manifest",
        "scope_manifest",
        "lifecycle_audit_trail",
        "integrity_assessment",
    )

    ARTIFACT_LABELS = {
        "public_disclosure": "Public disclosure state",
        "verification_attestation": "Claim verification provenance",
        "claim_lineage": "Canonical claim lineage hash",
        "source_snapshot_manifest": "Canonical source snapshot manifest",
        "evidence_manifest": "Claim-scoped evidence manifest",
        "scope_manifest": "Canonical claim scope",
        "lifecycle_audit_trail": "Persisted lifecycle audit trail",
        "integrity_assessment": "Integrity Monitor V2 observation",
    }

    def assess(self, context: VerificationContext) -> ComponentResult:
        raw_context = getattr(context, "transparency_context", None)
        transparency = raw_context if isinstance(raw_context, Mapping) else {}
        raw_artifacts = transparency.get("artifacts")
        raw_artifacts = raw_artifacts if isinstance(raw_artifacts, Mapping) else {}

        artifacts: dict[str, dict[str, Any]] = {}
        states: dict[str, str] = {}
        warnings: list[str] = []
        recommendations: list[str] = []
        earned = 0.0

        for key in self.ARTIFACT_KEYS:
            raw_artifact = raw_artifacts.get(key)
            artifact = dict(raw_artifact) if isinstance(raw_artifact, Mapping) else {
                "status": "UNKNOWN",
                "reason": "The canonical V2 transparency context did not supply this artifact.",
            }
            status = str(artifact.get("status") or "UNKNOWN").strip().upper()
            if status not in {"PRESENT", "MISSING", "INVALID", "UNKNOWN", "NOT_APPLICABLE"}:
                status = "UNKNOWN"
                artifact["status"] = status
                artifact["reason"] = "The artifact status was not recognised by the V2 contract."

            artifacts[key] = artifact
            states[key] = status

            if status == "PRESENT":
                earned += 1.0
            elif status == "INVALID":
                reason = str(
                    artifact.get("reason")
                    or "The artifact failed its V2 validation requirements."
                ).strip()
                warnings.append(
                    f"{self.ARTIFACT_LABELS[key]} is present but fails its V2 validation requirements: {reason}"
                )
                recommendations.append(
                    f"Resolve the validation issue for {self.ARTIFACT_LABELS[key].lower()}."
                )
            elif status == "MISSING":
                recommendations.append(
                    f"Provide or establish {self.ARTIFACT_LABELS[key].lower()}."
                )
            elif status == "UNKNOWN":
                warnings.append(
                    f"Availability of {self.ARTIFACT_LABELS[key].lower()} could not be established from the supplied V2 context."
                )

        score = min(earned, TRANSPARENCY_MAXIMUM)
        status = "Transparent" if score == TRANSPARENCY_MAXIMUM else "Partial"
        present_count = int(score)

        return ComponentResult(
            name=self.NAME,
            earned_points=score,
            maximum_points=TRANSPARENCY_MAXIMUM,
            status=status,
            reason=(
                "Derived from eight canonical V2 disclosure artifacts: public lifecycle state, "
                "claim verification provenance, claim lineage, Evidence Registry snapshot, "
                "evidence manifest, claim scope, persisted audit history and Integrity Monitor "
                "V2 observation. Legacy flat flags, PDF paths and the in-flight TVS certificate "
                "are not scoring inputs."
            ),
            details={
                "schema_version": transparency.get("schema_version", "2.0"),
                "claim_binding": transparency.get("claim_binding", {}),
                "artifacts": artifacts,
                "artifact_states": states,
                "observed_artifact_count": present_count,
                "required_artifact_count": len(self.ARTIFACT_KEYS),
                "legacy_metadata_flags_used": False,
            },
            warnings=tuple(dict.fromkeys(warnings)),
            recommendations=tuple(dict.fromkeys(recommendations)),
        )


__all__ = ["TransparencyAssessmentEngine"]
