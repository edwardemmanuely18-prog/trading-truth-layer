from __future__ import annotations

"""Public verification service for UCS V2.

This module is intentionally read-only. It resolves a locked/public UCS claim
version by its TVS certificate identity, assembles the existing canonical Plane B
state, and exposes a bounded public verification record.

The QR gateway is a locator only. It points to the canonical TTL public
verification endpoint; it is not the cryptographic proof of an artifact.
"""

from dataclasses import dataclass
import hashlib
import json
import logging
from time import perf_counter
from io import BytesIO
import os
import math
import re
from typing import Any, Mapping

import qrcode
from qrcode.constants import ERROR_CORRECT_H
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.rls_context import (\n    context_values,\n    set_rls_authorized_public_verification_context,\n    set_rls_public_verification_context,\n)
from .models import CanonicalClaim, ClaimStateSnapshot, ClaimLifecycle
from .claim_service import ClaimOperationsService
from .claim_governance import ClaimGovernanceService

_PERF_LOGGER = logging.getLogger("uvicorn.error")


def _timed_public_verification_resolve_stage(stage: str, operation):
    started = perf_counter()
    try:
        return operation()
    finally:
        _PERF_LOGGER.info(
            "ttl.public_verification.resolve stage=%s elapsed_ms=%.2f",
            stage,
            (perf_counter() - started) * 1000.0,
        )


class PublicVerificationNotFound(LookupError):
    """Raised when no public verification record is addressable."""


class PublicVerificationUnavailable(RuntimeError):
    """Raised when the canonical public verification state cannot be assembled."""


@dataclass(frozen=True, slots=True)
class PublicVerificationRecord:
    """Bounded public verification representation."""

    certificate_id: str
    verification_record_status: str
    artifact_verification_status: str
    claim: Mapping[str, Any]
    lifecycle: Mapping[str, Any]
    scope: Mapping[str, Any]
    evidence_basis: Mapping[str, Any]
    verification: Mapping[str, Any]
    public_trust: Mapping[str, Any]
    artifact: Mapping[str, Any]
    qr_gateway: Mapping[str, Any]
    claim_outputs: Mapping[str, Any]
    claim_intelligence: Mapping[str, Any]
    relationships: Mapping[str, Any]
    governance_history: Mapping[str, Any]
    notices: tuple[str, ...] = ()


class PublicClaimVerificationService:
    """Resolve and expose a public UCS V2 verification record."""

    QR_ERROR_CORRECTION = ERROR_CORRECT_H
    QR_BOX_SIZE = 10
    QR_BORDER = 4

    def __init__(
        self,
        *,
        db: Session,
        ucs: ClaimOperationsService,
        authorized_workspace_id: int | None = None,
    ) -> None:
        self.db = db
        self.ucs = ucs
        self.authorized_workspace_id = (
            int(authorized_workspace_id)
            if authorized_workspace_id is not None
            else None
        )
        if self.authorized_workspace_id is not None and self.authorized_workspace_id <= 0:
            raise ValueError("authorized_workspace_id must be a positive integer")

    @staticmethod
    def _base_url() -> str:
        configured = (
            os.getenv("TTL_PUBLIC_VERIFICATION_BASE_URL", "").strip()
            or os.getenv("PUBLIC_SITE_URL", "").strip()
        )
        if configured:
            return configured.rstrip("/")

        environment = (
            os.getenv("ENVIRONMENT", "")
            or os.getenv("VERCEL_ENV", "")
            or os.getenv("APP_ENV", "")
        ).strip().lower()

        configured_frontend = str(getattr(settings, "FRONTEND_BASE_URL", "") or "").strip()
        if configured_frontend:
            return configured_frontend.rstrip("/")

        if environment in {"production", "prod"}:
            return "https://www.tradingtruthlayer.com"

        return "http://localhost:3001"

    @classmethod
    def build_verification_path(cls, certificate_id: str) -> str:
        value = str(certificate_id or "").strip()
        if not value:
            raise ValueError("certificate_id is required to build a verification path.")
        return f"/verify/claim/{value}"

    @classmethod
    def build_verification_url(cls, certificate_id: str) -> str:
        return f"{cls._base_url()}{cls.build_verification_path(certificate_id)}"

    def validate_public_locator(self, certificate_id: str) -> None:
        """Validate an eligible locked/public certificate without building its full projection."""
        value = str(certificate_id or "").strip()
        if not value:
            raise PublicVerificationNotFound("Verification certificate is required.")

        located = self._locate_snapshot(value)
        if located is None:
            raise PublicVerificationNotFound(
                "The requested TTL verification record could not be located."
            )

    def resolve(self, certificate_id: str) -> PublicVerificationRecord:
        value = str(certificate_id or "").strip()
        if not value:
            raise PublicVerificationNotFound("Verification certificate is required.")

        located = _timed_public_verification_resolve_stage(
            "certificate_locator", lambda: self._locate_snapshot(value)
        )
        if located is None:
            raise PublicVerificationNotFound(
                "The requested TTL verification record could not be located."
            )

        workspace_id, claim_id, version_number = located
        result = _timed_public_verification_resolve_stage(
            "claim_state_and_snapshot_load", lambda: self.ucs.load_claim_state(
                workspace_id=workspace_id,
                claim_id=claim_id,
                version_number=version_number,
                load_snapshot=True,
            )
        )

        if not result.found or result.claim is None or result.snapshot_bundle is None:
            raise PublicVerificationNotFound(
                "The requested TTL verification record could not be loaded."
            )

        claim = result.claim

        # The claim-specific question is persisted separately from the canonical
        # Plane-A institutional question in the immutable authoring contract.
        # Public verification exposes only that single question field rather than
        # the complete private authoring contract.
        authoring_contract = _timed_public_verification_resolve_stage(
            "authoring_contract_load", lambda: self.ucs.get_claim_authoring_contract(
                workspace_id=workspace_id,
                claim_id=claim_id,
                version_number=version_number,
            )
        )

        # Prefer the durable compact canonical Plane B state. The internal UCS
        # read path already consumes this state, including materialized DAS/TPS
        # outputs. The archival bundle remains the compatibility fallback.
        canonical_state = (
            result.metadata.get("canonical_state")
            if result.metadata
            else None
        )

        if isinstance(canonical_state, ClaimStateSnapshot):
            snapshot = canonical_state
        else:
            snapshot = _timed_public_verification_resolve_stage(
                "snapshot_bundle_assembly", lambda: self.ucs.assemble_from_snapshot_bundle(
                    claim,
                    bundle=result.snapshot_bundle,
                )
            )

        _timed_public_verification_resolve_stage(
            "public_locked_lifecycle_assertion", lambda: self._assert_public_locked(claim, snapshot, value)
        )

        certificate = snapshot.verification
        actual_certificate_id = str(certificate.certificate_id or "").strip()
        if actual_certificate_id != value:
            raise PublicVerificationUnavailable(
                "The verification certificate identity does not match the canonical snapshot."
            )

        observed = snapshot.observed_scope
        evidence = snapshot.evidence
        public_trust = snapshot.public_trust

        governance_history = _timed_public_verification_resolve_stage(
            "governance_history_load_and_projection", lambda: self._public_governance_history(
                workspace_id=workspace_id,
                claim_id=claim_id,
                version_number=version_number,
            )
        )

        verification_url = self.build_verification_url(value)
        artifact_note = (
            "The QR gateway resolves the canonical TTL verification record. "
            "An exact artifact match requires the presented PDF/artifact bytes "
            "to be supplied through a supported artifact-verification workflow."
        )

        claim_payload = _timed_public_verification_resolve_stage(
            "claim_public_projection", lambda: self._claim_payload(claim, authoring_contract=authoring_contract)
        )
        claim_outputs = _timed_public_verification_resolve_stage(
            "claim_outputs_projection", lambda: self._claim_outputs_payload(claim=claim, snapshot=snapshot)
        )
        claim_intelligence = _timed_public_verification_resolve_stage(
            "claim_intelligence_projection", lambda: self._public_claim_intelligence(snapshot)
        )
        relationships = _timed_public_verification_resolve_stage(
            "relationships_projection", lambda: self._public_relationships(snapshot)
        )
        _record_projection_started = perf_counter()
        record = PublicVerificationRecord(
            certificate_id=value,
            verification_record_status="CANONICAL VERIFICATION RECORD LOCATED",
            artifact_verification_status="VALIDATION INCONCLUSIVE",
            claim=claim_payload,
            lifecycle=self._lifecycle_payload(claim),
            scope={
                "period_start": observed.period_start,
                "period_end": observed.period_end,
                "asset_classes": self._safe_values(observed.asset_classes),
                "symbols": self._safe_values(observed.symbols),
                "strategies": self._safe_values(observed.strategies),
                "currencies": self._safe_values(observed.currencies),
                "jurisdictions": self._safe_values(observed.jurisdictions),
                "evidence_types": self._safe_values(observed.evidence_types),
            },
            evidence_basis={
                "evidence_count": int(getattr(evidence, "evidence_count", 0) or 0),
                "evidence_type_count": int(getattr(evidence, "evidence_type_count", 0) or 0),
                "source_count": int(getattr(evidence, "source_count", 0) or 0),
                "coverage_ratio": getattr(evidence, "coverage_ratio", None),
                "required_coverage_ratio": getattr(
                    evidence,
                    "required_evidence_coverage_ratio",
                    None,
                ),
                "quality": getattr(evidence, "evidence_quality", None),
            },
            verification={
                "certificate_id": actual_certificate_id,
                "state": certificate.verification_state,
                "band": certificate.verification_band,
                "score": certificate.verification_score,
                "maximum": certificate.verification_maximum,
                "version": certificate.version,
                "generated_at": certificate.generated_at,
                "limitations": tuple(certificate.limitations or ()),
                "notes": tuple(certificate.notes or ()),
            },
            public_trust={
                "disclosure_class": public_trust.disclosure_class,
                "reliance_class": public_trust.reliance_class,
                "portability": public_trust.portability,
                "public_summary": public_trust.public_summary,
            },
            artifact={
                "certificate_identity": value,
                "claim_hash": claim.lineage.claim_hash,
                "version": claim.specification.identity.version_number,
                "artifact_match_status": "VALIDATION INCONCLUSIVE",
                "artifact_match_reason": artifact_note,
                "signature_status": "NOT_ASSESSED",
                "canonical_artifact_hash": None,
            },
            claim_outputs=claim_outputs,
            claim_intelligence=claim_intelligence,
            relationships=relationships,
            governance_history=governance_history,
            qr_gateway={
                "url": verification_url,
                "path": self.build_verification_path(value),
                "role": "LOCATOR",
                "proof": "QR IS NOT THE CRYPTOGRAPHIC PROOF",
            },
            notices=(
                "This page reports the canonical TTL verification record for the locked public claim version.",
                "Claim-derived DAS/TPS outputs are projected from the canonical materialized Plane B state and are not recalculated in the public interface.",
                "A historically authentic artifact may later have a different current institutional status; historical issuance state is not rewritten.",
            ),
        )
        _PERF_LOGGER.info(
            "ttl.public_verification.resolve stage=record_assembly elapsed_ms=%.2f",
            (perf_counter() - _record_projection_started) * 1000.0,
        )
        return record

    def _public_governance_history(
        self,
        *,
        workspace_id: int,
        claim_id: int,
        version_number: int,
    ) -> dict[str, Any]:
        """Project exact claim/version governance history for public disclosure.

        Governance remains the canonical producer. This projection deliberately
        excludes internal actor IDs and raw payloads while preserving the
        recorded review/dispute/challenge/approval history and audit timeline.
        """
        history = ClaimGovernanceService(self.db).list_history(
            workspace_id=workspace_id,
            claim_id=claim_id,
            version_number=version_number,
        )

        def project(record: Any) -> dict[str, Any]:
            if not isinstance(record, Mapping):
                return {}
            payload = record.get("payload")
            public: dict[str, Any] = {
                "id": record.get("id"),
                "record_type": record.get("record_type"),
                "status": record.get("status"),
                "title": record.get("title"),
                "summary": record.get("summary"),
                "reason": record.get("reason"),
                "outcome": record.get("outcome"),
                "parent_record_id": record.get("parent_record_id"),
                "created_at": record.get("created_at"),
                "updated_at": record.get("updated_at"),
                "resolved_at": record.get("resolved_at"),
            }

            if isinstance(payload, Mapping):
                actor = payload.get("actor_identity")
                if isinstance(actor, Mapping):
                    attribution = {
                        "name": actor.get("name"),
                        "title": actor.get("title"),
                        "organization": actor.get("organization"),
                        "type": actor.get("type"),
                        "independence_status": actor.get("independence_status"),
                    }
                    attribution = {
                        str(key): self._safe_json(item)
                        for key, item in attribution.items()
                        if item not in (None, "")
                    }
                    if attribution:
                        public["professional_attribution"] = attribution

                review = payload.get("review")
                if isinstance(review, Mapping):
                    review_view: dict[str, Any] = {}
                    for key in ("assessment", "confidence"):
                        if review.get(key) not in (None, ""):
                            review_view[key] = self._safe_json(review.get(key))
                    if review_view:
                        public["review_assessment"] = review_view

            return public

        keys = ("audit_timeline", "reviews", "disputes", "challenges", "approvals")
        projected = {key: [project(item) for item in (history.get(key) or [])] for key in keys}
        projected["materialization_status"] = str(history.get("materialization_status") or "NOT_MATERIALIZED")
        projected["record_count"] = int(history.get("record_count") or 0)
        projected["generated_at"] = history.get("generated_at")
        return projected

    def build_qr_png(self, certificate_id: str) -> bytes:
        url = self.build_verification_url(certificate_id)
        qr = qrcode.QRCode(
            version=None,
            error_correction=self.QR_ERROR_CORRECTION,
            box_size=self.QR_BOX_SIZE,
            border=self.QR_BORDER,
        )
        qr.add_data(url)
        qr.make(fit=True)
        image = qr.make_image(fill_color="black", back_color="white").convert("RGB")
        buffer = BytesIO()
        image.save(buffer, format="PNG", optimize=True)
        return buffer.getvalue()

    def _locate_snapshot(
        self,
        certificate_id: str,
    ) -> tuple[int, int, int] | None:
        """Resolve one eligible public certificate through the narrow DB capability.

        The SECURITY DEFINER locator checks LOCKED/PUBLIC lifecycle and requires
        the bundle and both PTL projection certificate identities to match. It
        returns only the internal identity for this exact claim version. The
        subsequent repository reads receive a request-local, exact-claim RLS
        context; the endpoint never receives a general workspace scope.
        """
        row = self.db.execute(
            text(
                """
                SELECT workspace_id, claim_id, version_number, composite_snapshot_id
                FROM public.ttl_resolve_public_ucs_certificate(:certificate_id)
                """
            ),
            {"certificate_id": certificate_id},
        ).first()
        if row is None:
            return None

        workspace_id = int(row[0])
        claim_id = int(row[1])
        version_number = int(row[2])
        composite_snapshot_id = str(row[3] or "").strip()
        if not composite_snapshot_id:
            raise PublicVerificationUnavailable(
                "The canonical public verification identity is incomplete."
            )

        if self.authorized_workspace_id is not None:
            # Internal preview requests arrive with a verified V2 user/workspace
            # RLS scope. Never replace that scope with the anonymous public
            # verification capability; bind the locator result to the exact
            # already-authorized workspace instead.
            values = context_values(self.db)
            if workspace_id != self.authorized_workspace_id:
                raise PublicVerificationNotFound(
                    "The requested verification record is not available in this workspace."
                )
            if (
                values.get("user_id") in {"", None}
                or values.get("workspace_id") != str(self.authorized_workspace_id)
            ):
                raise PublicVerificationUnavailable(
                    "The authenticated workspace read scope could not be confirmed."
                )
            try:
                set_rls_authorized_public_verification_context(
                    self.db,
                    workspace_id=workspace_id,
                    claim_id=claim_id,
                    version_number=version_number,
                    certificate_id=certificate_id,
                )
            except (RuntimeError, ValueError) as exc:
                raise PublicVerificationUnavailable(
                    "The authenticated exact-claim verification scope could not be established."
                ) from exc
        else:
            try:
                set_rls_public_verification_context(
                    self.db,
                    workspace_id=workspace_id,
                    claim_id=claim_id,
                    version_number=version_number,
                    certificate_id=certificate_id,
                )
            except (RuntimeError, ValueError) as exc:
                raise PublicVerificationUnavailable(
                    "The public verification read scope could not be established."
                ) from exc

        return workspace_id, claim_id, version_number

    @staticmethod
    def _assert_public_locked(
        claim: CanonicalClaim,
        snapshot: ClaimStateSnapshot,
        certificate_id: str,
    ) -> None:
        lifecycle = claim.lifecycle
        lifecycle_value = getattr(lifecycle.lifecycle, "value", lifecycle.lifecycle)
        visibility_value = getattr(lifecycle.visibility, "value", lifecycle.visibility)

        if lifecycle_value != ClaimLifecycle.LOCKED.value or str(visibility_value).upper() != "PUBLIC":
            raise PublicVerificationNotFound(
                "The requested TTL verification record is not publicly available."
            )

        snapshot_certificate = str(snapshot.verification.certificate_id or "").strip()
        if snapshot_certificate != certificate_id:
            raise PublicVerificationUnavailable(
                "The requested certificate does not resolve to the canonical locked claim state."
            )

    @staticmethod
    def _safe_values(values: Any) -> list[str]:
        if values is None:
            return []
        if isinstance(values, (str, bytes)):
            return [str(values)] if str(values).strip() else []
        try:
            return [str(value) for value in values if str(value).strip()]
        except TypeError:
            return []

    @staticmethod
    def _read(obj: Any, name: str, default: Any = None) -> Any:
        if obj is None:
            return default
        if isinstance(obj, Mapping):
            return obj.get(name, default)
        return getattr(obj, name, default)

    @staticmethod
    def _state_value(value: Any) -> str:
        """Normalize enum/dataclass state values to canonical state text."""
        if hasattr(value, "value"):
            value = getattr(value, "value")
        return str(value or "").strip().upper()

    @classmethod
    def _safe_json(cls, value: Any) -> Any:
        if value is None or isinstance(value, (str, int, float, bool)):
            return value
        if hasattr(value, "value") and not isinstance(value, Mapping):
            enum_value = getattr(value, "value", None)
            if enum_value is not None:
                return cls._safe_json(enum_value)
        if isinstance(value, Mapping):
            return {
                str(key): cls._safe_json(item)
                for key, item in value.items()
            }
        if isinstance(value, (list, tuple, set)):
            return [cls._safe_json(item) for item in value]
        return str(value)

    @classmethod
    def _primary_outputs(cls, claim: CanonicalClaim) -> tuple[str, ...]:
        specification = cls._read(claim, "specification")
        profile = cls._read(specification, "output_profile")
        values = cls._read(profile, "primary_outputs", default=())
        return tuple(
            str(value).strip()
            for value in (values or ())
            if str(value).strip()
        )

    @staticmethod
    def _claim_type_value(claim: CanonicalClaim) -> str:
        specification = claim.specification
        value = getattr(specification.claim_type, "value", specification.claim_type)
        return str(value or "").strip().upper()

    @classmethod
    def _das_allowlist(cls, claim_type: str) -> set[str]:
        try:
            from app.services.analytics_v2.analytics_engine import (
                DomainAnalyticsEngine,
            )

            return set(
                DomainAnalyticsEngine.CLAIM_OUTPUT_ALLOWLIST.get(
                    claim_type,
                    set(),
                )
            )
        except Exception:
            return set()

    @classmethod
    def _performance_values(
        cls,
        performance: Any,
    ) -> dict[str, Any]:
        """Extract public scalar/sequence TPS fields without exposing internals."""
        if performance is None:
            return {}

        field_names = (
            "trade_count",
            "gross_profit",
            "gross_loss",
            "net_profit",
            "win_rate",
            "loss_rate",
            "average_win",
            "average_loss",
            "payoff_ratio",
            "profit_factor",
            "expectancy",
            "trade_duration",
            "trade_frequency",
            "max_drawdown",
            "recovery_factor",
            "volatility",
            "sharpe",
            "sortino",
            "performance_band",
            "strategy_performance",
            "average_execution_price",
            "cancellation_rate",
            "execution_count",
            "order_count",
            "position_count",
            "symbol_count",
        )

        values: dict[str, Any] = {}
        for name in field_names:
            value = cls._read(performance, name)
            if value is not None:
                values[name] = cls._safe_json(value)

        derived = cls._read(performance, "derived_outputs", default={})
        if isinstance(derived, Mapping):
            for key, value in derived.items():
                if value is not None:
                    values[str(key)] = cls._safe_json(value)

        return values

    @classmethod
    def _performance_measurement_metadata(cls, performance: Any) -> dict[str, dict[str, Any]]:
        """Project canonical TPS measurement semantics for public presentation."""
        if performance is None:
            return {}

        metadata_candidates: list[Any] = []
        direct_metadata = cls._read(performance, "metadata", default=None)
        if isinstance(direct_metadata, Mapping):
            metadata_candidates.extend(
                [
                    direct_metadata.get("derived_output_metadata"),
                    direct_metadata.get("output_measurement_metadata"),
                    direct_metadata.get("measurement_metadata"),
                ]
            )
        metadata_candidates.extend(
            [
                cls._read(performance, "derived_output_metadata", default=None),
                cls._read(performance, "output_measurement_metadata", default=None),
                cls._read(performance, "measurement_metadata", default=None),
            ]
        )

        claim_metrics = cls._read(performance, "claim_metrics", default=None)
        claim_metrics_metadata = (
            cls._read(claim_metrics, "metadata", default=None)
            if claim_metrics is not None
            else None
        )
        if isinstance(claim_metrics_metadata, Mapping):
            metadata_candidates.extend(
                [
                    claim_metrics_metadata.get("derived_output_metadata"),
                    claim_metrics_metadata.get("output_measurement_metadata"),
                    claim_metrics_metadata.get("measurement_metadata"),
                ]
            )

        reporting_currency = None
        reporting_candidates = [
            cls._read(performance, "reporting_currency", default=None),
            cls._read(direct_metadata, "reporting_currency", default=None),
            cls._read(claim_metrics_metadata, "reporting_currency", default=None),
        ]
        for candidate in reporting_candidates:
            if isinstance(candidate, str) and candidate.strip():
                reporting_currency = candidate.strip().upper()
                break

        if isinstance(direct_metadata, Mapping):
            normalization = direct_metadata.get("currency_normalization")
            if reporting_currency is None and isinstance(normalization, Mapping):
                candidate = normalization.get("reporting_currency")
                if isinstance(candidate, str) and candidate.strip():
                    reporting_currency = candidate.strip().upper()

        result: dict[str, dict[str, Any]] = {}
        for candidate in metadata_candidates:
            if not isinstance(candidate, Mapping):
                continue
            for raw_key, raw_value in candidate.items():
                if not isinstance(raw_value, Mapping):
                    continue
                key = str(raw_key)
                normalized = key.strip().lower().replace("-", "_").replace(" ", "_")
                unit = cls._read(raw_value, "unit")
                unit_text = str(unit or "").strip().upper()
                raw_currency = cls._read(raw_value, "currency")
                effective_currency = raw_currency
                if effective_currency is None and unit_text == "CURRENCY":
                    effective_currency = reporting_currency
                entry = {
                    "unit": unit,
                    "display_unit": cls._read(raw_value, "display_unit"),
                    "currency": effective_currency,
                    "currency_source": cls._read(raw_value, "currency_source")
                    or ("reporting_currency" if effective_currency == reporting_currency and unit_text == "CURRENCY" else None),
                }
                if any(value is not None for value in entry.values()):
                    result[normalized] = entry

        return result

    @staticmethod
    def _public_source_environment(value: Any) -> str | None:
        """Reduce provider environment labels to a small public-safe vocabulary."""
        normalized = str(value or "").strip().upper().replace("-", "_").replace(" ", "_")
        if normalized in {"TEST", "TESTING", "SANDBOX", "QA", "UAT"}:
            return "TEST"
        if normalized in {"STAGING", "STAGE", "PREPRODUCTION", "PRE_PRODUCTION"}:
            return "STAGING"
        if normalized in {"PRODUCTION", "PROD", "LIVE"}:
            return "PRODUCTION"
        if normalized in {"DEVELOPMENT", "DEV", "LOCAL"}:
            return "DEVELOPMENT"
        return None

    @staticmethod
    def _public_source_series_key(item: Mapping[str, Any], *, metric: str, source: str | None, unit: str | None) -> str:
        """Create a stable opaque grouping key without disclosing private dimensions.

        The fingerprint prevents observations from being grouped when their
        canonical metric definition, reporting authority, unit, methodology,
        measurement dimension, period semantics, source schema/environment or
        scoped population differs. Raw identifiers and scope values never leave
        this serializer.
        """
        scope = item.get("scope") if isinstance(item.get("scope"), Mapping) else None
        material = {
            "metric_identity": str(item.get("metric_definition_id") or metric or "").strip().lower(),
            "native_metric": str(metric or "").strip().lower() if not item.get("metric_definition_id") else None,
            "source_identity": str(item.get("source_system_id") or source or "").strip().lower(),
            "unit": str(unit or "").strip().lower(),
            "methodology": str(item.get("methodology_name") or item.get("methodology") or "").strip().lower(),
            "methodology_version": str(item.get("methodology_version") or "").strip().lower(),
            "quantity_dimension": str(item.get("quantity_dimension") or "").strip().lower(),
            "period_semantics": str(item.get("period_semantics") or "").strip().lower(),
            "source_adapter_family": str(item.get("source_adapter_family") or "").strip().lower(),
            "source_schema_version": str(item.get("source_schema_version") or "").strip().lower(),
            "source_environment": str(item.get("source_environment") or item.get("environment") or "").strip().lower(),
            "scope": scope,
        }
        encoded = json.dumps(material, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
        return hashlib.sha256(encoded.encode("utf-8")).hexdigest()

    @classmethod
    def _public_analytics_intelligence(
        cls,
        raw: Any,
    ) -> dict[str, Any]:
        """Expose a bounded public summary of source-reported analytics.

        Computed metrics remain sourced from ``claim_outputs`` (the canonical
        locked TPS/DAS projection). This method only discloses source-submitted
        observations already classified as eligible, supporting and value-
        disclosed by the claim-scoped CIL analytics projection. Internal
        evidence IDs, adapter identifiers, schema details, mapping rationale,
        and raw scope payloads are deliberately excluded.
        """
        empty_counts = {
            "engine_interpretations": 0,
            "engine_computed_interpretations": 0,
            "engine_unavailable_interpretations": 0,
            "engine_insufficient_interpretations": 0,
            "declared_domain_outputs": 0,
            "computed_domain_outputs": 0,
            "source_metric_records": 0,
            "source_metric_eligible_supporting": 0,
            "source_metric_unmapped_candidates": 0,
            "source_metric_mapped_but_excluded": 0,
            "source_metric_mapping_incomplete": 0,
            "source_metric_not_applicable": 0,
            "source_metric_disclosed_eligible_values": 0,
            "unclassified_interpretations": 0,
        }
        if not isinstance(raw, Mapping):
            return {
                "schema_version": None,
                "status": "NOT_MATERIALIZED",
                "counts": empty_counts,
                "source_submitted_observations": [],
                "returned_source_observation_count": 0,
                "source_observations_truncated": False,
            }

        raw_counts = raw.get("counts")
        counts = dict(empty_counts)
        if isinstance(raw_counts, Mapping):
            for key in empty_counts:
                value = raw_counts.get(key)
                if isinstance(value, bool):
                    continue
                try:
                    number = int(value) if value is not None else None
                except (TypeError, ValueError, OverflowError):
                    number = None
                if number is not None and number >= 0:
                    counts[key] = number

        raw_rows = raw.get("source_submitted_observations")
        if not isinstance(raw_rows, (list, tuple)):
            raw_rows = ()

        public_rows: list[dict[str, Any]] = []
        max_rows = 250
        for item in raw_rows:
            if not isinstance(item, Mapping):
                continue
            provenance = str(item.get("provenance_type") or "").strip().upper()
            state = str(item.get("state") or "").strip().upper()
            disposition = str(item.get("claim_disposition") or "").strip().upper()
            # Defence in depth: only the exact CIL-produced public-safe category
            # is allowed through. Never promote candidates or excluded records.
            if provenance != "SOURCE_SUBMITTED" or state != "SOURCE_REPORTED":
                continue
            if disposition != "ELIGIBLE_SUPPORTING":
                continue
            if "value" not in item:
                continue

            title = item.get("title") or item.get("metric") or "Source-reported metric"
            metric = item.get("metric") or item.get("title") or "source_metric"
            source = item.get("source")
            verification_state = item.get("verification_state")
            if not isinstance(verification_state, str) or not verification_state.strip():
                verified = item.get("independently_verified")
                verification_state = (
                    "INDEPENDENTLY_VERIFIED" if verified is True
                    else "NOT_INDEPENDENTLY_VERIFIED" if verified is False
                    else "NOT_ESTABLISHED"
                )

            period = item.get("measurement_period")
            public_period = None
            if isinstance(period, Mapping):
                period_value = {
                    "start": period.get("start"),
                    "end": period.get("end"),
                    "semantics": period.get("semantics"),
                }
                if any(value not in (None, "") for value in period_value.values()):
                    public_period = period_value

            limitations = item.get("limitations")
            if not isinstance(limitations, (list, tuple)):
                limitations = []
            safe_limitations = [
                str(value)[:500]
                for value in limitations[:10]
                if isinstance(value, str) and value.strip()
            ]

            public_source = str(source)[:160] if isinstance(source, str) and source.strip() and not re.fullmatch(r"[0-9a-fA-F-]{24,}", source.strip()) and not any(token in source.strip().lower() for token in ("connection", "credential", "adapter_id", "source_system_id")) else "External source via IEC"
            public_unit = str(item.get("unit"))[:80] if item.get("unit") is not None else None
            environment = cls._public_source_environment(
                item.get("source_environment") or item.get("environment")
            )
            synthetic_reference_data = any(
                "SYNTHETIC" in limitation.upper()
                for limitation in safe_limitations
            )
            row = {
                "metric": str(metric)[:160],
                "title": str(title)[:200],
                "state": "SOURCE_REPORTED",
                "value": cls._safe_json(item.get("value")),
                "unit": public_unit,
                "owner_system": "IEC",
                "provenance_type": "SOURCE_SUBMITTED",
                "source": public_source,
                "series_key": cls._public_source_series_key(
                    item,
                    metric=str(metric),
                    source=public_source,
                    unit=public_unit,
                ),
                "environment_classification": environment,
                "synthetic_reference_data": synthetic_reference_data,
                "measurement_period": public_period,
                "methodology": str(item.get("methodology"))[:300] if item.get("methodology") is not None else None,
                "methodology_version": str(item.get("methodology_version"))[:100] if item.get("methodology_version") is not None else None,
                "independently_verified": item.get("independently_verified") if isinstance(item.get("independently_verified"), bool) else None,
                "verification_state": verification_state[:100],
                "limitations": safe_limitations,
            }
            public_rows.append(row)
            if len(public_rows) >= max_rows:
                break

        available_count = sum(
            1 for item in raw_rows
            if isinstance(item, Mapping)
            and str(item.get("provenance_type") or "").strip().upper() == "SOURCE_SUBMITTED"
            and str(item.get("state") or "").strip().upper() == "SOURCE_REPORTED"
            and str(item.get("claim_disposition") or "").strip().upper() == "ELIGIBLE_SUPPORTING"
            and "value" in item
        )
        counts["source_metric_disclosed_eligible_values"] = max(
            counts["source_metric_disclosed_eligible_values"], available_count
        )

        return {
            "schema_version": str(raw.get("schema_version") or "CIL_ANALYTICS_INTELLIGENCE_V1"),
            "status": "MATERIALIZED" if public_rows or any(counts.values()) else "MATERIALIZED_WITHOUT_DISCLOSED_SOURCE_VALUES",
            "counts": counts,
            "source_submitted_observations": public_rows,
            "returned_source_observation_count": len(public_rows),
            "source_observations_truncated": available_count > len(public_rows),
        }

    @classmethod
    def _public_claim_intelligence(
        cls,
        snapshot: ClaimStateSnapshot,
    ) -> dict[str, Any]:
        """Expose the bounded, public-safe CIL projection from the locked snapshot."""
        raw = cls._read(snapshot, "claim_intelligence", default={})
        if not isinstance(raw, Mapping) or not raw:
            return {
                "status": "NOT_MATERIALIZED",
                "claim_type": None,
                "confidence": None,
                "institutional_verdict": None,
                "intelligence_summary": None,
                "decision_dimensions": [],
                "analytical_interpretations": [],
                "findings": [],
                "strengths": [],
                "limitations": [],
                "observed_risks": [],
                "observed_controls": [],
                "recommendations": [],
                "revalidation_implications": [],
                "trust_contribution": {},
                "public_trust_posture": {},
                "analytics_intelligence": cls._public_analytics_intelligence(None),
            }

        safe_keys = (
            "status",
            "claim_intelligence_status",
            "claim_type",
            "profile_version",
            "version",
            "contract_version",
            "confidence",
            "institutional_verdict",
            "intelligence_summary",
            "decision_dimensions",
            "dimensions",
            "analytical_interpretations",
            "findings",
            "strengths",
            "limitations",
            "observed_risks",
            "observed_controls",
            "recommendations",
            "revalidation_implications",
            "trust_contribution",
            "public_trust_posture",
        )
        result: dict[str, Any] = {}
        for key in safe_keys:
            if key in raw:
                result[key] = cls._safe_json(raw.get(key))

        dimensions = result.get("decision_dimensions")
        if dimensions is None:
            dimensions = result.get("dimensions", [])
        result["decision_dimensions"] = cls._safe_json(dimensions or [])
        result.pop("dimensions", None)

        result.setdefault("status", raw.get("claim_intelligence_status") or raw.get("status") or "MATERIALIZED")
        result.setdefault("claim_type", raw.get("claim_type"))
        result.setdefault("confidence", raw.get("confidence"))
        result.setdefault("institutional_verdict", raw.get("institutional_verdict"))
        result.setdefault("intelligence_summary", raw.get("intelligence_summary"))
        result["analytics_intelligence"] = cls._public_analytics_intelligence(
            raw.get("analytics_intelligence")
        )
        return result

    @classmethod
    def _public_relationships(
        cls,
        snapshot: ClaimStateSnapshot,
    ) -> dict[str, Any]:
        """Expose the canonical institutional relationship projection without internal actor data."""
        relationship_state = cls._read(snapshot, "relationships")
        if relationship_state is None:
            return {
                "materialization_status": "NOT_MATERIALIZED",
                "supports": [],
                "consumed_by": [],
                "depends_on": [],
                "source_nodes": [],
                "processing_nodes": [],
                "institutional_consumers": [],
                "relationship_edges": [],
                "relationship_summary": None,
                "verification_certificate": None,
                "intelligence_version": None,
            }

        def values(name: str) -> list[Any]:
            value = cls._read(relationship_state, name, default=())
            if isinstance(value, Mapping):
                return cls._safe_json(value)
            if isinstance(value, (list, tuple, set)):
                return cls._safe_json(list(value))
            return [] if value in (None, "") else [cls._safe_json(value)]

        return {
            "materialization_status": cls._read(
                relationship_state, "materialization_status", default="MATERIALIZED"
            ),
            "supports": values("supports"),
            "consumed_by": values("consumed_by"),
            "depends_on": values("depends_on"),
            "source_nodes": values("source_nodes"),
            "processing_nodes": values("processing_nodes"),
            "institutional_consumers": values("institutional_consumers"),
            "relationship_edges": values("relationship_edges"),
            "relationship_summary": cls._read(relationship_state, "relationship_summary"),
            "verification_certificate": cls._read(relationship_state, "verification_certificate"),
            "intelligence_version": cls._read(relationship_state, "intelligence_version"),
        }

    @classmethod
    def _visualization_descriptor(
        cls,
        key: str,
        value: Any,
        metadata: Mapping[str, Any],
    ) -> dict[str, Any] | None:
        """Project explicit visualization semantics without calculating analytical values."""
        supplied = cls._read(metadata, "visualization", default=None)
        if isinstance(supplied, Mapping) and supplied.get("kind"):
            return cls._safe_json(supplied)

        normalized = str(key).strip().lower().replace("-", "_").replace(" ", "_")
        mapping = {
            "equity_curve": "TIME_SERIES",
            "equity_return_series": "RETURN_SERIES",
            "periodic_returns": "RETURN_SERIES",
            "pnl_distribution": "DISTRIBUTION",
            "p_and_l_distribution": "DISTRIBUTION",
            "fill_distribution": "DISTRIBUTION",
            "symbol_performance": "CATEGORY_VALUE",
            "symbol_attribution": "CATEGORY_VALUE",
            "strategy_performance": "CATEGORY_VALUE",
            "strategy_attribution": "CATEGORY_VALUE",
            "currency_by_symbol": "CATEGORY_VALUE",
            "currency_by_strategy": "CATEGORY_VALUE",
            "evidence_coverage": "COVERAGE_SERIES",
            "coverage_ratio": "COVERAGE_SERIES",
            "required_coverage_ratio": "COVERAGE_SERIES",
        }
        kind = mapping.get(normalized)
        if not kind:
            return None
        return {
            "kind": kind,
            "x_field": cls._read(metadata, "x_field"),
            "y_field": cls._read(metadata, "y_field"),
            "label_field": cls._read(metadata, "label_field"),
            "value_field": cls._read(metadata, "value_field"),
            "unit": cls._read(metadata, "unit"),
            "display_unit": cls._read(metadata, "display_unit"),
            "currency": cls._read(metadata, "currency"),
            "source_system": cls._read(metadata, "source_system") or cls._read(metadata, "source"),
        }

    @classmethod
    def _claim_outputs_payload(
        cls,
        *,
        claim: CanonicalClaim,
        snapshot: ClaimStateSnapshot,
    ) -> dict[str, Any]:
        claim_type = cls._claim_type_value(claim)
        profile_outputs = cls._primary_outputs(claim)
        declared = tuple(
            dict.fromkeys(
                str(value).strip().lower()
                for value in profile_outputs
                if str(value).strip()
            )
        )

        # Claim-specific DAS ownership is authoritative when a canonical
        # claim-type allowlist exists. Some claim-facing domains (notably Trust
        # Intelligence) are synthesized by their own claim engine and therefore
        # intentionally have no generic DAS allowlist. In that case the exact
        # materialized claim-version analytics maps are the authoritative output
        # surface. Never substitute a workspace/global analytics catalog.
        das_allowlist = cls._das_allowlist(claim_type)
        normalized_allowlist = {
            str(key).strip().lower(): key
            for key in das_allowlist
            if str(key).strip()
        }
        declared_das_keys = {
            normalized_allowlist[value]
            for value in declared
            if value in normalized_allowlist
        }

        # These are bounded, explicitly materialized DAS account-context
        # observations. They are part of the public Account & Operating
        # Environment disclosure even when the generic claim-output allowlist
        # is narrower.
        public_account_context_keys = {
            "accounts",
            "account_scope",
            "account_operating_state",
        }

        analytics = cls._read(snapshot, "analytics")
        domain_outputs = cls._read(analytics, "domain_outputs", default={})
        domain_states = cls._read(
            analytics,
            "domain_output_states",
            default={},
        )
        domain_metadata = cls._read(
            analytics,
            "domain_output_metadata",
            default={},
        )

        materialized_keys: set[str] = set()
        for candidate in (domain_outputs, domain_states, domain_metadata):
            if isinstance(candidate, Mapping):
                materialized_keys.update(
                    str(key).strip()
                    for key in candidate.keys()
                    if str(key).strip()
                )

        if das_allowlist:
            # Generic DAS outputs remain constrained to their canonical contract,
            # while the bounded account-context outputs are also publicly
            # projected for the Account & Operating Environment section.
            das_keys = set(das_allowlist) | public_account_context_keys
            selection_basis = "claim-type DAS output contract + account context"
        else:
            # Claim-facing analytics such as Trust Intelligence have no generic
            # DAS allowlist. Their exact claim/version materialized outputs remain
            # authoritative, supplemented only by the bounded account context.
            das_keys = set(materialized_keys) | public_account_context_keys
            selection_basis = (
                "claim-version materialized analytics + account context"
                if das_keys
                else "canonical claim output profile"
            )

        computed: list[dict[str, Any]] = []
        unavailable: list[dict[str, Any]] = []
        insufficient: list[dict[str, Any]] = []
        not_applicable: list[dict[str, Any]] = []
        seen: set[str] = set()

        normalized_key_map = {
            str(raw_key).strip().lower(): raw_key
            for raw_key in das_keys
        }

        if isinstance(domain_outputs, Mapping):
            # AnalyticsState stores the canonical metric value directly in
            # domain_outputs[key]. Its state and metadata live in the sibling
            # domain_output_states/domain_output_metadata maps. The public
            # verification projection must therefore read those structures in
            # exactly the same way as the internal Claim View.
            for raw_key, raw_value in domain_outputs.items():
                key = str(raw_key).strip()
                canonical_key = normalized_key_map.get(key.lower())
                if canonical_key is None:
                    continue

                canonical_key_text = str(canonical_key)
                key_norm = canonical_key_text.lower()
                raw_state = None
                if isinstance(domain_states, Mapping):
                    raw_state = domain_states.get(raw_key)
                    if raw_state is None:
                        raw_state = domain_states.get(key)
                    if raw_state is None:
                        raw_state = domain_states.get(canonical_key)
                state = cls._state_value(raw_state)

                metadata = None
                if isinstance(domain_metadata, Mapping):
                    metadata = domain_metadata.get(raw_key)
                    if metadata is None:
                        metadata = domain_metadata.get(key)
                    if metadata is None:
                        metadata = domain_metadata.get(canonical_key)
                metadata = metadata if isinstance(metadata, Mapping) else {}

                value = cls._safe_json(raw_value)
                label = str(
                    cls._read(metadata, "label")
                    or canonical_key_text.replace("_", " ").title()
                ).strip()
                source_system = str(
                    cls._read(metadata, "source")
                    or cls._read(metadata, "source_system")
                    or "DAS"
                ).strip() or "DAS"
                measurement = {
                    "unit": cls._read(metadata, "unit"),
                    "display_unit": cls._read(metadata, "display_unit"),
                    "currency": cls._read(metadata, "currency"),
                    "currency_source": cls._read(metadata, "currency_source"),
                }
                measurement = (
                    measurement
                    if any(item is not None for item in measurement.values())
                    else None
                )

                if state == "COMPUTED" and value is not None:
                    computed.append(
                        {
                            "key": canonical_key_text,
                            "label": label,
                            "value": value,
                            "source_system": source_system,
                            "domain": cls._read(metadata, "domain", default=""),
                            "methodology": cls._read(metadata, "methodology", default=""),
                            "required_inputs": cls._safe_json(
                                cls._read(metadata, "required_inputs", default=())
                            ),
                            "source_evidence": cls._safe_json(
                                cls._read(metadata, "source_evidence", default=())
                            ),
                            "measurement": measurement,
                            "visualization": cls._visualization_descriptor(
                                canonical_key_text,
                                value,
                                metadata,
                            ),
                        }
                    )
                    seen.add(key_norm)
                elif state == "NOT_APPLICABLE":
                    not_applicable.append(
                        {
                            "key": canonical_key_text,
                            "label": label,
                            "source_system": source_system,
                            "state": state,
                        }
                    )
                elif state == "INSUFFICIENT":
                    insufficient.append(
                        {
                            "key": canonical_key_text,
                            "label": label,
                            "source_system": source_system,
                            "state": state,
                            "reason": cls._safe_json(
                                cls._read(metadata, "reason", default=())
                            ),
                        }
                    )
                elif state == "UNAVAILABLE":
                    unavailable.append(
                        {
                            "key": canonical_key_text,
                            "label": label,
                            "source_system": source_system,
                            "state": state,
                            "reason": cls._safe_json(
                                cls._read(metadata, "reason", default=())
                                or cls._read(metadata, "limitations", default=())
                            ),
                        }
                    )

        # Trust Intelligence is a claim-facing canonical synthesis domain rather
        # than a generic DAS allowlist. Its elite analytical read model is already
        # persisted in the canonical AnalyticsState metadata by Claim Materialization.
        # The public verification adapter must expose those exact persisted outputs
        # so the verification UI can render the same graphs as the internal Claim
        # View. It must not recalculate trust state or construct a second analytics
        # engine here.
        if claim_type == "TRUST_INTELLIGENCE":
            trust_intelligence_elite = None
            if isinstance(domain_metadata, Mapping):
                candidate_elite = domain_metadata.get(
                    "trust_intelligence_elite"
                )
                if isinstance(candidate_elite, Mapping):
                    trust_intelligence_elite = candidate_elite

            if isinstance(trust_intelligence_elite, Mapping):
                def append_ti_output(
                    *,
                    key: str,
                    label: str,
                    value: Any,
                    visualization: Mapping[str, Any],
                    measurement: Mapping[str, Any] | None = None,
                    domain: str = "TRUST_INTELLIGENCE",
                    methodology: str = (
                        "canonical Trust Intelligence elite analytical read model"
                    ),
                    source_evidence: tuple[str, ...] = (
                        "trust_intelligence_elite",
                    ),
                ) -> None:
                    normalized = str(key).strip().lower()
                    if not normalized or normalized in seen:
                        return
                    if value is None:
                        return

                    safe_value = cls._safe_json(value)
                    if safe_value in (None, "", [], {}):
                        return

                    computed.append(
                        {
                            "key": str(key),
                            "label": str(label),
                            "value": safe_value,
                            "source_system": "TRUST_INTELLIGENCE",
                            "domain": domain,
                            "methodology": methodology,
                            "required_inputs": [],
                            "source_evidence": list(source_evidence),
                            "measurement": (
                                cls._safe_json(dict(measurement))
                                if isinstance(measurement, Mapping)
                                else None
                            ),
                            "visualization": cls._safe_json(
                                dict(visualization)
                            ),
                        }
                    )
                    seen.add(normalized)

                summary = cls._read(
                    trust_intelligence_elite,
                    "summary",
                    default={},
                )
                summary = summary if isinstance(summary, Mapping) else {}

                category_specs = (
                    (
                        "trust_intelligence_pillar_state_profile",
                        "Trust Intelligence pillar state profile",
                        {
                            "CURRENT": cls._read(summary, "current_pillars", 0) or 0,
                            "STALE": cls._read(summary, "stale_pillars", 0) or 0,
                            "MISSING": cls._read(summary, "missing_pillars", 0) or 0,
                        },
                    ),
                    (
                        "trust_intelligence_snapshot_state_distribution",
                        "Trust Intelligence snapshot state distribution",
                        cls._read(
                            trust_intelligence_elite,
                            "snapshot_state_distribution",
                            default={},
                        ),
                    ),
                    (
                        "trust_intelligence_verification_distribution",
                        "Trust Intelligence verification band distribution",
                        cls._read(
                            trust_intelligence_elite,
                            "verification_band_distribution",
                            default={},
                        ),
                    ),
                    (
                        "trust_intelligence_verification_state_distribution",
                        "Trust Intelligence verification state distribution",
                        cls._read(
                            trust_intelligence_elite,
                            "verification_state_distribution",
                            default={},
                        ),
                    ),
                    (
                        "trust_intelligence_dependency_health_profile",
                        "Trust Intelligence dependency health profile",
                        cls._read(
                            trust_intelligence_elite,
                            "dependency_health_distribution",
                            default={},
                        ),
                    ),
                    (
                        "trust_intelligence_lifecycle_distribution",
                        "Trust Intelligence lifecycle distribution",
                        cls._read(
                            trust_intelligence_elite,
                            "lifecycle_distribution",
                            default={},
                        ),
                    ),
                    (
                        "trust_intelligence_analytics_materialization_profile",
                        "Trust Intelligence analytics materialization profile",
                        cls._read(
                            trust_intelligence_elite,
                            "analytics_materialization_distribution",
                            default={},
                        ),
                    ),
                )

                for key, label, raw_record in category_specs:
                    if not isinstance(raw_record, Mapping):
                        continue
                    entries = []
                    for item_label, raw_value in raw_record.items():
                        try:
                            numeric_value = float(raw_value)
                        except (TypeError, ValueError):
                            continue
                        if not isinstance(numeric_value, (int, float)):
                            continue
                        if not math.isfinite(numeric_value):
                            continue
                        entries.append(
                            {
                                "label": str(item_label),
                                "value": numeric_value,
                            }
                        )
                    if not entries:
                        continue
                    append_ti_output(
                        key=key,
                        label=label,
                        value=entries,
                        visualization={
                            "kind": "CATEGORY_VALUE",
                            "label_field": "label",
                            "value_field": "value",
                            "unit": "COUNT",
                            "display_unit": "count",
                            "source_system": "TRUST_INTELLIGENCE",
                        },
                        measurement={
                            "unit": "COUNT",
                            "display_unit": "count",
                        },
                    )

                revalidation_scope = cls._read(
                    trust_intelligence_elite,
                    "revalidation_scope",
                    default={},
                )
                if isinstance(revalidation_scope, Mapping):
                    append_ti_output(
                        key="trust_intelligence_revalidation_scope_profile",
                        label="Trust Intelligence revalidation scope",
                        value=[
                            {
                                "label": "Affected pillars",
                                "value": float(
                                    cls._read(
                                        revalidation_scope,
                                        "affected_pillars",
                                        0,
                                    )
                                    or 0
                                ),
                            },
                            {
                                "label": "Total pillars",
                                "value": float(
                                    cls._read(
                                        revalidation_scope,
                                        "total_pillars",
                                        0,
                                    )
                                    or 0
                                ),
                            },
                            {
                                "label": "Revalidation required",
                                "value": 1.0
                                if bool(
                                    cls._read(
                                        revalidation_scope,
                                        "revalidation_required",
                                        False,
                                    )
                                )
                                else 0.0,
                            },
                        ],
                        visualization={
                            "kind": "CATEGORY_VALUE",
                            "label_field": "label",
                            "value_field": "value",
                            "unit": "COUNT",
                            "display_unit": "count",
                            "source_system": "TRUST_INTELLIGENCE",
                        },
                        measurement={
                            "unit": "COUNT",
                            "display_unit": "count",
                        },
                    )

                dependency_graph = cls._read(
                    trust_intelligence_elite,
                    "dependency_graph",
                    default=None,
                )
                if (
                    isinstance(dependency_graph, Mapping)
                    and isinstance(
                        cls._read(dependency_graph, "edges", default=None),
                        (list, tuple),
                    )
                ):
                    if cls._read(dependency_graph, "edges", default=()):
                        append_ti_output(
                            key="trust_intelligence_dependency_graph",
                            label="Trust Intelligence dependency graph",
                            value=dependency_graph,
                            visualization={
                                "kind": "RELATIONSHIP_GRAPH",
                                "source_system": "TRUST_INTELLIGENCE",
                            },
                        )

                revalidation_graph = cls._read(
                    trust_intelligence_elite,
                    "revalidation_graph",
                    default=None,
                )
                if (
                    isinstance(revalidation_graph, Mapping)
                    and cls._read(revalidation_graph, "edges", default=())
                ):
                    append_ti_output(
                        key="trust_intelligence_revalidation_graph",
                        label="Trust Intelligence revalidation graph",
                        value=revalidation_graph,
                        visualization={
                            "kind": "RELATIONSHIP_GRAPH",
                            "source_system": "TRUST_INTELLIGENCE",
                        },
                    )

                timeline_specs = (
                    (
                        "current_trust_state_timeline",
                        "trust_intelligence_current_trust_state_timeline",
                        "Current Trust State timeline",
                    ),
                    (
                        "historical_trust_state_timeline",
                        "trust_intelligence_historical_trust_state_timeline",
                        "Historical Trust State timeline",
                    ),
                    (
                        "trust_trend_timeline",
                        "trust_intelligence_trust_trend_timeline",
                        "Trust Trend timeline",
                    ),
                )

                for elite_key, public_key, label in timeline_specs:
                    timeline = cls._read(
                        trust_intelligence_elite,
                        elite_key,
                        default=(),
                    )
                    if not isinstance(timeline, (list, tuple)) or not timeline:
                        continue
                    append_ti_output(
                        key=public_key,
                        label=label,
                        value=timeline,
                        visualization={
                            "kind": "STATE_TIMELINE",
                            "x_field": "timestamp",
                            "value_field": "state",
                            "source_system": "TRUST_INTELLIGENCE",
                        },
                    )

                # Preserve the bounded canonical TI pillar register as a public
                # structured analytical output. The frontend may use this data for
                # drill-down/context even when a corresponding graph is not
                # rendered.
                pillars = cls._read(
                    trust_intelligence_elite,
                    "pillars",
                    default=(),
                )
                if isinstance(pillars, (list, tuple)) and pillars:
                    append_ti_output(
                        key="trust_intelligence_pillar_register",
                        label="Trust Intelligence pillar register",
                        value=pillars,
                        visualization={
                            "kind": "CATEGORY_VALUE",
                            "label_field": "claim_type",
                            "value_field": "snapshot_state",
                            "source_system": "TRUST_INTELLIGENCE",
                        },
                        methodology=(
                            "canonical Trust Intelligence pillar register "
                            "preserved from the locked claim snapshot"
                        ),
                    )

        performance_obj = cls._read(snapshot, "performance")
        performance = cls._performance_values(performance_obj)
        performance_measurements = cls._performance_measurement_metadata(performance_obj)

        # TPS is publicly projected for Trading claims by default. For other
        # claim types, only an explicitly declared primary output can surface.
        if claim_type == "TRADING":
            performance_keys = set(performance)
        else:
            performance_keys = {
                key
                for key in performance
                if key.lower() in declared
            }

        for key in performance_keys:
            if key.lower() in seen:
                continue
            value = performance.get(key)
            if value is None:
                continue
            computed.append(
                {
                    "key": key,
                    "label": key.replace("_", " ").title(),
                    "value": value,
                    "source_system": "TPS",
                    "domain": "TRADING_PERFORMANCE",
                    "methodology": "",
                    "required_inputs": [],
                    "source_evidence": [],
                    "measurement": performance_measurements.get(
                        str(key).strip().lower().replace("-", "_").replace(" ", "_")
                    ),
                    "visualization": cls._visualization_descriptor(
                        str(key),
                        value,
                        performance_measurements.get(
                            str(key).strip().lower().replace("-", "_").replace(" ", "_")
                        ) or {},
                    ),
                }
            )

        computed.sort(key=lambda item: (str(item["source_system"]), str(item["key"])))

        selected_keys = {str(key).lower() for key in das_keys}
        selected_keys.update(key.lower() for key in performance_keys)
        if claim_type == "TRUST_INTELLIGENCE":
            selected_keys.update(
                str(item.get("key", "")).strip().lower()
                for item in computed
                if str(item.get("source_system", "")).strip().upper()
                == "TRUST_INTELLIGENCE"
                and str(item.get("key", "")).strip()
            )

        computed_count = len(computed)
        declared_count = len(selected_keys)
        coverage = (
            computed_count / declared_count
            if declared_count > 0
            else None
        )

        return {
            "claim_type": claim_type,
            "contract_version": "1.0",
            "scope": "CLAIM_VERSION",
            "selection_basis": selection_basis,
            "computed": computed,
            "computed_count": computed_count,
            "declared_count": declared_count,
            "analytical_coverage_ratio": coverage,
            "unavailable": unavailable,
            "unavailable_count": len(unavailable),
            "insufficient": insufficient,
            "insufficient_count": len(insufficient),
            "not_applicable": not_applicable,
            "not_applicable_count": len(not_applicable),
            "sources": sorted(
                {
                    str(item["source_system"])
                    for item in computed
                }
                | {
                    str(item["source_system"])
                    for item in unavailable
                }
                | {
                    str(item["source_system"])
                    for item in insufficient
                }
                | {
                    str(item["source_system"])
                    for item in not_applicable
                }
            ),
            "analytics_version": cls._read(
                analytics,
                "analytics_version",
            ),
            "performance_version": cls._read(
                performance_obj,
                "version",
            ),
            "registry_snapshot_id": cls._read(
                analytics,
                "registry_snapshot_id",
            ),
            "measurement_metadata": performance_measurements,
            "account_context_keys": sorted(public_account_context_keys),
        }

    @classmethod
    def _claim_payload(
        cls,
        claim: CanonicalClaim,
        *,
        authoring_contract: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        specification = claim.specification
        identity = specification.identity

        submitted_question = cls._extract_submitted_question(
            authoring_contract
        )

        payload: dict[str, Any] = {
            "claim_id": identity.claim_id,
            "claim_type": getattr(
                specification.claim_type,
                "value",
                specification.claim_type,
            ),
            "name": specification.name,
            "institutional_question": specification.institutional_question,
            "purpose": specification.purpose,
            "version": identity.version_number,
            "root_claim_id": identity.root_claim_id,
            "parent_claim_id": identity.parent_claim_id,
            "claim_hash": claim.lineage.claim_hash,
        }

        # The public projection exposes the user-authored claim-form question
        # separately from the canonical TTL institutional question. It does not
        # expose the full authoring contract.
        if submitted_question is not None:
            payload["submitted_question"] = submitted_question

        return payload

    @staticmethod
    def _extract_submitted_question(
        authoring_contract: Mapping[str, Any] | None,
    ) -> str | None:
        """Return the persisted claim-form question without exposing the full contract."""
        if not isinstance(authoring_contract, Mapping):
            return None

        # The internal Claim View stores the user-authored claim question under
        # authoring_contract.institutional_question. Keep this source canonical
        # rather than guessing from unrelated fields.
        value = authoring_contract.get("institutional_question")
        if isinstance(value, str):
            normalized = value.strip()
            return normalized or None

        # Controlled compatibility for earlier authoring payloads, without
        # fabricating a question from unrelated metadata.
        for key in (
            "submitted_question",
            "user_question",
            "authored_question",
            "authoring_question",
            "claim_specific_question",
        ):
            value = authoring_contract.get(key)
            if isinstance(value, str):
                normalized = value.strip()
                if normalized:
                    return normalized

        return None

    @staticmethod
    def _lifecycle_payload(claim: CanonicalClaim) -> dict[str, Any]:
        lifecycle = claim.lifecycle
        return {
            "status": getattr(lifecycle.lifecycle, "value", lifecycle.lifecycle),
            "visibility": getattr(lifecycle.visibility, "value", lifecycle.visibility),
            "verified_at": claim.verified_at,
            "published_at": claim.published_at,
            "locked_at": claim.locked_at,
        }


__all__ = [
    "PublicClaimVerificationService",
    "PublicVerificationNotFound",
    "PublicVerificationUnavailable",
    "PublicVerificationRecord",
]
