from __future__ import annotations

"""
Trading Truth Layer — TPS V2
Evidence Registry projection boundary.

This module does not recreate Evidence Registry responsibilities.
It only projects already-canonical Registry context into PerformanceContext.

The adapter may expose additional semantic *views* of the same canonical
Registry observation when those views are explicitly present in the source
record (for example ACCOUNT.balance -> balances). It never invents values,
reconstructs missing lifecycle records, or queries providers/registries.
"""

from collections.abc import Mapping, Sequence
from typing import Any

from .models import (
    PerformanceContext,
    PerformanceEvidenceProfile,
    PerformanceLimitation,
    PerformanceScope,
)
from .performance_context import build_performance_context


class RegistryProjectionError(ValueError):
    """Raised when Registry context cannot be projected safely into TPS."""


SEMANTIC_EVIDENCE_KEYS = (
    "trades",
    "orders",
    "executions",
    "deals",
    "positions",
    "symbols",
    "prices",
    "quotes",
    "market_data",
    "balances",
    "equities",
    "margins",
    "buying_power",
    "cash_balances",
    "cash_transfers",
    "funding_events",
    "settlement_instructions",
    "settlement_confirmations",
    "custody_holdings",
    "corporate_actions",
    "bank_statements",
    "letters_of_credit",
    "bank_guarantees",
    "collateral",
    "payments",
)

# Canonical Evidence Registry classes are normally singular and uppercase
# (for example "TRADE", "ORDER", "EXECUTION", "ACCOUNT"). TPS consumes a
# semantic collection vocabulary (for example "trades", "orders",
# "executions"). Keep this translation local to the TPS adapter so Claim
# Operations remains independent of TPS' internal collection names.
EVIDENCE_KEY_ALIASES = {
    "trade": "trades",
    "trades": "trades",
    "order": "orders",
    "orders": "orders",
    "execution": "executions",
    "executions": "executions",
    "deal": "deals",
    "deals": "deals",
    "position": "positions",
    "positions": "positions",
    "symbol": "symbols",
    "symbols": "symbols",
    "price": "prices",
    "prices": "prices",
    "quote": "quotes",
    "quotes": "quotes",
    "market_data": "market_data",
    "marketdata": "market_data",
    "balance": "balances",
    "balances": "balances",
    "equity": "equities",
    "equities": "equities",
    "margin": "margins",
    "margins": "margins",
    "buying_power": "buying_power",
    "cash_balance": "cash_balances",
    "cash_balances": "cash_balances",
    "cash_transfer": "cash_transfers",
    "cash_transfers": "cash_transfers",
    "funding_event": "funding_events",
    "funding_events": "funding_events",
    "settlement_instruction": "settlement_instructions",
    "settlement_instructions": "settlement_instructions",
    "settlement_confirmation": "settlement_confirmations",
    "settlement_confirmations": "settlement_confirmations",
    "custody_holding": "custody_holdings",
    "custody_holdings": "custody_holdings",
    "corporate_action": "corporate_actions",
    "corporate_actions": "corporate_actions",
    "bank_statement": "bank_statements",
    "bank_statements": "bank_statements",
    "letter_of_credit": "letters_of_credit",
    "letters_of_credit": "letters_of_credit",
    "bank_guarantee": "bank_guarantees",
    "bank_guarantees": "bank_guarantees",
    "collateral": "collateral",
    "payment": "payments",
    "payments": "payments",
}

# ACCOUNT is a canonical Registry evidence class, but PerformanceContext has
# no generic accounts collection. We therefore project only explicit financial
# fields carried by the ACCOUNT observation into semantic financial views.
ACCOUNT_FIELD_MAP: dict[str, tuple[str, ...]] = {
    "balances": (
        "balance",
        "account_balance",
        "cash",
        "ledger_balance",
    ),
    "equities": (
        "equity",
        "account_equity",
    ),
    "margins": (
        "margin",
        "margin_used",
        "used_margin",
    ),
    "buying_power": (
        "buying_power",
        "available_buying_power",
    ),
    "cash_balances": (
        "cash_balance",
        "available_cash",
        "cash",
    ),
}

_SYMBOL_FIELDS = (
    "symbol",
    "instrument",
    "instrument_symbol",
    "asset",
    "ticker",
)

_SYMBOL_CONTAINERS = (
    "instrument",
    "identity",
    "market",
    "metadata",
    "custom_fields",
    "canonical_payload",
)


def _read_explicit(obj: Any, names: Sequence[str]) -> Any:
    """
    Read an explicitly named value from the record and a small set of known
    canonical containers.

    This is intentionally bounded. It is not a recursive semantic search.
    """
    if obj is None:
        return None

    def read_one(container: Any, name: str) -> Any:
        if container is None:
            return None
        if isinstance(container, Mapping):
            return container.get(name)
        return getattr(container, name, None)

    for name in names:
        value = read_one(obj, name)
        if value is not None:
            return value

    for container_name in _SYMBOL_CONTAINERS:
        container = read_one(obj, container_name)
        for name in names:
            value = read_one(container, name)
            if value is not None:
                return value

    return None


class TPSRegistryAdapter:
    """
    Semantic boundary from canonical Evidence Registry output to TPS.

    It does not query the database, acquire provider evidence, reconcile
    evidence, adjudicate conflicts, or decide verification sufficiency.
    """

    def build_context(
        self,
        *,
        scope: PerformanceScope,
        registry_context: Any,
        normalized_calculation_context: Any | None = None,
    ) -> PerformanceContext:
        envelope = self._normalize_envelope(registry_context)
        evidence = envelope["evidence"]

        profile = self._build_profile(envelope.get("evidence_profile"))
        metadata = dict(envelope.get("metadata") or {})

        snapshot_id = self._first(
            metadata,
            "registry_snapshot_id",
            "evidence_snapshot_id",
            "snapshot_id",
        )

        if snapshot_id and profile.registry_snapshot_id is None:
            profile = PerformanceEvidenceProfile(
                state=profile.state,
                total_objects=profile.total_objects,
                trading_objects=profile.trading_objects,
                market_objects=profile.market_objects,
                account_financial_objects=profile.account_financial_objects,
                financial_infrastructure_objects=profile.financial_infrastructure_objects,
                providers=profile.providers,
                evidence_types=profile.evidence_types,
                coverage_state=profile.coverage_state,
                coverage_start=profile.coverage_start,
                coverage_end=profile.coverage_end,
                reconciliation_state=profile.reconciliation_state,
                freshness_state=profile.freshness_state,
                registry_snapshot_id=str(snapshot_id),
                limitations=profile.limitations,
                metadata=profile.metadata,
            )

        return build_performance_context(
            scope=scope,
            evidence=evidence,
            evidence_profile=profile,
            reconciliation_context=envelope.get("reconciliation_context") or {},
            coverage_context=envelope.get("coverage_context") or {},
            freshness_context=envelope.get("freshness_context") or {},
            warnings=tuple(envelope.get("warnings") or ()),
            limitations=self._build_limitations(envelope.get("limitations") or ()),
            metadata=metadata,
        )

    @classmethod
    def _normalize_envelope(cls, registry_context: Any) -> dict[str, Any]:
        if registry_context is None:
            raise RegistryProjectionError(
                "Evidence Registry context cannot be None."
            )

        if isinstance(registry_context, Mapping):
            envelope = dict(registry_context)
        else:
            envelope = {
                "evidence": getattr(registry_context, "evidence", None),
                "evidence_profile": getattr(
                    registry_context,
                    "evidence_profile",
                    None,
                ),
                "reconciliation_context": getattr(
                    registry_context,
                    "reconciliation_context",
                    getattr(registry_context, "reconciliation", None),
                ),
                "coverage_context": getattr(
                    registry_context,
                    "coverage_context",
                    getattr(registry_context, "coverage", None),
                ),
                "freshness_context": getattr(
                    registry_context,
                    "freshness_context",
                    getattr(registry_context, "freshness", None),
                ),
                "warnings": getattr(registry_context, "warnings", ()),
                "limitations": getattr(registry_context, "limitations", ()),
                "metadata": getattr(registry_context, "metadata", {}),
            }

        evidence = envelope.get("evidence")
        if not isinstance(evidence, Mapping):
            raise RegistryProjectionError(
                "Registry context must provide an 'evidence' mapping."
            )

        normalized: dict[str, tuple[Any, ...]] = {
            key: ()
            for key in SEMANTIC_EVIDENCE_KEYS
        }

        unknown: list[str] = []
        account_records: list[Any] = []

        # Preserve direct canonical classes and normalize their collection
        # vocabulary. Duplicate aliases are appended rather than replacing
        # prior observations.
        for raw_key, raw_value in evidence.items():
            semantic_key = cls._canonical_evidence_key(raw_key)

            if semantic_key is None:
                canonical_name = str(
                    getattr(raw_key, "value", raw_key)
                ).strip().upper()
                if canonical_name in {"ACCOUNT", "ACCOUNT_CONTEXT"}:
                    account_records.extend(cls._collection(raw_value))
                    continue

                unknown.append(str(raw_key))
                continue

            collection = cls._collection(raw_value)
            normalized[semantic_key] = (
                normalized.get(semantic_key, ())
                + collection
            )

        # ACCOUNT is a canonical source class that can carry explicit financial
        # observations. Project only fields that are actually present. The
        # original ACCOUNT objects remain represented in metadata for lineage;
        # no synthetic DEAL/TRADE/ORDER/POSITION objects are created.
        account_records = tuple(account_records)
        projection_counts: dict[str, int] = {}
        if account_records:
            for target_key, field_names in ACCOUNT_FIELD_MAP.items():
                projected: list[dict[str, Any]] = []
                for record in account_records:
                    value = cls._read_explicit(record, field_names)
                    if value is None:
                        continue

                    projected.append(
                        {
                            "value": value,
                            "source_evidence_type": "ACCOUNT",
                            "projection_semantics": target_key.upper(),
                            "source_record": record,
                        }
                    )

                if projected:
                    normalized[target_key] = (
                        normalized.get(target_key, ())
                        + tuple(projected)
                    )
                    projection_counts[target_key] = len(projected)

        # Symbol vocabulary is an analytical view of explicit instrument
        # identifiers already present in canonical trading/market evidence.
        # It does not create a trade or market observation and never infers a
        # symbol from an opaque provider identifier.
        derived_symbols = cls._derive_symbols(normalized)
        if derived_symbols:
            existing_symbols = normalized.get("symbols", ())
            normalized["symbols"] = cls._merge_unique_values(
                existing_symbols,
                derived_symbols,
            )

        metadata = dict(envelope.get("metadata") or {})

        if unknown:
            metadata["unconsumed_evidence_classes"] = tuple(
                sorted(set(unknown))
            )

        if account_records:
            metadata["account_projection"] = {
                "source_observations": len(account_records),
                "projected_fields": dict(sorted(projection_counts.items())),
                "policy": "EXPLICIT_ACCOUNT_FIELDS_ONLY",
            }

        if derived_symbols:
            metadata["symbol_projection"] = {
                "derived_symbol_count": len(derived_symbols),
                "policy": "EXPLICIT_SYMBOL_FIELDS_ONLY",
                "source_collections": (
                    "trades",
                    "orders",
                    "executions",
                    "deals",
                    "positions",
                    "prices",
                    "quotes",
                    "market_data",
                ),
            }

        metadata["registry_projection"] = (
            "CANONICAL_EVIDENCE_TYPE_TO_TPS_SEMANTIC_COLLECTION"
        )
        envelope["metadata"] = metadata
        envelope["evidence"] = normalized
        return envelope

    @staticmethod
    def _derive_symbols(
        evidence: Mapping[str, Sequence[Any]],
    ) -> tuple[str, ...]:
        seen: set[str] = set()
        result: list[str] = []

        for collection_name in (
            "trades",
            "orders",
            "executions",
            "deals",
            "positions",
            "prices",
            "quotes",
            "market_data",
        ):
            for record in evidence.get(collection_name, ()):
                value = _read_explicit(record, _SYMBOL_FIELDS)
                if value is None or isinstance(value, Mapping):
                    continue

                text = str(value).strip()
                if not text or text in seen:
                    continue

                seen.add(text)
                result.append(text)

        return tuple(result)

    @staticmethod
    def _merge_unique_values(
        existing: Sequence[Any],
        derived: Sequence[Any],
    ) -> tuple[Any, ...]:
        result: list[Any] = []
        seen: set[str] = set()

        for value in (*existing, *derived):
            key = str(value).strip().upper()
            if not key or key in seen:
                continue
            seen.add(key)
            result.append(value)

        return tuple(result)

    @staticmethod
    def _canonical_evidence_key(key: Any) -> str | None:
        """Map canonical Registry evidence keys to TPS semantic collections."""
        raw = getattr(key, "value", key)
        normalized = (
            str(raw)
            .strip()
            .lower()
            .replace("-", "_")
            .replace(" ", "_")
        )
        if not normalized:
            return None
        return EVIDENCE_KEY_ALIASES.get(normalized)

    @staticmethod
    def _collection(value: Any) -> tuple[Any, ...]:
        if value is None:
            return ()
        if isinstance(value, tuple):
            return value
        if isinstance(value, list):
            return tuple(value)
        if isinstance(value, Sequence) and not isinstance(value, (str, bytes)):
            return tuple(value)
        raise RegistryProjectionError(
            f"Evidence collection must be a sequence; got {type(value)!r}."
        )

    @staticmethod
    def _first(mapping: Mapping[str, Any], *keys: str) -> Any:
        for key in keys:
            if mapping.get(key) is not None:
                return mapping[key]
        return None

    @staticmethod
    def _build_profile(value: Any) -> PerformanceEvidenceProfile:
        if value is None:
            return PerformanceEvidenceProfile()
        if isinstance(value, PerformanceEvidenceProfile):
            return value
        if not isinstance(value, Mapping):
            raise RegistryProjectionError(
                "Registry evidence_profile must be a mapping or PerformanceEvidenceProfile."
            )
        allowed = PerformanceEvidenceProfile.__dataclass_fields__
        return PerformanceEvidenceProfile(
            **{k: v for k, v in value.items() if k in allowed}
        )

    @staticmethod
    def _build_limitations(
        values: Sequence[Any],
    ) -> tuple[PerformanceLimitation, ...]:
        result: list[PerformanceLimitation] = []

        for value in values:
            if isinstance(value, PerformanceLimitation):
                result.append(value)
            elif isinstance(value, Mapping):
                result.append(
                    PerformanceLimitation(
                        code=str(
                            value.get("code", "REGISTRY_LIMITATION")
                        ),
                        message=str(
                            value.get(
                                "message",
                                "A limitation was supplied by the Evidence Registry.",
                            )
                        ),
                        details=dict(value.get("details") or {}),
                    )
                )
            else:
                result.append(
                    PerformanceLimitation(
                        code="REGISTRY_LIMITATION",
                        message=str(value),
                    )
                )

        return tuple(result)


def build_tps_context_from_registry(
    *,
    scope: PerformanceScope,
    registry_context: Any,
) -> PerformanceContext:
    """Functional convenience boundary used by TPS callers."""

    return TPSRegistryAdapter().build_context(
        scope=scope,
        registry_context=registry_context,
    )
