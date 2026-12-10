from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from ..verification_context import VerificationContext
from ..verification_models import ComponentResult


INTEGRITY_MAXIMUM = 18.0

VALID_STATES = {
    "valid",
    "healthy",
    "clean",
    "passed",
    "success",
    "completed",
    "complete",
}

WARNING_STATES = {
    "warning",
    "warn",
    "degraded",
    "attention",
    "review",
}

COMPROMISED_STATES = {
    "compromised",
    "failed",
    "invalid",
    "error",
    "critical",
    "tampered",
}


class IntegrityAssessmentEngine:
    """
    V2 Integrity component with the production V1 scoring contract.

    V1 formula:

        Scan Availability  5
        Integrity Status   5
        Alert Penalty      6
        Coverage Confidence 2
        ---------------------
        Maximum            18

    The underlying scan remains owned by the canonical integrity service.
    TVS only interprets the resulting state and applies the established
    verification score projection.
    """

    NAME = "Integrity"

    def assess(
        self,
        context: VerificationContext,
    ) -> ComponentResult:
        integrity = dict(
            context.integrity_context or {}
        )

        normalized = self._normalize(
            integrity
        )

        scan = normalized["scan"]
        alerts = normalized["alerts"]
        status = normalized["status"]

        scan_score = (
            5.0
            if scan is not None
            else 0.0
        )

        if status == "VALID":
            status_score = 5.0
        elif status == "WARNING":
            status_score = 3.0
        else:
            status_score = 0.0

        alert_count = len(alerts)

        alert_score = max(
            0.0,
            6.0 - (
                alert_count * 0.50
            ),
        )

        trade_count = self._claim_trade_count(
            context
        )

        if trade_count >= 50:
            coverage_score = 2.0
        elif trade_count >= 20:
            coverage_score = 1.5
        elif trade_count >= 10:
            coverage_score = 1.0
        elif trade_count > 0:
            coverage_score = 0.5
        else:
            coverage_score = 0.0

        earned = round(
            max(
                0.0,
                min(
                    scan_score
                    + status_score
                    + alert_score
                    + coverage_score,
                    INTEGRITY_MAXIMUM,
                ),
            ),
            2,
        )

        if scan is None:
            component_status = "UNAVAILABLE"
        elif status == "COMPROMISED":
            component_status = "COMPROMISED"
        elif status == "WARNING":
            component_status = "WARNING"
        elif status == "VALID":
            component_status = "VALID"
        else:
            component_status = "UNKNOWN"

        warnings: list[str] = []
        recommendations: list[str] = []

        if scan is None:
            warnings.append(
                "No canonical integrity scan is available."
            )

        if status == "COMPROMISED":
            warnings.append(
                "The upstream integrity subsystem reports a compromised "
                "or failed state."
            )
            recommendations.append(
                "Resolve the canonical integrity findings before relying "
                "on the verification result."
            )
        elif status == "WARNING":
            warnings.append(
                "The upstream integrity subsystem reports a warning state."
            )
            recommendations.append(
                "Review the upstream integrity findings."
            )

        if alert_count:
            warnings.append(
                f"{alert_count} integrity alert(s) affect the historical "
                "V1 score."
            )

        return ComponentResult(
            name=self.NAME,
            earned_points=earned,
            maximum_points=INTEGRITY_MAXIMUM,
            status=component_status,
            reason=(
                "Based on the canonical integrity scan, alert state and "
                "claim-level coverage using the production V1 formula."
            ),
            details={
                "scan_available": scan is not None,
                "scan_score": scan_score,
                "status_score": status_score,
                "alert_score": alert_score,
                "coverage_score": coverage_score,
                "alert_count": alert_count,
                "trade_count": trade_count,
                "canonical_status": status,
                "upstream_status": normalized[
                    "upstream_status"
                ],
            },
            warnings=tuple(warnings),
            recommendations=tuple(recommendations),
        )

    @staticmethod
    def _normalize(
        context: Mapping[str, Any],
    ) -> dict[str, Any]:
        scan = (
            context.get("scan")
            or context.get("integrity_scan")
        )

        alerts = (
            context.get("alerts")
            if context.get("alerts") is not None
            else context.get(
                "integrity_alerts",
                (),
            )
        )

        upstream_status = (
            context.get("status")
            or IntegrityAssessmentEngine._field(
                scan,
                "status",
            )
            or "unknown"
        )

        status_text = str(
            upstream_status
        ).strip().lower()

        if status_text in VALID_STATES:
            status = "VALID"
        elif status_text in WARNING_STATES:
            status = "WARNING"
        elif status_text in COMPROMISED_STATES:
            status = "COMPROMISED"
        else:
            status = "UNKNOWN"

        return {
            "scan": scan,
            "alerts": tuple(
                alerts or ()
            ),
            "status": status,
            "upstream_status": status_text,
        }

    @staticmethod
    def _claim_trade_count(
        context: VerificationContext,
    ) -> int:
        value = getattr(
            context,
            "claim_trade_count",
            None,
        )

        if value is not None:
            try:
                return int(value)
            except (
                TypeError,
                ValueError,
            ):
                pass

        metadata_value = (
            context.metadata.get(
                "claim_trade_count"
            )
        )

        if metadata_value is not None:
            try:
                return int(
                    metadata_value
                )
            except (
                TypeError,
                ValueError,
            ):
                pass

        # Parity contexts retain trade-like objects as trading evidence.
        try:
            return len(
                EvidenceLikeTradeResolver.trades(
                    context
                )
            )
        except Exception:
            return 0

    @staticmethod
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


class EvidenceLikeTradeResolver:
    """
    Small local resolver to avoid importing the Evidence scoring engine from
    Integrity and creating a component dependency.
    """

    @staticmethod
    def trades(
        context: VerificationContext,
    ) -> tuple[Any, ...]:
        for key in (
            "legacy_trades",
            "parity_trades",
        ):
            value = context.metadata.get(
                key
            )

            if isinstance(
                value,
                (list, tuple),
            ):
                return tuple(value)

        for attr in (
            "trades",
            "claim_trades",
            "trading_evidence",
        ):
            value = getattr(
                context,
                attr,
                None
            )

            if isinstance(
                value,
                (list, tuple),
            ):
                return tuple(value)

        try:
            return tuple(
                obj
                for obj in context.all_evidence()
                if any(
                    getattr(
                        obj,
                        key,
                        None,
                    ) is not None
                    for key in (
                        "opened_at",
                        "symbol",
                    )
                )
            )
        except Exception:
            return ()


__all__ = [
    "IntegrityAssessmentEngine",
]
