from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from .analytics_context import (
    AnalyticsContext,
    EVIDENCE_KEY_ALIASES,
    SEMANTIC_EVIDENCE_KEYS,
    _canonical_evidence_key,
)
from .models import AnalyticsScope
from app.services.source_native_contract_v2 import (
    CONTRACT_VERSION,
    DEFAULT_SOURCE_NATIVE_MAPPING_CATALOG,
    MappingRule,
    SourceNativeMappingCatalog,
    build_source_metric_inventory,
    build_source_native_record_inventory,
    project_source_native_record,
)


class DASRegistryProjectionError(ValueError):
    pass


class DASRegistryAdapter:
    """Projects already-canonical Registry state into DAS context.

    Optional mapping rules must come from a server-owned catalog; source
    declarations are never treated as mapping approval.
    """

    def __init__(
        self,
        *,
        source_native_mapping_rules: Sequence[MappingRule] = (),
        source_native_mapping_catalog: SourceNativeMappingCatalog | None = None,
    ) -> None:
        self.source_native_mapping_catalog = source_native_mapping_catalog or (
            SourceNativeMappingCatalog(rules=tuple(source_native_mapping_rules))
            if source_native_mapping_rules else DEFAULT_SOURCE_NATIVE_MAPPING_CATALOG
        )
        self._source_native_mapping_rules = self.source_native_mapping_catalog.rules

    def build_context(
        self,
        *,
        scope: AnalyticsScope,
        registry_context: Any,
        normalized_calculation_context: Any | None = None,
    ) -> AnalyticsContext:
        envelope = self._normalize_envelope(registry_context)

        metadata = dict(envelope.get("metadata") or {})
        # Preserve explicit upstream quality/control contexts without deriving
        # any new state. DAS domain processors may consume these canonical
        # declarations for consistency/reconciliation outputs.
        for context_key in (
            "reconciliation_context",
            "coverage_context",
            "freshness_context",
            "authority_context",
            "independence_context",
        ):
            value = envelope.get(context_key)
            if isinstance(value, Mapping):
                metadata.setdefault(context_key, dict(value))
        source_evidence = envelope.get("evidence", {})
        source_metrics = tuple(source_evidence.get("source_metrics", ())) if isinstance(source_evidence, Mapping) else ()
        source_records = tuple(source_evidence.get("institutional_source_records", ())) if isinstance(source_evidence, Mapping) else ()
        native_contract_meta = metadata.get("source_native_contract")
        native_contract_meta = native_contract_meta if isinstance(native_contract_meta, Mapping) else {}
        claim_type = scope.metadata.get("claim_type") if isinstance(scope.metadata, Mapping) else None
        claim_type = getattr(claim_type, "value", claim_type) or native_contract_meta.get("claim_type")
        source_native_projections: list[dict[str, Any]] = []
        target_collections = set(SEMANTIC_EVIDENCE_KEYS) - {
            "institutional_source_records", "source_metrics"
        }
        for source_record in source_records:
            projected = project_source_native_record(
                source_record,
                mapping_rules=self._source_native_mapping_rules,
                allowed_target_types=tuple(EVIDENCE_KEY_ALIASES.keys()),
                allowed_domain_views=(
                    "DAS", "TRADING", "RISK", "FINANCIAL", "GOVERNANCE",
                    "TRANSPARENCY", "IDENTITY", "COMPLIANCE", "INFRASTRUCTURE",
                    "DUE_DILIGENCE", "REPUTATION", "INTEGRITY",
                ),
                claim_type=(str(claim_type) if claim_type is not None else None),
            )
            if projected is None:
                continue
            target_collection = _canonical_evidence_key(projected.get("evidence_type"))
            if target_collection not in target_collections:
                continue
            source_evidence[target_collection] = tuple(source_evidence.get(target_collection, ())) + (projected,)
            source_native_projections.append(projected)
        metric_inventory = build_source_metric_inventory(source_metrics, mapping_rules=self._source_native_mapping_rules)
        record_inventory = build_source_native_record_inventory(source_records, mapping_rules=self._source_native_mapping_rules)
        metadata["source_native_mapping_catalog"] = self.source_native_mapping_catalog.describe()
        metadata["source_native_metric_inventory"] = metric_inventory
        metadata["source_native_record_inventory"] = record_inventory
        projected_source_ids = {
            str(item.get("source_evidence_id")) for item in source_native_projections
            if item.get("source_evidence_id") is not None
        }
        source_record_ids = {
            str(item.get("canonical_evidence_id") or item.get("evidence_id") or item.get("id"))
            for item in source_records
            if item.get("canonical_evidence_id") or item.get("evidence_id") or item.get("id")
        }
        metadata["source_native_projection_inventory"] = {
            "projected_object_count": len(source_native_projections),
            "source_evidence_ids": tuple(sorted(projected_source_ids)),
            "unprojected_source_evidence_ids": tuple(sorted(source_record_ids - projected_source_ids)),
            "unprojected_object_count": len(source_record_ids - projected_source_ids),
            "policy": "EXACT_APPROVED_MAP_AND_CLAIM_DOMAIN_REQUIRED; SOURCE_METRICS_REMAIN_SEPARATE_INPUT_OBSERVATIONS; UNPROJECTED_RECORDS_REMAIN_IN_INVENTORY",
        }
        metadata["source_native_metric_usage_policy"] = (
            "INVENTORIED_NOT_AUTO_CONSUMED; METRICS_ARE_CANDIDATES_ONLY_UNTIL_A_DOMAIN_INPUT_CONTRACT_EXISTS"
        )
        snapshot_id = (
            metadata.get("registry_snapshot_id")
            or metadata.get("evidence_snapshot_id")
            or metadata.get("snapshot_id")
        )

        return AnalyticsContext(
            scope=scope,
            evidence=envelope["evidence"],
            registry_snapshot_id=(
                str(snapshot_id) if snapshot_id is not None else None
            ),
            warnings=tuple(envelope.get("warnings") or ()),
            limitations=tuple(envelope.get("limitations") or ()),
            metadata=metadata,
            normalized_calculation_context=normalized_calculation_context,
        )

    @staticmethod
    def _normalize_envelope(registry_context: Any) -> dict[str, Any]:
        if registry_context is None:
            raise DASRegistryProjectionError(
                "Evidence Registry context cannot be None."
            )

        if isinstance(registry_context, Mapping):
            envelope = dict(registry_context)
        else:
            envelope = {
                "evidence": getattr(registry_context, "evidence", None),
                "warnings": getattr(registry_context, "warnings", ()),
                "limitations": getattr(registry_context, "limitations", ()),
                "metadata": getattr(registry_context, "metadata", {}),
            }

        evidence = envelope.get("evidence")
        if not isinstance(evidence, Mapping):
            raise DASRegistryProjectionError(
                "Registry context must provide an 'evidence' mapping."
            )

        normalized: dict[str, tuple[Any, ...]] = {
            key: ()
            for key in SEMANTIC_EVIDENCE_KEYS
        }
        for key, value in evidence.items():
            canonical_key = _canonical_evidence_key(key)
            collection = DASRegistryAdapter._collection(value)
            normalized[canonical_key] = (
                normalized.get(canonical_key, ())
                + collection
            )

        envelope["evidence"] = normalized
        envelope["metadata"] = dict(envelope.get("metadata") or {})
        return envelope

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
        raise DASRegistryProjectionError(
            f"Evidence collection must be a sequence; got {type(value)!r}."
        )


def build_das_context_from_registry(
    *,
    scope: AnalyticsScope,
    registry_context: Any,
) -> AnalyticsContext:
    return DASRegistryAdapter().build_context(
        scope=scope,
        registry_context=registry_context,
    )
