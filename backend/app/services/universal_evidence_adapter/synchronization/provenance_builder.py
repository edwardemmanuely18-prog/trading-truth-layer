from __future__ import annotations

"""
Institutional Provenance Builder

The Provenance Builder constructs the complete provenance record for every
piece of evidence synchronized into the Trading Truth Layer (TTL).

Responsibilities
----------------
- Preserve broker identity
- Preserve account identity
- Preserve synchronization identity
- Preserve original provider identifiers
- Preserve the canonical TTL source engine
- Compute evidence quality metrics
- Build immutable provenance metadata

The Provenance Builder does NOT:
- Canonicalize evidence
- Verify evidence
- Publish evidence

V2 upgrade
----------
This version consumes the Desktop Evidence Contract Registry when available
and computes explainable field-level completeness without changing the
canonical evidence payload.

Important semantic rule:
- 0 / False is a PRESENT value.
- None / missing is an absence of evidence.
- REQUIRED missing fields materially reduce completeness.
- CONDITIONAL missing fields reduce completeness only when the source marks
  the field as applicable/expected; otherwise they remain "not_assessed".
- OPTIONAL missing fields do not reduce completeness.
- DERIVED fields are recorded as derived and are not treated as provider
  omissions.

The score is an evidence-completeness score, not a truth/veracity score.
"""

import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Mapping

from app.services.universal_evidence_adapter.domain.transport.raw_evidence import (
    RawEvidence,
)


logger = logging.getLogger(__name__)


# ============================================================================
# Integrity Scores
# ============================================================================

@dataclass(slots=True)
class IntegrityScores:
    """
    Quality metrics attached to synchronized evidence.

    ``overall_score`` is intentionally a materialized dataclass field rather
    than a Python-only property so it survives the provenance serialization
    path (for example ``dataclasses.asdict``) and is available to Registry
    read-model consumers without browser-side recalculation.
    """

    integrity_score: float = 100.0
    completeness_score: float = 100.0
    authenticity_score: float = 100.0
    synchronization_score: float = 100.0
    canonicalization_score: float = 100.0
    overall_score: float = field(init=False, default=100.0)

    def __post_init__(self) -> None:
        self.overall_score = round(
            (
                float(self.integrity_score) +
                float(self.completeness_score) +
                float(self.authenticity_score) +
                float(self.synchronization_score) +
                float(self.canonicalization_score)
            ) / 5.0,
            2,
        )


# ============================================================================
# Completeness Model
# ============================================================================

class FieldState(str, Enum):
    PRESENT = "present"
    MISSING_REQUIRED = "missing_required"
    MISSING_CONDITIONAL = "missing_conditional"
    MISSING_OPTIONAL = "missing_optional"
    NOT_APPLICABLE = "not_applicable"
    DERIVED = "derived"
    NOT_ASSESSED = "not_assessed"


@dataclass(slots=True)
class FieldCompleteness:
    field: str
    state: FieldState
    requirement: str
    section: str
    weight: float
    value_present: bool
    description: str = ""


@dataclass(slots=True)
class CompletenessAssessment:
    """
    Explainable completeness result for one evidence object.
    """

    evidence_type: str
    score: float = 100.0
    required_total: int = 0
    required_present: int = 0
    required_missing: int = 0
    conditional_total: int = 0
    conditional_present: int = 0
    conditional_missing: int = 0
    optional_total: int = 0
    optional_present: int = 0
    optional_missing: int = 0
    derived_present: int = 0
    not_applicable: int = 0
    fields: list[FieldCompleteness] = field(default_factory=list)

    @property
    def missing_required_fields(self) -> tuple[str, ...]:
        return tuple(
            item.field
            for item in self.fields
            if item.state == FieldState.MISSING_REQUIRED
        )

    @property
    def missing_conditional_fields(self) -> tuple[str, ...]:
        return tuple(
            item.field
            for item in self.fields
            if item.state == FieldState.MISSING_CONDITIONAL
        )

    @property
    def present_fields(self) -> tuple[str, ...]:
        return tuple(
            item.field
            for item in self.fields
            if item.state in {
                FieldState.PRESENT,
                FieldState.DERIVED,
            }
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "evidence_type": self.evidence_type,
            "score": self.score,
            "required": {
                "total": self.required_total,
                "present": self.required_present,
                "missing": self.required_missing,
            },
            "conditional": {
                "total": self.conditional_total,
                "present": self.conditional_present,
                "missing": self.conditional_missing,
            },
            "optional": {
                "total": self.optional_total,
                "present": self.optional_present,
                "missing": self.optional_missing,
            },
            "derived_present": self.derived_present,
            "not_applicable": self.not_applicable,
            "missing_required_fields": list(self.missing_required_fields),
            "missing_conditional_fields": list(self.missing_conditional_fields),
            "present_fields": list(self.present_fields),
            "fields": [
                {
                    "field": item.field,
                    "state": item.state.value,
                    "requirement": item.requirement,
                    "section": item.section,
                    "weight": item.weight,
                    "value_present": item.value_present,
                    "description": item.description,
                }
                for item in self.fields
            ],
        }


# ============================================================================
# Provenance Record
# ============================================================================

@dataclass(slots=True)
class ProvenanceRecord:

    canonical_evidence_id: str

    evidence_hash: str

    provider_name: str

    provider_platform: str

    # Canonical acquisition/source engine identifier used by claim eligibility.
    #
    # This is intentionally distinct from ``provider_platform``:
    # - provider_platform identifies the external/provider platform;
    # - source_engine identifies the TTL acquisition/production engine that
    #   supplied the evidence (for example DESKTOP_TRADING_ENGINE).
    #
    # It is optional for backward compatibility with legacy provenance rows.
    source_engine: str | None = None

    broker_server: str | None = None

    broker_account_id: str | None = None
    broker_account_name: str | None = None

    account_state: str | None = None
    account_currency: str | None = None

    workspace_id: int | None = None

    synchronization_session: str | None = None
    synchronization_batch: str | None = None
    synchronization_sequence: int | None = None

    original_ticket_id: str | None = None
    original_order_id: str | None = None
    original_deal_id: str | None = None
    original_position_id: str | None = None
    original_execution_id: str | None = None

    received_at: datetime = field(
        default_factory=lambda: datetime.now(timezone.utc)
    )

    scores: IntegrityScores = field(
        default_factory=IntegrityScores
    )

    metadata: dict[str, Any] = field(default_factory=dict)


# ============================================================================
# Provenance Builder
# ============================================================================

class ProvenanceBuilder:
    """
    Builds institutional provenance records.

    The completeness evaluator remains here because this component already
    owns evidence-quality metrics. No new engine or scoring subsystem is
    introduced.
    """

    _CONTRACT_CACHE: dict[str, Any] | None = None

    # ------------------------------------------------------------------
    # Contract loading
    # ------------------------------------------------------------------

    @classmethod
    def _load_contract_registry(cls) -> Mapping[str, Any]:
        """
        Load the Desktop Evidence Contract Registry lazily.

        Lazy import avoids forcing the UEA synchronization package to import
        the entire desktop engine during bootstrap/circular-import-sensitive
        paths.
        """
        if cls._CONTRACT_CACHE is not None:
            return cls._CONTRACT_CACHE

        try:
            from app.services.evidence_acquisition.desktop_trading_engine.models import (
                EVIDENCE_CONTRACTS,
            )
        except Exception:
            # Compatibility behavior: provenance building must remain usable
            # even when the desktop contract module is unavailable.
            cls._CONTRACT_CACHE = {}
            return cls._CONTRACT_CACHE

        cls._CONTRACT_CACHE = dict(EVIDENCE_CONTRACTS)
        return cls._CONTRACT_CACHE

    # ------------------------------------------------------------------
    # Generic raw evidence access
    # ------------------------------------------------------------------

    @staticmethod
    def _read(source: Any, *paths: str) -> Any:
        """
        Read a value from object/dict paths.

        Supports dotted paths and preserves legitimate zero/False values.
        """
        for path in paths:
            current = source
            found = True

            for part in path.split("."):
                if current is None:
                    found = False
                    break

                if isinstance(current, Mapping):
                    if part not in current:
                        found = False
                        break
                    current = current[part]
                    continue

                try:
                    current = getattr(current, part)
                except AttributeError:
                    found = False
                    break

            if found:
                return current

        return None

    @staticmethod
    def _has_value(value: Any) -> bool:
        """
        Semantic presence test.

        0, 0.0, False and empty-but-valid containers are not automatically
        treated as missing. ``None`` is the canonical missing signal.
        """
        return value is not None

    @staticmethod
    def _evidence_type_key(evidence: RawEvidence) -> str:
        value = getattr(evidence, "evidence_type", None)
        if hasattr(value, "value"):
            value = value.value

        text = str(value or "").strip().upper()
        if text.endswith("EVIDENCE"):
            text = text[:-8]

        return text

    @staticmethod
    def _field_aliases(evidence_type: str, field_name: str) -> tuple[str, ...]:
        """
        Translate canonical desktop model fields into RawEvidence paths.

        The contract registry describes canonical DesktopEvidence model fields;
        RawEvidence stores the same semantics in identity/instrument/trading/
        timing/metadata/provider structures. This alias table keeps that
        boundary explicit rather than silently guessing.
        """
        common: dict[str, tuple[str, ...]] = {
            "trade_id": (
                "trading.trade_id",
                "provider_ids.trade_id",
                "metadata.trade.trade_id",
                "custom_fields.trade_id",
            ),
            "broker_trade_id": (
                "trading.broker_trade_id",
                "custom_fields.broker_trade_id",
            ),
            "trade_reference": (
                "trading.trade_reference",
                "custom_fields.trade_reference",
            ),
            "parent_trade_id": (
                "trading.parent_trade_id",
                "custom_fields.parent_trade_id",
            ),
            "order_id": (
                "provider_ids.order_id",
                "trading.order_id",
            ),
            "execution_id": (
                "provider_ids.execution_id",
                "trading.execution_id",
            ),
            "deal_id": (
                "provider_ids.deal_id",
                "trading.deal_id",
            ),
            "position_id": (
                "provider_ids.position_id",
                "trading.position_id",
            ),
            "ticket_id": (
                "provider_ids.ticket_id",
            ),
            "symbol": (
                "instrument.symbol",
                "trading.symbol",
            ),
            "asset_class": (
                "instrument.asset_class",
            ),
            "exchange": (
                "instrument.exchange",
            ),
            "market": (
                "instrument.market",
            ),
            "side": (
                "trading.side",
            ),
            "volume": (
                "trading.volume",
                "trading.quantity",
            ),
            "quantity": (
                "trading.quantity",
                "trading.volume",
            ),
            "entry_price": (
                "trading.entry_price",
                "trading.price",
            ),
            "exit_price": (
                "trading.exit_price",
            ),
            "average_entry_price": (
                "trading.average_entry_price",
                "trading.entry_price",
            ),
            "average_exit_price": (
                "trading.average_exit_price",
                "trading.exit_price",
            ),
            "execution_price": (
                "trading.execution_price",
                "trading.price",
                "trading.entry_price",
            ),
            "execution_quantity": (
                "trading.execution_quantity",
                "trading.quantity",
                "trading.volume",
            ),
            "execution_time": (
                "timing.executed_at",
                "timing.execution_time",
                "trading.execution_time",
            ),
            "contract_size": (
                "custom_fields.contract_size",
                "trading.contract_size",
                "instrument.contract_size",
            ),
            "point_size": (
                "custom_fields.point_size",
                "trading.point_size",
                "instrument.point_size",
            ),
            "realized_pnl": (
                "custom_fields.realized_pnl",
                "trading.realized_pnl",
                "trading.profit",
            ),
            "gross_pnl": (
                "custom_fields.gross_pnl",
                "trading.gross_pnl",
            ),
            "net_pnl": (
                "custom_fields.net_pnl",
                "trading.net_pnl",
                "trading.profit",
            ),
            "net_profit": (
                "custom_fields.net_profit",
                "trading.net_profit",
                "trading.net_pnl",
                "trading.profit",
            ),
            "unrealized_pnl": (
                "trading.unrealized_pnl",
            ),
            "commission": (
                "custom_fields.commission",
                "trading.commission",
            ),
            "fees": (
                "custom_fields.fees",
                "trading.fees",
            ),
            "fee": (
                "custom_fields.fee",
                "trading.fee",
                "trading.fees",
            ),
            "swap": (
                "custom_fields.swap",
                "trading.swap",
            ),
            "slippage": (
                "custom_fields.slippage",
                "trading.slippage",
            ),
            "strategy_id": (
                "trading.strategy_id",
                "custom_fields.strategy_id",
            ),
            "strategy_name": (
                "trading.strategy_name",
                "custom_fields.strategy_name",
            ),
            "trade_status": (
                "custom_fields.trade_status",
                "trading.trade_status",
            ),
            "position_status": (
                "trading.position_status",
                "custom_fields.position_status",
            ),
            "opened_at": (
                "timing.opened_at",
                "timing.created_at",
            ),
            "closed_at": (
                "timing.closed_at",
            ),
            "created_at": (
                "timing.created_at",
            ),
            "updated_at": (
                "timing.modified_at",
            ),
            "executed_at": (
                "timing.executed_at",
            ),
            "modified_at": (
                "timing.modified_at",
            ),
            "timestamp": (
                "timing.executed_at",
                "timing.created_at",
            ),
            "synchronized_at": (
                "timing.synchronized_at",
                "metadata.synchronization.synchronized_at",
            ),
            "history_status": (
                "custom_fields.history_status",
                "raw_payload.history_status",
                "raw_payload.status",
            ),
            "from_time": (
                "timing.opened_at",
                "raw_payload.from_time",
                "raw_payload.start_time",
            ),
            "to_time": (
                "timing.closed_at",
                "raw_payload.to_time",
                "raw_payload.end_time",
            ),
            "total_orders": (
                "custom_fields.total_orders",
                "raw_payload.total_orders",
            ),
            "total_executions": (
                "custom_fields.total_executions",
                "raw_payload.total_executions",
            ),
            "total_deals": (
                "custom_fields.total_deals",
                "raw_payload.total_deals",
            ),
            "total_trades": (
                "custom_fields.total_trades",
                "raw_payload.total_trades",
            ),
            "total_positions": (
                "custom_fields.total_positions",
                "raw_payload.total_positions",
            ),
            "account_id": (
                "broker_account_id",
                "metadata.account.broker_account_id",
            ),
            "account_name": (
                "metadata.account.broker_account_name",
            ),
            "currency": (
                "metadata.account.account_currency",
                "trading.currency",
            ),
            "broker_account_id": (
                "broker_account_id",
            ),
            "account_state": (
                "account_state",
                "metadata.account.account_state",
            ),
            "provider_name": (
                "provider_name",
            ),
            "provider_platform": (
                "provider_platform",
            ),
            "canonical_evidence_id": (
                "metadata.canonical.canonical_evidence_id",
                "metadata.transport.canonical_evidence_id",
            ),
            "evidence_hash": (
                "evidence_hash",
                "metadata.transport.evidence_hash",
            ),
            "synchronization_id": (
                "synchronization_id",
                "metadata.synchronization.synchronization_id",
            ),
        }

        # Provider DEAL is the canonical fill/execution-level record for
        # adapters that do not expose a separate Execution entity. Its typed
        # RawEvidence fields use entry_price/executed_at, while the Desktop
        # Evidence contract correctly names the semantic fields price/deal_time.
        # Resolve those aliases explicitly instead of marking real fills
        # incomplete or weakening the DEAL contract.
        evidence_specific: dict[str, dict[str, tuple[str, ...]]] = {
            "DEAL": {
                "price": (
                    "trading.entry_price",
                    "trading.execution_price",
                    "trading.price",
                    "custom_fields.price",
                    "raw_payload.price",
                ),
                "deal_time": (
                    "timing.executed_at",
                    "custom_fields.deal_time",
                    "raw_payload.deal_time",
                    "raw_payload.time",
                    "raw_payload.timestamp",
                ),
            },
        }
        specific_aliases = evidence_specific.get(evidence_type, {}).get(field_name)
        if specific_aliases is not None:
            return specific_aliases

        return common.get(field_name, (
            f"custom_fields.{field_name}",
            f"trading.{field_name}",
            f"timing.{field_name}",
            f"instrument.{field_name}",
        ))

    # ------------------------------------------------------------------
    # Conditional applicability
    # ------------------------------------------------------------------

    @classmethod
    def _conditional_applicable(
        cls,
        evidence: RawEvidence,
        evidence_type: str,
        field_name: str,
    ) -> bool:
        """
        Determine whether a conditional field should be assessed.

        Provider-specific applicability can be supplied through
        ``custom_fields`` using:
            expected_fields: ["realized_pnl", ...]
            applicable_fields: ["commission", ...]
            not_applicable_fields: ["deal_id", ...]
        Evidence-type lifecycle rules provide conservative defaults.
        """
        custom = getattr(evidence, "custom_fields", None) or {}

        expected = custom.get("expected_fields")
        if isinstance(expected, (list, tuple, set)):
            if field_name in expected:
                return True

        applicable = custom.get("applicable_fields")
        if isinstance(applicable, (list, tuple, set)):
            if field_name in applicable:
                return True

        not_applicable = custom.get("not_applicable_fields")
        if isinstance(not_applicable, (list, tuple, set)):
            if field_name in not_applicable:
                return False

        # Lifecycle-specific rules.
        if evidence_type == "TRADE":
            if field_name in {
                "closed_at",
                "exit_price",
                "realized_pnl",
                "net_pnl",
                "commission",
                "fees",
                "contract_size",
                "point_size",
            }:
                return True

        if evidence_type == "POSITION":
            status = cls._read(
                evidence,
                "trading.position_status",
                "custom_fields.position_status",
            )
            if field_name == "closed_at":
                return str(status or "").upper() in {
                    "CLOSED",
                    "CLOSED_POSITION",
                    "FLAT",
                    "COMPLETED",
                }

            if field_name == "current_price":
                return True

        if evidence_type == "ORDER":
            order_type = str(
                cls._read(
                    evidence,
                    "trading.order_type",
                    "custom_fields.order_type",
                ) or ""
            ).upper()

            if field_name == "limit_price":
                return "LIMIT" in order_type

            if field_name == "stop_price":
                return "STOP" in order_type

        # By default conditional fields are not assumed applicable. This
        # prevents every provider with a different contract from being
        # penalized for fields it simply does not expose.
        return False


    _IEAN_REQUIRED_FIELDS: dict[str, tuple[str, ...]] = {
        "REVIEW": (
            "reviewer_name",
            "relationship_to_institution",
            "assessment",
            "assessment_basis",
            "attestation_statement",
        ),
        "REFERENCE": (
            "reference_provider_name",
            "relationship_to_institution",
            "relationship_period",
            "reference_statement",
            "attestation_statement",
        ),
        "COUNTERPARTY_RECORD": (
            "counterparty_name",
            "representative_name",
            "relationship_type",
            "relationship_period",
            "counterparty_statement",
            "attestation_statement",
        ),
        "EXTERNAL_VALIDATION": (
            "validator_name",
            "validation_type",
            "validation_status",
            "effective_date",
            "validation_statement",
            "attestation_statement",
        ),
    }

    # ------------------------------------------------------------------
    # IEAN external-attestation completeness
    # ------------------------------------------------------------------

    @classmethod
    def _assess_iean_completeness(
        cls,
        evidence: RawEvidence,
    ) -> CompletenessAssessment:
        """Assess the structural IEAN attestation contract, not truthfulness."""
        evidence_type = cls._evidence_type_key(evidence)
        assessment = CompletenessAssessment(evidence_type=evidence_type)
        required = cls._IEAN_REQUIRED_FIELDS.get(evidence_type, ())

        for field_name in required:
            value = cls._read(
                evidence,
                f"custom_fields.{field_name}",
                f"raw_payload.{field_name}",
            )
            present = cls._has_value(value)
            state = FieldState.PRESENT if present else FieldState.MISSING_REQUIRED
            assessment.required_total += 1
            if present:
                assessment.required_present += 1
            else:
                assessment.required_missing += 1
            assessment.fields.append(
                FieldCompleteness(
                    field=field_name,
                    state=state,
                    requirement="required",
                    section="IEAN Attestation",
                    weight=1.0,
                    value_present=present,
                    description="Required field for the IEAN semantic evidence contract.",
                )
            )

        if assessment.required_total == 0:
            assessment.score = 100.0
        else:
            assessment.score = round(
                (assessment.required_present / assessment.required_total) * 100.0,
                2,
            )

        return assessment

    # ------------------------------------------------------------------
    # Field-level assessment
    # ------------------------------------------------------------------

    @classmethod
    def assess_completeness(
        cls,
        evidence: RawEvidence,
    ) -> CompletenessAssessment:
        """
        Assess one RawEvidence object against its canonical Desktop Evidence
        Contract.
        """
        evidence_type = cls._evidence_type_key(evidence)
        if evidence_type in cls._IEAN_REQUIRED_FIELDS:
            return cls._assess_iean_completeness(evidence)

        contracts = cls._load_contract_registry()

        contract = contracts.get(evidence_type)
        if contract is None:
            return CompletenessAssessment(
                evidence_type=evidence_type or "UNKNOWN",
                score=100.0,
            )

        assessment = CompletenessAssessment(
            evidence_type=evidence_type,
        )

        # Import lazily so this module remains compatible with contract
        # versions loaded by the application.
        for rule in contract.fields:
            value = None
            aliases = cls._field_aliases(evidence_type, rule.field)

            for alias in aliases:
                candidate = cls._read(evidence, alias)
                if candidate is not None:
                    value = candidate
                    break

            present = cls._has_value(value)
            requirement = getattr(rule.requirement, "value", str(rule.requirement))

            if requirement == "required":
                assessment.required_total += 1
                if present:
                    state = FieldState.PRESENT
                    assessment.required_present += 1
                else:
                    state = FieldState.MISSING_REQUIRED
                    assessment.required_missing += 1

            elif requirement == "conditional":
                assessment.conditional_total += 1

                if present:
                    state = FieldState.PRESENT
                    assessment.conditional_present += 1
                elif cls._conditional_applicable(
                    evidence,
                    evidence_type,
                    rule.field,
                ):
                    state = FieldState.MISSING_CONDITIONAL
                    assessment.conditional_missing += 1
                else:
                    state = FieldState.NOT_ASSESSED
                    assessment.not_applicable += 1

            elif requirement == "optional":
                assessment.optional_total += 1
                if present:
                    state = FieldState.PRESENT
                    assessment.optional_present += 1
                else:
                    state = FieldState.MISSING_OPTIONAL
                    assessment.optional_missing += 1

            elif requirement == "derived":
                if present:
                    state = FieldState.DERIVED
                    assessment.derived_present += 1
                else:
                    state = FieldState.NOT_ASSESSED
                    assessment.not_applicable += 1

            else:
                state = FieldState.NOT_ASSESSED
                assessment.not_applicable += 1

            assessment.fields.append(
                FieldCompleteness(
                    field=rule.field,
                    state=state,
                    requirement=requirement,
                    section=rule.section,
                    weight=float(rule.weight),
                    value_present=present,
                    description=rule.description,
                )
            )

        # Weighted completeness:
        # Required fields carry full importance.
        # Applicable conditional fields carry their declared weight.
        # Optional and non-applicable fields do not reduce score.
        #
        # This intentionally makes a missing conditional P&L field on a
        # provider that does not expose it a visible limitation only when the
        # source declares it applicable/expected.
        required_weight = sum(
            item.weight
            for item in assessment.fields
            if item.requirement == "required"
        )

        required_earned = sum(
            item.weight
            for item in assessment.fields
            if (
                item.requirement == "required"
                and item.state in {
                    FieldState.PRESENT,
                    FieldState.DERIVED,
                }
            )
        )

        conditional_weight = sum(
            item.weight
            for item in assessment.fields
            if (
                item.requirement == "conditional"
                and item.state in {
                    FieldState.PRESENT,
                    FieldState.MISSING_CONDITIONAL,
                }
            )
        )

        conditional_earned = sum(
            item.weight
            for item in assessment.fields
            if (
                item.requirement == "conditional"
                and item.state == FieldState.PRESENT
            )
        )

        denominator = required_weight + conditional_weight

        if denominator <= 0.0:
            assessment.score = 100.0
        else:
            assessment.score = round(
                max(
                    0.0,
                    min(
                        100.0,
                        (
                            (required_earned + conditional_earned)
                            / denominator
                        ) * 100.0,
                    ),
                ),
                2,
            )

        return assessment

    # ------------------------------------------------------------------
    # Score application
    # ------------------------------------------------------------------

    @staticmethod
    def _score_completeness(
        assessment: CompletenessAssessment,
    ) -> float:
        return float(assessment.score)

    # ------------------------------------------------------------------
    # Canonical source-engine resolution
    # ------------------------------------------------------------------

    @classmethod
    def _canonical_source_engine(cls, value: Any) -> str | None:
        """
        Normalize an explicitly supplied source-engine identifier.

        Only known TTL acquisition/production engines are accepted here.
        Unknown values are returned as ``None`` rather than being guessed,
        preserving provenance integrity.
        """
        if value is None:
            return None

        text = str(value).strip().upper()
        if not text:
            return None

        # A source-engine value may include a reporting acquisition suffix,
        # e.g. ``PROVIDER_REPORTING:AUTHENTICATED_ACCOUNT_RUNTIME``.
        prefix = text.split(":", 1)[0].strip()

        aliases = {
            "DESKTOP_TRADING_ENGINE": "DESKTOP_TRADING_ENGINE",
            "DESKTOP TRADING ENGINE": "DESKTOP_TRADING_ENGINE",
            "DESKTOP_ENGINE": "DESKTOP_TRADING_ENGINE",
            "DESKTOP ENGINE": "DESKTOP_TRADING_ENGINE",
            "DESKTOP": "DESKTOP_TRADING_ENGINE",
            "DESKTOP_SYNC": "DESKTOP_TRADING_ENGINE",
            "GATEWAY_ENGINE": "GATEWAY_ENGINE",
            "GATEWAY ENGINE": "GATEWAY_ENGINE",
            "GATEWAY": "GATEWAY_ENGINE",
            "GATEWAY_SYNC": "GATEWAY_ENGINE",
            "FINANCIAL_ENGINE": "FINANCIAL_ENGINE",
            "FINANCIAL ENGINE": "FINANCIAL_ENGINE",
            "FINANCIAL": "FINANCIAL_ENGINE",
            "FINANCIAL_SYNC": "FINANCIAL_ENGINE",
            "PROVIDER_REPORTING_ENGINE": "PROVIDER_REPORTING_ENGINE",
            "PROVIDER REPORTING ENGINE": "PROVIDER_REPORTING_ENGINE",
            "PROVIDER_REPORTING": "PROVIDER_REPORTING_ENGINE",
            "PROVIDER REPORTING": "PROVIDER_REPORTING_ENGINE",
            "PROVIDER-REPORTING": "PROVIDER_REPORTING_ENGINE",
            "PROVIDER-REPORTING-ENGINE": "PROVIDER_REPORTING_ENGINE",
            "REPORTING": "PROVIDER_REPORTING_ENGINE",
            "IEAN_EXTERNAL_ACQUISITION": "IEAN_EXTERNAL_ACQUISITION",
            "IEAN_EXTERNAL": "IEAN_EXTERNAL_ACQUISITION",
            "IEAN": "IEAN_EXTERNAL_ACQUISITION",
            "IEAN_EXTERNAL_ENGINE": "IEAN_EXTERNAL_ACQUISITION",
        }

        return aliases.get(text) or aliases.get(prefix)

    @classmethod
    def _resolve_source_engine(
        cls,
        evidence: RawEvidence,
    ) -> str | None:
        """
        Resolve the canonical TTL source engine without inventing provenance.

        Resolution order:
            1. Explicit source-engine metadata supplied by acquisition.
            2. Explicit custom/raw payload source-engine metadata.
            3. Canonical provider-platform label when it unambiguously names
               one of the TTL engines.

        The final fallback is intentionally conservative: an unknown
        provider/platform does not become a source engine by inference.
        """
        candidates = (
            cls._read(
                evidence,
                "metadata.additional_metadata.source_engine",
                "metadata.additional_metadata.acquisition_engine",
                "metadata.additional_metadata.engine",
            ),
            cls._read(
                evidence,
                "custom_fields.source_engine",
                "custom_fields.acquisition_engine",
                "custom_fields.engine",
            ),
            cls._read(
                evidence,
                "raw_payload.source_engine",
                "raw_payload.acquisition_engine",
                "raw_payload.engine",
            ),
        )

        for candidate in candidates:
            normalized = cls._canonical_source_engine(candidate)
            if normalized is not None:
                return normalized

        # Provider Reporting and the existing engines may also carry the
        # engine identity in the provider-platform field at the transport
        # boundary. This fallback remains conservative because only canonical
        # engine labels are accepted by _canonical_source_engine().
        return cls._canonical_source_engine(
            cls._read(evidence, "metadata.provider.provider_platform")
        )

    # ------------------------------------------------------------------
    # Main build
    # ------------------------------------------------------------------

    def build(
        self,
        *,
        canonical_evidence_id: str,
        evidence_hash: str,
        provider_name: str,
        provider_platform: str,
        source_engine: str | None = None,
        broker_server: str | None = None,
        broker_account_id: str | None = None,
        broker_account_name: str | None = None,
        account_state: str | None = None,
        account_currency: str | None = None,
        workspace_id: int | None = None,
        synchronization_session: str | None = None,
        synchronization_batch: str | None = None,
        synchronization_sequence: int | None = None,
        original_ticket_id: str | None = None,
        original_order_id: str | None = None,
        original_deal_id: str | None = None,
        original_position_id: str | None = None,
        original_execution_id: str | None = None,
        metadata: dict[str, Any] | None = None,
        completeness: CompletenessAssessment | None = None,
    ) -> ProvenanceRecord:
        """
        Construct a provenance record.

        ``completeness`` may be supplied by ``build_from_raw`` or an upstream
        orchestration path. The assessment is serialized into metadata so it
        is available to Registry/read-model consumers without altering the
        canonical evidence hash.
        """
        combined_metadata = dict(metadata or {})

        canonical_source_engine = self._canonical_source_engine(
            source_engine
        )

        # Keep a metadata alias for backward/read-model compatibility while
        # also exposing the canonical value as a first-class provenance field.
        if canonical_source_engine is not None:
            combined_metadata.setdefault(
                "source_engine",
                canonical_source_engine,
            )

        if completeness is not None:
            combined_metadata["evidence_completeness"] = completeness.to_dict()

        scores = IntegrityScores(
            completeness_score=(
                self._score_completeness(completeness)
                if completeness is not None
                else 100.0
            )
        )

        return ProvenanceRecord(
            canonical_evidence_id=canonical_evidence_id,
            evidence_hash=evidence_hash,
            provider_name=provider_name,
            provider_platform=provider_platform,
            source_engine=canonical_source_engine,
            broker_server=broker_server,
            broker_account_id=broker_account_id,
            broker_account_name=broker_account_name,
            account_state=account_state,
            account_currency=account_currency,
            workspace_id=workspace_id,
            synchronization_session=synchronization_session,
            synchronization_batch=synchronization_batch,
            synchronization_sequence=synchronization_sequence,
            original_ticket_id=original_ticket_id,
            original_order_id=original_order_id,
            original_deal_id=original_deal_id,
            original_position_id=original_position_id,
            original_execution_id=original_execution_id,
            scores=scores,
            metadata=combined_metadata,
        )

    def validate(
        self,
        provenance: ProvenanceRecord,
    ) -> list[str]:
        """
        Validate a provenance record.
        """

        issues: list[str] = []

        if not provenance.provider_name:
            issues.append("Provider name is required.")

        if not provenance.provider_platform:
            issues.append("Provider platform is required.")

        if not provenance.evidence_hash:
            issues.append("Evidence hash is required.")

        if not provenance.canonical_evidence_id:
            issues.append("Canonical evidence ID is required.")

        if provenance.scores.completeness_score < 0.0:
            issues.append("Completeness score cannot be negative.")

        if provenance.scores.completeness_score > 100.0:
            issues.append("Completeness score cannot exceed 100.")

        if provenance.scores.overall_score < 0.0:
            issues.append("Overall score cannot be negative.")

        if provenance.scores.overall_score > 100.0:
            issues.append("Overall score cannot exceed 100.")

        return issues

    def build_from_raw(
        self,
        *,
        canonical_evidence_id: str,
        evidence: RawEvidence,
    ) -> ProvenanceRecord:
        """
        Build provenance directly from RawEvidence and evaluate its field
        completeness using the canonical Desktop Evidence Contract.
        """
        from app.services.universal_evidence_adapter.domain.transport.artifact_lineage import (
            PROVIDER_REPORTING_ARTIFACT_LINEAGE_KEY,
            validate_provider_reporting_artifact_lineage,
        )

        completeness = self.assess_completeness(evidence)
        source_engine = self._resolve_source_engine(evidence)
        provenance_metadata = {
            "completeness_contract": (
                "iean_external_v1"
                if self._evidence_type_key(evidence) in self._IEAN_REQUIRED_FIELDS
                else "desktop_v2"
            ),
            "completeness_version": "1.0",
        }
        additional_metadata = getattr(evidence.metadata, "additional_metadata", None)
        additional_metadata = additional_metadata if isinstance(additional_metadata, dict) else {}
        custom_fields = getattr(evidence, "custom_fields", None)
        custom_fields = custom_fields if isinstance(custom_fields, dict) else {}
        provider_lineage = additional_metadata.get(PROVIDER_REPORTING_ARTIFACT_LINEAGE_KEY)
        if provider_lineage is None:
            provider_lineage = custom_fields.get(PROVIDER_REPORTING_ARTIFACT_LINEAGE_KEY)
        if provider_lineage is not None:
            provenance_metadata[PROVIDER_REPORTING_ARTIFACT_LINEAGE_KEY] = (
                validate_provider_reporting_artifact_lineage(
                    provider_lineage,
                    workspace_id=evidence.metadata.workspace.workspace_id,
                )
            )

        logger.debug(
            "Resolved source engine for provenance",
            extra={
                "evidence_type": self._evidence_type_key(evidence),
                "source_engine": source_engine,
                "canonical_evidence_id": canonical_evidence_id,
            },
        )

        provenance = self.build(
            canonical_evidence_id=canonical_evidence_id,
            evidence_hash=evidence.evidence_hash or "",
            provider_name=evidence.provider_name,
            provider_platform=evidence.provider_platform,
            source_engine=source_engine,
            broker_server=evidence.metadata.provider.broker_server,
            broker_account_id=evidence.broker_account_id,
            broker_account_name=evidence.metadata.account.broker_account_name,
            account_state=evidence.account_state,
            account_currency=evidence.metadata.account.account_currency,
            workspace_id=evidence.metadata.workspace.workspace_id,
            synchronization_session=evidence.metadata.synchronization.synchronization_session,
            synchronization_batch=evidence.metadata.synchronization.synchronization_batch,
            synchronization_sequence=evidence.metadata.synchronization.synchronization_sequence,
            original_ticket_id=evidence.provider_ids.ticket_id,
            original_order_id=evidence.provider_ids.order_id,
            original_deal_id=evidence.provider_ids.deal_id,
            original_position_id=evidence.provider_ids.position_id,
            original_execution_id=evidence.provider_ids.execution_id,
            metadata=provenance_metadata,
            completeness=completeness,
        )

        return provenance

    # ----------------------------------------------------------------------

    def process(
        self,
        *,
        canonical_evidence_id: str,
        evidence: RawEvidence,
    ) -> ProvenanceRecord:
        """
        Pipeline entry point.

        Construct institutional provenance and attach an explainable
        completeness assessment.
        """

        return self.build_from_raw(
            canonical_evidence_id=canonical_evidence_id,
            evidence=evidence,
        )


# ============================================================================
# Backwards Compatibility
# ============================================================================

EvidenceProvenanceBuilder = ProvenanceBuilder


__all__ = [
    "FieldState",
    "FieldCompleteness",
    "CompletenessAssessment",
    "IntegrityScores",
    "ProvenanceRecord",
    "ProvenanceBuilder",
    "EvidenceProvenanceBuilder",
]
