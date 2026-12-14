from __future__ import annotations

"""
Institutional Evidence Canonicalizer

Transforms standardized broker evidence into the canonical evidence model
used throughout the Trading Truth Layer (TTL).

Responsibilities
----------------
- Produce broker-neutral canonical evidence
- Preserve provider identity
- Preserve synchronization identity
- Preserve execution information
- Preserve financial information
- Preserve evidence-event timing information
- Produce immutable canonical objects

The canonicalizer does NOT:
- Verify evidence
- Publish evidence
- Deduplicate evidence
"""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Mapping

from app.services.universal_evidence_adapter.domain.transport.raw_evidence import (
    EvidenceType,
    RawEvidence,
)

from app.services.universal_evidence_adapter.synchronization.provenance_builder import (
    ProvenanceRecord,
)

from app.services.claim_operations_v2.authority_ontology import (
    normalize_authority_instrument,
    normalize_authority_type,
)


# ============================================================================
# Canonical Identity
# ============================================================================

@dataclass(slots=True)
class CanonicalIdentity:
    canonical_evidence_id: str
    evidence_hash: str
    evidence_version: int = 1


# ============================================================================
# Provider Information
# ============================================================================

@dataclass(slots=True)
class ProviderInformation:
    provider_name: str
    provider_platform: str
    broker_server: str | None = None
    broker_account_id: str | None = None
    broker_account_name: str | None = None
    account_state: str | None = None
    account_currency: str | None = None


# ============================================================================
# Instrument Information
# ============================================================================

@dataclass(slots=True)
class InstrumentInformation:
    symbol: str | None = None
    asset_class: str | None = None
    market: str | None = None
    exchange: str | None = None


# ============================================================================
# Execution Information
# ============================================================================

@dataclass(slots=True)
class ExecutionInformation:
    ticket_id: str | None = None
    order_id: str | None = None
    deal_id: str | None = None
    position_id: str | None = None
    execution_id: str | None = None

    # Explicit lifecycle relationships for completed TRADE evidence.
    # These are additive to the legacy single relationship identifiers above.
    entry_order_id: str | None = None
    exit_order_id: str | None = None
    entry_execution_id: str | None = None
    exit_execution_id: str | None = None
    entry_deal_id: str | None = None
    exit_deal_id: str | None = None

    side: str | None = None
    volume: float | None = None
    entry_price: float | None = None
    exit_price: float | None = None
    executed_at: datetime | None = None


# ============================================================================
# Evidence Timing
# ============================================================================

@dataclass(slots=True)
class TimingInformation:
    """
    Canonical evidence-event timing.

    These are semantic event timestamps and are distinct from
    ``synchronized_at`` which represents synchronization time.

    ``executed_at`` is intentionally retained here in addition to
    ``ExecutionInformation.executed_at`` for backward compatibility.
    """

    created_at: datetime | None = None
    opened_at: datetime | None = None
    executed_at: datetime | None = None
    modified_at: datetime | None = None
    closed_at: datetime | None = None
    observed_at: datetime | None = None


# ============================================================================
# Financial Information
# ============================================================================

@dataclass(slots=True)
class FinancialInformation:
    profit: float | None = None
    commission: float | None = None
    swap: float | None = None
    fees: float | None = None
    balance: float | None = None
    equity: float | None = None
    unrealized_pnl: float | None = None
    realized_pnl: float | None = None
    used_margin: float | None = None
    free_margin: float | None = None
    initial_margin: float | None = None
    intraday_margin: float | None = None
    maintenance_margin: float | None = None
    position_margin: float | None = None
    excess_initial_margin: float | None = None
    excess_maintenance_margin: float | None = None
    buying_power: float | None = None
    collateral: float | None = None
    margin_level: float | None = None


# ============================================================================
# Canonical Evidence
# ============================================================================

@dataclass(slots=True)
class CanonicalEvidence:
    identity: CanonicalIdentity
    provider: ProviderInformation
    evidence_type: EvidenceType

    instrument: InstrumentInformation = field(
        default_factory=InstrumentInformation
    )

    execution: ExecutionInformation = field(
        default_factory=ExecutionInformation
    )

    timing: TimingInformation = field(
        default_factory=TimingInformation
    )

    financial: FinancialInformation = field(
        default_factory=FinancialInformation
    )

    provenance: ProvenanceRecord | None = None

    metadata: dict[str, Any] = field(
        default_factory=dict
    )

    synchronized_at: datetime = field(
        default_factory=lambda: datetime.now(timezone.utc)
    )


# ============================================================================
# Evidence Canonicalizer
# ============================================================================

class EvidenceCanonicalizer:
    """
    Produces canonical evidence objects.
    """

    @staticmethod
    def _timing_from_raw(evidence: RawEvidence) -> TimingInformation:
        """
        Preserve every semantic event timestamp already present on RawEvidence.

        ``synchronized_at`` is deliberately excluded from this structure
        because it is synchronization metadata, not evidence-event time.
        """
        timing = evidence.timing

        return TimingInformation(
            created_at=timing.created_at,
            opened_at=timing.opened_at,
            executed_at=timing.executed_at,
            modified_at=timing.modified_at,
            closed_at=timing.closed_at,
            observed_at=timing.observed_at,
        )

    @staticmethod
    def _first_non_empty(*values: Any) -> Any:
        """Return the first value that is not None/blank."""
        for value in values:
            if value is None:
                continue
            if isinstance(value, str) and not value.strip():
                continue
            return value
        return None

    @staticmethod
    def _nested_value(root: Any, *path: str) -> Any:
        """Safely read a nested mapping/object path."""
        current = root
        for key in path:
            if current is None:
                return None
            if isinstance(current, dict):
                current = current.get(key)
            else:
                current = getattr(current, key, None)
        return current

    @classmethod
    def _account_currency_from_raw(cls, evidence: RawEvidence) -> str | None:
        """Resolve the broker account currency without inventing a value."""
        custom = evidence.custom_fields or {}
        metadata = evidence.metadata
        payload = evidence.raw_payload or {}

        return cls._first_non_empty(
            getattr(getattr(metadata, "account", None), "account_currency", None),
            custom.get("account_currency"),
            custom.get("currency"),
            cls._nested_value(custom, "account", "currency"),
            cls._nested_value(custom, "account_fields", "currency"),
            cls._nested_value(payload, "account", "currency"),
            cls._nested_value(payload, "account_summary", "currency"),
        )

    @classmethod
    def _provider_reference(
        cls,
        evidence: RawEvidence,
        *,
        metadata: dict[str, Any],
    ) -> tuple[str | None, str | None]:
        """
        Select the strongest provider/native reference already supplied by the
        provider. No identifier is synthesized from unrelated values.
        """
        identifiers = evidence.provider_ids
        evidence_type = (
            evidence.evidence_type.value
            if hasattr(evidence.evidence_type, "value")
            else str(evidence.evidence_type)
        ).upper()

        candidates: dict[str, tuple[tuple[str, Any], ...]] = {
            "GATEWAY": (
                ("gateway_id", metadata.get("gateway_id")),
                ("external_id", identifiers.external_id),
            ),
            "SESSION": (
                ("session_id", metadata.get("session_id")),
                ("external_id", identifiers.external_id),
            ),
            "AUTHENTICATION": (
                ("authentication_id", metadata.get("authentication_id")),
                ("external_id", identifiers.external_id),
            ),
            "ENDPOINT": (
                ("endpoint_id", metadata.get("endpoint_id")),
                ("external_id", identifiers.external_id),
            ),
            "CONNECTION": (
                ("provider_connection_id", metadata.get("provider_connection_id")),
                ("connection_id", metadata.get("connection_id")),
                ("external_id", identifiers.external_id),
            ),
            "ACCOUNT": (
                ("account_id", identifiers.external_id),
                ("gateway_account_id", metadata.get("gateway_account_id")),
                ("account_id", metadata.get("account_id")),
            ),
            "INSTRUMENT": (
                ("instrument_id", metadata.get("instrument_id")),
                ("security_id", metadata.get("security_id")),
                ("external_id", identifiers.external_id),
            ),
            "ORDER": (
                ("order_id", identifiers.order_id),
                ("ticket_id", identifiers.ticket_id),
                ("broker_order_id", metadata.get("broker_order_id")),
                ("external_id", identifiers.external_id),
            ),
            "EXECUTION": (
                ("execution_id", identifiers.execution_id),
                ("order_id", identifiers.order_id),
                ("deal_id", identifiers.deal_id),
                ("external_id", identifiers.external_id),
            ),
            "DEAL": (
                ("deal_id", identifiers.deal_id),
                ("execution_id", identifiers.execution_id),
                ("order_id", identifiers.order_id),
                ("external_id", identifiers.external_id),
            ),
            "POSITION": (
                ("position_id", identifiers.position_id),
                ("trade_id", identifiers.trade_id),
                # IBKR OpenPosition records do not expose a position-specific
                # identifier. security_id is the provider-native identifier
                # present on the position record and is retained as the
                # strongest native reference without fabricating a position ID.
                ("security_id", metadata.get("security_id")),
                ("external_id", identifiers.external_id),
            ),
            "TRADE": (
                ("trade_id", identifiers.trade_id),
                ("order_id", identifiers.order_id),
                ("execution_id", identifiers.execution_id),
                ("deal_id", identifiers.deal_id),
                ("external_id", identifiers.external_id),
            ),
        }

        selected = candidates.get(
            evidence_type,
            (
                ("external_id", identifiers.external_id),
            ),
        )

        for reference_type, value in selected:
            if value is not None and not (
                isinstance(value, str) and not value.strip()
            ):
                return str(value), reference_type

        return None, None

    def canonicalize(
        self,
        *,
        identity: CanonicalIdentity,
        provider: ProviderInformation,
        evidence_type: EvidenceType,
        instrument: InstrumentInformation | None = None,
        execution: ExecutionInformation | None = None,
        timing: TimingInformation | None = None,
        financial: FinancialInformation | None = None,
        provenance: ProvenanceRecord | None = None,
        metadata: dict[str, Any] | None = None,
        synchronized_at: datetime | None = None,
    ) -> CanonicalEvidence:
        return CanonicalEvidence(
            identity=identity,
            provider=provider,
            evidence_type=evidence_type,
            instrument=instrument or InstrumentInformation(),
            execution=execution or ExecutionInformation(),
            timing=timing or TimingInformation(),
            financial=financial or FinancialInformation(),
            provenance=provenance,
            metadata=metadata or {},
            synchronized_at=(
                synchronized_at
                or datetime.now(timezone.utc)
            ),
        )

    @classmethod
    def _financial_value(
        cls,
        evidence: RawEvidence,
        *names: str,
    ) -> Any:
        """Resolve a financial value from every legitimate transport layer.

        Gateway providers may place the same semantic value in typed trading
        information, custom fields, or the preserved provider payload. The
        canonicalizer should preserve the value rather than require a single
        provider-specific placement.
        """
        trading = getattr(evidence, "trading", None)
        custom = evidence.custom_fields or {}
        payload = evidence.raw_payload or {}

        for name in names:
            value = getattr(trading, name, None) if trading is not None else None
            if value is not None:
                return value

            value = custom.get(name)
            if value is not None:
                return value

            value = cls._nested_value(payload, name)
            if value is not None:
                return value

            # Common provider payload groupings.
            value = cls._nested_value(payload, "financial", name)
            if value is not None:
                return value

            value = cls._nested_value(payload, "account_summary", name)
            if value is not None:
                return value

        return None

    @classmethod
    def _financial_value_with_aliases(
        cls,
        evidence: RawEvidence,
        *names: str,
    ) -> Any:
        """Resolve provider financial aliases from typed/custom/raw layers."""
        aliases: dict[str, tuple[str, ...]] = {
            "equity": (
                "equity",
                "current_equity",
                "account_value",
                "net_liquidation",
                "net_liquidation_value",
                "total_equity",
            ),
            "balance": (
                "balance",
                "current_balance",
                "cash_balance",
                "cash",
                "starting_cash",
            ),
            "buying_power": (
                "buying_power",
                "available_buying_power",
                "buyingPower",
                "availableBuyingPower",
            ),
            "unrealized_pnl": (
                "unrealized_pnl",
                "unrealized_profit",
                "unrealized_loss",
                "floating_profit",
                "unrealised_pnl",
            ),
            "realized_pnl": (
                "realized_pnl",
                "realized_profit",
                "total_realized_pnl",
                "fifo_pnl_realized",
                "realised_pnl",
            ),
        }
        expanded: list[str] = []
        for name in names:
            expanded.extend(aliases.get(name, (name,)))

        # Some providers represent the semantic BUYING_POWER evidence class as
        # available_funds/availableFunds. Permit that provider alias only when
        # the evidence is explicitly typed BUYING_POWER.
        evidence_type = getattr(evidence, "evidence_type", None)
        evidence_type = getattr(evidence_type, "value", evidence_type)
        if str(evidence_type or "").strip().upper() == "BUYING_POWER":
            expanded.extend(("available_funds", "availableFunds"))

        return cls._financial_value(
            evidence,
            *tuple(dict.fromkeys(expanded)),
        )

    @classmethod
    def _promote_surface_fields(
        cls,
        evidence: RawEvidence,
        metadata: dict[str, Any],
        fields: tuple[str, ...],
    ) -> None:
        """Promote provider fields into the flat canonical metadata surface."""
        for field_name in fields:
            if metadata.get(field_name) is not None:
                continue
            value = cls._financial_value_with_aliases(
                evidence,
                field_name,
            )
            if value is not None:
                metadata[field_name] = value

    @classmethod
    def _authority_context_from_raw(
        cls,
        evidence: RawEvidence,
        *,
        metadata: dict[str, Any],
    ) -> dict[str, Any]:
        """
        Preserve explicit authority declarations carried by the evidence.

        Authority is source-specific institutional metadata. This helper only
        promotes values that are already present on RawEvidence/custom fields
        or inside the preserved provider payload. It never infers authority
        from the evidence type, provider name, broker identity, or the mere
        presence of an evidence record.

        The resulting structure is intentionally metadata-level because the
        existing Evidence Registry persistence contract stores canonical and
        provenance metadata alongside the typed canonical evidence object.
        """
        custom_fields = evidence.custom_fields or {}
        raw_payload = evidence.raw_payload or {}

        authority_candidates: list[Any] = [
            metadata.get("authority"),
            metadata.get("authority_context"),
            metadata.get("authority_basis"),
            metadata.get("authority_bases"),
            custom_fields.get("authority"),
            custom_fields.get("authority_context"),
            custom_fields.get("authority_basis"),
            custom_fields.get("authority_bases"),
            cls._nested_value(raw_payload, "authority"),
            cls._nested_value(raw_payload, "authority_context"),
            cls._nested_value(raw_payload, "authority_basis"),
            cls._nested_value(raw_payload, "authority_bases"),
        ]

        explicit_records: list[dict[str, Any]] = []

        def add_record(value: Any) -> None:
            if isinstance(value, Mapping):
                record = dict(value)
                if record:
                    explicit_records.append(record)
                return
            if isinstance(value, (list, tuple, set)):
                for item in value:
                    if isinstance(item, Mapping):
                        record = dict(item)
                        if record:
                            explicit_records.append(record)

        # Mapping/list authority payloads have priority because they already
        # represent explicit source-level authority semantics.
        for candidate in authority_candidates:
            add_record(candidate)

        # Some providers expose authority fields flat rather than under an
        # "authority" object. Preserve those fields as one explicit basis only
        # when at least one authority-specific value is actually present.
        flat = {
            "authority_type": cls._first_non_empty(
                metadata.get("authority_type"),
                metadata.get("authority_holder_type"),
                metadata.get("subject_authority_type"),
                metadata.get("authorized_party_type"),
                metadata.get("authorised_party_type"),
                custom_fields.get("authority_type"),
                custom_fields.get("authority_holder_type"),
                custom_fields.get("subject_authority_type"),
                custom_fields.get("authorized_party_type"),
                custom_fields.get("authorised_party_type"),
                cls._nested_value(raw_payload, "authority_type"),
                cls._nested_value(raw_payload, "authority_holder_type"),
                cls._nested_value(raw_payload, "subject_authority_type"),
                cls._nested_value(raw_payload, "authorized_party_type"),
                cls._nested_value(raw_payload, "authorised_party_type"),
            ),
            "source_id": cls._first_non_empty(
                metadata.get("authority_source_id"),
                metadata.get("authority_issuer_id"),
                metadata.get("decision_source_id"),
                metadata.get("source_id"),
                custom_fields.get("authority_source_id"),
                custom_fields.get("authority_issuer_id"),
                custom_fields.get("decision_source_id"),
                cls._nested_value(raw_payload, "authority_source_id"),
                cls._nested_value(raw_payload, "authority_issuer_id"),
                cls._nested_value(raw_payload, "decision_source_id"),
            ),
            "source_name": cls._first_non_empty(
                metadata.get("authority_source_name"),
                metadata.get("authority_issuer_name"),
                metadata.get("decision_source_name"),
                custom_fields.get("authority_source_name"),
                custom_fields.get("authority_issuer_name"),
                custom_fields.get("decision_source_name"),
                cls._nested_value(raw_payload, "authority_source_name"),
                cls._nested_value(raw_payload, "authority_issuer_name"),
                cls._nested_value(raw_payload, "decision_source_name"),
            ),
            "basis": cls._first_non_empty(
                metadata.get("authority_basis_description"),
                metadata.get("authority_basis"),
                metadata.get("authorization_basis"),
                metadata.get("authorisation_basis"),
                metadata.get("authority_description"),
                custom_fields.get("authority_basis_description"),
                custom_fields.get("authority_basis"),
                custom_fields.get("authorization_basis"),
                custom_fields.get("authorisation_basis"),
                custom_fields.get("authority_description"),
                cls._nested_value(raw_payload, "authority_basis_description"),
                cls._nested_value(raw_payload, "authority_basis"),
                cls._nested_value(raw_payload, "authorization_basis"),
                cls._nested_value(raw_payload, "authorisation_basis"),
                cls._nested_value(raw_payload, "authority_description"),
            ),
            "contract_id": cls._first_non_empty(
                metadata.get("authority_contract_id"),
                custom_fields.get("authority_contract_id"),
                cls._nested_value(raw_payload, "authority_contract_id"),
            ),
            "jurisdiction": cls._first_non_empty(
                metadata.get("authority_jurisdiction"),
                custom_fields.get("authority_jurisdiction"),
                cls._nested_value(raw_payload, "authority_jurisdiction"),
            ),
            "effective_from": cls._first_non_empty(
                metadata.get("authority_effective_from"),
                custom_fields.get("authority_effective_from"),
                cls._nested_value(raw_payload, "authority_effective_from"),
            ),
            "effective_to": cls._first_non_empty(
                metadata.get("authority_effective_to"),
                custom_fields.get("authority_effective_to"),
                cls._nested_value(raw_payload, "authority_effective_to"),
            ),
            "scope_description": cls._first_non_empty(
                metadata.get("authority_scope_description"),
                custom_fields.get("authority_scope_description"),
                cls._nested_value(raw_payload, "authority_scope_description"),
            ),
            "authority_instrument": cls._first_non_empty(
                metadata.get("authority_instrument"),
                metadata.get("authority_document_type"),
                metadata.get("authority_document_kind"),
                metadata.get("authorization_instrument"),
                metadata.get("authorisation_instrument"),
                metadata.get("authorization_type"),
                metadata.get("authorisation_type"),
                custom_fields.get("authority_instrument"),
                custom_fields.get("authority_document_type"),
                custom_fields.get("authority_document_kind"),
                custom_fields.get("authorization_instrument"),
                custom_fields.get("authorisation_instrument"),
                cls._nested_value(raw_payload, "authority_instrument"),
                cls._nested_value(raw_payload, "authority_document_type"),
                cls._nested_value(raw_payload, "authority_document_kind"),
                cls._nested_value(raw_payload, "authorization_instrument"),
                cls._nested_value(raw_payload, "authorisation_instrument"),
                cls._nested_value(raw_payload, "authorization_type"),
                cls._nested_value(raw_payload, "authorisation_type"),
            ),
        }

        if any(cls._first_non_empty(value) is not None for value in flat.values()):
            explicit_records.append(
                {
                    key: value
                    for key, value in flat.items()
                    if cls._first_non_empty(value) is not None
                }
            )

        # If the provider supplied explicit basis records, normalize only the
        # supported authority fields while preserving all source facts. No
        # values are derived from broker/provider identity.
        normalized_bases: list[dict[str, Any]] = []

        for record in explicit_records:
            native_authority_type = cls._first_non_empty(
                record.get("authority_type"),
                record.get("authority_holder_type"),
                record.get("subject_authority_type"),
                record.get("authorized_party_type"),
                record.get("authorised_party_type"),
            )
            record_type = cls._first_non_empty(record.get("type"))
            if native_authority_type is None and normalize_authority_type(record_type) is not None:
                native_authority_type = record_type
            native_instrument = cls._first_non_empty(
                record.get("authority_instrument"),
                record.get("instrument_type"),
                record.get("authority_document_type"),
                record.get("document_type"),
                record.get("record_type"),
                record_type if normalize_authority_type(record_type) is None else None,
            )
            normalized = {
                "authority_type": normalize_authority_type(native_authority_type),
                "native_authority_type": native_authority_type,
                "authority_instrument": normalize_authority_instrument(native_instrument),
                "native_authority_instrument": native_instrument,
                "source_id": cls._first_non_empty(
                    record.get("source_id"),
                    record.get("authority_source_id"),
                    record.get("provider_id"),
                ),
                "source_name": cls._first_non_empty(
                    record.get("source_name"),
                    record.get("authority_source_name"),
                ),
                "basis": cls._first_non_empty(
                    record.get("basis"),
                    record.get("description"),
                    record.get("authority_basis"),
                ),
                "contract_id": cls._first_non_empty(
                    record.get("contract_id"),
                    record.get("authority_contract_id"),
                ),
                "jurisdiction": cls._first_non_empty(
                    record.get("jurisdiction"),
                    record.get("authority_jurisdiction"),
                ),
                "effective_from": cls._first_non_empty(
                    record.get("effective_from"),
                    record.get("authority_effective_from"),
                ),
                "effective_to": cls._first_non_empty(
                    record.get("effective_to"),
                    record.get("authority_effective_to"),
                ),
                "scope_description": cls._first_non_empty(
                    record.get("scope_description"),
                    record.get("authority_scope_description"),
                    record.get("scope"),
                ),
                "authority_weight": record.get(
                    "authority_weight",
                    1.0,
                ),
                "independent": bool(
                    record.get(
                        "independent",
                        record.get("independent_authority", False),
                    )
                ),
                "limitations": record.get(
                    "limitations",
                    record.get("authority_limitations", ()),
                ),
            }

            normalized = {
                key: value
                for key, value in normalized.items()
                if value is not None
                and not (
                    key == "limitations"
                    and not value
                )
            }

            # A source-specific authority record must contain actual authority
            # semantics. Do not create a basis from a source_id alone unless
            # the provider explicitly supplied it as an authority declaration.
            if any(
                key in normalized
                for key in (
                    "authority_type",
                    "source_id",
                    "source_name",
                    "basis",
                    "contract_id",
                    "jurisdiction",
                    "effective_from",
                    "effective_to",
                    "scope_description",
                )
            ):
                normalized_bases.append(normalized)

        if not normalized_bases:
            return {}

        generated_at = datetime.now(timezone.utc).isoformat()

        return {
            "status": "OBSERVED",
            "authority_bases": normalized_bases,
            "basis_count": len(normalized_bases),
            "generated_at": generated_at,
        }

    def canonicalize_raw(
        self,
        evidence: RawEvidence,
        *,
        canonical_evidence_id: str,
        provenance: ProvenanceRecord,
    ) -> CanonicalEvidence:
        """
        Transform RawEvidence into CanonicalEvidence while preserving the
        complete semantic EvidenceTiming contract.
        """
        from app.services.universal_evidence_adapter.domain.transport.artifact_lineage import (
            PROVIDER_REPORTING_ARTIFACT_LINEAGE_KEY,
            validate_provider_reporting_artifact_lineage,
        )

        canonical_timing = self._timing_from_raw(evidence)

        # Preserve semantic event timestamps in the canonical metadata surface
        # as well as the typed ``timing`` structure. The V2 registry read
        # service explicitly exposes these metadata/provenance timing keys to
        # the claim eligibility resolver. Never use synchronized_at as an
        # evidence-event timestamp.
        metadata = dict(evidence.custom_fields or {})
        provider_lineage = metadata.get(PROVIDER_REPORTING_ARTIFACT_LINEAGE_KEY)
        if provider_lineage is not None:
            evidence_workspace_id = getattr(
                getattr(getattr(evidence, "metadata", None), "workspace", None),
                "workspace_id",
                None,
            )
            metadata[PROVIDER_REPORTING_ARTIFACT_LINEAGE_KEY] = (
                validate_provider_reporting_artifact_lineage(
                    provider_lineage,
                    workspace_id=evidence_workspace_id,
                )
            )

        # Preserve transport-level environment/provider reference explicitly.
        environment = self._first_non_empty(
            metadata.get("environment"),
            metadata.get("account_environment"),
            getattr(
                getattr(evidence.metadata, "account", None),
                "environment",
                None,
            ),
        )
        if environment is not None:
            metadata.setdefault(
                "environment",
                str(environment).strip().lower(),
            )

        provider_reference = self._first_non_empty(
            metadata.get("provider_reference"),
            metadata.get("native_identifier"),
        )
        if provider_reference is not None:
            metadata.setdefault(
                "provider_reference",
                str(provider_reference),
            )

        # Preserve an explicit source-level authority declaration when the
        # provider transport already carries one. This never infers authority
        # from evidence type or provider identity.
        authority_context = self._authority_context_from_raw(
            evidence,
            metadata=metadata,
        )
        if authority_context:
            metadata["authority_context"] = authority_context

        # Promote financial values to the canonical metadata surface as well
        # as the typed FinancialInformation structure. This keeps older Registry
        # readers and Evidence Explorer aliases compatible.
        self._promote_surface_fields(
            evidence,
            metadata,
            (
                "balance",
                "current_balance",
                "equity",
                "current_equity",
                "account_value",
                "cash",
                "cash_balance",
                "available_cash",
                "available_funds",
                "free_margin",
                "available_margin",
                "used_margin",
                "margin",
                "initial_margin",
                "intraday_margin",
                "maintenance_margin",
                "position_margin",
                "excess_initial_margin",
                "excess_maintenance_margin",
                "margin_level",
                "buying_power",
                "collateral",
                "available_equity",
                "realized_pnl",
                "realized_profit",
                "unrealized_pnl",
                "unrealized_profit",
                "floating_profit",
                "profit",
                "commission",
                "fees",
                "fee_amount",
                "trade_fee",
                "trade_fee_currency",
                "balance_delta",
                "closed_trade_profit_loss",
                "transaction_id",
                "swap",
                "currency",
                "account_currency",
            ),
        )

        # Provider-reporting execution/order surfaces can carry semantics that
        # are not part of the compact typed dataclasses. Preserve them in the
        # canonical metadata surface so the Evidence Explorer can render the
        # provider-native values without introducing provider-specific schema.
        self._promote_surface_fields(
            evidence,
            metadata,
            (
                "execution_price",
                "average_fill_price",
                "remaining_quantity",
                "limit_price",
                "stop_price",
                "market_position",
                "entry_exit_classification",
                "position_quantity_signed",
                "side",
                "fee_amount",
                "trade_fee",
                "trade_fee_currency",
                "balance_delta",
                "closed_trade_profit_loss",
                "transaction_id",
                "activity_kind",
            ),
        )

        if evidence.evidence_type == EvidenceType.POSITION:
            self._promote_surface_fields(
                evidence,
                metadata,
                (
                    "position_status",
                    "opened_at",
                    "modified_at",
                    "closed_at",
                    "average_price",
                    "open_price",
                    "current_price",
                    "market_value",
                    "exposure",
                    "quantity",
                    "position_quantity_signed",
                    "direction",
                    "side",
                    "currency",
                ),
            )

        # Preserve normalized provider metadata as explicit canonical fields.
        raw_provider = getattr(evidence.metadata, "provider", None)
        raw_account = getattr(evidence.metadata, "account", None)

        if metadata.get("provider_platform") is None:
            provider_platform = self._first_non_empty(
                getattr(raw_provider, "provider_platform", None),
                metadata.get("gateway_type"),
                metadata.get("platform"),
            )
            if provider_platform is not None:
                metadata["provider_platform"] = provider_platform

        if metadata.get("broker_server") is None:
            broker_server = self._first_non_empty(
                getattr(raw_provider, "broker_server", None),
                metadata.get("broker_server"),
            )
            if broker_server is not None:
                metadata["broker_server"] = broker_server

        account_currency = self._account_currency_from_raw(evidence)

        # Financial/position providers may carry currency outside the account
        # metadata envelope. Preserve the strongest value available without
        # inventing a reporting currency.
        evidence_currency = self._first_non_empty(
            getattr(evidence.trading, "currency", None),
            metadata.get("currency"),
            metadata.get("account_currency"),
            self._nested_value(
                evidence.raw_payload,
                "currency",
            ),
            self._nested_value(
                evidence.raw_payload,
                "financial",
                "currency",
            ),
        )
        if account_currency is None:
            account_currency = evidence_currency

        if account_currency is not None:
            metadata.setdefault("account_currency", account_currency)
            metadata.setdefault("currency", account_currency)

        # ``active`` / ``account_state`` is lifecycle state, not environment.
        # Never allow it to become an environment value such as "active".
        environment = self._first_non_empty(
            metadata.get("environment"),
            metadata.get("account_environment"),
            getattr(raw_account, "environment", None),
        )
        if environment is not None:
            normalized_environment = str(environment).strip().lower()
            metadata.setdefault("environment", normalized_environment)
            metadata.setdefault("account_environment", normalized_environment)
            metadata.setdefault("account_state", normalized_environment)

        # Preserve provider/native relationship identifiers that are not part
        # of the compact typed canonical execution contract.
        provider_identity_metadata = {
            "ticket_id": evidence.provider_ids.ticket_id,
            "order_id": evidence.provider_ids.order_id,
            "deal_id": evidence.provider_ids.deal_id,
            "position_id": evidence.provider_ids.position_id,
            "execution_id": evidence.provider_ids.execution_id,
            "trade_id": evidence.provider_ids.trade_id,
        }

        for key, value in provider_identity_metadata.items():
            if value is not None and metadata.get(key) is None:
                metadata[key] = value

        existing_provider_reference = self._first_non_empty(
            metadata.get("provider_reference"),
            metadata.get("native_identifier"),
        )

        provider_reference, provider_reference_type = self._provider_reference(
            evidence,
            metadata=metadata,
        )

        if provider_reference is None and existing_provider_reference is not None:
            provider_reference = str(existing_provider_reference)
            provider_reference_type = (
                metadata.get("provider_reference_type")
                or "provider_reference"
            )
        if provider_reference is not None:
            metadata.setdefault(
                "provider_reference",
                provider_reference,
            )
            metadata.setdefault(
                "provider_reference_type",
                provider_reference_type,
            )
            metadata.setdefault(
                "native_identifier",
                provider_reference,
            )

        # Preserve the explicit entry/exit relationship contract introduced by
        # the desktop trading engine. Do not infer values: only carry through
        # provider-supplied/derived values already present on RawEvidence.
        lifecycle_relationships = metadata.get("lifecycle_relationships")
        if not isinstance(lifecycle_relationships, dict):
            lifecycle_relationships = {}

        lifecycle_field_names = (
            "entry_order_id",
            "exit_order_id",
            "entry_execution_id",
            "exit_execution_id",
            "entry_deal_id",
            "exit_deal_id",
        )

        for field_name in lifecycle_field_names:
            value = metadata.get(field_name)
            if value is not None:
                lifecycle_relationships[field_name] = value

        if lifecycle_relationships:
            metadata["lifecycle_relationships"] = lifecycle_relationships

        timing_metadata = {
            "created_at": canonical_timing.created_at,
            "opened_at": canonical_timing.opened_at,
            "executed_at": canonical_timing.executed_at,
            "modified_at": canonical_timing.modified_at,
            "closed_at": canonical_timing.closed_at,
            "observed_at": canonical_timing.observed_at,
        }

        for key, value in timing_metadata.items():
            if value is not None and metadata.get(key) is None:
                metadata[key] = value

        # For a TRADE, preserve its full lifecycle payload alongside the typed
        # compact canonical structures. This prevents fields such as duration,
        # trade status, gross/net P&L, slippage and strategy data from being
        # silently discarded by canonicalization.
        # Preserve provider/native identifier aliases explicitly so the Explorer
        # can distinguish the canonical trade key from the provider trade key.
        for identifier_field in (
            "trade_id",
            "broker_trade_id",
            "provider_trade_id",
            "order_id",
            "execution_id",
            "deal_id",
            "position_id",
        ):
            if metadata.get(identifier_field) is None:
                value = evidence.custom_fields.get(identifier_field)
                if value is None:
                    value = getattr(evidence.provider_ids, identifier_field, None)
                if value is not None:
                    metadata[identifier_field] = value

        if evidence.evidence_type == EvidenceType.TRADE:
            trade_surface_fields = (
                "trade_status",
                "parent_trade_id",
                "trade_id",
                "broker_trade_id",
                "provider_trade_id",
                "trade_reference",
                "trade_price",
                "trade_money",
                "quantity",
                "volume",
                "proceeds",
                "net_cash",
                "realized_pnl",
                "fifo_pnl_realized",
                "unrealized_pnl",
                "mtm_pnl",
                "gross_pnl",
                "net_pnl",
                "net_profit",
                "commission",
                "commission_currency",
                "taxes",
                "swap",
                "fees",
                "slippage",
                "cost",
                "close_price",
                "open_close_indicator",
                "order_type",
                "order_id",
                "execution_id",
                "conid",
                "security_id",
                "security_id_type",
                "isin",
                "figi",
                "exchange",
                "listing_exchange",
                "asset_class",
                "market",
                "exchange_order_id",
                "transaction_type",
                "report_date",
                "order_time",
                "strategy_id",
                "strategy_name",
                "contract_size",
                "point_size",
            )
            for field_name in trade_surface_fields:
                if field_name in metadata:
                    continue
                value = getattr(evidence.trading, field_name, None)
                if value is None:
                    value = evidence.custom_fields.get(field_name)
                if value is not None:
                    metadata[field_name] = value

        if evidence.evidence_type == EvidenceType.ACCOUNT:
            account_surface_fields = (
                "account_name",
                "broker_account_name",
                "account_type",
                "account_type_code",
                "account_id",
                "account_number",
                "provider_account_id",
                "provider_account_key",
                "currency",
                "account_currency",
                "leverage",
                "max_leverage",
                "trading_enabled",
                "read_only",
                "access_rights",
                "date_opened",
                "date_funded",
            )
            account_object = getattr(evidence.metadata, "account", None)
            for field_name in account_surface_fields:
                if metadata.get(field_name) is not None:
                    continue
                value = evidence.custom_fields.get(field_name)
                if value is None and field_name == "account_name" and account_object is not None:
                    value = getattr(account_object, "broker_account_name", None)
                if value is not None:
                    metadata[field_name] = value
            # Keep the Explorer-friendly canonical spelling alongside the
            # broker-neutral RawMetadata field used by the registry identity.
            if metadata.get("broker_account_name") is not None:
                metadata.setdefault("account_name", metadata["broker_account_name"])

        if evidence.evidence_type == EvidenceType.EQUITY:
            equity_surface_fields = (
                "equity",
                "balance",
                "cash",
                "unrealized_pnl",
                "unrealized_profit",
                "unrealized_loss",
                "realized_pnl",
                "total_realized_pnl",
                "net_liquidation_value",
                "equity_with_loan_value",
                "total_equity",
                "net_cash",
                "available_funds",
                "available_equity",
                "performance_timestamp",
            )
            for field_name in equity_surface_fields:
                if metadata.get(field_name) is not None:
                    continue
                value = evidence.custom_fields.get(field_name)
                if value is not None:
                    metadata[field_name] = value

        if evidence.evidence_type == EvidenceType.INSTRUMENT:
            instrument_surface_fields = (
                "symbol",
                "description",
                "asset_class",
                "exchange",
                "listing_exchange",
                "market",
                "conid",
                "security_id",
                "security_id_type",
                "isin",
                "figi",
                "currency",
            )
            for field_name in instrument_surface_fields:
                if metadata.get(field_name) is not None:
                    continue
                value = evidence.custom_fields.get(field_name)
                if value is not None:
                    metadata[field_name] = value

        if evidence.evidence_type == EvidenceType.POSITION:
            for field_name in (
                "currency",
                "fifo_pnl_unrealized",
                "mark_price",
                "position_value",
                "cost_basis_price",
                "position",
                "symbol",
                "description",
                "asset_class",
                "security_id",
                "security_id_type",
                "open_price",
                "side",
                "open_datetime",
            ):
                if metadata.get(field_name) is None:
                    value = evidence.custom_fields.get(field_name)
                    if value is not None:
                        metadata[field_name] = value

        if evidence.evidence_type == EvidenceType.MARKET_DATA:
            market_surface_fields = (
                "market_data_id",
                "instrument_id",
                "security_id",
                "bid",
                "ask",
                "last",
                "open_price",
                "high_price",
                "low_price",
                "close_price",
                "volume",
                "market_timestamp",
                "market_data_type",
                "last_exchange",
            )
            for field_name in market_surface_fields:
                if metadata.get(field_name) is not None:
                    continue
                value = metadata.get(field_name)
                if value is None:
                    value = evidence.custom_fields.get(field_name)
                if value is not None:
                    metadata[field_name] = value

        if evidence.evidence_type == EvidenceType.QUOTE:
            quote_surface_fields = (
                "quote_id",
                "instrument_id",
                "security_id",
                "bid_price",
                "ask_price",
                "bid_size",
                "ask_size",
                "spread",
                "quote_timestamp",
                "executable",
            )
            for field_name in quote_surface_fields:
                if metadata.get(field_name) is not None:
                    continue
                value = metadata.get(field_name)
                if value is None:
                    value = evidence.custom_fields.get(field_name)
                if value is not None:
                    metadata[field_name] = value

        if evidence.evidence_type == EvidenceType.POSITION:
            position_surface_fields = (
                "position_id",
                "security_id",
                "security_id_type",
                "conid",
                "symbol",
                "direction",
                "average_price",
                "open_price",
                "current_price",
                "market_value",
                "unrealized_pnl",
                "realized_pnl",
                "margin_used",
                "leverage",
                "position_observation_source",
            )
            for field_name in position_surface_fields:
                if metadata.get(field_name) is not None:
                    continue
                value = getattr(evidence.trading, field_name, None)
                if value is None:
                    value = evidence.custom_fields.get(field_name)
                if value is not None:
                    metadata[field_name] = value

        # Provide one canonical semantic timestamp without inventing one from
        # synchronization time. The precedence reflects the event semantics
        # used by claim-scoped evidence eligibility.
        semantic_timestamp = {
            # Gateway open-order data is a point-in-time snapshot when the
            # provider does not expose an order-creation event timestamp.
            EvidenceType.ORDER: (
                canonical_timing.created_at
                or canonical_timing.observed_at
            ),
            EvidenceType.EXECUTION: (
                canonical_timing.executed_at
                or canonical_timing.observed_at
            ),
            EvidenceType.DEAL: (
                canonical_timing.executed_at
                or canonical_timing.observed_at
            ),
            EvidenceType.TRADE: (
                canonical_timing.opened_at
                or canonical_timing.closed_at
                or canonical_timing.executed_at
                or canonical_timing.observed_at
            ),
            EvidenceType.POSITION: (
                canonical_timing.opened_at
                or canonical_timing.modified_at
                or canonical_timing.closed_at
                or canonical_timing.observed_at
            ),
            # Point-in-time financial/market snapshots must use the provider's
            # observation time, never synchronization time.
            EvidenceType.BALANCE: canonical_timing.observed_at,
            EvidenceType.EQUITY: canonical_timing.observed_at,
            EvidenceType.MARGIN: canonical_timing.observed_at,
            EvidenceType.BUYING_POWER: canonical_timing.observed_at,
            EvidenceType.PRICE: canonical_timing.observed_at,
            EvidenceType.QUOTE: canonical_timing.observed_at,
            EvidenceType.MARKET_DATA: canonical_timing.observed_at,
        }.get(evidence.evidence_type)

        if semantic_timestamp is None:
            semantic_timestamp = (
                canonical_timing.observed_at
                or canonical_timing.executed_at
                or canonical_timing.opened_at
                or canonical_timing.created_at
                or canonical_timing.closed_at
            )

        if semantic_timestamp is not None and metadata.get("timestamp") is None:
            metadata["timestamp"] = semantic_timestamp

        return self.canonicalize(
            identity=CanonicalIdentity(
                canonical_evidence_id=canonical_evidence_id,
                evidence_hash=evidence.evidence_hash or "",
            ),
            provider=ProviderInformation(
                provider_name=evidence.provider_name,
                provider_platform=(
                    str(
                        self._first_non_empty(
                            evidence.provider_platform,
                            metadata.get("provider_platform"),
                            metadata.get("gateway_type"),
                            metadata.get("platform"),
                        )
                    )
                    if self._first_non_empty(
                        evidence.provider_platform,
                        metadata.get("provider_platform"),
                        metadata.get("gateway_type"),
                        metadata.get("platform"),
                    ) is not None
                    else "unknown"
                ),
                broker_server=self._first_non_empty(
                    getattr(
                        evidence.metadata.provider,
                        "broker_server",
                        None,
                    ),
                    metadata.get("broker_server"),
                ),
                broker_account_id=evidence.broker_account_id,
                broker_account_name=self._first_non_empty(
                    getattr(
                        evidence.metadata.account,
                        "broker_account_name",
                        None,
                    ),
                    metadata.get("broker_account_name"),
                    metadata.get("account_name"),
                ),
                account_state=evidence.account_state,
                account_currency=account_currency,
            ),
            evidence_type=evidence.evidence_type,
            instrument=InstrumentInformation(
                symbol=evidence.instrument.symbol,
                asset_class=evidence.instrument.asset_class,
                exchange=evidence.instrument.exchange,
                market=evidence.instrument.market,
            ),
            execution=ExecutionInformation(
                ticket_id=evidence.provider_ids.ticket_id,
                order_id=evidence.provider_ids.order_id,
                deal_id=evidence.provider_ids.deal_id,
                position_id=evidence.provider_ids.position_id,
                execution_id=evidence.provider_ids.execution_id,

                entry_order_id=metadata.get("entry_order_id"),
                exit_order_id=metadata.get("exit_order_id"),
                entry_execution_id=metadata.get("entry_execution_id"),
                exit_execution_id=metadata.get("exit_execution_id"),
                entry_deal_id=metadata.get("entry_deal_id"),
                exit_deal_id=metadata.get("exit_deal_id"),

                side=evidence.trading.side,
                volume=evidence.trading.volume,
                entry_price=evidence.trading.entry_price,
                exit_price=evidence.trading.exit_price,
                executed_at=evidence.timing.executed_at,
            ),
            timing=canonical_timing,
            financial=FinancialInformation(
                profit=self._financial_value(
                    evidence,
                    "profit",
                    "net_profit",
                ),
                commission=self._financial_value(
                    evidence,
                    "commission",
                ),
                swap=self._financial_value(
                    evidence,
                    "swap",
                ),
                fees=self._financial_value(
                    evidence,
                    "fees",
                ),
                balance=self._financial_value(
                    evidence,
                    "balance",
                    "current_balance",
                    "cash_balance",
                    "cash",
                ),
                equity=self._financial_value(
                    evidence,
                    "equity",
                    "current_equity",
                    "account_value",
                    "net_liquidation",
                    "net_liquidation_value",
                    "total_equity",
                ),
                unrealized_pnl=self._financial_value(
                    evidence,
                    "unrealized_pnl",
                    "unrealized_profit",
                    "floating_profit",
                    "unrealised_pnl",
                ),
                realized_pnl=self._financial_value(
                    evidence,
                    "realized_pnl",
                    "realized_profit",
                    "realised_pnl",
                ),
                used_margin=self._financial_value(
                    evidence,
                    "used_margin",
                    "margin_used",
                    "margin",
                ),
                free_margin=self._financial_value(
                    evidence,
                    "free_margin",
                    "available_funds",
                    "available_margin",
                ),
                initial_margin=self._financial_value(
                    evidence,
                    "initial_margin",
                ),
                intraday_margin=self._financial_value(
                    evidence,
                    "intraday_margin",
                ),
                maintenance_margin=self._financial_value(
                    evidence,
                    "maintenance_margin",
                ),
                position_margin=self._financial_value(
                    evidence,
                    "position_margin",
                ),
                excess_initial_margin=self._financial_value(
                    evidence,
                    "excess_initial_margin",
                ),
                excess_maintenance_margin=self._financial_value(
                    evidence,
                    "excess_maintenance_margin",
                ),
                buying_power=self._financial_value_with_aliases(
                    evidence,
                    "buying_power",
                ),
                collateral=self._financial_value(
                    evidence,
                    "collateral",
                    "excess_liquidity",
                ),
                margin_level=self._financial_value(
                    evidence,
                    "margin_level",
                ),
            ),
            provenance=provenance,
            metadata=metadata,
            synchronized_at=evidence.timing.synchronized_at,
        )

    def validate(
        self,
        evidence: CanonicalEvidence,
    ) -> list[str]:
        """
        Validate canonical identity, provider identity, relationship
        identifiers, and semantic event timing before publication.

        Synchronization time is never accepted as a substitute for event time.
        """
        issues: list[str] = []

        if not evidence.identity.canonical_evidence_id:
            issues.append("Canonical evidence ID is required.")

        if not evidence.identity.evidence_hash:
            issues.append("Evidence hash is required.")

        if not evidence.provider.provider_name:
            issues.append("Provider name is required.")

        if not evidence.provider.provider_platform:
            issues.append("Provider platform is required.")

        metadata = evidence.metadata or {}

        # Resolve the canonical provider/native reference from metadata.
        # This value is required by the infrastructure-reference validation
        # below and must never be an undefined local.
        provider_reference = self._first_non_empty(
            metadata.get("provider_reference"),
            metadata.get("native_identifier"),
        )

        execution = evidence.execution
        evidence_type = (
            evidence.evidence_type.value
            if hasattr(evidence.evidence_type, "value")
            else str(evidence.evidence_type)
        ).upper()

        identifiers = {
            "ticket_id": execution.ticket_id or metadata.get("ticket_id"),
            "order_id": execution.order_id or metadata.get("order_id"),
            "deal_id": execution.deal_id or metadata.get("deal_id"),
            "position_id": (
                execution.position_id
                or metadata.get("position_id")
                or metadata.get("broker_position_id")
            ),
            "security_id": (
                metadata.get("security_id")
                or metadata.get("provider_security_id")
            ),
            "execution_id": (
                execution.execution_id
                or metadata.get("execution_id")
            ),
            "trade_id": (
                metadata.get("trade_id")
                or metadata.get("broker_trade_id")
            ),
            "broker_ticket": metadata.get("broker_ticket"),
            "trade_reference": metadata.get("trade_reference"),
        }

        timing = evidence.timing

        # Binance TRADE records represent provider fill/execution events.
        # Accept executed_at as the semantic TRADE timestamp without inventing
        # opened_at/closed_at lifecycle timestamps.
        semantic_timestamp = {
            "ORDER": timing.created_at or timing.observed_at,
            "EXECUTION": timing.executed_at or timing.observed_at,
            "DEAL": timing.executed_at or timing.observed_at,
            "TRADE": (
                timing.opened_at
                or timing.closed_at
                or timing.executed_at
                or timing.observed_at
            ),
            "POSITION": (
                timing.opened_at
                or timing.modified_at
                or timing.closed_at
                or timing.observed_at
            ),
        }.get(evidence_type)

        if evidence_type in {
            "ORDER",
            "EXECUTION",
            "DEAL",
            "TRADE",
            "POSITION",
        } and semantic_timestamp is None:
            issues.append(
                f"{evidence_type} semantic event timestamp is required."
            )

        identifier_ok = {
            "ORDER": identifiers["order_id"] or identifiers["ticket_id"],
            "EXECUTION": (
                identifiers["execution_id"]
                or identifiers["order_id"]
                or identifiers["deal_id"]
            ),
            "DEAL": (
                identifiers["deal_id"]
                or identifiers["execution_id"]
                or identifiers["order_id"]
            ),
            "TRADE": (
                identifiers["trade_id"]
                or identifiers["order_id"]
                or identifiers["execution_id"]
                or identifiers["deal_id"]
                or identifiers["broker_ticket"]
                or identifiers["trade_reference"]
            ),
            "POSITION": (
                identifiers["position_id"]
                or identifiers["trade_id"]
                or identifiers["security_id"]
            ),
        }.get(evidence_type, True)

        if not identifier_ok:
            issues.append(
                f"{evidence_type} provider/native identifier is required."
            )

        if evidence_type in {
            "GATEWAY",
            "SESSION",
            "AUTHENTICATION",
            "ENDPOINT",
            "CONNECTION",
            "ACCOUNT",
            "INSTRUMENT",
            "ORDER",
            "EXECUTION",
            "DEAL",
            "POSITION",
            "TRADE",
        } and evidence_type != "AUTHENTICATION":
            if evidence_type in {
                "GATEWAY",
                "SESSION",
                "ENDPOINT",
                "CONNECTION",
                "ACCOUNT",
                "INSTRUMENT",
            } and not provider_reference:
                # Infrastructure identifiers may exist on their typed fields;
                # avoid fabricating a value, but require one when metadata has
                # otherwise established the canonical reference contract.
                typed_ref = {
                    "GATEWAY": metadata.get("gateway_id"),
                    "SESSION": metadata.get("session_id"),
                    "ENDPOINT": metadata.get("endpoint_id"),
                    "CONNECTION": (
                        metadata.get("provider_connection_id")
                        or metadata.get("connection_id")
                    ),
                    "ACCOUNT": (
                        metadata.get("gateway_account_id")
                        or metadata.get("account_id")
                    ),
                    "INSTRUMENT": (
                        metadata.get("instrument_id")
                        or metadata.get("security_id")
                    ),
                }.get(evidence_type)
                if not typed_ref:
                    issues.append(
                        f"{evidence_type} provider/native reference is required."
                    )

        if evidence_type == "TRADE":
            lifecycle = metadata.get("lifecycle_relationships") or {}
            if lifecycle and not any(
                lifecycle.get(name)
                for name in (
                    "entry_order_id",
                    "exit_order_id",
                    "entry_execution_id",
                    "exit_execution_id",
                    "entry_deal_id",
                    "exit_deal_id",
                )
            ):
                issues.append(
                    "TRADE lifecycle_relationships is present but contains no "
                    "recognized relationship identifiers."
                )

        return issues

    # ----------------------------------------------------------------------

    def process(
        self,
        *,
        evidence: RawEvidence,
        canonical_evidence_id: str,
        provenance: ProvenanceRecord,
    ) -> CanonicalEvidence:
        """
        Pipeline entry point.

        Produce canonical evidence.
        """
        return self.canonicalize_raw(
            evidence=evidence,
            canonical_evidence_id=canonical_evidence_id,
            provenance=provenance,
        )


__all__ = [
    "CanonicalIdentity",
    "ProviderInformation",
    "InstrumentInformation",
    "ExecutionInformation",
    "TimingInformation",
    "FinancialInformation",
    "CanonicalEvidence",
    "EvidenceCanonicalizer",
]
