"""
Trading Truth Layer (TTL)

Financial Infrastructure Engine

Financial Package -> UEA Raw Evidence Adapter

This module is an integration boundary only.

Responsibilities
----------------
- Consume FinancialSynchronizationBatch / FinancialEvidencePackage output.
- Convert canonical Financial Engine evidence into UEA RawEvidence.
- Preserve provider-native identifiers and payloads.
- Preserve acquisition/provenance metadata.
- Preserve semantic event / observation timestamps.
- Never acquire provider data.
- Never validate, deduplicate, canonicalize or publish evidence.

The Universal Evidence Adapter remains responsible for the canonical
evidence lifecycle after RawEvidence has been produced.
"""

from __future__ import annotations

from dataclasses import asdict
from dataclasses import is_dataclass
from datetime import datetime
from enum import Enum
from typing import Any, Iterable

from app.services.evidence_acquisition.financial_engine.models import (
    FinancialEvidence,
    FinancialEvidencePackage,
    FinancialSynchronizationBatch,
)

from app.services.universal_evidence_adapter.domain.transport.raw_evidence import (
    EvidenceStatus,
    EvidenceTiming,
    EvidenceType,
    InstrumentInformation,
    ProviderIdentifiers,
    RawEvidence,
    TradingInformation,
)

from app.services.universal_evidence_adapter.domain.transport.raw_metadata import (
    BrokerAccountInformation,
    ProviderInformation,
    RawMetadata,
    SynchronizationInformation,
    TransportInformation,
    WorkspaceInformation,
    SynchronizationQuality,
)

from app.services.universal_evidence_adapter.domain.transport.raw_metadata_builder import (
    RawMetadataBuilder,
    raw_metadata_builder,
)
from app.services.universal_evidence_adapter.domain.transport.observation_capture import (
    capture_point_in_time_observation,
)


class FinancialPackageRawEvidenceAdapter:
    """
    Convert Financial Engine canonical evidence into UEA RawEvidence.

    No provider acquisition is performed here.

    Account identity is mandatory for the current UEA transport contract.
    For accountless financial evidence, callers may supply an explicit
    ``account_id`` representing the provider-controlled scope. The adapter
    never invents an account identifier.
    """

    ENGINE_SOURCE = "FINANCIAL_ENGINE"
    ENGINE_METHOD = "financial"
    PROVIDER_PLATFORM = "Financial Infrastructure"

    _TYPE_MAP: dict[str, EvidenceType] = {
        "cash_balance": EvidenceType.BALANCE,
        "cash_transfer": EvidenceType.DEPOSIT,
        "settlement_instruction": EvidenceType.HISTORY,
        "settlement_confirmation": EvidenceType.HISTORY,
        "custody_holding": EvidenceType.COLLATERAL,
        "funding_event": EvidenceType.DEPOSIT,
        "corporate_action": EvidenceType.HISTORY,
        "bank_statement": EvidenceType.HISTORY,
        "letter_of_credit": EvidenceType.CUSTOM,
        "bank_guarantee": EvidenceType.CUSTOM,
        "collateral": EvidenceType.COLLATERAL,
        "margin": EvidenceType.MARGIN,
        "payment": EvidenceType.DEPOSIT,
    }

    def __init__(
        self,
        metadata_builder: RawMetadataBuilder | None = None,
    ) -> None:
        self.metadata_builder = metadata_builder or raw_metadata_builder

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def adapt_batch(
        self,
        batch: FinancialSynchronizationBatch,
        *,
        workspace_id: int | None = None,
        provider_id: str | None = None,
        account_id: str | None = None,
        provider_source_context_id: str | None = None,
    ) -> list[RawEvidence]:
        """
        Adapt every canonical evidence object in a Financial batch.
        """

        if batch is None:
            raise ValueError("Financial synchronization batch is required.")

        result: list[RawEvidence] = []

        for sequence, envelope in enumerate(batch.evidences, start=1):
            result.append(
                self.adapt_evidence(
                    envelope.evidence,
                    workspace_id=workspace_id,
                    provider_id=provider_id,
                    account_id=account_id,
                    synchronization_id=batch.batch_id,
                    synchronization_batch=batch.batch_id,
                    synchronization_sequence=sequence,
                    batch_metadata=batch.metadata,
                    batch_started_at=batch.started_at,
                    provider_source_context_id=provider_source_context_id,
                )
            )

        return result

    def adapt_package(
        self,
        package: FinancialEvidencePackage,
        *,
        provider: str | None = None,
        workspace_id: int | None = None,
        provider_id: str | None = None,
        account_id: str | None = None,
        synchronization_id: str | None = None,
    ) -> list[RawEvidence]:
        """
        Adapt a FinancialEvidencePackage directly.

        This method is useful when a caller has a package before it has been
        wrapped in FinancialSynchronizationBatch.
        """

        if package is None:
            raise ValueError("Financial evidence package is required.")

        evidence_objects = self._package_evidence(package)

        batch_id = synchronization_id or self._identifier()
        provider_value = provider or self._package_provider(package)

        result: list[RawEvidence] = []

        for sequence, evidence in enumerate(evidence_objects, start=1):
            # The package provider is represented by the canonical evidence
            # object whenever available. The explicit provider argument is
            # only a fallback for package-level context.
            if provider_value and not evidence.provider:
                evidence.provider = provider_value  # pragma: no cover

            result.append(
                self.adapt_evidence(
                    evidence,
                    workspace_id=workspace_id,
                    provider_id=provider_id,
                    account_id=account_id,
                    synchronization_id=batch_id,
                    synchronization_batch=batch_id,
                    synchronization_sequence=sequence,
                    batch_metadata=getattr(package, "metadata", None),
                    batch_started_at=None,
                )
            )

        return result

    def adapt_evidence(
        self,
        evidence: FinancialEvidence,
        *,
        workspace_id: int | None = None,
        provider_id: str | None = None,
        provider_source_context_id: str | None = None,
        account_id: str | None = None,
        synchronization_id: str | None = None,
        synchronization_session: str | None = None,
        synchronization_batch: str | None = None,
        synchronization_sequence: int = 1,
        batch_metadata: dict[str, Any] | None = None,
        batch_started_at: datetime | None = None,
    ) -> RawEvidence:
        """
        Convert one canonical FinancialEvidence object into RawEvidence.
        """

        if evidence is None:
            raise ValueError("Financial evidence is required.")

        resolved_account_id = self._account_id(
            evidence,
            explicit_account_id=account_id,
        )

        if not resolved_account_id:
            raise ValueError(
                "Financial evidence cannot enter the UEA without an "
                "explicit provider-controlled account identity."
            )

        evidence_type = self._map_evidence_type(
            evidence,
        )

        provider_name = self._provider_name(evidence)
        provider_reference = self._provider_reference(evidence)

        synchronization_id = (
            synchronization_id
            or str(evidence.metadata.get("synchronization_id") or self._identifier())
        )

        synchronization_session = (
            synchronization_session
            or str(
                evidence.metadata.get("synchronization_session")
                or synchronization_id
            )
        )

        synchronization_batch = (
            synchronization_batch
            or str(
                evidence.metadata.get("synchronization_batch")
                or synchronization_id
            )
        )

        payload = self._serialize(evidence)

        metadata = self._build_metadata(
            evidence=evidence,
            provider_name=provider_name,
            workspace_id=workspace_id,
            provider_id=provider_id,
            provider_source_context_id=provider_source_context_id,
            account_id=resolved_account_id,
            synchronization_id=synchronization_id,
            synchronization_session=synchronization_session,
            synchronization_batch=synchronization_batch,
            synchronization_sequence=synchronization_sequence,
            batch_metadata=batch_metadata,
            batch_started_at=batch_started_at,
            payload=payload,
        )

        raw = RawEvidence(
            evidence_type=evidence_type,
            metadata=metadata,
            status=self._status(evidence),
            provider_ids=ProviderIdentifiers(
                external_id=provider_reference,
            ),
            instrument=InstrumentInformation(),
            trading=TradingInformation(),
            timing=EvidenceTiming(),
            raw_payload=payload,
            custom_fields=self._custom_fields(
                evidence,
                provider_reference=provider_reference,
                batch_metadata=batch_metadata,
            ),
            tags=[
                "financial",
                f"financial:{self._enum_value(evidence.evidence_type)}",
                f"provider:{provider_name}",
            ],
        )

        self._populate_semantic_fields(
            raw,
            evidence,
        )

        self._finalize(raw)
        capture_point_in_time_observation(
            raw,
            captured_at=self._coerce_datetime(evidence.acquired_at),
            capture_basis="FINANCIAL_ACQUISITION_RESULT_CAPTURE",
        )

        return raw

    # ------------------------------------------------------------------
    # Package provider resolution
    # ------------------------------------------------------------------

    @staticmethod
    def _package_provider(
        package: FinancialEvidencePackage,
    ) -> str | None:
        """Resolve provider identity from provider-controlled package data."""
        if package.institution is not None:
            provider = getattr(package.institution, "provider", None)
            if provider is not None:
                return FinancialPackageRawEvidenceAdapter._enum_value(
                    provider
                ).upper()

        for evidence in FinancialPackageRawEvidenceAdapter._package_evidence(
            package
        ):
            provider = getattr(evidence, "provider", None)
            if provider is not None:
                return FinancialPackageRawEvidenceAdapter._enum_value(
                    provider
                ).upper()

        return None

    # ------------------------------------------------------------------
    # Package traversal
    # ------------------------------------------------------------------

    @staticmethod
    def _package_evidence(
        package: FinancialEvidencePackage,
    ) -> list[FinancialEvidence]:
        collections = (
            "cash_balances",
            "cash_transfers",
            "settlement_instructions",
            "settlement_confirmations",
            "custody_holdings",
            "funding_events",
            "corporate_actions",
            "bank_statements",
            "letters_of_credit",
            "bank_guarantees",
            "collateral",
            "margin",
            "payments",
        )

        result: list[FinancialEvidence] = []

        for collection_name in collections:
            values = getattr(package, collection_name, None) or []
            result.extend(values)

        return result

    # ------------------------------------------------------------------
    # Metadata
    # ------------------------------------------------------------------

    def _build_metadata(
        self,
        *,
        evidence: FinancialEvidence,
        provider_name: str,
        workspace_id: int | None,
        provider_id: str | None,
        provider_source_context_id: str | None,
        account_id: str,
        synchronization_id: str,
        synchronization_session: str,
        synchronization_batch: str,
        synchronization_sequence: int,
        batch_metadata: dict[str, Any] | None,
        batch_started_at: datetime | None,
        payload: dict[str, Any],
    ) -> RawMetadata:
        metadata = dict(batch_metadata or {})
        metadata.update(evidence.metadata or {})

        acquisition_method = str(
            metadata.get("acquisition_method")
            or "provider_api"
        )

        provider_platform = str(
            metadata.get("provider_platform")
            or self.PROVIDER_PLATFORM
        )

        account = evidence.account

        account_state = str(
            metadata.get("account_state")
            or (account.metadata.get("account_state") if account else None)
            or "UNKNOWN"
        )

        account_currency = self._currency_code(
            getattr(account, "currency", None)
        )

        provider_version = metadata.get("provider_version")

        synchronization = SynchronizationInformation(
            synchronization_id=synchronization_id,
            synchronization_session=synchronization_session,
            synchronization_batch=synchronization_batch,
            synchronization_sequence=synchronization_sequence,
            # The registry maps this value to the canonical source engine.
            synchronization_method=self.ENGINE_METHOD,
        )

        provider = ProviderInformation(
            provider_name=provider_name,
            provider_platform=provider_platform,
            broker_company=(
                evidence.account.institution.legal_name
                if evidence.account is not None
                else None
            ),
            broker_server=None,
            provider_version=(
                str(provider_version)
                if provider_version is not None
                else None
            ),
        )

        broker_account = BrokerAccountInformation(
            broker_account_id=account_id,
            broker_account_name=(
                account.account_name
                if account is not None
                else None
            ),
            broker_account_type=(
                self._enum_value(account.account_type)
                if account is not None
                else None
            ),
            account_state=account_state,
            account_currency=account_currency,
            leverage=self._metadata_string(
                metadata,
                "leverage",
            ),
        )

        workspace = WorkspaceInformation(
            workspace_id=workspace_id,
            provider_id=provider_id,
        )

        transport = TransportInformation(
            transport_version="1.0",
            desktop_engine_version=None,
            payload_hash=self.metadata_builder.hash_payload(payload),
            evidence_hash=self.metadata_builder.hash_payload(payload),
            payload_size=self.metadata_builder.payload_size(payload),
            encoding="utf-8",
        )

        additional_metadata = {
            "source_engine": self.ENGINE_SOURCE,
            "provider_source_context_id": provider_source_context_id,
            "engine": self.ENGINE_SOURCE,
            "provider": provider_name,
            "provider_reference": self._provider_reference(evidence),
            "acquisition_method": acquisition_method,
            "batch_started_at": (
                batch_started_at.isoformat()
                if batch_started_at is not None
                else None
            ),
        }

        # Preserve provider-specific metadata without overriding the
        # canonical fields above.
        for key, value in metadata.items():
            additional_metadata.setdefault(
                key,
                self._serialize_value(value),
            )

        raw_metadata = RawMetadata(
            synchronization=synchronization,
            provider=provider,
            account=broker_account,
            workspace=workspace,
            transport=transport,
            quality=SynchronizationQuality(),
            additional_metadata=additional_metadata,
        )

        issues = raw_metadata.validate()
        if issues:
            raise ValueError(
                "Invalid financial RawMetadata:\n"
                + "\n".join(issues)
            )

        return raw_metadata

    # ------------------------------------------------------------------
    # Financial -> UEA semantic mapping
    # ------------------------------------------------------------------

    def _populate_semantic_fields(
        self,
        raw: RawEvidence,
        evidence: FinancialEvidence,
    ) -> None:
        """
        Populate only values explicitly present on the Financial model.

        No derived or default financial values are created.
        """

        value = lambda name: getattr(evidence, name, None)

        # Currency is common across financial evidence subclasses.
        currency = self._currency_code(
            value("currency")
        )
        if currency is not None:
            raw.trading.currency = currency

        # Cash balance
        for source, target in (
            ("available_balance", "cash"),
            ("ledger_balance", "balance"),
            ("booked_balance", "current_balance"),
            ("pending_balance", "available_cash"),
        ):
            item = value(source)
            if item is not None:
                setattr(raw.trading, target, self._number(item))

        # Transfers / funding / payments
        amount = value("amount")
        if amount is not None:
            raw.trading.cash = self._number(amount)

        # Margin
        for source, target in (
            ("required_margin", "initial_margin"),
            ("posted_margin", "used_margin"),
            ("excess_margin", "available_margin"),
        ):
            item = value(source)
            if item is not None:
                setattr(raw.trading, target, self._number(item))

        # Holdings / collateral
        for source, target in (
            ("quantity", "volume"),
            ("market_value", "market_value"),
        ):
            item = value(source)
            if item is not None:
                setattr(raw.trading, target, self._number(item))

        # Status-like fields: preserve only provider/model values.
        status = (
            value("status")
            or value("transfer_type")
            or value("instruction_status")
            or value("settlement_status")
            or value("guarantee_status")
            or value("payment_status")
        )
        if status is not None:
            raw.trading.status = str(status)

        # Observation and effective/value dates are different semantics.
        # An explicit provider observation time wins; otherwise the shared
        # acquisition helper below records the Financial model's acquired_at.
        explicit_observed_at = (
            value("observed_at")
            or (evidence.metadata or {}).get("source_observed_at")
            or (evidence.metadata or {}).get("observed_at")
        )
        if explicit_observed_at is not None:
            normalized_observed_at = self._coerce_datetime(explicit_observed_at)
            if normalized_observed_at is not None:
                raw.timing.observed_at = normalized_observed_at
                raw.custom_fields.setdefault(
                    "source_observation_basis",
                    "FINANCIAL_PROVIDER_OBSERVATION_TIMESTAMP",
                )

        # Preserve provider value/effective dates without mislabelling them as
        # the time the acquisition result was observed.
        for source_name, target_name in (
            ("value_date", "provider_value_date"),
            ("valuation_date", "provider_valuation_date"),
            ("effective_date", "provider_effective_date"),
        ):
            source_value = value(source_name)
            if source_value is not None:
                raw.custom_fields[target_name] = self._serialize_value(source_value)

        raw.timing.created_at = self._coerce_datetime(
            value("issue_date")
            or value("announcement_date")
            or value("initiated_at")
        )

        raw.timing.executed_at = self._coerce_datetime(
            value("execution_date")
        )

        raw.timing.closed_at = self._coerce_datetime(
            value("completed_at")
            or value("settled_at")
        )

        # Keep synchronization time separate from acquisition/observation time.
        # EvidenceTiming owns a capture-time default; only overwrite it when
        # the Financial model actually supplied a synchronization timestamp.
        if evidence.synchronized_at is not None:
            synchronized_at = self._coerce_datetime(evidence.synchronized_at)
            if synchronized_at is not None:
                raw.timing.synchronized_at = synchronized_at

        # Preserve stable financial identifiers.
        reference = self._provider_reference(evidence)
        if reference:
            raw.provider_ids.external_id = reference

    # ------------------------------------------------------------------
    # Identity / type helpers
    # ------------------------------------------------------------------

    def _map_evidence_type(
        self,
        evidence: FinancialEvidence,
    ) -> EvidenceType:
        key = self._enum_value(evidence.evidence_type)
        try:
            return self._TYPE_MAP[key]
        except KeyError as exc:
            raise ValueError(
                f"Unsupported Financial evidence type: {key}"
            ) from exc

    @staticmethod
    def _provider_name(
        evidence: FinancialEvidence,
    ) -> str:
        provider = evidence.provider
        return (
            str(getattr(provider, "value", provider))
            .strip()
            .upper()
        )

    @staticmethod
    def _provider_reference(
        evidence: FinancialEvidence,
    ) -> str | None:
        metadata = evidence.metadata or {}

        for value in (
            evidence.source_reference,
            metadata.get("provider_reference"),
            metadata.get("native_identifier"),
            metadata.get("external_id"),
            metadata.get("reference"),
        ):
            if value is not None:
                text = str(value).strip()
                if text:
                    return text

        # Evidence-specific identifiers are preserved as stable provider
        # references when the model exposes them.
        for name in (
            "transfer_reference",
            "instruction_id",
            "confirmation_id",
            "security_id",
            "funding_reference",
            "corporate_action_id",
            "statement_reference",
            "lc_reference",
            "guarantee_reference",
            "collateral_id",
            "margin_id",
            "payment_reference",
        ):
            value = getattr(evidence, name, None)
            if value:
                return str(value)

        return None

    @staticmethod
    def _account_id(
        evidence: FinancialEvidence,
        *,
        explicit_account_id: str | None,
    ) -> str | None:
        if explicit_account_id:
            value = str(explicit_account_id).strip()
            if value:
                return value

        account = evidence.account
        if account is not None and account.account_id:
            return str(account.account_id).strip()

        metadata = evidence.metadata or {}
        for key in (
            "account_id",
            "financial_account_id",
            "broker_account_id",
        ):
            value = metadata.get(key)
            if value:
                text = str(value).strip()
                if text:
                    return text

        return None

    @staticmethod
    def _status(
        evidence: FinancialEvidence,
    ) -> EvidenceStatus:
        value = (
            evidence.metadata.get("status")
            if evidence.metadata
            else None
        )

        if value is None:
            return EvidenceStatus.NEW

        normalized = str(
            getattr(value, "value", value)
        ).strip().upper()

        try:
            return EvidenceStatus[normalized]
        except KeyError:
            return EvidenceStatus.NEW

    # ------------------------------------------------------------------
    # Raw transport helpers
    # ------------------------------------------------------------------

    def _custom_fields(
        self,
        evidence: FinancialEvidence,
        *,
        provider_reference: str | None,
        batch_metadata: dict[str, Any] | None,
    ) -> dict[str, Any]:
        result = dict(batch_metadata or {})
        result.update(evidence.metadata or {})

        if provider_reference is not None:
            result["provider_reference"] = provider_reference
            result["native_identifier"] = provider_reference

        result["source_engine"] = self.ENGINE_SOURCE
        result["acquisition_method"] = result.get(
            "acquisition_method",
            "provider_api",
        )

        return self._serialize_mapping(result)

    @staticmethod
    def _serialize(
        value: Any,
    ) -> dict[str, Any]:
        if is_dataclass(value):
            return FinancialPackageRawEvidenceAdapter._serialize_mapping(
                asdict(value)
            )

        if isinstance(value, dict):
            return FinancialPackageRawEvidenceAdapter._serialize_mapping(
                value
            )

        if hasattr(value, "__dict__"):
            return FinancialPackageRawEvidenceAdapter._serialize_mapping(
                vars(value)
            )

        raise TypeError(
            f"Cannot serialize financial evidence of type "
            f"{type(value).__name__}."
        )

    @staticmethod
    def _serialize_mapping(
        value: dict[str, Any],
    ) -> dict[str, Any]:
        return {
            str(key): FinancialPackageRawEvidenceAdapter._serialize_value(
                item
            )
            for key, item in value.items()
        }

    @staticmethod
    def _serialize_value(
        value: Any,
    ) -> Any:
        if isinstance(value, Enum):
            return value.value

        if isinstance(value, datetime):
            return value.isoformat()

        if is_dataclass(value):
            return FinancialPackageRawEvidenceAdapter._serialize_mapping(
                asdict(value)
            )

        if isinstance(value, dict):
            return FinancialPackageRawEvidenceAdapter._serialize_mapping(
                value
            )

        if isinstance(value, (list, tuple)):
            return [
                FinancialPackageRawEvidenceAdapter._serialize_value(item)
                for item in value
            ]

        try:
            # Decimal and similar scalar types should remain exact in the
            # serialized provider payload rather than becoming binary floats.
            from decimal import Decimal

            if isinstance(value, Decimal):
                return str(value)
        except Exception:
            pass

        return value

    @staticmethod
    def _number(
        value: Any,
    ) -> float | None:
        if value is None:
            return None

        try:
            return float(value)
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _enum_value(
        value: Any,
    ) -> str:
        return str(
            getattr(value, "value", value)
        ).strip().lower()

    @staticmethod
    def _currency_code(
        value: Any,
    ) -> str | None:
        if value is None:
            return None

        code = getattr(value, "code", value)
        text = str(code).strip().upper()

        return text or None

    @staticmethod
    def _metadata_string(
        metadata: dict[str, Any],
        key: str,
    ) -> str | None:
        value = metadata.get(key)
        if value is None:
            return None

        text = str(value).strip()
        return text or None

    @staticmethod
    def _coerce_datetime(
        value: Any,
    ) -> datetime | None:
        if value is None:
            return None

        if isinstance(value, datetime):
            return value

        if isinstance(value, str):
            text = value.strip()
            if not text:
                return None

            try:
                return datetime.fromisoformat(
                    text.replace("Z", "+00:00")
                )
            except ValueError:
                return None

        return None

    @staticmethod
    def _identifier() -> str:
        from uuid import uuid4

        return str(uuid4())

    # ------------------------------------------------------------------
    # Integrity
    # ------------------------------------------------------------------

    def _finalize(
        self,
        evidence: RawEvidence,
    ) -> None:
        payload_hash = self.metadata_builder.hash_payload(
            evidence.raw_payload,
        )

        evidence.metadata.transport.payload_hash = payload_hash
        evidence.metadata.transport.evidence_hash = payload_hash
        evidence.metadata.transport.payload_size = (
            self.metadata_builder.payload_size(
                evidence.raw_payload,
            )
        )


financial_raw_evidence_adapter = FinancialPackageRawEvidenceAdapter()


__all__ = [
    "FinancialPackageRawEvidenceAdapter",
    "financial_raw_evidence_adapter",
]
