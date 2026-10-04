from __future__ import annotations

from collections import defaultdict
from dataclasses import replace
from datetime import datetime, timezone
from decimal import Decimal
from hashlib import sha256
from typing import Any, Mapping, Sequence
from uuid import uuid4

from .models import (
    AdjudicationRecord,
    AuthorityAssessment,
    ConflictRecord,
    CoverageAssessment,
    DependencyAssessment,
    EvidenceGraph,
    EvidenceGraphEdge,
    EvidenceGraphNode,
    EvidenceReasoningContext,
    IndependenceAssessment,
    ReconciliationAssessment,
    ReconciliationMatch,
    RepresentationAssessment,
)


class EvidenceReasoningError(ValueError):
    pass


def _value(obj: Any, *names: str, default: Any = None) -> Any:
    if obj is None:
        return default
    if isinstance(obj, Mapping):
        for name in names:
            if name in obj:
                return obj[name]
        return default
    for name in names:
        if hasattr(obj, name):
            return getattr(obj, name)
    return default


def _evidence_value(obj: Any, *names: str, default: Any = None) -> Any:
    """Read canonical evidence fields from known typed evidence containers."""
    direct = _value(obj, *names, default=None)
    if direct is not None:
        return direct
    for container_name in (
        "identity", "provider", "instrument", "execution", "timing",
        "financial", "provenance", "metadata", "custom_fields",
        "canonical_payload", "provenance_payload",
    ):
        container = _value(obj, container_name, default=None)
        if not isinstance(container, Mapping):
            continue
        value = _value(container, *names, default=None)
        if value is not None:
            return value
        for nested_name in ("account", "provider", "instrument", "context", "source"):
            nested = container.get(nested_name)
            if isinstance(nested, Mapping):
                value = _value(nested, *names, default=None)
                if value is not None:
                    return value
    return default


def _text(value: Any) -> str | None:
    if value is None:
        return None
    rendered = str(getattr(value, "value", value)).strip()
    return rendered or None


def _flatten(registry_context: Any) -> tuple[Any, ...]:
    evidence = _value(registry_context, "evidence", default={})
    if not isinstance(evidence, Mapping):
        return ()
    items: list[Any] = []
    for collection in evidence.values():
        if isinstance(collection, (list, tuple, set)):
            items.extend(collection)
        elif collection is not None:
            items.append(collection)
    return tuple(items)


def _evidence_id(item: Any) -> str | None:
    value = _evidence_value(item, "canonical_evidence_id", "evidence_id", "id", "external_id")
    return _text(value)


def _source_anchor(item: Any) -> str | None:
    value = _evidence_value(
        item,
        "provider_source_context_id",
        "source_id",
        "source_system",
        "provider_id",
        "provider_name",
        "provider",
        "source",
    )
    return _text(value)


def _claim_scope_fields(scope: Any) -> dict[str, Any]:
    if scope is None:
        return {}
    names = (
        "workspace_id", "account_ids", "member_ids", "entity_ids",
        "symbols", "strategy_tags", "period_start", "period_end",
        "jurisdictions",
    )
    result = {}
    for name in names:
        value = _value(scope, name, default=None)
        if value is not None:
            result[name] = value
    return result


class EvidenceReasoningService:
    """Claim-scoped evidence reasoning and reconciliation service."""

    VERSION = "2.0"
    KEY_FIELDS = (
        "external_reference", "original_id", "order_id", "deal_id",
        "execution_id", "trade_id", "position_id", "canonical_evidence_id",
    )
    DIMENSION_FIELDS = (
        ("price", ("price", "entry_price", "exit_price")),
        ("quantity", ("quantity", "volume", "size", "amount_quantity")),
        ("financial", ("profit", "realized_pnl", "net_pnl", "value", "amount")),
        ("time", ("timestamp", "event_time", "executed_at", "deal_time", "opened_at", "closed_at")),
    )

    # Trust Intelligence is a cross-pillar synthesis claim. Its authoritative
    # basis can only be established from the canonical lower-pillar snapshot
    # projection already assembled by Claim Operations. We require the complete
    # eleven-pillar projection and a current, usable TVS verification state for
    # every pillar before creating the explicit TI authority context.
    TRUST_INTELLIGENCE_PILLARS = (
        "IDENTITY",
        "INFRASTRUCTURE",
        "FINANCIAL",
        "TRADING",
        "RISK",
        "GOVERNANCE",
        "DUE_DILIGENCE",
        "TRANSPARENCY",
        "INTEGRITY",
        "COMPLIANCE",
        "REPUTATION",
    )
    # Canonical TVS states used by the existing V2 runtime/lifecycle contract.
    # ESTABLISHMENT_READY is the current positive state; compatibility labels
    # are retained for persisted historical snapshots.
    TRUST_INTELLIGENCE_ESTABLISHMENT_STATES = frozenset(
        {
            "ESTABLISHMENT_READY",
            "VERIFIED",
            "SUPPORTED",
            "ESTABLISHED",
            "PASSED",
            "ACCEPTED",
        }
    )
    # LIMITED_OR_CONDITIONAL is explicit TVS verification context. Whether it
    # permits lifecycle establishment is decided by ClaimLifecycleGate using
    # the claim's allow_partial / allow_conditional policy.
    TRUST_INTELLIGENCE_CONDITIONAL_VERIFICATION_STATES = frozenset(
        {"LIMITED_OR_CONDITIONAL"}
    )
    TRUST_INTELLIGENCE_HARD_BLOCKING_VERIFICATION_STATES = frozenset(
        {
            "",
            "UNKNOWN",
            "UNAVAILABLE",
            "PENDING",
            "FAILED",
            "BLOCKED",
            "REJECTED",
            "INCONCLUSIVE",
            "INSUFFICIENT",
            "CONTEXT_INCOMPLETE",
        }
    )
    # LIMITED is the canonical band accompanying LIMITED_OR_CONDITIONAL; it is
    # preserved as a limitation rather than treated as absent verification.
    TRUST_INTELLIGENCE_HARD_BLOCKING_BANDS = frozenset(
        {
            "BLOCKED",
            "INCONCLUSIVE",
            "INSUFFICIENT",
            "CONTEXT_INCOMPLETE",
        }
    )

    def evaluate(
        self,
        *,
        workspace_id: int,
        claim_id: int,
        claim_scope: Any,
        registry_context: Any,
        eligibility: Any | None = None,
        normalized_calculation_context: Any | None = None,
        tps_result: Any | None = None,
        das_result: Any | None = None,
    ) -> EvidenceReasoningContext:
        records = _flatten(registry_context)
        calculation_run_id = _text(_value(normalized_calculation_context, "calculation_run_id", default=None))
        registry_snapshot_id = _text(
            _value(normalized_calculation_context, "registry_snapshot_id", default=None)
            or _value(registry_context, "metadata", default={}).get("registry_snapshot_id")
            if isinstance(_value(registry_context, "metadata", default={}), Mapping) else _value(normalized_calculation_context, "registry_snapshot_id", default=None)
        )

        authority = self._authority(records, registry_context)
        coverage = self._coverage(records, eligibility)
        independence, dependency = self._independence_and_dependency(records)
        representation = self._representation(records, claim_scope)
        reconciliation = self._reconcile(
            records,
            normalized_calculation_context,
            integrity_mode=self._is_integrity_context(registry_context),
        )
        graph = self._graph(records, claim_id, workspace_id, calculation_run_id, normalized_calculation_context, reconciliation)

        limitations = tuple(dict.fromkeys((
            *authority.limitations, *coverage.limitations, *independence.limitations,
            *dependency.limitations, *representation.limitations, *reconciliation.limitations,
        )))
        warnings = tuple(
            f"{len(reconciliation.conflicts)} reconciliation conflict(s) preserved for claim-scoped reasoning."
            for _ in [0] if reconciliation.conflicts
        )

        core_statuses = {
            "authority": authority.status,
            "coverage": coverage.status,
            "independence": independence.status,
            "dependency": dependency.status,
            "representation": representation.status,
            "reconciliation": reconciliation.status,
        }
        limited_states = {
            "UNKNOWN",
            "UNAVAILABLE",
            "NOT_AVAILABLE",
            "PARTIAL",
            "CONFLICTED",
            "INCONCLUSIVE",
            "UNRECONCILED",
        }
        reasoning_status = (
            "MATERIALIZED_BUT_LIMITED"
            if limitations
            or warnings
            or reconciliation.unresolved_conflict_count > 0
            or any(str(value).upper() in limited_states for value in core_statuses.values())
            else "MATERIALIZED"
        )
        reasoning_run_id = (
            f"reasoning:{workspace_id}:{claim_id}:"
            f"{calculation_run_id or registry_snapshot_id or 'unspecified'}"
        )
        generated_at = datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")

        print(
            "[UCS DEBUG][REASONING][CANONICAL_STATE]",
            {
                "workspace_id": workspace_id,
                "claim_id": claim_id,
                "record_count": len(records),
                "source_anchor_count": independence.source_anchor_count,
                "independent_source_anchor_count": independence.independent_source_anchor_count,
                "independence_status": independence.status,
                "reconciliation_status": reconciliation.status,
                "reconciliation_matches": len(reconciliation.matches),
                "reconciliation_conflicts": len(reconciliation.conflicts),
            },
            flush=True,
        )

        return EvidenceReasoningContext(
            workspace_id=int(workspace_id),
            claim_id=int(claim_id),
            calculation_run_id=calculation_run_id,
            registry_snapshot_id=registry_snapshot_id,
            authority_context=authority,
            coverage_context=coverage,
            independence_context=independence,
            dependency_context=dependency,
            representation_context=representation,
            reconciliation_context=reconciliation,
            conflicts=tuple(reconciliation.conflicts),
            adjudications=(),
            evidence_graph=graph,
            limitations=limitations,
            warnings=warnings,
            reasoning_status=reasoning_status,
            reasoning_run_id=reasoning_run_id,
            generated_at=generated_at,
            metadata={
                "service_version": self.VERSION,
                "evidence_record_count": len(records),
                "tps_available": tps_result is not None,
                "das_available": das_result is not None,
                "reasoning_is_not_verification": True,
                "reasoning_status": reasoning_status,
                "reasoning_run_id": reasoning_run_id,
                "core_statuses": core_statuses,
            },
        )

    @staticmethod
    def _authority_mappings(value: Any) -> tuple[Mapping[str, Any], ...]:
        """Return bounded authority mappings without recursively scanning payloads."""
        if isinstance(value, Mapping):
            return (value,)
        if isinstance(value, (list, tuple, set)):
            return tuple(item for item in value if isinstance(item, Mapping))
        return ()

    @classmethod
    def _authority_candidates(cls, item: Any) -> tuple[Mapping[str, Any], ...]:
        """
        Collect only explicitly named authority containers from one evidence
        object and its durable canonical/provenance payloads.

        The function deliberately avoids a recursive payload walk. Provider
        identity, claim scope, and arbitrary free-form metadata are never
        converted into authority.
        """
        candidates: list[Mapping[str, Any]] = []
        seen: set[int] = set()

        def add(value: Any) -> None:
            if not isinstance(value, Mapping):
                return
            marker = id(value)
            if marker in seen:
                return
            seen.add(marker)
            candidates.append(value)

        # First-class authority context on the projected record.
        for key in ("authority_context", "authority"):
            add(_value(item, key, default=None))

        # The Evidence Registry deliberately preserves these durable payloads.
        for payload_key in ("canonical_payload", "provenance_payload", "metadata"):
            payload = _value(item, payload_key, default=None)
            if not isinstance(payload, Mapping):
                continue

            # Explicit named containers only. We do not recurse through trading
            # payloads merely because they happen to contain arbitrary fields.
            for key in ("authority_context", "authority"):
                add(payload.get(key))

            # Support an explicitly persisted authority-bases collection at the
            # payload root.
            for key in ("authority_bases", "authority_basis_records"):
                for basis in cls._authority_mappings(payload.get(key)):
                    add(basis)

            # Support a singular explicitly persisted authority basis.
            if any(
                payload.get(key) is not None
                for key in (
                    "authority_type",
                    "authority_basis",
                    "basis",
                    "authority_source_id",
                    "authority_source_name",
                )
            ):
                add(payload)

        return tuple(candidates)

    @staticmethod
    def _normalize_authority_basis(
        raw: Mapping[str, Any],
        *,
        item: Any,
    ) -> Mapping[str, Any] | None:
        """
        Normalize one explicitly declared source authority basis.

        A qualifying basis must contain an authority type, a textual basis, and
        an explicit source identity. Source identity may be carried by the
        authority record itself or by the already-source-bound evidence item.
        No authority is inferred from a provider merely because a record exists.
        """
        authority_type = _text(
            _value(raw, "authority_type", "type", default=None)
        )
        basis = _text(
            _value(raw, "basis", "authority_basis", "basis_text", default=None)
        )
        if not authority_type or not basis:
            return None

        source_id = _text(
            _value(
                raw,
                "source_id",
                "authority_source_id",
                "source_reference",
                default=None,
            )
        )
        source_name = _text(
            _value(
                raw,
                "source_name",
                "authority_source_name",
                default=None,
            )
        )

        # A source-bound evidence record may supply the source anchor when the
        # authority declaration omitted a duplicate identifier. This does not
        # create authority; it only binds the explicit authority declaration to
        # its containing source record.
        if not source_id and not source_name:
            source_id = _text(
                _value(
                    item,
                    "provider_source_context_id",
                    "provider_id",
                    "source_id",
                    "source_system",
                    default=None,
                )
            )
            provider = _value(item, "provider", default=None)
            if isinstance(provider, Mapping):
                source_name = _text(provider.get("provider_name"))
            else:
                source_name = _text(
                    _value(item, "provider_name", default=None)
                )

        if not source_id and not source_name:
            return None

        limitations_raw = _value(raw, "limitations", default=()) or ()
        if isinstance(limitations_raw, str):
            limitations = (limitations_raw,)
        elif isinstance(limitations_raw, (list, tuple, set)):
            limitations = tuple(
                text for value in limitations_raw
                if (text := _text(value))
            )
        else:
            limitations = ()

        normalized: dict[str, Any] = {
            "authority_type": authority_type,
            "source_id": source_id,
            "source_name": source_name,
            "basis": basis,
            "contract_id": _text(_value(raw, "contract_id", default=None)),
            "jurisdiction": _text(_value(raw, "jurisdiction", default=None)),
            "effective_from": _text(
                _value(raw, "effective_from", default=None)
            ),
            "effective_to": _text(_value(raw, "effective_to", default=None)),
            "scope_description": _text(
                _value(
                    raw,
                    "scope_description",
                    "authority_scope",
                    "scope",
                    default=None,
                )
            ),
            "authority_weight": _value(
                raw, "authority_weight", default=1.0
            ),
            "independent": bool(
                _value(raw, "independent", default=False)
            ),
            "limitations": limitations,
        }

        return normalized

    @classmethod
    def _trust_intelligence_cross_pillar_basis(
        cls,
        *,
        registry_context: Any,
    ) -> tuple[Mapping[str, Any], ...]:
        """
        Establish the explicit Trust Intelligence authority context from the
        canonical lower-pillar dependency projection already available to
        Evidence Reasoning.

        The TI projector is assembled before CNS normalization, while Evidence
        Reasoning consumes the post-CNS claim-scoped projection. Therefore this
        method accepts the canonical TI metadata *and* the already-flattened
        cross-pillar evidence records as equivalent transport representations.
        It never queries persistence, reruns TVS, inspects provider payloads,
        or infers authority from lifecycle state alone.
        """
        metadata = _value(registry_context, "metadata", default={})
        if not isinstance(metadata, Mapping):
            metadata = {}

        states = metadata.get("cross_pillar_dependency_states")
        if not isinstance(states, Mapping):
            states = {}

        summary = metadata.get("cross_pillar_dependency_summary")
        if not isinstance(summary, Mapping):
            summary = {}

        # TVS verification results are normally enumerated separately by the
        # TI projector. CNS may omit part of that metadata, however, while the
        # canonical cross-pillar evidence records still retain the exact TVS
        # projection. Build a bounded fallback index from those records.
        verification_results = metadata.get("verification_results")
        if not isinstance(verification_results, (list, tuple, set)):
            verification_results = ()

        verification_by_claim: dict[tuple[int, int], Mapping[str, Any]] = {}
        for result in verification_results:
            if not isinstance(result, Mapping):
                continue
            source_claim_id = int(
                result.get("source_claim_id")
                or result.get("claim_id")
                or 0
            )
            source_version = int(result.get("version_number") or 0)
            if source_claim_id and source_version:
                verification_by_claim[(source_claim_id, source_version)] = result

        required_count = len(cls.TRUST_INTELLIGENCE_PILLARS)

        # Fallback source of dependency topology and TVS verification state:
        # the evidence records that are already present in this Reasoning call.
        # Only records explicitly carrying one of the eleven canonical
        # claim types are considered.
        record_states: dict[str, dict[str, Any]] = {}
        try:
            flattened_records = _flatten(registry_context)
        except Exception:
            flattened_records = ()

        for record in flattened_records:
            claim_type = _text(
                _evidence_value(record, "claim_type", "type", default=None)
            )
            if not claim_type:
                continue
            claim_type = claim_type.upper()
            if claim_type not in cls.TRUST_INTELLIGENCE_PILLARS:
                continue

            claim_id = int(
                _evidence_value(
                    record,
                    "source_claim_id",
                    "claim_id",
                    default=0,
                )
                or 0
            )
            version = int(
                _evidence_value(record, "version_number", default=0) or 0
            )
            candidate = record_states.get(claim_type, {})
            if claim_id and version:
                candidate.setdefault("claim_id", claim_id)
                candidate.setdefault("version_number", version)

            for key in (
                "snapshot_state",
                "snapshot_id",
                "snapshot_generated_at",
                "verification_available",
                "verification_state",
                "verification_band",
                "certificate_id",
                "verification_verified_at",
                "verified_at",
            ):
                value = _evidence_value(record, key, default=None)
                if value is not None and candidate.get(key) in (None, ""):
                    candidate[key] = value

            # Some projections expose verification materialization rather than
            # the duplicate availability flag. Treat it only as a transport
            # marker; actual authority still requires an explicit TVS state/band.
            if candidate.get("verification_available") is None:
                materialized = _evidence_value(
                    record,
                    "verification_materialized",
                    "verification_snapshot_available",
                    default=None,
                )
                if materialized is not None:
                    candidate["verification_available"] = bool(materialized)

            record_states[claim_type] = candidate

        normalized_states: dict[str, Mapping[str, Any]] = {}
        for pillar in cls.TRUST_INTELLIGENCE_PILLARS:
            metadata_state = states.get(pillar) or states.get(pillar.lower())
            record_state = record_states.get(pillar, {})
            if not isinstance(metadata_state, Mapping):
                metadata_state = {}

            merged = dict(record_state)
            # Canonical metadata wins where it is present; record-level values
            # supply only transport fields lost during normalization.
            for key, value in metadata_state.items():
                if value is not None:
                    merged[key] = value

            if not merged:
                normalized_states[pillar] = {}
            else:
                normalized_states[pillar] = merged

        # Summary can also disappear during CNS normalization. Reconstruct only
        # from the eleven bounded dependency states; never infer a dependency
        # that is not actually represented.
        selected_count = int(summary.get("selected_count", 0) or 0)
        current_count = int(summary.get("current_count", 0) or 0)
        if selected_count == 0:
            selected_count = sum(bool(normalized_states[pillar]) for pillar in cls.TRUST_INTELLIGENCE_PILLARS)
        if current_count == 0:
            current_count = sum(
                1
                for pillar in cls.TRUST_INTELLIGENCE_PILLARS
                if _text(normalized_states[pillar].get("snapshot_state")) == "CURRENT"
            )

        blocking_reasons: list[str] = []
        conditional_reasons: list[str] = []
        snapshot_ids: list[str] = []
        verified_at: list[str] = []
        verification_count = 0
        establishment_ready_count = 0
        conditional_verification_count = 0

        for pillar in cls.TRUST_INTELLIGENCE_PILLARS:
            state = normalized_states[pillar]
            if not state:
                blocking_reasons.append(f"{pillar}: dependency_state_missing")
                continue

            snapshot_state = (_text(state.get("snapshot_state")) or "").upper()
            source_claim_id = int(
                state.get("claim_id")
                or state.get("source_claim_id")
                or 0
            )
            source_version = int(state.get("version_number") or 0)
            verification = verification_by_claim.get(
                (source_claim_id, source_version),
                {},
            )

            # Use metadata/record values first, then fall back to the separate
            # TVS result for any field omitted by the normalized dependency state.
            verification_state = (
                _text(state.get("verification_state"))
                or _text(verification.get("verification_state"))
                or _text(verification.get("state"))
                or ""
            ).upper()
            verification_band = (
                _text(state.get("verification_band"))
                or _text(verification.get("verification_band"))
                or ""
            ).upper()
            certificate_id = (
                state.get("certificate_id")
                or verification.get("certificate_id")
            )
            verification_available = bool(
                state.get("verification_available")
                or state.get("verification_snapshot_available")
                or state.get("verification_materialized")
                or certificate_id
                or verification_state
                or verification_band
            )

            if snapshot_state != "CURRENT":
                blocking_reasons.append(
                    f"{pillar}: snapshot_state={snapshot_state or 'UNKNOWN'}"
                )

            if not verification_available:
                blocking_reasons.append(
                    f"{pillar}: verification_unavailable"
                )

            # TVS state semantics are owned by TVS / ClaimLifecycleGate.
            # Evidence Reasoning only determines whether an explicit canonical
            # verification context exists for this dependency.
            effective_verification_label = (
                verification_state or verification_band
            )
            if (
                effective_verification_label
                in cls.TRUST_INTELLIGENCE_ESTABLISHMENT_STATES
            ):
                establishment_ready_count += 1
                verification_count += 1
            elif (
                effective_verification_label
                in cls.TRUST_INTELLIGENCE_CONDITIONAL_VERIFICATION_STATES
            ):
                conditional_verification_count += 1
                verification_count += 1
                conditional_reasons.append(
                    f"{pillar}: TVS verification state={effective_verification_label}"
                )
            elif (
                effective_verification_label
                in cls.TRUST_INTELLIGENCE_HARD_BLOCKING_VERIFICATION_STATES
            ):
                blocking_reasons.append(
                    f"{pillar}: verification_state={effective_verification_label or 'UNKNOWN'}"
                )
            else:
                blocking_reasons.append(
                    f"{pillar}: unrecognized_verification_state={effective_verification_label or 'UNKNOWN'}"
                )

            if verification_band in cls.TRUST_INTELLIGENCE_HARD_BLOCKING_BANDS:
                blocking_reasons.append(
                    f"{pillar}: verification_band={verification_band}"
                )

            if (
                verification_state in cls.TRUST_INTELLIGENCE_HARD_BLOCKING_VERIFICATION_STATES
                and verification_state
            ):
                reason = f"{pillar}: verification_state_blocking={verification_state}"
                if reason not in blocking_reasons:
                    blocking_reasons.append(reason)

            snapshot_id = _text(state.get("snapshot_id"))
            if snapshot_id:
                snapshot_ids.append(f"{pillar}:{snapshot_id}")
            else:
                blocking_reasons.append(f"{pillar}: snapshot_id_missing")

            verified_value = _text(
                state.get("verification_verified_at")
                or state.get("verified_at")
                or verification.get("verified_at")
                or verification.get("generated_at")
            )
            if verified_value:
                verified_at.append(verified_value)


        print(
            "[UCS DEBUG][AUTHORITY][TI_CROSS_PILLAR_CHECK]",
            {
                "required_count": required_count,
                "selected_count": selected_count,
                "current_count": current_count,
                "metadata_state_count": sum(bool(states.get(pillar) or states.get(pillar.lower())) for pillar in cls.TRUST_INTELLIGENCE_PILLARS),
                "record_state_count": len(record_states),
                "verification_result_count": len(verification_by_claim),
                "verification_count": verification_count,
                "establishment_ready_count": establishment_ready_count,
                "conditional_verification_count": conditional_verification_count,
                "snapshot_count": len(snapshot_ids),
                "blocking_reasons": tuple(blocking_reasons),
                "conditional_reasons": tuple(conditional_reasons),
            },
            flush=True,
        )

        if (
            selected_count < required_count
            or current_count < required_count
            or blocking_reasons
            or len(normalized_states) != required_count
            or len(snapshot_ids) != required_count
            or verification_count != required_count
        ):
            return ()

        source_material = "|".join(sorted(snapshot_ids))
        digest = sha256(source_material.encode("utf-8")).hexdigest()[:24]

        basis = (
            "Trust Intelligence cross-pillar authority is established from the "
            "current canonical UCS snapshot projection of all eleven lower "
            "pillars, with explicit TVS verification state materialized for "
            "each dependency. This is a bounded institutional attestation "
            "context for cross-pillar synthesis; it does not assert an "
            "independent external auditor or provider authority."
        )

        return (
            {
                "authority_type": "AUDITOR",
                "source_id": f"ti-cross-pillar:{digest}",
                "source_name": "TTL CANONICAL CROSS-PILLAR TVS",
                "basis": basis,
                "contract_id": "TRUST_INTELLIGENCE_CROSS_PILLAR_V1",
                "jurisdiction": None,
                "effective_from": min(verified_at) if verified_at else None,
                "effective_to": max(verified_at) if verified_at else None,
                "scope_description": (
                    "Workspace "
                    f"{_text(_value(registry_context, 'workspace_id', default=None)) or 'unknown'}; "
                    "Trust Intelligence claim "
                    f"{_text(_value(registry_context, 'claim_id', default=None)) or 'unknown'}; "
                    "11 lower-pillar canonical snapshots: "
                    + ", ".join(snapshot_ids)
                ),
                "authority_weight": 1.0,
                "independent": False,
                "limitations": tuple(
                    (
                        "Derived from canonical cross-pillar TVS/UCS state; "
                        "not an independent external audit.",
                    )
                    + tuple(conditional_reasons)
                ),
            },
        )

    @classmethod
    def _authority(
        cls,
        records: Sequence[Any],
        registry_context: Any | None = None,
    ) -> AuthorityAssessment:
        statuses: list[str] = []
        bases: list[Mapping[str, Any]] = []
        basis_texts: list[str] = []
        types: list[str] = []
        limitations: list[str] = []
        scopes: list[Mapping[str, Any]] = []
        effective_periods: list[Mapping[str, Any]] = []

        claim_type = (
            _text(_value(registry_context, "claim_type", default=None))
            if registry_context is not None
            else None
        )
        metadata = (
            _value(registry_context, "metadata", default={})
            if registry_context is not None
            else {}
        )
        if claim_type is None and isinstance(metadata, Mapping):
            claim_type = _text(metadata.get("claim_type"))

        # The current Claim Materialization transport does not always place the
        # current claim type on the normalized top-level/metadata envelope. The
        # TI augmentation, however, emits an explicit canonical cross-pillar
        # projection marker. Use that marker only as a narrow transport-level
        # discriminator; it is not evidence and does not establish authority by
        # itself. The authority basis still comes exclusively from the complete
        # eleven-pillar + TVS projection below.
        ti_projection = (
            metadata.get("cross_pillar_projection")
            if isinstance(metadata, Mapping)
            else None
        )
        is_trust_intelligence = bool(
            claim_type
            and claim_type.upper() == "TRUST_INTELLIGENCE"
        )
        if not is_trust_intelligence and isinstance(ti_projection, Mapping):
            is_trust_intelligence = (
                _text(ti_projection.get("source"))
                == "CANONICAL_UCS_CLAIM_INVENTORY"
                and int(
                    (metadata.get("cross_pillar_dependency_summary") or {}).get(
                        "required_count", 0
                    )
                    or 0
                )
                == len(cls.TRUST_INTELLIGENCE_PILLARS)
            )

        if is_trust_intelligence:
            ti_bases = cls._trust_intelligence_cross_pillar_basis(
                registry_context=registry_context,
            )
            bases.extend(ti_bases)
            print(
                "[UCS DEBUG][AUTHORITY][TI_PROJECTION]",
                {
                    "claim_type": claim_type,
                    "projection_detected": isinstance(ti_projection, Mapping),
                    "authority_bases_added": len(ti_bases),
                },
                flush=True,
            )

        # A first-class Registry authority context is already an explicit
        # upstream declaration. It is safe to consume, but never synthesized.
        explicit_registry_authority = _value(
            registry_context,
            "authority_context",
            default=None,
        )
        for candidate in cls._authority_mappings(explicit_registry_authority):
            status = _text(
                _value(candidate, "status", "authority_status", default=None)
            )
            if status:
                statuses.append(status.upper())

            raw_bases = _value(
                candidate,
                "authority_bases",
                "authority_basis_records",
                default=(),
            )
            for raw_basis in cls._authority_mappings(raw_bases):
                normalized = cls._normalize_authority_basis(
                    raw_basis,
                    item={},
                )
                if normalized is not None:
                    bases.append(normalized)

        for item in records:
            for ctx in cls._authority_candidates(item):
                status = _text(
                    _value(
                        ctx,
                        "status",
                        "authority_status",
                        "provenance_status",
                        default=None,
                    )
                )
                if status:
                    statuses.append(status.upper())

                source_type = _text(
                    _value(
                        ctx,
                        "type",
                        "source_type",
                        "authority_type",
                        default=None,
                    )
                )
                if source_type:
                    types.append(source_type)

                normalized = cls._normalize_authority_basis(
                    ctx,
                    item=item,
                )
                if normalized is not None:
                    bases.append(normalized)

                # A source authority context may carry multiple structured
                # bases. Preserve every explicit basis rather than collapsing
                # the declaration to the first textual basis.
                raw_bases = _value(
                    ctx,
                    "authority_bases",
                    "authority_basis_records",
                    default=(),
                )
                for raw_basis in cls._authority_mappings(raw_bases):
                    normalized_basis = cls._normalize_authority_basis(
                        raw_basis,
                        item=item,
                    )
                    if normalized_basis is not None:
                        bases.append(normalized_basis)

                scope = _value(
                    ctx,
                    "scope",
                    "authority_scope",
                    "scope_definition",
                    default=None,
                )
                if isinstance(scope, Mapping):
                    scopes.append(dict(scope))

                effective = _value(
                    ctx,
                    "effective_period",
                    default=None,
                )
                if isinstance(effective, Mapping):
                    effective_periods.append(dict(effective))
                else:
                    effective_from = _text(
                        _value(ctx, "effective_from", default=None)
                    )
                    effective_to = _text(
                        _value(ctx, "effective_to", default=None)
                    )
                    if effective_from or effective_to:
                        effective_periods.append(
                            {
                                "effective_from": effective_from,
                                "effective_to": effective_to,
                            }
                        )

                explicit_basis = _text(
                    _value(ctx, "basis", "authority_basis", default=None)
                )
                if explicit_basis:
                    basis_texts.append(explicit_basis)

        # De-duplicate basis records deterministically while preserving the
        # original source declarations.
        deduped: list[Mapping[str, Any]] = []
        seen_basis: set[tuple[str, str, str, str]] = set()
        for basis in bases:
            key = (
                str(basis.get("authority_type") or "").upper(),
                str(basis.get("source_id") or ""),
                str(basis.get("source_name") or ""),
                str(basis.get("basis") or ""),
            )
            if key in seen_basis:
                continue
            seen_basis.add(key)
            deduped.append(basis)

        if not records and not deduped:
            status = "NOT_OBSERVED"
        elif deduped:
            status = "ESTABLISHED"
        elif any(item in {"ESTABLISHED", "VERIFIED", "PROVIDER_DIRECT"} for item in statuses):
            # Preserve declared status for diagnostics, but do not let it create
            # a basis. Downstream UCS materialization still requires bases.
            status = "DECLARED"
            limitations.append(
                "Authority status was declared, but no explicit source-specific authority basis was materialized."
            )
        elif statuses:
            status = "DECLARED"
        else:
            status = "UNKNOWN"
            limitations.append(
                "No explicit source authority basis was present; connected status was not treated as authority."
            )

        if not deduped:
            limitations.append(
                "No qualifying source-specific authority basis was materialized."
            )

        return AuthorityAssessment(
            status=status,
            basis=basis_texts[0] if basis_texts else (deduped[0].get("basis") if deduped else None),
            source_type=types[0] if types else (str(deduped[0].get("authority_type")) if deduped else None),
            scope=scopes[0] if scopes else {},
            effective_period=effective_periods[0] if effective_periods else {},
            authority_bases=tuple(deduped),
            limitations=tuple(dict.fromkeys(limitations)),
        )

    def _coverage(self, records: Sequence[Any], eligibility: Any | None) -> CoverageAssessment:
        missing: list[str] = []
        required = satisfied = 0
        if eligibility is not None:
            counts = _value(eligibility, "counts", default={})
            if isinstance(counts, Mapping):
                required = int(counts.get("required_requirements", counts.get("missing_required_requirements", 0)) or 0)
                missing_count = int(counts.get("missing_required_requirements", 0) or 0)
                satisfied = max(0, required - missing_count)
            for req in _value(eligibility, "missing_required_requirements", default=()) or ():
                missing.append(_text(_value(req, "evidence_type", "code", "name", default=req)) or "UNKNOWN")
        types = sorted({_text(_value(item, "evidence_type", "type", default=item.__class__.__name__)) or "UNKNOWN" for item in records})
        status = "UNKNOWN" if eligibility is None and not records else ("PARTIAL" if missing else "OBSERVED")
        return CoverageAssessment(
            status=status,
            required_count=required,
            satisfied_count=satisfied,
            missing_requirements=tuple(dict.fromkeys(missing)),
            observed_records=len(records),
            observed_types=tuple(types),
        )

    def _independence_and_dependency(self, records: Sequence[Any]):
        groups: dict[str, list[str]] = defaultdict(list)
        upstream: dict[str, list[str]] = defaultdict(list)
        limitations = []
        for item in records:
            eid = _evidence_id(item)
            if not eid:
                continue
            anchor = _source_anchor(item) or f"unknown:{eid}"
            groups[anchor].append(eid)
            deps = _evidence_value(
                item,
                "upstream_source_ids",
                "dependency_source_ids",
                "upstream_sources",
                default=(),
            ) or ()
            if isinstance(deps, str):
                deps = (deps,)
            for dep in deps:
                rendered = _text(dep)
                if rendered:
                    upstream[anchor].append(rendered)
        if not groups:
            status = "UNKNOWN"
            limitations.append("No explicit source anchors were observed; independence was not inferred.")
        else:
            status = "OBSERVED"
        indep_count = sum(1 for key in groups if not upstream.get(key))
        indep = IndependenceAssessment(
            status=status,
            source_anchor_count=len(groups),
            independent_source_anchor_count=indep_count,
            source_groups={k: tuple(v) for k,v in groups.items()},
            dependency_groups={k: tuple(dict.fromkeys(v)) for k,v in upstream.items()},
            limitations=tuple(dict.fromkeys(limitations)),
        )
        dep_groups = tuple(
            tuple(dict.fromkeys(v))
            for v in upstream.values() if v
        )
        dependency = DependencyAssessment(
            status="OBSERVED" if upstream else ("UNKNOWN" if not groups else "NONE_DECLARED"),
            upstream_source_ids={k: tuple(dict.fromkeys(v)) for k,v in upstream.items()},
            same_upstream_groups=dep_groups,
        )
        return indep, dependency

    def _representation(self, records: Sequence[Any], claim_scope: Any) -> RepresentationAssessment:
        expected = _claim_scope_fields(claim_scope)
        observed: dict[str, set[str]] = defaultdict(set)
        mismatches: list[Mapping[str, Any]] = []
        aliases = {
            "account_ids": ("account_id", "account_number", "broker_account_id"),
            "entity_ids": ("entity_id", "original_entity_id"),
            "symbols": ("symbol", "instrument", "asset"),
            "member_ids": ("member_id", "member_name"),
            "strategy_tags": ("strategy", "strategy_tag", "strategy_name"),
        }
        for key, names in aliases.items():
            for item in records:
                for name in names:
                    value = _text(_value(item, name, default=None))
                    if value:
                        observed[key].add(value)
                        break
        for key, expected_value in expected.items():
            if key not in aliases:
                continue
            expected_values = expected_value if isinstance(expected_value, (list, tuple, set)) else (expected_value,)
            expected_norm = {str(v).strip() for v in expected_values if v is not None and str(v).strip()}
            actual = observed.get(key, set())
            if expected_norm and actual and not (expected_norm & actual):
                mismatches.append({"field": key, "expected": sorted(expected_norm), "observed": sorted(actual)})
        status = "MATCH" if not mismatches else "MISMATCH"
        if not records and expected:
            status = "UNOBSERVED"
        return RepresentationAssessment(
            status=status,
            claim_scope_fields=expected,
            evidence_values={k: tuple(sorted(v)) for k,v in observed.items()},
            mismatches=tuple(mismatches),
            limitations=(("Evidence representation was not observed for one or more declared scope fields.",) if status == "UNOBSERVED" else ()),
        )

    @staticmethod
    def _is_integrity_context(registry_context: Any | None) -> bool:
        """Detect the canonical Integrity claim without trusting UI state."""
        metadata = _value(registry_context, "metadata", default={})
        if isinstance(metadata, Mapping):
            required = {
                str(v).strip().upper().replace("-", "_").replace(" ", "_")
                for v in (_value(metadata, "required_evidence_types", default=()) or ())
                if str(v).strip()
            }
            if "INTEGRITY_SCAN" in required:
                return True
            claim_type = _text(_value(metadata, "claim_type", default=None))
            if claim_type and claim_type.upper() == "INTEGRITY":
                return True
        claim_type = _text(_value(registry_context, "claim_type", default=None))
        return bool(claim_type and claim_type.upper() == "INTEGRITY")

    def _reconcile(
        self,
        records: Sequence[Any],
        normalized_context: Any | None,
        *,
        integrity_mode: bool = False,
    ) -> ReconciliationAssessment:
        """Reconcile independent source representations without false Integrity conflicts.

        Generic reconciliation may compare domain dimensions, but Integrity is a
        different control surface: it concerns the identity and cryptographic
        representation of canonical evidence. Provider-level trading identifiers
        such as order_id/deal_id may legitimately recur across systems and their
        content hashes may legitimately differ because the provider payloads differ.

        Therefore Integrity reconciliation only compares records that explicitly
        assert the *same canonical_evidence_id* across independent source anchors,
        and only evaluates their explicit evidence hashes.
        """
        source_anchors: set[str] = set()
        by_key: dict[tuple[str, str, str], list[Any]] = defaultdict(list)

        for item in records:
            eid = _evidence_id(item)
            if not eid:
                continue
            anchor = _source_anchor(item) or f"unknown:{eid}"
            source_anchors.add(anchor)

            evidence_type = _text(
                _evidence_value(item, "evidence_type", "type", default=None)
            ) or "UNKNOWN"
            normalized_type = evidence_type.strip().upper().replace("-", "_").replace(" ", "_")

            # Integrity must use the explicit canonical evidence identity. Do not
            # fall back to order_id/deal_id/external_reference/etc.; those fields
            # are provider/event identifiers, not canonical evidence identity.
            if integrity_mode:
                canonical_identity = _text(
                    _evidence_value(item, "canonical_evidence_id", default=None)
                )
                if canonical_identity:
                    by_key[(normalized_type, "canonical_evidence_id", canonical_identity)].append(
                        (anchor, item)
                    )
                continue

            # Generic reconciliation semantics for the other claim types.
            for key in self.KEY_FIELDS:
                value = _text(_evidence_value(item, key, default=None))
                if value:
                    by_key[(normalized_type, key, value)].append((anchor, item))
                    break

        matches: list[ReconciliationMatch] = []
        conflicts: list[ConflictRecord] = []
        dimensions = [name for name, _ in self.DIMENSION_FIELDS]

        if integrity_mode:
            comparable_groups = 0
            hash_matches = 0
            hash_conflicts = 0
            identity_collisions = 0

            for (evidence_type, key_type, key_value), anchored_items in by_key.items():
                distinct_anchors = {anchor for anchor, _ in anchored_items}
                if len(distinct_anchors) < 2:
                    continue

                comparable_groups += 1
                base_pairs_seen: set[tuple[str, str]] = set()
                for index, (left_anchor, base) in enumerate(anchored_items):
                    base_id = _evidence_id(base) or "UNKNOWN"
                    for right_anchor, other in anchored_items[index + 1:]:
                        if left_anchor == right_anchor:
                            continue
                        pair_key = tuple(sorted((left_anchor, right_anchor)))
                        if pair_key in base_pairs_seen:
                            continue
                        base_pairs_seen.add(pair_key)
                        other_id = _evidence_id(other) or "UNKNOWN"
                        identity_collisions += 1

                        left_hash = _text(
                            _evidence_value(
                                base,
                                "evidence_hash",
                                "payload_hash",
                                "content_hash",
                                "hash",
                                default=None,
                            )
                        )
                        right_hash = _text(
                            _evidence_value(
                                other,
                                "evidence_hash",
                                "payload_hash",
                                "content_hash",
                                "hash",
                                default=None,
                            )
                        )

                        # Missing hash is handled by Integrity Scan coverage.
                        # A reconciliation conflict exists only where both
                        # independent representations carry explicit hashes and
                        # those hashes disagree for the same canonical identity.
                        if left_hash and right_hash:
                            status, difference = self._compare(left_hash, right_hash)
                            matches.append(
                                ReconciliationMatch(
                                    base_id,
                                    other_id,
                                    key_type,
                                    key_value,
                                    "hash",
                                    status,
                                    left_hash,
                                    right_hash,
                                    difference,
                                )
                            )
                            if status == "MATCH":
                                hash_matches += 1
                            else:
                                hash_conflicts += 1
                                conflicts.append(
                                    ConflictRecord(
                                        conflict_id=f"conflict:{uuid4().hex}",
                                        evidence_ids=(base_id, other_id),
                                        dimension="hash",
                                        status="UNRESOLVED",
                                        materiality="UNKNOWN",
                                        details={
                                            "evidence_type": evidence_type,
                                            "key_type": key_type,
                                            "key_value": key_value,
                                            "left_hash": left_hash,
                                            "right_hash": right_hash,
                                            "difference": difference,
                                            "reason": (
                                                "Independent sources explicitly expose the "
                                                "same canonical evidence identity with different "
                                                "content hashes."
                                            ),
                                        },
                                    )
                                )

            if not records:
                status = "UNRECONCILED"
            elif conflicts:
                status = "CONFLICT"
            elif matches:
                status = "RECONCILED"
            else:
                # The Integrity reconciliation assessment completed, but no two
                # independent sources asserted the same canonical evidence object.
                # This is not a conflict and must not be manufactured from provider
                # identifiers that happen to collide across systems.
                status = "NOT_APPLICABLE"

            limitations: tuple[str, ...] = ()
            if records:
                limitations = (
                    "Integrity reconciliation uses explicit canonical evidence identity and explicit hashes; provider/event identifiers are not treated as canonical cross-source identity.",
                )
                if status == "NOT_APPLICABLE":
                    limitations += (
                        "No shared canonical evidence identity was asserted across independent sources, so cross-source hash reconciliation was not applicable.",
                    )

            print(
                "[UCS DEBUG][RECONCILIATION][INTEGRITY]",
                {
                    "source_anchor_count": len(source_anchors),
                    "comparable_groups": comparable_groups,
                    "hash_matches": hash_matches,
                    "hash_conflicts": hash_conflicts,
                    "identity_collisions": identity_collisions,
                    "status": status,
                },
                flush=True,
            )
            return ReconciliationAssessment(
                status=status,
                matches=tuple(matches),
                conflicts=tuple(conflicts),
                unresolved_conflict_count=len(conflicts),
                dimensions_checked=("hash",),
                limitations=limitations,
            )

        # Existing generic reconciliation semantics for non-Integrity claims.
        for (evidence_type, key_type, key_value), anchored_items in by_key.items():
            if len({anchor for anchor, _ in anchored_items}) < 2:
                continue

            for index, (left_anchor, base) in enumerate(anchored_items):
                base_id = _evidence_id(base) or "UNKNOWN"
                for right_anchor, other in anchored_items[index + 1:]:
                    if left_anchor == right_anchor:
                        continue
                    other_id = _evidence_id(other) or "UNKNOWN"
                    for dimension, names in self.DIMENSION_FIELDS:
                        left = next((
                            _evidence_value(base, n, default=None)
                            for n in names
                            if _evidence_value(base, n, default=None) is not None
                        ), None)
                        right = next((
                            _evidence_value(other, n, default=None)
                            for n in names
                            if _evidence_value(other, n, default=None) is not None
                        ), None)
                        if left is None or right is None:
                            continue
                        status, diff = self._compare(left, right)
                        matches.append(
                            ReconciliationMatch(
                                base_id,
                                other_id,
                                key_type,
                                key_value,
                                dimension,
                                status,
                                left,
                                right,
                                diff,
                            )
                        )
                        if status == "CONFLICT":
                            conflicts.append(
                                ConflictRecord(
                                    conflict_id=f"conflict:{uuid4().hex}",
                                    evidence_ids=(base_id, other_id),
                                    dimension=dimension,
                                    status="UNRESOLVED",
                                    materiality="UNKNOWN",
                                    details={
                                        "key_type": key_type,
                                        "key_value": key_value,
                                        "left": left,
                                        "right": right,
                                        "difference": diff,
                                    },
                                )
                            )

        if not records:
            status = "UNRECONCILED"
        elif conflicts:
            status = "CONFLICT"
        elif matches:
            status = "RECONCILED"
        elif len(source_anchors) < 2:
            status = "NOT_APPLICABLE"
        else:
            status = "NO_COMPARABLE_KEYS"

        limitations = ()
        if records and status == "NO_COMPARABLE_KEYS":
            limitations = (
                "Multiple source anchors were observed, but no comparable cross-source identity keys were available.",
            )
        elif records and status == "NOT_APPLICABLE":
            limitations = (
                "Only one source anchor was observed; cross-source reconciliation is not applicable to this evidence population.",
            )

        return ReconciliationAssessment(
            status=status,
            matches=tuple(matches),
            conflicts=tuple(conflicts),
            unresolved_conflict_count=len(conflicts),
            dimensions_checked=tuple(dimensions),
            limitations=limitations,
        )

    @staticmethod
    def _compare(left: Any, right: Any):
        try:
            if isinstance(left, str) and isinstance(right, str):
                if left.strip() == right.strip():
                    return "MATCH", None
            else:
                a = Decimal(str(left))
                b = Decimal(str(right))
                if a == b:
                    return "MATCH", Decimal("0")
                return "CONFLICT", b - a
        except Exception:
            if str(left).strip() == str(right).strip():
                return "MATCH", None
            return "CONFLICT", None
        return "CONFLICT", None

    def attach_engine_lineage(
        self,
        *,
        context: EvidenceReasoningContext,
        tps_result: Any | None,
        das_result: Any | None,
        tvs_certificate: Any | None,
        snapshot_id: str | None,
    ) -> EvidenceReasoningContext:
        """Extend the claim graph with calculation-run and engine-result lineage.

        This is a derived lineage operation. It never changes source evidence or
        engine ownership. The same immutable reasoning context is persisted in
        the claim snapshot so one calculation run is traversable end-to-end.
        """
        graph = context.evidence_graph
        nodes = list(graph.nodes)
        edges = list(graph.edges)
        node_ids = {node.node_id for node in nodes}

        def add_node(node: EvidenceGraphNode) -> None:
            if node.node_id not in node_ids:
                nodes.append(node)
                node_ids.add(node.node_id)

        def add_edge(edge: EvidenceGraphEdge) -> None:
            if not any(
                existing.source_node_id == edge.source_node_id
                and existing.target_node_id == edge.target_node_id
                and existing.relationship == edge.relationship
                for existing in edges
            ):
                edges.append(edge)

        claim_node = f"claim:{context.claim_id}"
        run_id = context.calculation_run_id
        run_node = f"calculation-run:{run_id}" if run_id else None
        if run_node:
            add_node(EvidenceGraphNode(
                run_node,
                "CALCULATION_RUN",
                run_id,
                {"workspace_id": context.workspace_id},
            ))
            add_edge(EvidenceGraphEdge(
                run_node,
                claim_node,
                "MATERIALIZES_CLAIM_VERSION",
            ))

        result_specs = (
            ("TPS_RESULT", "TPS", tps_result, "PRODUCED_TPS"),
            ("DAS_RESULT", "DAS", das_result, "PRODUCED_DAS"),
            ("VERIFICATION_CONTEXT", "TVS", tvs_certificate, "PRODUCED_VERIFICATION"),
        )

        result_nodes: list[str] = []
        for node_type, engine_name, result, edge_name in result_specs:
            if result is None:
                continue
            reference_id = (
                _text(_value(result, "certificate_id", "verification_certificate_id", default=None))
                if node_type == "VERIFICATION_CONTEXT"
                else _text(_value(result, "result_id", "performance_result_id", "analytics_result_id", "id", default=None))
            )
            reference_id = reference_id or f"{engine_name.lower()}:{run_id or uuid4().hex}"
            node_id = f"{node_type.lower()}:{reference_id}"
            add_node(EvidenceGraphNode(
                node_id,
                node_type,
                reference_id,
                {
                    "engine": engine_name,
                    "calculation_run_id": run_id,
                },
            ))
            result_nodes.append(node_id)
            if run_node:
                add_edge(EvidenceGraphEdge(run_node, node_id, edge_name))
            add_edge(EvidenceGraphEdge(node_id, claim_node, "SUPPORTS" if engine_name != "TVS" else "ESTABLISHES"))

        reasoning_node = f"reasoning:{context.claim_id}:{run_id or 'unbound'}"
        add_node(EvidenceGraphNode(
            reasoning_node,
            "REASONING_CONTEXT",
            run_id,
            {"service_version": self.VERSION},
        ))
        if run_node:
            add_edge(EvidenceGraphEdge(run_node, reasoning_node, "PRODUCED_REASONING"))
        for result_node in result_nodes:
            if result_node.startswith("verification_context:"):
                add_edge(EvidenceGraphEdge(reasoning_node, result_node, "INFORMS"))

        if snapshot_id:
            snapshot_node = f"snapshot:{snapshot_id}"
            add_node(EvidenceGraphNode(
                snapshot_node,
                "CLAIM_SNAPSHOT",
                snapshot_id,
                {"claim_id": context.claim_id, "version_scope": "CURRENT_MATERIALIZATION"},
            ))
            add_edge(EvidenceGraphEdge(claim_node, snapshot_node, "MATERIALIZED_AS"))
            for result_node in result_nodes:
                add_edge(EvidenceGraphEdge(result_node, snapshot_node, "CAPTURED_IN"))
            add_edge(EvidenceGraphEdge(reasoning_node, snapshot_node, "CAPTURED_IN"))

        metadata = dict(graph.metadata)
        metadata.update({
            "calculation_run_lineage_complete": True,
            "calculation_run_id": run_id,
            "engine_result_nodes": tuple(result_nodes),
            "snapshot_id": snapshot_id,
        })
        enriched_graph = EvidenceGraph(
            nodes=tuple(nodes),
            edges=tuple(edges),
            truncated=graph.truncated,
            metadata=metadata,
        )
        return replace(context, evidence_graph=enriched_graph)

    def _graph(self, records: Sequence[Any], claim_id: int, workspace_id: int, calculation_run_id: str | None, normalized_context: Any | None, reconciliation: ReconciliationAssessment) -> EvidenceGraph:
        nodes: list[EvidenceGraphNode] = []
        edges: list[EvidenceGraphEdge] = []
        claim_node = f"claim:{claim_id}"
        nodes.append(EvidenceGraphNode(claim_node, "CLAIM", str(claim_id), {"workspace_id": workspace_id}))
        run_id = calculation_run_id or _text(_value(normalized_context, "normalization_id", default=None))
        if run_id:
            run_node = f"calculation-run:{run_id}"
            nodes.append(EvidenceGraphNode(run_node, "CALCULATION_RUN", run_id))
            edges.append(EvidenceGraphEdge(run_node, claim_node, "MATERIALIZES_CLAIM_VERSION"))
        seen_sources: set[str] = set()
        for item in records:
            eid = _evidence_id(item)
            if not eid:
                continue
            e_node = f"evidence:{eid}"
            nodes.append(EvidenceGraphNode(e_node, "CANONICAL_EVIDENCE", eid))
            source = _source_anchor(item)
            explicit_psc = _text(_value(item, "provider_source_context_id", default=None))
            if explicit_psc:
                p_node = f"psc:{explicit_psc}"
                if explicit_psc not in seen_sources:
                    nodes.append(EvidenceGraphNode(p_node, "PSC", explicit_psc))
                    seen_sources.add(explicit_psc)
                if source and source != explicit_psc:
                    s_node = f"source:{source}"
                    if source not in seen_sources:
                        nodes.append(EvidenceGraphNode(s_node, "SOURCE", source))
                        seen_sources.add(source)
                    edges.append(EvidenceGraphEdge(s_node, p_node, "ANCHORED_BY"))
                edges.append(EvidenceGraphEdge(p_node, e_node, "SUPPLIES"))
            elif source:
                s_node = f"source:{source}"
                if source not in seen_sources:
                    nodes.append(EvidenceGraphNode(s_node, "SOURCE", source))
                    seen_sources.add(source)
                edges.append(EvidenceGraphEdge(s_node, e_node, "SUPPLIED"))
            artifact = _text(_value(item, "artifact_id", "raw_artifact_id", "artifact_reference", default=None))
            if artifact:
                a_node = f"artifact:{artifact}"
                nodes.append(EvidenceGraphNode(a_node, "ARTIFACT", artifact))
                edges.append(EvidenceGraphEdge(a_node, e_node, "YIELDS_CANONICAL_EVIDENCE"))
            report = _text(_value(item, "report_id", "report_reference", default=None))
            if report:
                r_node = f"report:{report}"
                nodes.append(EvidenceGraphNode(r_node, "REPORT", report))
                edges.append(EvidenceGraphEdge(r_node, e_node, "CONTAINS"))
            assertion = _text(_value(item, "assertion_id", "claim_assertion_id", default=None))
            if assertion:
                as_node = f"assertion:{assertion}"
                nodes.append(EvidenceGraphNode(as_node, "ASSERTION", assertion))
                edges.append(EvidenceGraphEdge(as_node, e_node, "SUPPORTED_BY"))
            if run_id:
                edges.append(EvidenceGraphEdge(run_node, e_node, "INPUT"))
            edges.append(EvidenceGraphEdge(e_node, claim_node, "ELIGIBLE_FOR"))
        for conflict in reconciliation.conflicts:
            c_node = f"conflict:{conflict.conflict_id}"
            nodes.append(EvidenceGraphNode(c_node, "CONFLICT", conflict.conflict_id, conflict.details))
            for eid in conflict.evidence_ids:
                edges.append(EvidenceGraphEdge(f"evidence:{eid}", c_node, "CONFLICTS_WITH"))
            edges.append(EvidenceGraphEdge(c_node, claim_node, "IMPACTS"))
        return EvidenceGraph(nodes=tuple(nodes), edges=tuple(edges), metadata={"minimum_chain_supported": True})
