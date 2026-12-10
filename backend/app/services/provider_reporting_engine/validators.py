from __future__ import annotations

import hashlib

from .exceptions import ValidationError
from .models import CanonicalEvidencePackage, ReportArtifact, ReportRequest


class ReportingValidator:
    def validate_request(self, request: ReportRequest) -> None:
        issues = request.validate()
        if request.acquisition_method is None:
            issues.append("acquisition_method is required")
        if request.workspace_id is None:
            issues.append("workspace_id is required")
        if issues:
            raise ValidationError("; ".join(issues))

    def validate_connection(
        self,
        *,
        connection,
        request: ReportRequest,
    ) -> None:
        if connection.workspace_id != request.workspace_id:
            raise ValidationError(
                "Provider connection workspace does not match the report request."
            )

    def validate_artifact(self, artifact: ReportArtifact) -> None:
        actual = hashlib.sha256(
            artifact.content
        ).hexdigest()

        if actual != artifact.sha256:
            raise ValidationError(
                "Report artifact SHA-256 does not match its content."
            )

        if not artifact.immutable:
            raise ValidationError(
                "Provider report artifacts must be immutable."
            )

    def validate_package(
        self,
        package: CanonicalEvidencePackage,
    ) -> None:
        if not package.workspace_id:
            raise ValidationError(
                "Canonical reporting package must preserve workspace identity."
            )
        if not package.connection_id:
            raise ValidationError(
                "Canonical reporting package must preserve connection identity."
            )
        if not package.artifact_id:
            raise ValidationError(
                "Canonical reporting package must preserve artifact identity."
            )

        for item in package.evidence:
            if not item.artifact_hash:
                raise ValidationError(
                    f"Evidence item {item.evidence_id} has no artifact hash."
                )

            if item.evidence_class.value == "TTL_RECONCILED":
                raise ValidationError(
                    "Provider Reporting Engine cannot emit TTL_RECONCILED evidence."
                )
