from __future__ import annotations

"""
TTL V2 claim evidence eligibility.

This module is deliberately non-computational.

Responsibilities:
    Claim Type + canonical UCS evidence matrix + Claim Scope
        -> map Registry evidence to claim requirements, then classify each
           object as eligible or excluded without discarding mapped evidence.

Non-responsibilities:
    - acquiring/provider evidence
    - registering evidence
    - reconciling evidence
    - calculating TPS metrics
    - calculating TVS verification
    - deciding institutional sufficiency

The canonical CLAIM_EVIDENCE_MATRIX remains the source of truth for the
claim-type -> evidence requirement mapping.
"""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Mapping, Sequence

from .models import (
    CLAIM_EVIDENCE_MATRIX,
    ClaimScope,
    ClaimType,
    EvidenceOrigin,
    EvidenceRequirement,
    EvidenceRequirementLevel,
    EvidenceRole,
)


SEMANTIC_COLLECTION_ALIASES: dict[str, str] = {
    "trade": "trades", "trades": "trades",
    "order": "orders", "orders": "orders",
    "execution": "executions", "executions": "executions",
    "deal": "deals", "deals": "deals",
    "position": "positions", "positions": "positions",
    "symbol": "symbols", "symbols": "symbols",
    "price": "prices", "prices": "prices",
    "quote": "quotes", "quotes": "quotes",
    "market_data": "market_data", "marketdata": "market_data",
    "balance": "balances", "balances": "balances",
    "equity": "equities", "equities": "equities",
    "margin": "margins", "margins": "margins",
    "buying_power": "buying_power",
    "cash_balance": "cash_balances", "cash_balances": "cash_balances",
    "cash_transfer": "cash_transfers", "cash_transfers": "cash_transfers",
    "funding_event": "funding_events", "funding_events": "funding_events",
    "settlement_instruction": "settlement_instructions", "settlement_instructions": "settlement_instructions",
    "settlement_confirmation": "settlement_confirmations", "settlement_confirmations": "settlement_confirmations",
    "custody_holding": "custody_holdings", "custody_holdings": "custody_holdings",
    "corporate_action": "corporate_actions", "corporate_actions": "corporate_actions",
    "bank_statement": "bank_statements", "bank_statements": "bank_statements",
    "letter_of_credit": "letters_of_credit", "letters_of_credit": "letters_of_credit",
    "bank_guarantee": "bank_guarantees", "bank_guarantees": "bank_guarantees",
    "collateral": "collateral", "payment": "payments", "payments": "payments",
}


class EvidenceEligibilityError(ValueError):
    """Raised when evidence eligibility cannot be evaluated safely."""


@dataclass(frozen=True, slots=True)
class EvidenceEligibilityRecord:
    """One canonical Registry object evaluated against a claim contract."""

    evidence_id: str
    eligible: bool
    matched_requirements: tuple[str, ...] = ()
    excluded_reasons: tuple[str, ...] = ()
    evidence_type: str | None = None
    origin: str | None = None
    source_engine: str | None = None
    requirement_levels: tuple[str, ...] = ()
    roles: tuple[str, ...] = ()
    metadata: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class ClaimEvidenceEligibilityResult:
    """Deterministic claim-scoped evidence-selection result."""

    claim_type: ClaimType
    scope: ClaimScope
    records: tuple[EvidenceEligibilityRecord, ...]
    eligible_evidence: Mapping[str, tuple[Any, ...]]
    excluded_evidence: Mapping[str, tuple[Any, ...]]
    requirements: tuple[EvidenceRequirement, ...]
    matched_requirement_keys: tuple[str, ...]
    missing_required_requirements: tuple[str, ...]
    counts: Mapping[str, int]
    metadata: Mapping[str, Any] = field(default_factory=dict)
    # All evidence objects mapped to this claim contract, including objects
    # excluded by scope or other eligibility gates.
    claim_evidence: Mapping[str, tuple[Any, ...]] = field(default_factory=dict)

    @property
    def mapped_count(self) -> int:
        return sum(len(items) for items in self.claim_evidence.values())

    @property
    def eligible_count(self) -> int:
        return sum(len(items) for items in self.eligible_evidence.values())

    @property
    def excluded_count(self) -> int:
        return sum(len(items) for items in self.excluded_evidence.values())


class ClaimEvidenceEligibilityResolver:
    """
    Canonical claim evidence eligibility resolver.

    The resolver consumes an already-materialized Evidence Registry context.
    The context may be either a mapping with an ``evidence`` mapping or an
    object exposing an ``evidence`` attribute.
    """

    def __init__(
        self,
        *,
        evidence_matrix: Mapping[ClaimType, Sequence[EvidenceRequirement]] | None = None,
    ) -> None:
        self._matrix = evidence_matrix or CLAIM_EVIDENCE_MATRIX

    def resolve(
        self,
        *,
        claim_type: ClaimType,
        scope: ClaimScope,
        registry_context: Any,
    ) -> ClaimEvidenceEligibilityResult:
        requirements = tuple(self._matrix.get(claim_type, ()))
        if not requirements:
            raise EvidenceEligibilityError(
                f"No canonical evidence requirements exist for {claim_type.value}."
            )

        envelope = self._normalize_registry_context(registry_context)
        evidence_map = envelope["evidence"]

        required_types = {
            self._semantic_key(str(req.evidence_type))
            for req in requirements
            if req.evidence_type
        }

        # The Evidence Registry may expose a workspace snapshot containing many
        # collections. Select only collections that can satisfy this claim type
        # BEFORE evaluating individual objects. This is the critical claim-scope
        # boundary: irrelevant workspace collections never enter the claim
        # eligibility pass.
        claim_domain = self._semantic_key(claim_type.value)
        relevant_collections: list[tuple[str, Sequence[Any]]] = []
        for collection_key, objects in evidence_map.items():
            semantic_key = self._semantic_key(collection_key)
            if (
                semantic_key in required_types
                or semantic_key == claim_domain
            ):
                relevant_collections.append((collection_key, objects))

        claim_evidence: dict[str, list[Any]] = {}
        eligible: dict[str, list[Any]] = {}
        excluded: dict[str, list[Any]] = {}
        records: list[EvidenceEligibilityRecord] = []
        matched_keys: set[str] = set()

        for collection_key, objects in relevant_collections:
            for obj in objects:
                matches = self._match_requirements(
                    obj,
                    requirements,
                    collection_key=collection_key,
                )

                # Mapping answers "does this registered evidence class belong
                # to this claim contract?" independently of scope eligibility.
                if matches:
                    claim_key = self._semantic_collection_key(
                        collection_key=collection_key,
                        evidence_type=self._evidence_type(obj),
                    )
                    claim_evidence.setdefault(
                        claim_key,
                        [],
                    ).append(obj)

                record = self._evaluate_object(
                    obj=obj,
                    collection_key=collection_key,
                    scope=scope,
                    matches=matches,
                )
                records.append(record)

                if record.eligible:
                    semantic_key = self._semantic_collection_key(
                        collection_key=collection_key,
                        evidence_type=record.evidence_type,
                    )
                    eligible.setdefault(
                        semantic_key,
                        [],
                    ).append(obj)
                    matched_keys.update(record.matched_requirements)
                else:
                    excluded.setdefault(
                        collection_key,
                        [],
                    ).append(obj)

        required_keys = {
            self._requirement_key(requirement)
            for requirement in requirements
            if requirement.level == EvidenceRequirementLevel.REQUIRED
        }
        missing_required = tuple(
            sorted(required_keys - matched_keys)
        )

        mapped_by_requirement: dict[str, int] = {}
        eligible_by_requirement: dict[str, int] = {}
        excluded_by_requirement: dict[str, int] = {}

        for record in records:
            for requirement_key in record.matched_requirements:
                mapped_by_requirement[requirement_key] = (
                    mapped_by_requirement.get(requirement_key, 0) + 1
                )
                if record.eligible:
                    eligible_by_requirement[requirement_key] = (
                        eligible_by_requirement.get(requirement_key, 0) + 1
                    )
                else:
                    excluded_by_requirement[requirement_key] = (
                        excluded_by_requirement.get(requirement_key, 0) + 1
                    )

        requirement_status: dict[str, dict[str, Any]] = {}
        for requirement in requirements:
            key = self._requirement_key(requirement)
            mapped_count = mapped_by_requirement.get(key, 0)
            eligible_count = eligible_by_requirement.get(key, 0)
            excluded_count = excluded_by_requirement.get(key, 0)

            if eligible_count > 0:
                availability_state = "ELIGIBLE"
            elif mapped_count > 0:
                availability_state = "MAPPED_BUT_NOT_ELIGIBLE"
            else:
                availability_state = "UNAVAILABLE"

            requirement_status[key] = {
                "level": self._enum_value(requirement.level),
                "role": self._enum_value(requirement.role),
                "origin": self._enum_value(requirement.origin),
                "source_engines": tuple(
                    self._normalize_engine(engine)
                    for engine in (requirement.source_engines or ())
                ),
                "mapped": mapped_count > 0,
                "mapped_count": mapped_count,
                "eligible_count": eligible_count,
                "excluded_count": excluded_count,
                "availability_state": availability_state,
                "matched": key in matched_keys,
                "required_missing": (
                    key in missing_required
                    and requirement.level == EvidenceRequirementLevel.REQUIRED
                ),
            }

        workspace_evidence_total = (
            envelope.get("evidence_profile", {}).get("total_objects")
            if isinstance(
                envelope.get("evidence_profile"),
                Mapping,
            )
            else None
        )

        return ClaimEvidenceEligibilityResult(
            claim_type=claim_type,
            scope=scope,
            records=tuple(records),
            claim_evidence={
                key: tuple(value)
                for key, value in claim_evidence.items()
            },
            eligible_evidence={
                key: tuple(value)
                for key, value in eligible.items()
            },
            excluded_evidence={
                key: tuple(value)
                for key, value in excluded.items()
            },
            requirements=requirements,
            matched_requirement_keys=tuple(
                sorted(matched_keys)
            ),
            missing_required_requirements=missing_required,
            counts={
                "registered": sum(
                    len(items)
                    for _, items in relevant_collections
                ),
                "mapped": sum(
                    len(items)
                    for items in claim_evidence.values()
                ),
                "eligible": sum(
                    len(items)
                    for items in eligible.values()
                ),
                "excluded": sum(
                    len(items)
                    for items in excluded.values()
                ),
                "required_requirements": len(required_keys),
                "missing_required_requirements": len(missing_required),
            },
            metadata={
                "claim_type": claim_type.value,
                "scope": self._scope_metadata(scope),
                "required_evidence_types": tuple(
                    self._requirement_key(requirement)
                    for requirement in requirements
                ),
                "required_evidence_types_only": tuple(
                    self._requirement_key(requirement)
                    for requirement in requirements
                    if requirement.level == EvidenceRequirementLevel.REQUIRED
                ),
                "claim_evidence_by_type": {
                    key: len(value)
                    for key, value in claim_evidence.items()
                },
                "claim_evidence_types": tuple(
                    sorted(claim_evidence.keys())
                ),
                "eligible_evidence_by_type": {
                    key: len(value)
                    for key, value in eligible.items()
                },
                "eligible_evidence_types": tuple(
                    sorted(eligible.keys())
                ),
                "excluded_evidence_by_type": {
                    key: len(value)
                    for key, value in excluded.items()
                },
                "requirement_status": requirement_status,
                "unresolved_source_engine_evidence_count": sum(
                    1
                    for record in records
                    if record.eligible and not record.source_engine
                ),
                "eligible_source_engines": tuple(
                    sorted(
                        {
                            record.source_engine
                            for record in records
                            if record.eligible and record.source_engine
                        }
                    )
                ),
                "registry_snapshot_id": envelope.get(
                    "metadata",
                    {},
                ).get("registry_snapshot_id")
                or envelope.get("source_snapshot_id"),
                "claim_scoped_collection_count": len(
                    relevant_collections
                ),
                "claim_scoped": True,
                "workspace_evidence_total": workspace_evidence_total,
            },
        )


    def _match_requirements(
        self,
        obj: Any,
        requirements: Sequence[EvidenceRequirement],
        *,
        collection_key: str | None = None,
    ) -> tuple[EvidenceRequirement, ...]:
        evidence_type = self._evidence_type(obj)
        if not evidence_type and collection_key:
            evidence_type = collection_key
        origin = self._origin(obj)
        source_engine = self._source_engine(obj)

        matched: list[EvidenceRequirement] = []
        for requirement in requirements:
            type_match = (
                not requirement.evidence_type
                or self._semantic_key(requirement.evidence_type)
                == self._semantic_key(evidence_type)
            )
            required_origin = self._canonical_text(requirement.origin).lower()
            observed_origin = self._canonical_text(origin).lower()
            origin_match = (
                not requirement.origin
                or required_origin == observed_origin
            )

            required_engines = {
                self._canonical_text(engine).upper()
                for engine in (requirement.source_engines or ())
                if self._canonical_text(engine)
            }
            observed_engine = self._canonical_text(source_engine).upper()

            # Source-engine constraints are contractual, but representation is
            # not: canonical records may carry an Enum, a qualified Enum name,
            # or a plain string. Normalize all forms before comparison.
            source_match = (
                not required_engines
                or observed_engine in required_engines
            )

            if type_match and origin_match and source_match:
                matched.append(requirement)
            
        return tuple(matched)

    def _evaluate_object(
        self,
        *,
        obj: Any,
        collection_key: str,
        scope: ClaimScope,
        matches: Sequence[EvidenceRequirement],
    ) -> EvidenceEligibilityRecord:
        evidence_id = self._evidence_id(obj, collection_key)
        evidence_type = self._evidence_type(obj)
        origin = self._origin(obj)
        source_engine = self._source_engine(obj)

        reasons: list[str] = []
        matched_keys: list[str] = []

        if not matches:
            reasons.append("CLAIM_TYPE_EVIDENCE_MAPPING_MISMATCH")

        else:
            for requirement in matches:
                matched_keys.append(self._requirement_key(requirement))

        scope_reason = self._scope_exclusion_reason(obj, scope)
        if scope_reason:
            reasons.append(scope_reason)

        eligible = bool(matches) and not reasons

        levels = tuple(
            sorted({requirement.level.value for requirement in matches})
        )
        roles = tuple(
            sorted({requirement.role.value for requirement in matches})
        )

        return EvidenceEligibilityRecord(
            evidence_id=evidence_id,
            eligible=eligible,
            matched_requirements=tuple(sorted(set(matched_keys))),
            excluded_reasons=tuple(dict.fromkeys(reasons)),
            evidence_type=evidence_type,
            origin=origin,
            source_engine=source_engine,
            requirement_levels=levels,
            roles=roles,
            metadata={
                "collection": collection_key,
            },
        )

    def _scope_exclusion_reason(
        self,
        obj: Any,
        scope: ClaimScope,
    ) -> str | None:
        timestamp = self._timestamp(obj)

        period_start = self._scope_datetime(scope.period_start)
        period_end = self._scope_datetime(scope.period_end)

        if scope.period_start is not None:
            if period_start is None:
                return "INVALID_CLAIM_SCOPE_PERIOD_START"

            if timestamp is None:
                return "TIMESTAMP_REQUIRED_FOR_CLAIM_SCOPE"

            if self._datetime_outside_lower_bound(timestamp, period_start):
                return "OUTSIDE_TEMPORAL_SCOPE"

        if scope.period_end is not None:
            if period_end is None:
                return "INVALID_CLAIM_SCOPE_PERIOD_END"

            if timestamp is None:
                return "TIMESTAMP_REQUIRED_FOR_CLAIM_SCOPE"

            if self._datetime_outside_upper_bound(timestamp, period_end):
                return "OUTSIDE_TEMPORAL_SCOPE"

        member_id = self._first_value(obj, "member_id")
        if scope.member_ids and member_id is not None:
            if int(member_id) not in set(scope.member_ids):
                return "OUTSIDE_MEMBER_SCOPE"

        account_id = self._first_value(obj, "account_id", "account")
        if scope.account_ids and account_id is not None:
            if str(account_id) not in set(scope.account_ids):
                return "OUTSIDE_ACCOUNT_SCOPE"

        symbol = self._first_value(obj, "symbol", "asset", "instrument")
        if scope.symbols and symbol is not None:
            normalized = {str(value).upper() for value in scope.symbols}
            if str(symbol).upper() not in normalized:
                return "OUTSIDE_SYMBOL_SCOPE"

        strategy = self._first_value(
            obj,
            "strategy_tag",
            "strategy",
            "strategy_name",
        )
        if getattr(scope, "strategies", ()) and strategy is not None:
            normalized = {str(value) for value in scope.strategies}
            if str(strategy) not in normalized:
                return "OUTSIDE_STRATEGY_SCOPE"

        currency = self._first_value(
            obj,
            "currency",
            "quote_currency",
            "base_currency",
        )
        if getattr(scope, "currencies", ()) and currency is not None:
            normalized = {str(value).upper() for value in scope.currencies}
            if str(currency).upper() not in normalized:
                return "OUTSIDE_CURRENCY_SCOPE"

        jurisdiction = self._first_value(
            obj,
            "jurisdiction",
            "country",
            "region",
        )
        if getattr(scope, "jurisdictions", ()) and jurisdiction is not None:
            normalized = {str(value) for value in scope.jurisdictions}
            if str(jurisdiction) not in normalized:
                return "OUTSIDE_JURISDICTION_SCOPE"

        return None

    @staticmethod
    def _scope_datetime(value: str | None) -> datetime | None:
        if value is None:
            return None

        if isinstance(value, datetime):
            return value

        try:
            return datetime.fromisoformat(
                value.replace("Z", "+00:00")
            )
        except (TypeError, ValueError):
            return None


    @staticmethod
    def _datetime_outside_lower_bound(
        timestamp: datetime,
        boundary: datetime,
    ) -> bool:
        timestamp, boundary = (
            ClaimEvidenceEligibilityResolver._align_datetime_pair(
                timestamp,
                boundary,
            )
        )
        return timestamp < boundary


    @staticmethod
    def _datetime_outside_upper_bound(
        timestamp: datetime,
        boundary: datetime,
    ) -> bool:
        timestamp, boundary = (
            ClaimEvidenceEligibilityResolver._align_datetime_pair(
                timestamp,
                boundary,
            )
        )
        return timestamp > boundary


    @staticmethod
    def _align_datetime_pair(
        timestamp: datetime,
        boundary: datetime,
    ) -> tuple[datetime, datetime]:
        """
        Normalize naive/aware datetime combinations before comparison.

        Canonical UCS scope dates are expected to represent UTC when no
        timezone is explicitly supplied.
        """
        if timestamp.tzinfo is None and boundary.tzinfo is None:
            return timestamp, boundary

        if timestamp.tzinfo is None:
            timestamp = timestamp.replace(tzinfo=boundary.tzinfo)

        elif boundary.tzinfo is None:
            boundary = boundary.replace(tzinfo=timestamp.tzinfo)

        return timestamp, boundary

    @staticmethod
    def _normalize_registry_context(registry_context: Any) -> dict[str, Any]:
        if registry_context is None:
            raise EvidenceEligibilityError(
                "Evidence Registry context cannot be None."
            )

        if isinstance(registry_context, Mapping):
            envelope = dict(registry_context)
        else:
            envelope = {
                "evidence": getattr(registry_context, "evidence", None),
                "metadata": getattr(registry_context, "metadata", {}),
                "source_snapshot_id": getattr(
                    registry_context,
                    "source_snapshot_id",
                    None,
                ),
            }

        evidence = envelope.get("evidence")
        if not isinstance(evidence, Mapping):
            raise EvidenceEligibilityError(
                "Evidence Registry context must provide an 'evidence' mapping."
            )

        normalized = {
            str(key): tuple(value or ())
            for key, value in evidence.items()
        }
        envelope["evidence"] = normalized
        envelope["metadata"] = dict(envelope.get("metadata") or {})
        return envelope

    @staticmethod
    def _scope_metadata(scope: ClaimScope) -> dict[str, Any]:
        values: dict[str, Any] = {}
        for name in (
            "period_start",
            "period_end",
            "member_ids",
            "account_ids",
            "asset_classes",
            "symbols",
            "strategies",
            "currencies",
            "jurisdictions",
            "aggregation_level",
        ):
            value = getattr(scope, name, None)
            if isinstance(value, datetime):
                value = value.isoformat()
            elif isinstance(value, tuple):
                value = list(value)
            values[name] = value
        return values

    @staticmethod
    def _canonical_text(value: Any) -> str:
        """Return a stable semantic string for enums and plain values."""
        raw = getattr(value, "value", value)
        text = str(raw or "").strip()
        # Defensive normalization for Enum string representations such as
        # ``EvidenceType.MARGIN`` / ``SourceEngine.DESKTOP_TRADING_ENGINE``.
        if "." in text:
            text = text.rsplit(".", 1)[-1]
        return text

    @classmethod
    def _requirement_key(cls, requirement: EvidenceRequirement) -> str:
        return cls._canonical_text(requirement.evidence_type).upper()

    @staticmethod
    def _field(obj: Any, name: str, default: Any = None) -> Any:
        if isinstance(obj, Mapping):
            return obj.get(name, default)
        return getattr(obj, name, default)

    @classmethod
    def _first_value(
        cls,
        obj: Any,
        *names: str,
    ) -> Any:
        for name in names:
            value = cls._field(obj, name)
            if value is not None:
                return value

        if not isinstance(obj, Mapping):
            return None

        provider = obj.get("provider")
        if isinstance(provider, Mapping):
            for name in names:
                value = provider.get(name)
                if value is not None:
                    return value

        for payload_name in (
            "canonical_payload",
            "metadata",
            "provenance_payload",
            "provenance",
        ):
            payload = obj.get(payload_name)
            value = cls._nested_first(
                payload,
                names,
                max_depth=3,
            )
            if value is not None:
                return value

        return None

    @classmethod
    def _nested_first(
        cls,
        value: Any,
        names: Sequence[str],
        *,
        max_depth: int,
    ) -> Any:
        if max_depth < 0:
            return None

        if isinstance(value, Mapping):
            for name in names:
                if value.get(name) is not None:
                    return value[name]

            for child in value.values():
                nested = cls._nested_first(
                    child,
                    names,
                    max_depth=max_depth - 1,
                )
                if nested is not None:
                    return nested
            return None

        if isinstance(value, (tuple, list)):
            for child in value:
                nested = cls._nested_first(
                    child,
                    names,
                    max_depth=max_depth - 1,
                )
                if nested is not None:
                    return nested

        return None

    @classmethod
    def _evidence_id(cls, obj: Any, collection_key: str) -> str:
        value = cls._first_value(
            obj,
            "evidence_id",
            "canonical_evidence_id",
            "id",
            "object_id",
        )
        if value is not None:
            return str(value)
        return f"{collection_key}:{id(obj)}"

    @classmethod
    def _evidence_type(cls, obj: Any) -> str:
        value = cls._first_value(
            obj,
            "evidence_type",
            "type",
            "kind",
        )
        return cls._canonical_text(value)

    @classmethod
    def _origin(cls, obj: Any) -> str:
        value = cls._first_value(
            obj,
            "origin",
            "evidence_origin",
        )
        if isinstance(value, EvidenceOrigin):
            return value.value
        return cls._canonical_text(value) or EvidenceOrigin.ACQUISITION.value

    @staticmethod
    def _enum_value(value: Any) -> str:
        return str(getattr(value, "value", value or "")).strip()

    @staticmethod
    def _normalize_engine(value: Any) -> str | None:
        if value is None:
            return None
        rendered = str(getattr(value, "value", value)).strip().upper()
        if not rendered:
            return None
        aliases = {
            "DESKTOP": "DESKTOP_TRADING_ENGINE",
            "DESKTOP_ENGINE": "DESKTOP_TRADING_ENGINE",
            "DESKTOP_TRADING": "DESKTOP_TRADING_ENGINE",
            "DESKTOP_TRADING_ENGINE": "DESKTOP_TRADING_ENGINE",
            "GATEWAY": "GATEWAY_ENGINE",
            "GATEWAY_ENGINE": "GATEWAY_ENGINE",
            "FINANCIAL": "FINANCIAL_ENGINE",
            "FINANCIAL_ENGINE": "FINANCIAL_ENGINE",
        }
        return aliases.get(rendered, rendered)

    @classmethod
    def _source_engine(cls, obj: Any) -> str:
        value = cls._first_value(
            obj,
            "source_engine",
            "engine",
            "source_system",
            "origin_engine",
        )
        if value is not None:
            return cls._canonical_text(value).upper()
        return ""

    @classmethod
    def _timestamp(cls, obj: Any) -> datetime | None:
        # Canonical semantic event-time precedence.
        #
        # Important:
        # - `executed_at` is a first-class canonical timing field exposed by
        #   the Evidence Registry serializer.
        # - `synchronized_at` / `registered_at` are intentionally excluded
        #   because they describe acquisition/registry timing, not the
        #   underlying trading event.
        value = cls._first_value(
            obj,
            "timestamp",
            "event_time",
            "trade_time",
            "execution_time",
            "executed_at",
            "deal_time",
            "opened_at",
            "closed_at",
            "created_at",
            "occurred_at",
            "snapshot_time",
            "recorded_at",
            "updated_at",
            "observed_at",
            "as_of",
        )
        if isinstance(value, datetime):
            return value
        if isinstance(value, str):
            normalized = value.strip()
            if not normalized:
                return None

            try:
                return datetime.fromisoformat(
                    normalized.replace("Z", "+00:00")
                )
            except ValueError:
                return None

        return None

    @classmethod
    def _semantic_key(cls, value: Any) -> str:
        normalized = (
            cls._canonical_text(value)
            .lower()
            .replace("-", "_")
            .replace(" ", "_")
        )
        return SEMANTIC_COLLECTION_ALIASES.get(
            normalized,
            normalized,
        )

    @classmethod
    def _semantic_collection_key(
        cls,
        *,
        collection_key: str,
        evidence_type: str | None,
    ) -> str:
        for candidate in (evidence_type, collection_key):
            if not candidate:
                continue
            normalized = str(candidate).strip().lower().replace("-", "_").replace(" ", "_")
            mapped = SEMANTIC_COLLECTION_ALIASES.get(normalized)
            if mapped:
                return mapped
        return str(collection_key).strip().lower()



__all__ = [
    "ClaimEvidenceEligibilityResolver",
    "ClaimEvidenceEligibilityResult",
    "EvidenceEligibilityError",
    "EvidenceEligibilityRecord",
]
