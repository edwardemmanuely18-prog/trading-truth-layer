from __future__ import annotations

"""Build the deterministic Claim Intelligence input context from Plane A/B."""

from dataclasses import dataclass
from typing import Any, Mapping

from .claim_intelligence_contract import ClaimIntent


@dataclass(frozen=True, slots=True)
class _ContextView:
    claim: Any
    specification: Any


class ClaimIntelligenceContextBuilder:
    """Resolve authored intent without inventing missing institutional policy."""

    @staticmethod
    def _read(obj: Any, *names: str, default: Any = None) -> Any:
        if obj is None:
            return default
        if isinstance(obj, Mapping):
            for name in names:
                if name in obj and obj[name] is not None:
                    return obj[name]
            return default
        for name in names:
            value = getattr(obj, name, None)
            if value is not None:
                return value
        return default

    @staticmethod
    def _text(value: Any, default: str = "") -> str:
        if value is None:
            return default
        value = getattr(value, "value", value)
        text = str(value).strip()
        return text or default

    @staticmethod
    def _tuple(value: Any) -> tuple[str, ...]:
        if value is None:
            return ()
        if isinstance(value, str):
            return (value,) if value.strip() else ()
        if isinstance(value, (list, tuple, set)):
            return tuple(str(item).strip() for item in value if str(item).strip())
        return (str(value).strip(),) if str(value).strip() else ()

    @classmethod
    def _scope(cls, specification: Any) -> tuple[dict[str, Any], str]:
        scope = cls._read(specification, "scope", default=None)
        fields = (
            "period_start", "period_end", "entity_ids", "account_ids", "member_ids",
            "asset_classes", "symbols", "strategies", "currencies", "jurisdictions",
            "aggregation_level", "source_ids",
        )
        result: dict[str, Any] = {}
        for name in fields:
            value = cls._read(scope, name, default=None)
            if isinstance(value, (list, tuple, set)):
                result[name] = list(value)
            elif value is not None:
                result[name] = value
        parts: list[str] = []
        start = result.get("period_start")
        end = result.get("period_end")
        if start or end:
            parts.append(f"period {start or 'open'} → {end or 'open'}")
        for name, label in (
            ("entity_ids", "entities"),
            ("account_ids", "accounts"),
            ("member_ids", "members"),
            ("symbols", "symbols"),
            ("strategies", "strategies"),
            ("source_ids", "sources"),
        ):
            values = result.get(name) or []
            if values:
                parts.append(f"{label} {len(values)}")
        return result, "; ".join(parts) if parts else "Claim-defined scope"

    @classmethod
    def _freshness(cls, specification: Any) -> dict[str, Any]:
        freshness = cls._read(specification, "freshness_revalidation", default=None)
        keys = (
            "freshness_mode", "freshness_basis", "expected_freshness_seconds",
            "evidence_age_limit_seconds", "change_sensitive", "stale_policy",
            "event_triggers", "review_conditions", "revalidation_scope", "adaptive_monitoring",
        )
        result: dict[str, Any] = {}
        for key in keys:
            value = cls._read(freshness, key, default=None)
            if value is None:
                continue
            result[key] = list(value) if isinstance(value, (tuple, list, set)) else value
        return result

    @classmethod
    def build(
        cls,
        *,
        claim: Any,
        claim_type: str,
        profile: Any,
        evidence: Any,
        performance: Any,
        analytics: Any,
        verification: Any,
        evidence_reasoning: Any,
        temporal_state: Any,
    ) -> tuple[ClaimIntent, dict[str, Any]]:
        specification = cls._read(claim, "specification")
        identity = cls._read(specification, "identity")
        consumers = cls._read(specification, "consumers")
        reliability = cls._read(specification, "reliability_policy")
        materiality = cls._read(specification, "materiality_context")
        scope, scope_summary = cls._scope(specification)
        freshness = cls._freshness(specification)

        question = cls._text(
            cls._read(specification, "institutional_question", "question"),
            "Institutional question not explicitly authored.",
        )
        purpose = cls._text(
            cls._read(specification, "purpose"),
            "Claim purpose not explicitly authored.",
        )
        decision = cls._text(
            cls._read(specification, "decision_context", "decision_supported"),
            purpose,
        )
        business_context = cls._read(specification, "business_context")
        intended_consumers = cls._tuple(cls._read(consumers, "intended_consumers", default=()))
        reliance_class = cls._text(cls._read(consumers, "reliance_class"), "NONE").upper()
        reliance_limitations = cls._tuple(cls._read(consumers, "reliance_limitations", default=()))
        permitted_use = cls._tuple(
            cls._read(consumers, "permitted_use", "permitted_decisions", default=())
        )
        restrictions = cls._tuple(
            cls._read(consumers, "restrictions", default=())
            or cls._read(specification, "methodology_notes", default=())
        )
        materiality_level = cls._text(cls._read(materiality, "default_level"), "MODERATE").upper()
        materiality_dimensions = cls._tuple(cls._read(materiality, "decision_impact_dimensions", default=()))
        freshness_policy = freshness

        intent = ClaimIntent(
            claim_name=cls._text(cls._read(specification, "name"), f"{claim_type.title()} Claim"),
            claim_type=claim_type,
            institutional_question=question,
            purpose=purpose,
            decision_supported=decision,
            business_context=str(business_context).strip() if business_context else None,
            intended_consumers=intended_consumers,
            reliance_class=reliance_class,
            reliance_limitations=reliance_limitations,
            permitted_use=permitted_use,
            scope=scope,
            scope_summary=scope_summary,
            restrictions=restrictions,
            materiality_level=materiality_level,
            materiality_dimensions=materiality_dimensions,
            freshness_policy=freshness_policy,
        )

        text_blob = " ".join(
            value.lower()
            for value in (
                question,
                purpose,
                decision,
                business_context or "",
            )
        )
        return intent, {
            "text_blob": text_blob,
            "claim_id": cls._read(identity, "claim_id"),
            "version_number": cls._read(identity, "version_number"),
            "verification_state": cls._text(cls._read(verification, "verification_state", "state"), "NOT_AVAILABLE").upper(),
            "analytics_available": bool(cls._read(analytics, "available", default=False)),
            "performance_available": bool(cls._read(performance, "available", default=False)),
            "reasoning_available": evidence_reasoning is not None,
            "temporal_available": temporal_state is not None,
            "reliability": {
                "freshness_window_seconds": cls._read(reliability, "freshness_window_seconds"),
                "revalidation_interval_seconds": cls._read(reliability, "revalidation_interval_seconds"),
                "stale_evidence_policy": cls._read(reliability, "stale_evidence_policy"),
                "conflict_policy": cls._read(reliability, "conflict_policy"),
            },
            "scope_summary": scope_summary,
        }
