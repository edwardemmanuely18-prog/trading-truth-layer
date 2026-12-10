from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4
from typing import Any

from .models import (
    CanonicalEvidenceItem,
    CanonicalEvidencePackage,
    EvidenceClass,
    ParsedReport,
    ReportArtifact,
    ReportDefinition,
    ReportRequest,
)
from .provider import ProviderReportingAdapter


class ReportMapper:
    """Maps parsed provider reports into the shared canonical evidence vocabulary."""

    def map(
        self,
        *,
        request: ReportRequest,
        artifact: ReportArtifact,
        parsed: ParsedReport,
        definition: ReportDefinition,
        adapter: ProviderReportingAdapter,
    ) -> CanonicalEvidencePackage:
        mapping = adapter.report_evidence_map(
            definition.report_id
        )
        evidence: list[CanonicalEvidenceItem] = []

        evidence_classes = definition.evidence_classes or (
            EvidenceClass.PROVIDER_SOURCE,
        )
        evidence_class = evidence_classes[0]
        artifact_source_authority = str(
            artifact.metadata.get(
                "source_authority",
                definition.source_authority,
            )
        )

        for row_index, row in enumerate(parsed.rows):
            normalized_row = dict(row or {})
            evidence_types = self._classify_row(
                row=normalized_row,
                definition=definition,
                mapping=mapping,
            )

            row_evidence_class = self._coerce_evidence_class(
                normalized_row.pop("_evidence_class", None),
                evidence_class,
            )

            # Provider-generated reports frequently carry the account identity
            # inside the artifact rows rather than in the upload envelope. Preserve
            # that identity at the canonical-item boundary so the UEA transport can
            # derive provider references without consulting the Desktop Engine.
            provider_account_id = (
                artifact.provider_account_id
                or _first_non_empty(
                    normalized_row.get("provider_account_id"),
                    normalized_row.get("account_id"),
                    normalized_row.get("login"),
                    normalized_row.get("account_number"),
                    parsed.metadata.get("provider_account_id"),
                    parsed.metadata.get("account_id"),
                    parsed.metadata.get("account_login"),
                )
            )

            for evidence_type in evidence_types:
                source_ts = self._extract_timestamp(
                    normalized_row
                )

                source_record = {
                    "row_index": row_index,
                    **normalized_row,
                }

                evidence.append(
                    CanonicalEvidenceItem(
                        evidence_id=str(uuid4()),
                        evidence_type=evidence_type,
                        evidence_class=row_evidence_class,
                        provider_id=artifact.provider_id,
                        provider_account_id=provider_account_id,
                        report_id=artifact.report_id,
                        source_record=source_record,
                        normalized=normalized_row,
                        source_authority=artifact_source_authority,
                        source_timestamp=source_ts,
                        artifact_id=artifact.artifact_id,
                        artifact_hash=artifact.sha256,
                    )
                )

        return CanonicalEvidencePackage(
            package_id=str(uuid4()),
            workspace_id=request.workspace_id,
            connection_id=request.connection_id,
            provider_id=artifact.provider_id,
            report_id=artifact.report_id,
            artifact_id=artifact.artifact_id,
            acquisition_method=artifact.acquisition_method,
            evidence=evidence,
            metadata={
                **{k: v for k, v in parsed.metadata.items() if k not in {"filename"}},
                "source_artifact_hash": artifact.sha256,
                "row_count": len(parsed.rows),
                "provider_name": adapter.provider_name,
                "provider_platform": artifact.provider_id,
                "provider_account_id": _first_non_empty(
                    artifact.provider_account_id,
                    parsed.metadata.get("provider_account_id"),
                    parsed.metadata.get("account_id"),
                    parsed.metadata.get("account_login"),
                ),
                "account_id": _first_non_empty(
                    artifact.provider_account_id,
                    parsed.metadata.get("provider_account_id"),
                    parsed.metadata.get("account_id"),
                    parsed.metadata.get("account_login"),
                ),
                "source_engine": "PROVIDER_REPORTING_ENGINE",
                "evidence_class": _enum_value(evidence_class),
                "source_authority": artifact_source_authority,
                "provider_generated_artifact": bool(
                    artifact.metadata.get(
                        "provider_generated_artifact",
                        False,
                    )
                ),
            },
        )

    @classmethod
    def _classify_row(
        cls,
        *,
        row: dict[str, Any],
        definition: ReportDefinition,
        mapping: dict[str, tuple[str, ...]],
    ) -> tuple[str, ...]:
        explicit_type = cls._explicit_row_type(row)
        if explicit_type:
            candidate = tuple(
                value.strip().upper()
                for value in (
                    mapping.get(explicit_type.lower(), ())
                    or (explicit_type,)
                )
                if str(value).strip()
            )
            if candidate:
                return tuple(dict.fromkeys(candidate))

        if not mapping:
            return tuple(definition.evidence_types)

        # Prefer structural fields over arbitrary value substring matches.
        structural_values: list[str] = []
        for key in (
            "record_type",
            "evidence_type",
            "category",
            "kind",
            "section",
            "type",
            "event_type",
            "source_type",
            "record_kind",
        ):
            value = row.get(key)
            if value not in (None, ""):
                structural_values.append(str(value).lower())

        structural_haystack = " ".join(structural_values)
        if structural_haystack:
            for token, evidence_types in mapping.items():
                if token.lower() in structural_haystack:
                    return tuple(dict.fromkeys(evidence_types))

        haystack = " ".join(
            f"{key} {value}".lower()
            for key, value in row.items()
        )

        matches: list[str] = []
        for token, evidence_types in mapping.items():
            if token.lower() in haystack:
                matches.extend(evidence_types)

        return tuple(
            dict.fromkeys(
                matches or definition.evidence_types
            )
        )

    @staticmethod
    def _explicit_row_type(row: dict[str, Any]) -> str | None:
        for key in (
            "evidence_type",
            "record_type",
            "record_kind",
            "source_type",
            "event_type",
            "category",
            "kind",
            "section",
        ):
            value = row.get(key)
            if value not in (None, ""):
                return str(value).strip()
        return None

    @staticmethod
    def _coerce_evidence_class(value: Any, fallback: EvidenceClass) -> EvidenceClass:
        if isinstance(value, EvidenceClass):
            return value
        if value is None:
            return fallback
        text = getattr(value, "value", value)
        try:
            return EvidenceClass(str(text).upper())
        except ValueError:
            return fallback

    @staticmethod
    def _extract_timestamp(
        row: dict[str, Any],
    ) -> datetime | None:
        preferred_keys = (
            "timestamp",
            "datetime",
            "date_time",
            "time",
            "date",
            "created_at",
            "updated_at",
            "modified_at",
            "order_time",
            "execution_time",
            "execution_timestamp",
            "deal_time",
            "deal_timestamp",
            "trade_time",
            "execution_time",
            "executed_at",
            "open_time",
            "close_time",
            "opened_at",
            "closed_at",
            "observed_at",
        )

        for key in preferred_keys:
            if key not in row:
                continue
            parsed = _parse_timestamp(row.get(key))
            if parsed is not None:
                return parsed

        for key, value in row.items():
            if value is None:
                continue
            if not any(
                token in str(key).lower()
                for token in (
                    "time",
                    "date",
                    "timestamp",
                    "datetime",
                )
            ):
                continue
            parsed = _parse_timestamp(value)
            if parsed is not None:
                return parsed

        return None


def _parse_timestamp(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return (
            value.replace(tzinfo=timezone.utc)
            if value.tzinfo is None
            else value
        )
    text = str(value).strip()
    if not text:
        return None

    # Provider APIs may emit Unix epoch seconds or milliseconds. Parse numeric
    # timestamps at the canonical mapping boundary so a provider-native event
    # time survives into CanonicalEvidenceItem.source_timestamp. Values below
    # 1e9 are rejected as epoch time to avoid misclassifying compact dates.
    try:
        numeric = float(text)
    except ValueError:
        numeric = None

    if numeric is not None:
        if abs(numeric) >= 1_000_000_000_000:
            epoch_seconds = numeric / 1000.0
        elif abs(numeric) >= 1_000_000_000:
            epoch_seconds = numeric
        else:
            epoch_seconds = None

        if epoch_seconds is not None:
            try:
                return datetime.fromtimestamp(
                    epoch_seconds,
                    tz=timezone.utc,
                )
            except (OverflowError, OSError, ValueError):
                return None

    try:
        parsed = datetime.fromisoformat(
            text.replace("Z", "+00:00")
        )
    except ValueError:
        return None
    return (
        parsed.replace(tzinfo=timezone.utc)
        if parsed.tzinfo is None
        else parsed
    )


def _enum_value(value: Any) -> Any:
    return getattr(value, "value", value)

def _first_non_empty(*values: Any) -> str | None:
    """Return the first non-empty scalar as a string."""
    for value in values:
        if value is None:
            continue
        text = str(value).strip()
        if text:
            return text
    return None
