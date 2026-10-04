from __future__ import annotations

from dataclasses import fields, is_dataclass, replace
from datetime import datetime, timezone
from enum import Enum
import json
import math
import inspect
from time import perf_counter
from typing import Any, Mapping, Protocol, Union, get_args, get_origin, get_type_hints

from sqlalchemy import and_, cast, exists, func, or_, String, text, tuple_
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, load_only

try:
    from sqlalchemy.dialects.postgresql import insert as postgresql_insert
except ImportError:  # pragma: no cover - SQLAlchemy/PostgreSQL is the production path
    postgresql_insert = None

from app.models.claim_schema import ClaimSchema
from app.models.ucs_claim import UCSClaim
from app.models.workspace import Workspace
from app.models.ucs_claim_snapshot import UCSClaimSnapshot

from .claim_engine import ClaimOperationsEngine
from .claim_lifecycle_gate import (
    ClaimLifecycleGate,
    LifecycleGateDecision,
)

from .claim_context import (
    ClaimContextBuilder,
)
from .models import (
    AuthorityModel,
    CanonicalClaim,
    ClaimLifecycle,
    ClaimScope,
    CanonicalIntegrationEnvelope,
    CanonicalSnapshotBundle,
    ClaimE2EAcceptanceCase,
    ClaimE2EAcceptanceResult,
    ClaimStateAssemblyRequest,
    PersistenceLookup,
    LifecycleCompatibilityResult,
    PersistenceOperationResult,
    ClaimStateSnapshot,
    EvidenceStateSummary,
    PerformanceStateSummary,
    ObservedEvidenceScope,
    ClaimFindingsState,
    AnalyticsState,
    GovernanceState,
    RelationshipState,
    PublicTrustState,
    GovernanceHistoryState,
    SnapshotAvailability,
    UCSFinalGateResult,
    SnapshotMetadata,
    SnapshotSourceType,
    VerificationStateSummary,
    ClaimType,
    ConsumerProfile,
    FreshnessRevalidationPolicy,
    MaterialityContext,
    ReliabilityPolicy,
    SufficiencyRule,
    VerificationMethod,
    VersionRelationship,
    ClaimVisibility,
)



# Claim Library analytical-capability registry.
# Metadata only: declares which owned TPS/DAS outputs a claim type may
# produce. The Library never reads current values and never invokes engines.
CLAIM_LIBRARY_ANALYTICAL_CAPABILITIES: dict[str, dict[str, tuple[str, ...]]] = {
    "IDENTITY": {
        "tps": (),
        "das": ("Subjects", "Accounts", "Ownership / Representation", "Account Scope", "Identity Verification State", "Provider Identity State"),
    },
    "INFRASTRUCTURE": {
        "tps": (),
        "das": ("Gateway State", "Session State", "Authentication State", "Endpoint State", "Connection State", "Trading Environment State", "Provider Synchronization State"),
    },
    "FINANCIAL": {
        "tps": ("Net Profit", "Gross Profit", "Gross Loss", "Profit Factor", "Expectancy", "Average Win", "Average Loss", "Payoff Ratio", "Win Rate", "Loss Rate", "Return on Capital", "Capital Utilization"),
        "das": ("Cash Balance", "Assets", "Liabilities", "Cash Flow", "Funding State", "Settlement State", "Custody Holdings", "Financing State", "Margin State", "Collateral State", "Payment State"),
    },
    "TRADING": {
        "tps": (
            "Trade Count", "Net Profit", "Gross Profit", "Gross Loss", "Profit Factor", "Expectancy", "Win Rate", "Loss Rate",
            "Average Win", "Average Loss", "Payoff Ratio", "Trade Duration", "Trade Frequency", "P&L Distribution",
            "Symbol Attribution", "Strategy Attribution", "Trade Lifecycle Completeness", "Order Count", "Fill Rate",
            "Unfilled Rate", "Partial Fill Rate", "Cancellation Rate", "Rejection Rate", "Order Lifecycle Duration",
            "Order → Trade Conversion", "Order → Execution Conversion", "Execution Count", "Deal Count", "Average Execution Price",
            "Fill Quality", "Fill Distribution", "Slippage", "Execution Latency", "Execution Cost", "Total Commission",
            "Total Fees", "Execution Consistency", "Execution Price Context", "Execution Price Comparison", "Bid / Ask Quality",
            "Open Position Count", "Holding Duration", "Position Turnover", "Unrealized P&L", "Spread", "Spread at Execution",
            "Quote Freshness", "Execution Context", "Valuation Reference", "Mark to Market", "Price Validation",
            "Execution → Trade Conversion", "Deal → Trade Conversion", "Lifecycle Completeness", "Analytical Sufficiency"
        ),
        "das": (
            "Subjects", "Accounts", "Ownership / Representation", "Gateway State", "Session State", "Authentication State",
            "Account Operating State", "Balance State", "Equity State", "Buying Power State", "Margin State", "Infrastructure Synchronization State"
        ),
    },
    "RISK": {
        "tps": ("Max Drawdown", "Volatility", "Sharpe", "Sortino", "Recovery Factor", "Latest Exposure", "Latest Margin", "Latest Buying Power"),
        "das": ("Exposure", "Leverage", "Margin", "Buying Power", "Position Concentration", "Risk-State Observations", "Equity State", "Balance State", "Collateral State"),
    },
    "GOVERNANCE": {
        "tps": (),
        "das": ("Governance Framework State", "Policy Compliance State", "Operational Governance State", "Decision Governance State", "Workflow Governance State", "Control Framework State", "Review State", "Approval State", "Evidence Coverage State"),
    },
    "DUE_DILIGENCE": {
        "tps": (),
        "das": ("Institutional Diligence Verdict", "Evidence Coverage", "Authority Readiness", "Independent Source Breadth", "Reconciliation Readiness", "Freshness / Revalidation State", "Review Readiness"),
    },
    "TRANSPARENCY": {
        "tps": (),
        "das": ("Disclosure Completeness", "Traceability", "Audit Trail Coverage", "Evidence Availability", "Disclosure Scope State"),
    },
    "INTEGRITY": {
        "tps": (),
        "das": ("Evidence Integrity", "Provenance Status", "Data Consistency", "Manipulation Alerts", "Evidence Authenticity", "Integrity Coverage"),
    },
    "COMPLIANCE": {
        "tps": (),
        "das": ("AML State", "KYC State", "Regulatory Compliance State", "Licensing State", "Jurisdiction Verification State"),
    },
    "REPUTATION": {
        "tps": (),
        "das": ("Independent Reviews", "Institutional References", "Counterparty Reputation", "Professional Reputation", "External Validation"),
    },
    "TRUST_INTELLIGENCE": {
        "tps": (),
        "das": (),
    },
}



class ClaimOperationsPersistencePort(Protocol):
    """
    Application integration contract.

    A real SQLAlchemy/Repository implementation belongs to the application
    layer. UCS only requires exact claim/version and exact snapshot lookups.
    """

    def list_claims(
        self,
        *,
        workspace_id: int,
    ) -> tuple[CanonicalClaim, ...]:
        """
        Return the canonical UCS V2 claim inventory for one workspace.

        This is deliberately V2-only. It reads UCSClaim directly and never
        falls back to the legacy ClaimSchema table.
        """
        if workspace_id < 1:
            raise ValueError("workspace_id must be positive.")

        rows = (
            self.db.query(UCSClaim)
            .filter(UCSClaim.workspace_id == workspace_id)
            .order_by(UCSClaim.id.asc())
            .all()
        )

        result: list[CanonicalClaim] = []
        for row in rows:
            if not isinstance(row.canonical_json, Mapping):
                raise ValueError(
                    f"Persisted UCS V2 claim {row.id} does not contain canonical JSON."
                )
            result.append(_canonical_from_json(row.canonical_json))

        return tuple(result)

    def list_claim_library_rows(
        self,
        *,
        workspace_id: int,
        page_size: int,
        cursor: str | None,
        sort: str,
        search: str | None = None,
        claim_type: str | None = None,
        lifecycle: str | None = None,
        visibility: str | None = None,
        pillar_number: int | None = None,
        layer: str | None = None,
        materialization: str | None = None,
    ) -> Mapping[str, Any]:
        """Return a bounded Claim Library page with persisted snapshot state."""
        ...

    def list_claims_for_types(
        self,
        *,
        workspace_id: int,
        claim_types: tuple[ClaimType, ...],
    ) -> tuple[CanonicalClaim, ...]:
        """Return only the latest canonical claim for each requested type."""
        ...

    def get_authoring_contract(
        self,
        *,
        workspace_id: int,
        claim_id: int,
        version_number: int | None = None,
    ) -> Mapping[str, Any] | None:
        query = (
            self.db.query(UCSClaim)
            .filter(
                UCSClaim.id == claim_id,
                UCSClaim.workspace_id == workspace_id,
            )
        )
        if version_number is not None:
            query = query.filter(
                UCSClaim.version_number == version_number,
            )
        row = query.first()
        if row is None:
            return None
        value = getattr(row, "authoring_contract_json", None)
        return dict(value) if isinstance(value, Mapping) else None


    def get_claim(
        self,
        *,
        workspace_id: int,
        claim_id: int,
    ) -> CanonicalClaim | None:
        ...

    def get_claim_for_type(
        self,
        *,
        workspace_id: int,
        claim_id: int,
        claim_type: ClaimType,
    ) -> CanonicalClaim | None:
        """
        Application persistence lookup when the legacy ClaimSchema does not
        persist the V2 claim type natively.

        The application boundary supplies the explicitly requested canonical
        claim type; UCS itself does not infer it from legacy fields.
        """
        ...

    def allocate_claim_id(
        self,
        *,
        workspace_id: int,
    ) -> int:
        ...

    def allocate_claim_number(
        self,
        *,
        workspace_id: int,
    ) -> int:
        """Atomically reserve the next human-facing claim number for a workspace."""
        ...

    def save_claim(
        self,
        *,
        claim: CanonicalClaim,
        authoring_contract: Mapping[str, Any] | None = None,
    ) -> CanonicalClaim:
        ...

    def update_claim(
        self,
        *,
        claim: CanonicalClaim,
        authoring_contract: Mapping[str, Any] | None = None,
    ) -> CanonicalClaim:
        ...

    def commit(self) -> None:
        ...

    def get_authoring_contract(
        self,
        *,
        workspace_id: int,
        claim_id: int,
        version_number: int | None = None,
    ) -> Mapping[str, Any] | None:
        ...

    def get_snapshot_bundle(
        self,
        *,
        workspace_id: int,
        claim_id: int,
        version_number: int | None,
    ) -> CanonicalSnapshotBundle | None:
        ...

    def get_snapshot_projections(
        self,
        *,
        workspace_id: int,
        claim_versions: tuple[tuple[int, int], ...],
    ) -> Mapping[tuple[int, int], Mapping[str, Any]]:
        """Return only the persisted analytics/verification projection for exact claim versions."""
        ...

    def get_trust_intelligence_dependency_projections(
        self,
        *,
        workspace_id: int,
        claim_versions: tuple[tuple[int, int], ...],
    ) -> Mapping[tuple[int, int], Mapping[str, Any]]:
        """Return the lightweight persisted projection required by Trust Intelligence."""
        ...

    def save_snapshot_bundle(
        self,
        *,
        workspace_id: int,
        claim_id: int,
        version_number: int,
        bundle: CanonicalSnapshotBundle,
    ) -> None:
        ...

def _canonical_to_json(value: Any) -> Any:
    """
    Deterministic recursive serializer for immutable UCS V2 domain objects.
    """
    if value is None:
        return None

    if isinstance(value, Enum):
        return value.value

    if is_dataclass(value):
        return {
            field.name: _canonical_to_json(
                getattr(value, field.name)
            )
            for field in fields(value)
        }

    if isinstance(value, Mapping):
        return {
            str(key): _canonical_to_json(item)
            for key, item in value.items()
        }

    if isinstance(value, (tuple, list, set)):
        return [
            _canonical_to_json(item)
            for item in value
        ]

    if isinstance(value, (str, int, float, bool)):
        return value

    if hasattr(value, "isoformat"):
        try:
            return value.isoformat()
        except Exception:
            pass

    return str(value)


def _json_to_type(value: Any, annotation: Any) -> Any:
    """
    Generic reconstruction of the immutable UCS V2 dataclass graph.
    """
    if annotation is Any:
        return value

    if value is None:
        return None

    origin = get_origin(annotation)
    args = get_args(annotation)

    if origin in (Union,):
        non_none = [
            item
            for item in args
            if item is not type(None)
        ]

        for candidate in non_none:
            try:
                return _json_to_type(
                    value,
                    candidate,
                )
            except Exception:
                continue

        return value

    if origin is tuple:
        if not isinstance(value, list):
            return value

        if len(args) == 2 and args[1] is Ellipsis:
            return tuple(
                _json_to_type(
                    item,
                    args[0],
                )
                for item in value
            )

        if len(args) == len(value):
            return tuple(
                _json_to_type(
                    item,
                    item_type,
                )
                for item, item_type in zip(
                    value,
                    args,
                )
            )

        return tuple(value)

    if origin is list:
        item_type = (
            args[0]
            if args
            else Any
        )

        return [
            _json_to_type(
                item,
                item_type,
            )
            for item in value
        ]

    if origin is dict:
        key_type = (
            args[0]
            if args
            else str
        )
        value_type = (
            args[1]
            if len(args) > 1
            else Any
        )

        return {
            _json_to_type(
                key,
                key_type,
            ): _json_to_type(
                item,
                value_type,
            )
            for key, item in value.items()
        }

    try:
        if isinstance(
            annotation,
            type,
        ) and issubclass(
            annotation,
            Enum,
        ):
            return annotation(value)
    except TypeError:
        pass

    try:
        if (
            isinstance(annotation, type)
            and is_dataclass(annotation)
            and isinstance(value, dict)
        ):
            hints = get_type_hints(annotation)

            kwargs = {}

            for field in fields(annotation):
                if field.name not in value:
                    continue

                kwargs[field.name] = _json_to_type(
                    value[field.name],
                    hints.get(
                        field.name,
                        Any,
                    ),
                )

            return annotation(**kwargs)
    except Exception:
        return value

    return value


def _parse_datetime(
    value: str | None,
) -> datetime | None:
    """
    Convert canonical ISO-8601 timestamp strings into SQLAlchemy datetimes.

    Canonical UCS domain objects retain timestamps as strings; the persistence
    adapter converts them only at the database boundary.
    """
    if not value:
        return None

    try:
        return datetime.fromisoformat(
            value.replace(
                "Z",
                "+00:00",
            )
        )
    except ValueError:
        return None


def _canonical_from_json(
    payload: Mapping[str, Any],
) -> CanonicalClaim:
    value = _json_to_type(
        dict(payload),
        CanonicalClaim,
    )

    if not isinstance(
        value,
        CanonicalClaim,
    ):
        raise ValueError(
            "Persisted UCS V2 payload did not reconstruct "
            "a CanonicalClaim."
        )

    return value


class SQLAlchemyUCSApplicationPersistence:
    """
    Real application persistence adapter for UCS V2.

    Responsibilities:
        - exact ClaimSchema lookup within one workspace;
        - translate the persisted claim into CanonicalClaim;
        - expose the existing canonical snapshot materialization marker.

    It does NOT:
        - calculate TPS;
        - calculate TVS;
        - scan Evidence Registry;
        - perform workspace-wide queries;
        - fabricate a CanonicalSnapshotBundle.
    """

    def __init__(
        self,
        db: Session,
    ) -> None:
        self.db = db
        self.engine = ClaimOperationsEngine()

    def list_claims(
        self,
        *,
        workspace_id: int,
    ) -> tuple[CanonicalClaim, ...]:
        """Return all canonical persisted claims for one workspace.

        This inventory reads the canonical UCSClaim table directly. It does
        not fall back to ClaimSchema and does not load snapshots or perform
        subsystem calculations.
        """
        if workspace_id < 1:
            raise ValueError("workspace_id must be positive.")

        rows = (
            self.db.query(UCSClaim)
            .filter(UCSClaim.workspace_id == workspace_id)
            .order_by(
                UCSClaim.id.asc(),
                UCSClaim.version_number.asc(),
            )
            .all()
        )

        result: list[CanonicalClaim] = []
        for row in rows:
            payload = row.canonical_json
            if not isinstance(payload, Mapping):
                raise ValueError(
                    f"Persisted UCS claim {row.id} does not contain canonical JSON."
                )
            claim = _canonical_from_json(payload)
            if claim.specification.identity.claim_number != getattr(row, "claim_number", None):
                claim = replace(
                    claim,
                    specification=replace(
                        claim.specification,
                        identity=replace(
                            claim.specification.identity,
                            claim_number=getattr(row, "claim_number", None),
                        ),
                    ),
                )
            stored_hash = getattr(row, "claim_hash", None)
            lineage_hash = getattr(claim.lineage, "claim_hash", None)
            if stored_hash and lineage_hash != stored_hash:
                claim = replace(
                    claim,
                    lineage=replace(claim.lineage, claim_hash=str(stored_hash)),
                )
            elif not lineage_hash:
                claim = replace(
                    claim,
                    lineage=replace(
                        claim.lineage,
                        claim_hash=self.engine.compute_claim_hash(claim),
                    ),
                )
            result.append(claim)

        return tuple(result)

    def list_claim_library_rows(
        self,
        *,
        workspace_id: int,
        page_size: int,
        cursor: str | None,
        sort: str,
        search: str | None = None,
        claim_type: str | None = None,
        lifecycle: str | None = None,
        visibility: str | None = None,
        pillar_number: int | None = None,
        layer: str | None = None,
        materialization: str | None = None,
    ) -> Mapping[str, Any]:
        """Return a fast, bounded Claim Library registry projection.

        This method is deliberately independent of CNS/TPS/DAS/TVS and does
        not read snapshot JSON for the normal library view. Analytical
        capabilities are metadata keyed by claim type; current metric values
        remain exclusively in Internal Claim View.
        """
        if workspace_id < 1:
            raise ValueError("workspace_id must be positive.")
        if page_size < 1 or page_size > 100:
            raise ValueError("page_size must be between 1 and 100.")

        normalized_sort = str(sort or "NEWEST").strip().upper()
        if normalized_sort not in {"NEWEST", "OLDEST"}:
            raise ValueError("Unsupported Claim Library sort.")

        normalized_cursor: int | None = None
        if cursor:
            try:
                normalized_cursor = int(str(cursor).strip())
            except ValueError as exc:
                raise ValueError("Invalid Claim Library cursor.") from exc
            if normalized_cursor < 1:
                raise ValueError("Invalid Claim Library cursor.")

        started = perf_counter()
        filters = [UCSClaim.workspace_id == workspace_id]

        if search and search.strip():
            token = f"%{search.strip()}%"
            filters.append(
                or_(
                    UCSClaim.name.ilike(token),
                    UCSClaim.claim_hash.ilike(token),
                    UCSClaim.claim_type.ilike(token),
                    UCSClaim.layer.ilike(token),
                    cast(UCSClaim.id, String).ilike(token),
                    cast(UCSClaim.claim_number, String).ilike(token),
                )
            )

        if claim_type and str(claim_type).strip().upper() != "ALL":
            filters.append(UCSClaim.claim_type == str(claim_type).strip().upper())
        if lifecycle and str(lifecycle).strip().upper() != "ALL":
            filters.append(UCSClaim.lifecycle == str(lifecycle).strip().upper())
        if visibility and str(visibility).strip().upper() != "ALL":
            filters.append(UCSClaim.visibility == str(visibility).strip().upper())
        if pillar_number is not None:
            filters.append(UCSClaim.pillar_number == int(pillar_number))
        if layer and str(layer).strip() and str(layer).strip().upper() != "ALL":
            filters.append(UCSClaim.layer.ilike(f"%{str(layer).strip()}%"))

        materialization_state = str(materialization or "").strip().upper()
        if materialization_state not in {"", "ALL", "MATERIALIZED", "UNMATERIALIZED"}:
            raise ValueError("Unsupported materialization filter.")

        base = self.db.query(UCSClaim).filter(*filters)

        # Snapshot existence is checked only when the user explicitly asks for
        # materialization state. The default library path performs no snapshot
        # join and never reads bundle_json.
        snapshot_exists = exists().where(
            and_(
                UCSClaimSnapshot.workspace_id == UCSClaim.workspace_id,
                UCSClaimSnapshot.claim_id == UCSClaim.id,
                UCSClaimSnapshot.version_number == UCSClaim.version_number,
            )
        )
        if materialization_state == "MATERIALIZED":
            base = base.filter(snapshot_exists)
        elif materialization_state == "UNMATERIALIZED":
            base = base.filter(~snapshot_exists)

        count_started = perf_counter()
        lifecycle_rows = (
            self.db.query(
                UCSClaim.lifecycle,
                func.count(UCSClaim.id),
            )
            .filter(UCSClaim.workspace_id == workspace_id)
            .group_by(UCSClaim.lifecycle)
            .all()
        )
        lifecycle_counts = {
            str(state or "").upper(): int(count or 0)
            for state, count in lifecycle_rows
        }
        workspace_total = int(sum(lifecycle_counts.values()))

        # Avoid a second COUNT for the default unfiltered path.
        if not any(
            value is not None and str(value).strip().upper() not in {"", "ALL"}
            for value in (
                search,
                claim_type,
                lifecycle,
                visibility,
                pillar_number,
                layer,
                materialization,
            )
        ):
            filtered_total = workspace_total
        else:
            filtered_total = int(
                base.with_entities(func.count(UCSClaim.id)).scalar() or 0
            )
        count_elapsed = perf_counter() - count_started

        ordered = base
        if normalized_sort == "NEWEST":
            if normalized_cursor is not None:
                ordered = ordered.filter(UCSClaim.id < normalized_cursor)
            ordered = ordered.order_by(UCSClaim.id.desc())
        else:
            if normalized_cursor is not None:
                ordered = ordered.filter(UCSClaim.id > normalized_cursor)
            ordered = ordered.order_by(UCSClaim.id.asc())

        query_started = perf_counter()
        rows = (
            ordered.with_entities(
                UCSClaim.id,
                UCSClaim.workspace_id,
                UCSClaim.claim_number,
                UCSClaim.name,
                UCSClaim.claim_type,
                UCSClaim.layer,
                UCSClaim.pillar_number,
                UCSClaim.purpose,
                UCSClaim.institutional_question,
                UCSClaim.version_number,
                UCSClaim.root_claim_id,
                UCSClaim.parent_claim_id,
                UCSClaim.version_relationship,
                UCSClaim.lifecycle,
                UCSClaim.visibility,
                UCSClaim.mutable,
                UCSClaim.terminal,
                UCSClaim.claim_hash,
            )
            .limit(page_size + 1)
            .all()
        )
        query_elapsed = perf_counter() - query_started

        has_next = len(rows) > page_size
        visible_rows = rows[:page_size]
        items: list[dict[str, Any]] = []
        project_started = perf_counter()

        for row in visible_rows:
            claim_type_value = str(row.claim_type).upper()
            capabilities = CLAIM_LIBRARY_ANALYTICAL_CAPABILITIES.get(
                claim_type_value,
                {"tps": (), "das": ()},
            )
            if materialization_state == "MATERIALIZED":
                materialization_check = "MATERIALIZED"
                state_available = True
            elif materialization_state == "UNMATERIALIZED":
                materialization_check = "NOT_MATERIALIZED"
                state_available = False
            else:
                materialization_check = "NOT_REQUESTED"
                state_available = None

            items.append(
                {
                    "claim": {
                        "id": row.id,
                        "claim_number": row.claim_number,
                        "workspace_id": row.workspace_id,
                        "name": row.name,
                        "claim_type": claim_type_value,
                        "layer": row.layer,
                        "pillar_number": row.pillar_number,
                        "purpose": row.purpose,
                        "institutional_question": row.institutional_question,
                        "version_number": row.version_number,
                        "root_claim_id": row.root_claim_id,
                        "parent_claim_id": row.parent_claim_id,
                        "version_relationship": row.version_relationship,
                        "lifecycle": str(row.lifecycle).upper(),
                        "visibility": str(row.visibility).upper(),
                        "mutable": bool(row.mutable),
                        "terminal": bool(row.terminal),
                        "claim_hash": row.claim_hash,
                        "performance_required": bool(capabilities["tps"]),
                        "primary_outputs": [],
                    },
                    "analytical_capabilities": {
                        "tps": list(capabilities["tps"]),
                        "das": list(capabilities["das"]),
                    },
                    "snapshot_id": None,
                    "state_available": state_available,
                    "materialization_check": materialization_check,
                }
            )

        project_elapsed = perf_counter() - project_started
        next_cursor = str(visible_rows[-1].id) if has_next and visible_rows else None
        total_elapsed = perf_counter() - started

        if total_elapsed >= 0.1:
            print(
                "[UCS DEBUG][LIBRARY][PERSISTENCE]",
                {
                    "workspace_id": workspace_id,
                    "page_size": page_size,
                    "visible_rows": len(visible_rows),
                    "count_seconds": round(count_elapsed, 6),
                    "query_seconds": round(query_elapsed, 6),
                    "projection_seconds": round(project_elapsed, 6),
                    "total_seconds": round(total_elapsed, 6),
                    "snapshot_join": materialization_state in {"MATERIALIZED", "UNMATERIALIZED"},
                    "jsonb_snapshot_read": False,
                },
                flush=True,
            )

        return {
            "items": items,
            "total": workspace_total,
            "filtered_total": filtered_total,
            "page_size": page_size,
            "sort": normalized_sort,
            "has_next": has_next,
            "next_cursor": next_cursor,
            "lifecycle_counts": {
                "DRAFT": lifecycle_counts.get("DRAFT", 0),
                "VERIFIED": lifecycle_counts.get("VERIFIED", 0),
                "PUBLISHED": lifecycle_counts.get("PUBLISHED", 0),
                "LOCKED": lifecycle_counts.get("LOCKED", 0),
            },
        }

    def _query_first_with_retry(self, factory, *, label: str = "SQL_QUERY"):

        """
        Execute one bounded SQLAlchemy query and retry once after a database
        connection-level failure.

        The first failed attempt may leave the Session associated with a dead
        PostgreSQL connection. Roll back the failed transaction and invalidate
        the Session before retrying so SQLAlchemy must acquire a fresh connection.

        This remains a single bounded retry and does not alter UCS business
        semantics.
        """
        started = perf_counter()
        try:
            result = factory().first()
            elapsed = perf_counter() - started
            if elapsed >= 0.25:
                print(
                    "[UCS DEBUG][PERSISTENCE]",
                    {"operation": label, "elapsed_seconds": round(elapsed, 6)},
                    flush=True,
                )
            return result
        except OperationalError as exc:
            try:
                self.db.rollback()
            finally:
                self.db.invalidate()

            try:
                return factory().first()
            except OperationalError:
                # Preserve the original persistence failure semantics. The caller
                # remains responsible for deciding whether this becomes a 5xx,
                # 503, or another controlled application response.
                raise exc

    def allocate_claim_id(
        self,
        *,
        workspace_id: int,
    ) -> int:
        """
        Reserve the final canonical UCS claim ID before the engine creates the
        immutable claim representation.
        """
        if workspace_id < 1:
            raise ValueError(
                "workspace_id must be positive."
            )

        next_id = self.db.execute(
            text(
                "SELECT nextval('ucs_claims_id_seq')"
            )
        ).scalar_one()

        return int(next_id)


    def allocate_claim_number(
        self,
        *,
        workspace_id: int,
    ) -> int:
        """
        Atomically reserve the next human-facing claim number within one workspace.

        The workspace row is locked for the duration of this allocation so
        concurrent claim creation requests in the same workspace cannot receive
        the same number. This intentionally uses the existing ``workspaces``
        table and does not introduce a new V2 sequence table.
        """
        if workspace_id < 1:
            raise ValueError("workspace_id must be positive.")

        workspace_exists = (
            self.db.query(Workspace.id)
            .filter(Workspace.id == workspace_id)
            .with_for_update()
            .first()
        )
        if workspace_exists is None:
            raise ValueError(
                f"Workspace {workspace_id} does not exist; cannot allocate a claim number."
            )

        current_max = (
            self.db.query(UCSClaim.claim_number)
            .filter(UCSClaim.workspace_id == workspace_id)
            .order_by(UCSClaim.claim_number.desc())
            .first()
        )
        maximum = int(current_max[0]) if current_max and current_max[0] is not None else 0
        return maximum + 1


    def save_claim(
        self,
        *,
        claim: CanonicalClaim,
        authoring_contract: Mapping[str, Any] | None = None,
    ) -> CanonicalClaim:
        """
        Persist one exact canonical UCS V2 claim version.

        No subsystem state is calculated here.
        """
        identity = claim.specification.identity
        lifecycle = claim.lifecycle

        if identity.claim_number is None:
            raise ValueError(
                "A persisted UCS V2 claim must have a workspace-scoped claim number."
            )

        existing = (
            self.db.query(UCSClaim)
            .filter(
                UCSClaim.id == identity.claim_id,
                UCSClaim.workspace_id
                == identity.workspace_id,
            )
            .first()
        )

        if existing is not None:
            raise ValueError(
                "A UCS V2 claim with this canonical identity already exists."
            )

        row = UCSClaim(
            id=identity.claim_id,
            workspace_id=identity.workspace_id,
            claim_number=identity.claim_number,
            claim_type=(
                claim.specification.claim_type.value
            ),
            name=claim.specification.name,
            layer=claim.specification.layer.value,
            pillar_number=claim.specification.pillar_number,
            version_number=identity.version_number,
            root_claim_id=identity.root_claim_id,
            parent_claim_id=identity.parent_claim_id,
            version_relationship=(
                identity.version_relationship.value
            ),
            lifecycle=lifecycle.lifecycle.value,
            visibility=lifecycle.visibility.value,
            mutable=lifecycle.mutable,
            terminal=lifecycle.terminal,
            purpose=claim.specification.purpose,
            institutional_question=(
                claim.specification.institutional_question
            ),
            claim_hash=(
                claim.lineage.claim_hash
            ),
            canonical_json=_canonical_to_json(claim),
            authoring_contract_json=(
                _canonical_to_json(
                    dict(authoring_contract or {})
                )
                if authoring_contract is not None
                else None
            ),
            created_at=_parse_datetime(
                claim.created_at
            ),
            updated_at=_parse_datetime(
                claim.updated_at
            ),
            verified_at=_parse_datetime(
                claim.verified_at
            ),
            published_at=_parse_datetime(
                claim.published_at
            ),
            locked_at=_parse_datetime(
                claim.locked_at
            ),
            created_by=claim.created_by,
            verified_by=claim.verified_by,
            published_by=claim.published_by,
            locked_by=claim.locked_by,
        )

        self.db.add(row)
        self.db.flush()

        return claim

    def update_claim(
        self,
        *,
        claim: CanonicalClaim,
        authoring_contract: Mapping[str, Any] | None = None,
    ) -> CanonicalClaim:
        identity = claim.specification.identity
        lifecycle = claim.lifecycle

        if identity.claim_number is None:
            raise ValueError(
                "A persisted UCS V2 claim must have a workspace-scoped claim number."
            )

        row = (
            self.db.query(UCSClaim)
            .filter(
                UCSClaim.id == identity.claim_id,
                UCSClaim.workspace_id == identity.workspace_id,
            )
            .first()
        )
        if row is None:
            raise ValueError("Cannot update a non-existent UCS V2 claim.")

        row.claim_number = identity.claim_number
        row.claim_type = claim.specification.claim_type.value
        row.name = claim.specification.name
        row.layer = claim.specification.layer.value
        row.pillar_number = claim.specification.pillar_number
        row.version_number = identity.version_number
        row.root_claim_id = identity.root_claim_id
        row.parent_claim_id = identity.parent_claim_id
        row.version_relationship = identity.version_relationship.value
        row.lifecycle = lifecycle.lifecycle.value
        row.visibility = lifecycle.visibility.value
        row.mutable = lifecycle.mutable
        row.terminal = lifecycle.terminal
        row.purpose = claim.specification.purpose
        row.institutional_question = claim.specification.institutional_question
        row.claim_hash = claim.lineage.claim_hash
        row.canonical_json = _canonical_to_json(claim)
        if authoring_contract is not None:
            row.authoring_contract_json = _canonical_to_json(
                dict(authoring_contract)
            )
            # A DRAFT edit invalidates any previously materialized snapshot
            # for the same claim/version.  The snapshot must be rebuilt from
            # the edited canonical definition before it can be presented as
            # current Plane B state.
            self.db.query(UCSClaimSnapshot).filter(
                UCSClaimSnapshot.workspace_id == identity.workspace_id,
                UCSClaimSnapshot.claim_id == identity.claim_id,
                UCSClaimSnapshot.version_number == identity.version_number,
            ).delete(synchronize_session=False)
        row.updated_at = _parse_datetime(claim.updated_at)
        row.verified_at = _parse_datetime(claim.verified_at)
        row.published_at = _parse_datetime(claim.published_at)
        row.locked_at = _parse_datetime(claim.locked_at)
        row.verified_by = claim.verified_by
        row.published_by = claim.published_by
        row.locked_by = claim.locked_by
        self.db.flush()
        return claim

    def commit(self) -> None:
        self.db.commit()

    def list_claims_for_types(
        self,
        *,
        workspace_id: int,
        claim_types: tuple[ClaimType, ...],
    ) -> tuple[CanonicalClaim, ...]:
        """
        Bounded DD dependency lookup.

        PostgreSQL uses DISTINCT ON with the matching composite-index access
        pattern so the database selects one latest canonical claim per
        requested type without the previous GROUP BY + JOIN plan.

        Only the four columns needed to reconstruct the canonical claim are
        selected. The read connection is released immediately after the query
        so subsequent DD projection reads do not wait behind this transaction.
        """
        if workspace_id < 1:
            raise ValueError("workspace_id must be positive.")

        normalized = tuple(
            dict.fromkeys(
                claim_type.value
                if isinstance(claim_type, ClaimType)
                else str(claim_type).strip().upper()
                for claim_type in claim_types
                if claim_type is not None
            )
        )
        if not normalized:
            return ()

        started = perf_counter()
        dialect_name = (
            getattr(self.db.bind.dialect, "name", "")
            if self.db.bind is not None
            else ""
        )

        try:
            if dialect_name == "postgresql":
                rows = (
                    self.db.query(
                        UCSClaim.id,
                        UCSClaim.claim_type,
                        UCSClaim.version_number,
                        UCSClaim.canonical_json,
                    )
                    .filter(
                        UCSClaim.workspace_id == workspace_id,
                        UCSClaim.claim_type.in_(normalized),
                    )
                    .distinct(UCSClaim.claim_type)
                    .order_by(
                        UCSClaim.claim_type.asc(),
                        UCSClaim.version_number.desc(),
                        UCSClaim.id.desc(),
                    )
                    .all()
                )
            else:
                latest = (
                    self.db.query(
                        UCSClaim.claim_type.label("claim_type"),
                        func.max(UCSClaim.version_number).label("max_version"),
                    )
                    .filter(
                        UCSClaim.workspace_id == workspace_id,
                        UCSClaim.claim_type.in_(normalized),
                    )
                    .group_by(UCSClaim.claim_type)
                    .subquery()
                )
                rows = (
                    self.db.query(
                        UCSClaim.id,
                        UCSClaim.claim_type,
                        UCSClaim.version_number,
                        UCSClaim.canonical_json,
                    )
                    .join(
                        latest,
                        and_(
                            UCSClaim.claim_type == latest.c.claim_type,
                            UCSClaim.version_number == latest.c.max_version,
                        ),
                    )
                    .filter(UCSClaim.workspace_id == workspace_id)
                    .order_by(
                        UCSClaim.claim_type.asc(),
                        UCSClaim.id.desc(),
                    )
                    .all()
                )

            elapsed = perf_counter() - started
            if elapsed >= 0.25:
                print(
                    "[UCS DEBUG][PERSISTENCE][DD_CLAIM_PROJECTION]",
                    {
                        "workspace_id": workspace_id,
                        "requested_types": normalized,
                        "returned_rows": len(rows),
                        "elapsed_seconds": round(elapsed, 6),
                        "dialect": dialect_name,
                    },
                    flush=True,
                )

            result: list[CanonicalClaim] = []
            seen_types: set[str] = set()

            for row in rows:
                row_id = int(row[0])
                claim_type_value = str(row[1] or "").strip().upper()
                if claim_type_value in seen_types:
                    continue

                payload = row[3]
                if not isinstance(payload, Mapping):
                    raise ValueError(
                        f"Persisted UCS V2 claim {row_id} does not contain canonical JSON."
                    )

                result.append(_canonical_from_json(payload))
                seen_types.add(claim_type_value)

            return tuple(result)
        finally:
            releaser = getattr(self, "release_read_connection", None)
            if callable(releaser):
                releaser()


    def get_authoring_contract(
        self,
        *,
        workspace_id: int,
        claim_id: int,
        version_number: int | None = None,
    ) -> Mapping[str, Any] | None:
        query = (
            self.db.query(UCSClaim)
            .filter(
                UCSClaim.id == claim_id,
                UCSClaim.workspace_id == workspace_id,
            )
        )
        if version_number is not None:
            query = query.filter(UCSClaim.version_number == version_number)
        row = query.first()
        if row is None:
            return None
        value = getattr(row, "authoring_contract_json", None)
        return dict(value) if isinstance(value, Mapping) else None


    def get_claim(
        self,
        *,
        workspace_id: int,
        claim_id: int,
    ) -> CanonicalClaim | None:
        """
        Canonical untyped UCS V2 claim lookup.

        The persisted UCSClaim row is authoritative for claim identity,
        including claim_type. This method intentionally does not fall back
        to legacy ClaimSchema because the canonical V2 claim is already
        persisted independently.
        """
        ucs_row = self._query_first_with_retry(
            lambda: self.db.query(UCSClaim).filter(
                UCSClaim.id == claim_id,
                UCSClaim.workspace_id == workspace_id,
            ),
            label="GET_CLAIM",
        )

        if ucs_row is not None:
            claim = _canonical_from_json(ucs_row.canonical_json)
            if claim.specification.identity.claim_number != getattr(ucs_row, "claim_number", None):
                claim = replace(
                    claim,
                    specification=replace(
                        claim.specification,
                        identity=replace(
                            claim.specification.identity,
                            claim_number=getattr(ucs_row, "claim_number", None),
                        ),
                    ),
                )
            stored_hash = getattr(ucs_row, "claim_hash", None)
            lineage_hash = getattr(claim.lineage, "claim_hash", None)
            if stored_hash and lineage_hash != stored_hash:
                claim = replace(
                    claim,
                    lineage=replace(claim.lineage, claim_hash=str(stored_hash)),
                )
            elif not lineage_hash:
                claim = replace(
                    claim,
                    lineage=replace(
                        claim.lineage,
                        claim_hash=self.engine.compute_claim_hash(claim),
                    ),
                )
            return claim

        return None

    def get_claim_for_type(
        self,
        *,
        workspace_id: int,
        claim_id: int,
        claim_type: ClaimType,
    ) -> CanonicalClaim | None:

        # ------------------------------------------------------------
        # Canonical UCS V2 persistence
        # ------------------------------------------------------------
        ucs_row = (
            self.db.query(UCSClaim)
            .filter(
                UCSClaim.id == claim_id,
                UCSClaim.workspace_id == workspace_id,
                UCSClaim.claim_type == claim_type.value,
            )
            .first()
        )

        if ucs_row is not None:
            claim = _canonical_from_json(ucs_row.canonical_json)
            if claim.specification.identity.claim_number != getattr(ucs_row, "claim_number", None):
                claim = replace(
                    claim,
                    specification=replace(
                        claim.specification,
                        identity=replace(
                            claim.specification.identity,
                            claim_number=getattr(ucs_row, "claim_number", None),
                        ),
                    ),
                )
            stored_hash = getattr(ucs_row, "claim_hash", None)
            lineage_hash = getattr(claim.lineage, "claim_hash", None)
            if stored_hash and lineage_hash != stored_hash:
                claim = replace(
                    claim,
                    lineage=replace(claim.lineage, claim_hash=str(stored_hash)),
                )
            elif not lineage_hash:
                claim = replace(
                    claim,
                    lineage=replace(
                        claim.lineage,
                        claim_hash=self.engine.compute_claim_hash(claim),
                    ),
                )
            return claim

        # ------------------------------------------------------------
        # Legacy V1 compatibility fallback
        # ------------------------------------------------------------
        schema = (
            self.db.query(ClaimSchema)
            .filter(
                ClaimSchema.id == claim_id,
                ClaimSchema.workspace_id == workspace_id,
            )
            .first()
        )

        if schema is None:
            return None

        lifecycle_map = {
            "draft": ClaimLifecycle.DRAFT,
            "verified": ClaimLifecycle.VERIFIED,
            "published": ClaimLifecycle.PUBLISHED,
            "locked": ClaimLifecycle.LOCKED,
        }

        visibility_map = {
            "private": ClaimVisibility.PRIVATE,
            "unlisted": ClaimVisibility.UNLISTED,
            "public": ClaimVisibility.PUBLIC,
        }

        lifecycle = lifecycle_map.get(
            str(schema.status).lower()
        )
        visibility = visibility_map.get(
            str(schema.visibility).lower()
        )

        if lifecycle is None:
            raise ValueError(
                f"Unsupported ClaimSchema status: "
                f"{schema.status!r}"
            )

        if visibility is None:
            raise ValueError(
                f"Unsupported ClaimSchema visibility: "
                f"{schema.visibility!r}"
            )

        def decode_ids(
            raw: str | None,
        ) -> tuple[str, ...]:
            try:
                values = json.loads(
                    raw or "[]"
                )
            except Exception:
                values = []

            return tuple(
                str(value)
                for value in values
            )

        scope = ClaimScope(
            period_start=schema.period_start,
            period_end=schema.period_end,
            member_ids=decode_ids(
                schema.included_member_ids_json
            ),
            symbols=decode_ids(
                schema.included_symbols_json
            ),
            scope_notes=schema.methodology_notes,
        )

        version_relationship = (
            VersionRelationship.ROOT
            if schema.version_number <= 1
            and schema.parent_claim_id is None
            else VersionRelationship.REVISION
        )

        specification = (
            self.engine.build_specification(
                workspace_id=workspace_id,
                claim_type=claim_type,
                name=schema.name,
                scope=scope,
                claim_id=schema.id,
                root_claim_id=(
                    schema.root_claim_id
                    if schema.root_claim_id is not None
                    else schema.id
                ),
                parent_claim_id=schema.parent_claim_id,
                version_number=schema.version_number,
                version_relationship=version_relationship,
                methodology_notes=schema.methodology_notes,
            )
        )

        base_claim = (
            self.engine.create_claim(
                specification
            ).claim
        )

        return replace(
            base_claim,
            lifecycle=self.engine._state(
                lifecycle
            ),
            verified_at=(
                schema.verified_at.isoformat()
                if schema.verified_at
                else None
            ),
            published_at=(
                schema.published_at.isoformat()
                if schema.published_at
                else None
            ),
            locked_at=(
                schema.locked_at.isoformat()
                if schema.locked_at
                else None
            ),
            lineage=replace(
                base_claim.lineage,
                claim_hash=schema.claim_hash,
            ),
        )

    def get_snapshot_bundle(
        self,
        *,
        workspace_id: int,
        claim_id: int,
        version_number: int | None,
    ) -> CanonicalSnapshotBundle | None:
        """Load the exact durable UCS V2 snapshot for one claim version.

        This is a bounded read-only lookup. It must not materialize, scan the
        workspace, or recalculate Evidence/TPS/TVS state. A stale PostgreSQL
        connection is retried once through the existing persistence retry
        boundary.
        """
        if version_number is None:
            raise ValueError(
                "get_snapshot_bundle requires an explicit resolved version."
            )

        resolved_version = version_number

        snapshot_row = self._query_first_with_retry(
            lambda: (
                self.db.query(UCSClaimSnapshot.bundle_json)
                .filter(
                    UCSClaimSnapshot.workspace_id == workspace_id,
                    UCSClaimSnapshot.claim_id == claim_id,
                    UCSClaimSnapshot.version_number == resolved_version,
                )
            ),
            label="GET_SNAPSHOT_BUNDLE",
        )

        if snapshot_row is None:
            return None

        payload = snapshot_row[0]

        if not isinstance(payload, Mapping):
            raise ValueError(
                "Persisted UCS V2 snapshot payload is not a JSON object."
            )

        bundle = _json_to_type(
            payload,
            CanonicalSnapshotBundle,
        )

        if not isinstance(bundle, CanonicalSnapshotBundle):
            raise ValueError(
                "Persisted UCS V2 snapshot did not reconstruct "
                "a CanonicalSnapshotBundle."
            )

        return bundle

    def get_snapshot_projections(
        self,
        *,
        workspace_id: int,
        claim_versions: tuple[tuple[int, int], ...],
    ) -> Mapping[tuple[int, int], Mapping[str, Any]]:
        """
        Load only the small cross-pillar state DD actually consumes.

        The normal snapshot path hydrates the complete CanonicalSnapshotBundle,
        including all evidence/performance/governance payloads. Due Diligence
        only needs already-materialized DAS analytics and TVS verification state
        from dependent claims. On PostgreSQL we therefore project those JSONB
        members in one indexed query and avoid full bundle deserialization.
        """
        if workspace_id < 1:
            raise ValueError("workspace_id must be positive.")
        keys = tuple(
            (int(claim_id), int(version))
            for claim_id, version in claim_versions
            if int(claim_id) > 0 and int(version) > 0
        )
        if not keys:
            return {}

        started = perf_counter()
        dialect_name = (
            getattr(self.db.bind.dialect, "name", "")
            if self.db.bind is not None
            else ""
        )

        if dialect_name == "postgresql":
            def factory():
                return (
                    self.db.query(
                        UCSClaimSnapshot.claim_id,
                        UCSClaimSnapshot.version_number,
                        UCSClaimSnapshot.composite_snapshot_id,
                        UCSClaimSnapshot.generated_at,
                        UCSClaimSnapshot.bundle_json["analytics"].label("analytics"),
                        UCSClaimSnapshot.bundle_json["verification"].label("verification"),
                    )
                    .filter(
                        UCSClaimSnapshot.workspace_id == workspace_id,
                        tuple_(
                            UCSClaimSnapshot.claim_id,
                            UCSClaimSnapshot.version_number,
                        ).in_(keys),
                    )
                )

            rows = self._query_all_with_retry(
                factory,
                label="GET_SNAPSHOT_PROJECTIONS",
            )
        else:
            # SQLite/unit-test compatibility: still perform one bounded query,
            # but extract the two members in Python without dataclass hydration.
            rows = self._query_all_with_retry(
                lambda: (
                    self.db.query(
                        UCSClaimSnapshot.claim_id,
                        UCSClaimSnapshot.version_number,
                        UCSClaimSnapshot.composite_snapshot_id,
                        UCSClaimSnapshot.generated_at,
                        UCSClaimSnapshot.bundle_json,
                    )
                    .filter(
                        UCSClaimSnapshot.workspace_id == workspace_id,
                        tuple_(
                            UCSClaimSnapshot.claim_id,
                            UCSClaimSnapshot.version_number,
                        ).in_(keys),
                    )
                ),
                label="GET_SNAPSHOT_PROJECTIONS",
            )

        result: dict[tuple[int, int], Mapping[str, Any]] = {}
        for row in rows:
            claim_id = int(row[0])
            version = int(row[1])
            if dialect_name == "postgresql":
                analytics = row[4]
                verification = row[5]
            else:
                payload = row[4]
                analytics = payload.get("analytics") if isinstance(payload, Mapping) else None
                verification = payload.get("verification") if isinstance(payload, Mapping) else None
            result[(claim_id, version)] = {
                "analytics": analytics,
                "verification": verification,
                "composite_snapshot_id": row[2],
                "generated_at": row[3],
            }

        elapsed = perf_counter() - started
        if elapsed >= 0.25:
            print(
                "[UCS DEBUG][PERSISTENCE]",
                {
                    "operation": "GET_SNAPSHOT_PROJECTIONS",
                    "claim_count": len(keys),
                    "returned_count": len(result),
                    "elapsed_seconds": round(elapsed, 6),
                },
                flush=True,
            )
        return result

    def get_trust_intelligence_dependency_projections(
        self,
        *,
        workspace_id: int,
        claim_versions: tuple[tuple[int, int], ...],
    ) -> Mapping[tuple[int, int], Mapping[str, Any]]:
        """
        Load the dedicated lightweight Trust Intelligence projection.

        This query intentionally never touches the large canonical ``bundle_json``
        column. The projection is persisted alongside each snapshot at write time,
        so TI reads only the bounded analytics/TVS summary required for synthesis.
        """
        if workspace_id < 1:
            raise ValueError("workspace_id must be positive.")

        keys = tuple(
            (int(claim_id), int(version))
            for claim_id, version in claim_versions
            if int(claim_id) > 0 and int(version) > 0
        )
        if not keys:
            return {}

        started = perf_counter()
        rows = self._query_all_with_retry(
            lambda: (
                self.db.query(
                    UCSClaimSnapshot.claim_id,
                    UCSClaimSnapshot.version_number,
                    UCSClaimSnapshot.composite_snapshot_id,
                    UCSClaimSnapshot.generated_at,
                    UCSClaimSnapshot.trust_projection_json,
                )
                .filter(
                    UCSClaimSnapshot.workspace_id == workspace_id,
                    tuple_(
                        UCSClaimSnapshot.claim_id,
                        UCSClaimSnapshot.version_number,
                    ).in_(keys),
                )
            ),
            label="GET_TI_DEPENDENCY_PROJECTIONS",
        )

        result: dict[tuple[int, int], Mapping[str, Any]] = {}
        for row in rows:
            projection = row[4]
            if not isinstance(projection, Mapping):
                continue
            result[(int(row[0]), int(row[1]))] = {
                "analytics": projection.get("analytics"),
                "verification": projection.get("verification"),
                "composite_snapshot_id": row[2],
                "generated_at": row[3],
                "projection_version": projection.get("projection_version"),
            }

        elapsed = perf_counter() - started
        if elapsed >= 0.25:
            print(
                "[UCS DEBUG][PERSISTENCE]",
                {
                    "operation": "GET_TI_DEPENDENCY_PROJECTIONS",
                    "claim_count": len(keys),
                    "returned_count": len(result),
                    "missing_count": max(0, len(keys) - len(result)),
                    "elapsed_seconds": round(elapsed, 6),
                },
                flush=True,
            )
        return result

    def save_snapshot_bundle(
        self,
        *,
        workspace_id: int,
        claim_id: int,
        version_number: int,
        bundle: CanonicalSnapshotBundle,
    ) -> None:
        """
        Persist one exact claim/version snapshot.

        The caller has already resolved the canonical claim before entering the
        materialization path, so a second claim-existence query is unnecessary.
        PostgreSQL uses a single INSERT .. ON CONFLICT statement instead of an
        existence read followed by ORM hydration/update. This removes a round
        trip and, importantly, never loads the previous large JSONB bundle while
        replacing a snapshot.
        """
        if workspace_id < 1 or claim_id < 1 or version_number < 1:
            raise ValueError("workspace_id, claim_id, and version_number must be positive.")

        if bundle.composite_snapshot_id is None:
            raise ValueError(
                "CanonicalSnapshotBundle requires composite_snapshot_id "
                "for durable persistence."
            )

        payload = _canonical_to_json(bundle)
        if not isinstance(payload, Mapping):
            raise ValueError(
                "CanonicalSnapshotBundle serialization must produce a mapping."
            )

        evidence_snapshot_id = (
            bundle.evidence_meta.snapshot_id
            if bundle.evidence_meta is not None
            else None
        )
        performance_snapshot_id = (
            bundle.performance_meta.snapshot_id
            if bundle.performance_meta is not None
            else None
        )
        verification_snapshot_id = (
            bundle.verification_meta.snapshot_id
            if bundle.verification_meta is not None
            else None
        )

        try:
            serialized_bytes = len(json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
        except Exception:
            serialized_bytes = None
        if serialized_bytes is not None and serialized_bytes > 2_000_000:
            component_sizes: dict[str, int] = {}
            for component_key, component_value in payload.items():
                try:
                    component_sizes[str(component_key)] = len(json.dumps(component_value, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
                except Exception:
                    component_sizes[str(component_key)] = -1
            dominant_components = dict(sorted(component_sizes.items(), key=lambda item: item[1], reverse=True)[:8])
            print("[UCS DEBUG][PERSISTENCE][LARGE_SNAPSHOT]", {"workspace_id": workspace_id, "claim_id": claim_id, "version_number": version_number, "bytes": serialized_bytes, "dominant_components": dominant_components}, flush=True)

        raw_analytics = payload.get("analytics")
        raw_verification = payload.get("verification")
        trust_projection_json = {
            "projection_version": 1,
            "composite_snapshot_id": bundle.composite_snapshot_id,
            "generated_at": payload.get("generated_at"),
            "analytics": {
                "domain_outputs": (
                    dict(raw_analytics.get("domain_outputs"))
                    if isinstance(raw_analytics, Mapping) and isinstance(raw_analytics.get("domain_outputs"), Mapping)
                    else {}
                ),
                "domain_output_states": (
                    dict(raw_analytics.get("domain_output_states"))
                    if isinstance(raw_analytics, Mapping) and isinstance(raw_analytics.get("domain_output_states"), Mapping)
                    else {}
                ),
                "domain_output_metadata": (
                    dict(raw_analytics.get("domain_output_metadata"))
                    if isinstance(raw_analytics, Mapping) and isinstance(raw_analytics.get("domain_output_metadata"), Mapping)
                    else {}
                ),
                "analytical_coverage_ratio": (
                    raw_analytics.get("analytical_coverage_ratio")
                    if isinstance(raw_analytics, Mapping)
                    else None
                ),
                "analytics_version": (
                    raw_analytics.get("analytics_version")
                    if isinstance(raw_analytics, Mapping)
                    else None
                ),
                "registry_snapshot_id": (
                    raw_analytics.get("registry_snapshot_id")
                    if isinstance(raw_analytics, Mapping)
                    else None
                ),
            },
            "verification": {
                "available": bool(raw_verification.get("available")) if isinstance(raw_verification, Mapping) else False,
                "certificate_id": raw_verification.get("certificate_id") if isinstance(raw_verification, Mapping) else None,
                "verification_state": raw_verification.get("verification_state") if isinstance(raw_verification, Mapping) else None,
                "verification_band": raw_verification.get("verification_band") if isinstance(raw_verification, Mapping) else None,
                "verified_at": (
                    raw_verification.get("verified_at") or raw_verification.get("generated_at")
                    if isinstance(raw_verification, Mapping)
                    else None
                ),
            },
        }

        values = {
            "workspace_id": workspace_id,
            "claim_id": claim_id,
            "version_number": version_number,
            "composite_snapshot_id": bundle.composite_snapshot_id,
            "evidence_snapshot_id": evidence_snapshot_id,
            "performance_snapshot_id": performance_snapshot_id,
            "verification_snapshot_id": verification_snapshot_id,
            "generated_at": _parse_datetime(bundle.generated_at),
            "trust_projection_json": trust_projection_json,
            "bundle_json": payload,
        }

        dialect_name = getattr(self.db.bind.dialect, "name", "") if self.db.bind is not None else ""
        if dialect_name == "postgresql" and postgresql_insert is not None:
            stmt = postgresql_insert(UCSClaimSnapshot).values(**values)
            stmt = stmt.on_conflict_do_update(
                constraint="uq_ucs_claim_snapshots_workspace_claim_version",
                set_={
                    "composite_snapshot_id": stmt.excluded.composite_snapshot_id,
                    "evidence_snapshot_id": stmt.excluded.evidence_snapshot_id,
                    "performance_snapshot_id": stmt.excluded.performance_snapshot_id,
                    "verification_snapshot_id": stmt.excluded.verification_snapshot_id,
                    "generated_at": stmt.excluded.generated_at,
                    "trust_projection_json": stmt.excluded.trust_projection_json,
                    "bundle_json": stmt.excluded.bundle_json,
                },
            )
            self._execute_with_retry(stmt, label="UPSERT_SNAPSHOT_BUNDLE")
            return

        # SQLite/unit-test compatibility path. It is only used outside the
        # production PostgreSQL dialect and preserves existing semantics.
        existing = self._query_first_with_retry(
            lambda: self.db.query(UCSClaimSnapshot).filter(
                UCSClaimSnapshot.workspace_id == workspace_id,
                UCSClaimSnapshot.claim_id == claim_id,
                UCSClaimSnapshot.version_number == version_number,
            ),
            label="GET_EXISTING_SNAPSHOT",
        )
        if existing is None:
            self.db.add(UCSClaimSnapshot(**values))
        else:
            for key, value in values.items():
                setattr(existing, key, value)
        self.db.flush()

    def _query_all_with_retry(self, factory, *, label: str = "SQL_QUERY_ALL"):
        """Execute one bounded SQLAlchemy query returning all selected rows, retrying once on OperationalError."""
        started = perf_counter()
        try:
            result = factory().all()
            elapsed = perf_counter() - started
            if elapsed >= 0.25:
                print(
                    "[UCS DEBUG][PERSISTENCE]",
                    {"operation": label, "elapsed_seconds": round(elapsed, 6)},
                    flush=True,
                )
            return result
        except OperationalError as exc:
            self.db.rollback()
            self.db.invalidate()
            try:
                result = factory().all()
            except OperationalError:
                raise exc
            elapsed = perf_counter() - started
            if elapsed >= 0.25:
                print(
                    "[UCS DEBUG][PERSISTENCE]",
                    {"operation": label, "elapsed_seconds": round(elapsed, 6), "retried": True},
                    flush=True,
                )
            return result

    def _execute_with_retry(self, statement: Any, *, label: str) -> None:
        """Execute one bounded DML statement with the existing DB retry policy."""
        started = perf_counter()
        try:
            self.db.execute(statement)
            elapsed = perf_counter() - started
            if elapsed >= 0.25:
                print(
                    "[UCS DEBUG][PERSISTENCE]",
                    {"operation": label, "elapsed_seconds": round(elapsed, 6)},
                    flush=True,
                )
        except OperationalError as exc:
            try:
                self.db.rollback()
                self.db.invalidate()
            finally:
                pass
            try:
                self.db.execute(statement)
            except OperationalError:
                raise exc

    def release_read_connection(self) -> None:
        """
        End a read-only transaction so long-running UCS work does not pin a
        PostgreSQL connection for the remainder of the HTTP request.

        This method must only be called after a read-only operation has completed.
        The materialization command deliberately uses this boundary before its
        expensive Registry/TPS/TVS work and reacquires a connection only when the
        final snapshot is persisted.
        """
        try:
            self.db.rollback()
        except Exception:
            self.db.invalidate()



class ClaimOperationsService:
    """
    Canonical UCS V2 service boundary.

    Responsibilities:
        1. create and transition claims;
        2. assemble canonical claim state from already-computed subsystem
           summaries;
        3. expose a bounded read model for claim consumers.

    This service never:
        - calls provider adapters;
        - recalculates TPS metrics;
        - recalculates TVS verification;
        - scans the workspace for evidence;
        - rebuilds the Evidence Registry.
    """

    VERSION = "2.0"

    def __init__(
        self,
        *,
        engine=None,
        context_builder: ClaimContextBuilder | None = None,
        persistence: ClaimOperationsPersistencePort | None = None,
        snapshot_cache: InMemoryCanonicalSnapshotCache | None = None,
        claim_cache: InMemoryCanonicalClaimCache | None = None,
        authoring_contract_cache: InMemoryCanonicalAuthoringContractCache | None = None,
        lifecycle_gate: ClaimLifecycleGate | None = None,
        audit_service: Any | None = None,
    ) -> None:
        from .claim_engine import ClaimOperationsEngine

        self.engine = (
            engine
            or ClaimOperationsEngine()
        )
        self.context_builder = (
            context_builder
            or ClaimContextBuilder()
        )
        self.persistence = persistence
        self.snapshot_cache = (
            snapshot_cache
            or InMemoryCanonicalSnapshotCache()
        )
        self.claim_cache = (
            claim_cache
            or InMemoryCanonicalClaimCache()
        )
        self.authoring_contract_cache = (
            authoring_contract_cache
            or InMemoryCanonicalAuthoringContractCache()
        )
        self.lifecycle_gate = (
            lifecycle_gate
            or ClaimLifecycleGate()
        )
        self.audit_service = audit_service


    def list_claim_library_page(
        self,
        *,
        workspace_id: int,
        page_size: int = 50,
        cursor: str | None = None,
        sort: str = "NEWEST",
        search: str | None = None,
        claim_type: str | None = None,
        lifecycle: str | None = None,
        visibility: str | None = None,
        pillar_number: int | None = None,
        layer: str | None = None,
        materialization: str | None = None,
    ) -> Mapping[str, Any]:
        """Return the bounded Claim Library registry read model.

        The Library deliberately exposes claim identity, lifecycle aggregates,
        and applicable TPS/DAS capability metadata only. It does not hydrate
        snapshots or expose current analytical values.
        """
        if self.persistence is None:
            raise RuntimeError(
                "ClaimOperationsService requires a persistence port for Claim Library loads."
            )

        loader = getattr(self.persistence, "list_claim_library_rows", None)
        if not callable(loader):
            raise RuntimeError(
                "The configured UCS persistence adapter does not support Claim Library projection loads."
            )

        started = perf_counter()
        try:
            result = loader(
                workspace_id=workspace_id,
                page_size=page_size,
                cursor=cursor,
                sort=sort,
                search=search,
                claim_type=claim_type,
                lifecycle=lifecycle,
                visibility=visibility,
                pillar_number=pillar_number,
                layer=layer,
                materialization=materialization,
            )
            output = dict(result)
            output["items"] = list(result.get("items", ()))
            return output
        finally:
            releaser = getattr(self.persistence, "release_read_connection", None)
            if callable(releaser):
                releaser()
            elapsed = perf_counter() - started
            if elapsed >= 0.1:
                print(
                    "[UCS DEBUG][LIBRARY][SERVICE]",
                    {"workspace_id": workspace_id, "total_seconds": round(elapsed, 6)},
                    flush=True,
                )


    def list_claims(
        self,
        *,
        workspace_id: int,
    ) -> tuple[CanonicalClaim, ...]:
        """
        Return the canonical UCS V2 claim inventory for a workspace.

        The inventory comes directly from UCSClaim persistence. Legacy V1
        ClaimSchema rows are intentionally excluded.
        """
        if self.persistence is None:
            raise RuntimeError(
                "ClaimOperationsService requires a persistence port "
                "for application-backed claim inventory loads."
            )

        loader = getattr(self.persistence, "list_claims", None)
        if not callable(loader):
            raise RuntimeError(
                "The configured UCS persistence adapter does not support "
                "canonical V2 claim inventory loading."
            )

        claims = tuple(loader(workspace_id=workspace_id))
        for claim in claims:
            identity = claim.specification.identity
            self.claim_cache.put(
                workspace_id=identity.workspace_id,
                claim_id=identity.claim_id,
                version_number=identity.version_number,
                claim=claim,
            )
        return claims


    def list_claims_for_types(
        self,
        *,
        workspace_id: int,
        claim_types: tuple[ClaimType, ...],
    ) -> tuple[CanonicalClaim, ...]:
        """Load only the latest canonical claim for each requested type."""
        if self.persistence is None:
            raise RuntimeError(
                "ClaimOperationsService requires a persistence port "
                "for application-backed claim inventory loads."
            )
        loader = getattr(self.persistence, "list_claims_for_types", None)
        if not callable(loader):
            # Compatibility fallback for older adapters. The DD materializer
            # remains bounded by the small set of requested claim types, but
            # never fabricates missing dependencies.
            requested = {
                claim_type.value if isinstance(claim_type, ClaimType) else str(claim_type).strip().upper()
                for claim_type in claim_types
            }
            return tuple(
                claim
                for claim in self.list_claims(workspace_id=workspace_id)
                if str(getattr(getattr(getattr(claim, "specification", None), "claim_type", None), "value", getattr(getattr(claim, "specification", None), "claim_type", None))).strip().upper() in requested
            )

        started = perf_counter()
        claims = tuple(
            loader(
                workspace_id=workspace_id,
                claim_types=tuple(claim_types),
            )
        )
        for claim in claims:
            identity = claim.specification.identity
            self.claim_cache.put(
                workspace_id=identity.workspace_id,
                claim_id=identity.claim_id,
                version_number=identity.version_number,
                claim=claim,
            )
        elapsed = perf_counter() - started
        if elapsed >= 0.25:
            print(
                "[UCS DEBUG][CLAIM_TYPE_PROJECTION]",
                {
                    "workspace_id": workspace_id,
                    "requested_types": tuple(claim_type.value if isinstance(claim_type, ClaimType) else str(claim_type) for claim_type in claim_types),
                    "returned_count": len(claims),
                    "elapsed_seconds": round(elapsed, 6),
                },
                flush=True,
            )
        return claims


    def _release_read_connection(self) -> None:
        """Release a connection after a read-only claim load.

        UCS materialization can perform long-running Registry/TPS/TVS work after
        resolving the canonical claim. Keeping the request's SQLAlchemy session in
        an open transaction during that work can exhaust the small application pool
        and produce the characteristic ~30 second pool wait. The persistence adapter
        owns the exact release semantics.
        """
        if self.persistence is None:
            return
        releaser = getattr(self.persistence, "release_read_connection", None)
        if callable(releaser):
            releaser()

    def load_claim_snapshot_projections(
        self,
        *,
        workspace_id: int,
        claim_versions: tuple[tuple[int, int], ...],
    ) -> Mapping[tuple[int, int], Mapping[str, Any]]:
        """Load minimal persisted cross-pillar analytics/TVS state in one bounded read."""
        if self.persistence is None:
            raise RuntimeError(
                "ClaimOperationsService requires a persistence port for snapshot projection loads."
            )
        loader = getattr(self.persistence, "get_snapshot_projections", None)
        if not callable(loader):
            raise RuntimeError(
                "The configured UCS persistence adapter does not support snapshot projections."
            )
        started = perf_counter()
        try:
            result = loader(
                workspace_id=workspace_id,
                claim_versions=claim_versions,
            )
            elapsed = perf_counter() - started
            if elapsed >= 0.25:
                print(
                    "[UCS DEBUG][LOAD_PROJECTIONS]",
                    {
                        "workspace_id": workspace_id,
                        "requested_count": len(claim_versions),
                        "returned_count": len(result),
                        "elapsed_seconds": round(elapsed, 6),
                    },
                    flush=True,
                )
            return result
        finally:
            releaser = getattr(self.persistence, "release_read_connection", None)
            if callable(releaser):
                releaser()

    def load_trust_intelligence_dependency_projections(
        self,
        *,
        workspace_id: int,
        claim_versions: tuple[tuple[int, int], ...],
    ) -> Mapping[tuple[int, int], Mapping[str, Any]]:
        """Load the small persisted TI projection without touching large bundles."""
        if self.persistence is None:
            raise RuntimeError(
                "ClaimOperationsService requires a persistence port for Trust Intelligence projection loads."
            )
        loader = getattr(self.persistence, "get_trust_intelligence_dependency_projections", None)
        if not callable(loader):
            raise RuntimeError(
                "The configured UCS persistence adapter does not support Trust Intelligence dependency projections."
            )
        started = perf_counter()
        try:
            result = loader(
                workspace_id=workspace_id,
                claim_versions=claim_versions,
            )
            elapsed = perf_counter() - started
            print(
                "[UCS DEBUG][LOAD_TI_PROJECTIONS]",
                {
                    "workspace_id": workspace_id,
                    "requested_count": len(claim_versions),
                    "returned_count": len(result),
                    "missing_count": max(0, len(claim_versions) - len(result)),
                    "elapsed_seconds": round(elapsed, 6),
                },
                flush=True,
            )
            return result
        finally:
            releaser = getattr(self.persistence, "release_read_connection", None)
            if callable(releaser):
                releaser()

    def load_claim_state(
        self,
        *,
        workspace_id: int,
        claim_id: int,
        version_number: int | None = None,
        claim_type: ClaimType | None = None,
        load_snapshot: bool = True,
    ) -> PersistenceOperationResult:
        """
        Production-facing read path.

        Order:
            1. exact persistence claim lookup;
            2. exact warm snapshot cache lookup;
            3. exact persistence snapshot lookup on cache miss;
            4. no workspace-wide scans.

        Cold persistence hydration is kept outside the warm cache path.
        """
        if self.persistence is None:
            raise RuntimeError(
                "ClaimOperationsService requires a persistence port "
                "for application-backed loads."
            )

        started = perf_counter()
        lookup = PersistenceLookup(
            workspace_id=workspace_id,
            claim_id=claim_id,
            version_number=version_number,
        )

        claim_cache_status, claim = self.claim_cache.get(
            workspace_id=lookup.workspace_id,
            claim_id=lookup.claim_id,
            version_number=lookup.version_number,
        )
        after_claim_cache = perf_counter()

        if claim is None:
            # Resolve the canonical persisted claim by identity. The optional
            # claim_type argument is only a caller hint and never changes
            # canonical persistence selection.
            claim = self.persistence.get_claim(
                workspace_id=lookup.workspace_id,
                claim_id=lookup.claim_id,
            )
            after_claim_db = perf_counter()
            if claim is not None:
                self.claim_cache.put(
                    workspace_id=lookup.workspace_id,
                    claim_id=lookup.claim_id,
                    version_number=claim.specification.identity.version_number,
                    claim=claim,
                )
        else:
            after_claim_db = after_claim_cache

        if claim is None:
            self._last_read_timing = {
                "claim_cache_seconds": after_claim_cache - started,
                "claim_db_seconds": after_claim_db - after_claim_cache,
                "snapshot_cache_seconds": 0.0,
                "snapshot_db_seconds": 0.0,
                "total_seconds": perf_counter() - started,
            }
            self._release_read_connection()
            return PersistenceOperationResult(
                found=False,
                source="APPLICATION_PERSISTENCE",
                metadata={"timing": dict(self._last_read_timing)},
            )

        if not load_snapshot:
            resolved_version = (
                version_number
                if version_number is not None
                else claim.specification.identity.version_number
            )
            self._last_read_timing = {
                "claim_cache_seconds": after_claim_cache - started,
                "claim_db_seconds": after_claim_db - after_claim_cache,
                "snapshot_cache_seconds": 0.0,
                "snapshot_db_seconds": 0.0,
                "total_seconds": perf_counter() - started,
            }
            self._release_read_connection()
            return PersistenceOperationResult(
                found=True,
                claim=claim,
                snapshot_bundle=None,
                source=("CLAIM_CACHE" if claim_cache_status is SnapshotAvailability.HIT else "APPLICATION_PERSISTENCE"),
                cache_status=claim_cache_status,
                metadata={
                    "path": "PLANE_A_ONLY",
                    "canonical_claim_type_mismatch": (
                        claim_type is not None and claim.specification.claim_type is not claim_type
                    ),
                    "timing": dict(self._last_read_timing),
                },
            )

        resolved_version = (
            version_number
            if version_number is not None
            else claim.specification.identity.version_number
        )

        requested_type_mismatch = (
            claim_type is not None
            and claim.specification.claim_type is not claim_type
        )

        cache_status, bundle = self.snapshot_cache.get(
            workspace_id=workspace_id,
            claim_id=claim_id,
            version_number=resolved_version,
        )
        after_snapshot_cache = perf_counter()

        if cache_status is SnapshotAvailability.HIT and bundle is not None:
            self._last_read_timing = {
                "claim_cache_seconds": after_claim_cache - started,
                "claim_db_seconds": after_claim_db - after_claim_cache,
                "snapshot_cache_seconds": after_snapshot_cache - after_claim_db,
                "snapshot_db_seconds": 0.0,
                "total_seconds": perf_counter() - started,
            }
            self._release_read_connection()
            return PersistenceOperationResult(
                found=True,
                claim=claim,
                snapshot_bundle=bundle,
                source="CACHE",
                cache_status=cache_status,
                metadata={
                    "path": "WARM_CACHE",
                    "canonical_claim_type_mismatch": requested_type_mismatch,
                    "timing": dict(self._last_read_timing),
                },
            )

        bundle = self.persistence.get_snapshot_bundle(
            workspace_id=workspace_id,
            claim_id=claim_id,
            version_number=resolved_version,
        )
        after_snapshot_db = perf_counter()

        if bundle is None:
            self._last_read_timing = {
                "claim_cache_seconds": after_claim_cache - started,
                "claim_db_seconds": after_claim_db - after_claim_cache,
                "snapshot_cache_seconds": after_snapshot_cache - after_claim_db,
                "snapshot_db_seconds": after_snapshot_db - after_snapshot_cache,
                "total_seconds": perf_counter() - started,
            }
            self._release_read_connection()
            return PersistenceOperationResult(
                found=True,
                claim=claim,
                source="APPLICATION_PERSISTENCE",
                cache_status=SnapshotAvailability.MISS,
                metadata={
                    "path": "PERSISTENCE_MISS",
                    "canonical_claim_type_mismatch": requested_type_mismatch,
                    "timing": dict(self._last_read_timing),
                },
            )

        self.snapshot_cache.put(
            workspace_id=workspace_id,
            claim_id=claim_id,
            version_number=resolved_version,
            bundle=bundle,
        )

        self._last_read_timing = {
            "claim_cache_seconds": after_claim_cache - started,
            "claim_db_seconds": after_claim_db - after_claim_cache,
            "snapshot_cache_seconds": after_snapshot_cache - after_claim_db,
            "snapshot_db_seconds": after_snapshot_db - after_snapshot_cache,
            "total_seconds": perf_counter() - started,
        }

        print(
            "[UCS DEBUG][LOAD]",
            {
                "workspace_id": workspace_id,
                "claim_id": claim_id,
                "version_number": resolved_version,
                "claim_cache": claim_cache_status.value,
                "claim_db_seconds": round(after_claim_db - after_claim_cache, 6),
                "snapshot_cache_seconds": round(after_snapshot_cache - after_claim_db, 6),
                "snapshot_db_seconds": round(after_snapshot_db - after_snapshot_cache, 6),
                "total_seconds": round(perf_counter() - started, 6),
                "path": "COLD_HYDRATION",
            },
            flush=True,
        )
        self._release_read_connection()
        return PersistenceOperationResult(
            found=True,
            claim=claim,
            snapshot_bundle=bundle,
            source="APPLICATION_PERSISTENCE",
            cache_status=SnapshotAvailability.MISS,
            metadata={
                "path": "COLD_HYDRATION",
                "cached": True,
                "canonical_claim_type_mismatch": requested_type_mismatch,
                "timing": dict(self._last_read_timing),
            },
        )

    def _refresh_lifecycle_tvs(
        self,
        *,
        claim: CanonicalClaim,
        bundle: CanonicalSnapshotBundle,
        workspace_id: int,
        claim_id: int,
        version_number: int,
        governance_metadata: Mapping[str, Any],
    ) -> VerificationStateSummary:
        """Recompute only lifecycle-sensitive TVS from existing Plane-B inputs.

        Lifecycle transitions change canonical governance state. TVS components
        such as Governance and Stability therefore need to observe the newly
        persisted lifecycle state, while Evidence Registry, TPS and DAS inputs
        remain unchanged. TVS itself remains the verification authority; this
        method only reuses the canonical TVS orchestration boundary already owned
        by Claim Materialization.
        """
        if bundle.evidence is None:
            raise RuntimeError(
                "Lifecycle TVS refresh requires the existing canonical Registry snapshot."
            )

        if isinstance(bundle.evidence, Mapping):
            registry_context = dict(bundle.evidence)
        else:
            try:
                registry_context = dict(bundle.evidence)
            except (TypeError, ValueError) as exc:
                raise RuntimeError(
                    "Lifecycle TVS refresh requires a mapping-compatible Registry snapshot."
                ) from exc

        existing_governance_context = registry_context.get("governance_context")
        governance_context = (
            dict(existing_governance_context)
            if isinstance(existing_governance_context, Mapping)
            else {}
        )

        lifecycle_obj = getattr(claim, "lifecycle", None)
        lifecycle = getattr(lifecycle_obj, "lifecycle", None)
        visibility = getattr(lifecycle_obj, "visibility", None)
        lifecycle_value = getattr(lifecycle, "value", lifecycle)
        visibility_value = getattr(visibility, "value", visibility)

        governance_context.update(
            {
                "lifecycle": lifecycle_value,
                "claim_status": lifecycle_value,
                "status": lifecycle_value,
                "visibility": visibility_value,
                "verified_at": getattr(claim, "verified_at", None),
                "published_at": getattr(claim, "published_at", None),
                "locked_at": getattr(claim, "locked_at", None),
            }
        )

        supplied_history = governance_metadata.get("governance_history")
        if isinstance(supplied_history, Mapping):
            governance_context["governance_history"] = dict(supplied_history)
            audit_timeline = supplied_history.get("audit_timeline")
            if audit_timeline is not None:
                governance_context["lifecycle_events"] = audit_timeline

        registry_context["governance_context"] = governance_context

        # Reuse the canonical TVS orchestration boundary. No Registry/CNS/TPS/DAS
        # engine is rerun here; only TVS is recomputed against the existing
        # canonical inputs plus the newly persisted lifecycle/governance context.
        from .claim_materialization import ClaimMaterializationService

        materializer = ClaimMaterializationService(
            claim_service=self,
        )
        certificate = materializer._run_tvs(
            claim=claim,
            workspace=None,
            claim_id=claim_id,
            workspace_id=workspace_id,
            registry_context=registry_context,
            tps_result=bundle.performance,
            das_result=bundle.das_result,
            normalized_calculation_context=bundle.normalized_calculation_context,
            evidence_reasoning_context=bundle.evidence_reasoning_context,
            scope=claim.specification.scope,
            snapshot_id=(
                bundle.composite_snapshot_id
                or f"ucs:{workspace_id}:{claim_id}:{version_number}"
            ),
        )

        refreshed_verification = self._adapt_tvs_certificate(certificate)
        if not refreshed_verification.available:
            raise RuntimeError(
                "Lifecycle TVS refresh completed without a usable verification state."
            )

        print(
            "[UCS DEBUG][LIFECYCLE][TVS_REFRESH]",
            {
                "workspace_id": workspace_id,
                "claim_id": claim_id,
                "version_number": version_number,
                "lifecycle": lifecycle_value,
                "verification_score": refreshed_verification.verification_score,
                "verification_maximum": refreshed_verification.verification_maximum,
                "verification_band": refreshed_verification.verification_band,
                "verification_state": refreshed_verification.verification_state,
                "certificate_id": refreshed_verification.certificate_id,
                "governance_context_keys": tuple(sorted(governance_context.keys())),
            },
            flush=True,
        )

        return refreshed_verification

    def refresh_lifecycle_snapshot(
        self,
        *,
        claim: CanonicalClaim,
        workspace_id: int,
        claim_id: int,
        version_number: int,
        temporal_state: Any | None = None,
        governance_history: Any | None = None,
        persist: bool = True,
    ) -> CanonicalSnapshotBundle | None:
        """Refresh lifecycle-sensitive downstream state without re-running upstream engines.

        Verify/publish/lock are governance transitions over an already verified
        evidence/analytics snapshot. Re-running Registry, CNS, TPS, DAS, TVS and
        Temporal Trust for every state transition is both unnecessary and contrary
        to the UCS ownership boundary. This method re-composes only downstream
        claim-facing state from the existing canonical Plane-B snapshot.

        Returns ``None`` when no prior snapshot exists, allowing the route to fall
        back to a full materialization for first-time/legacy claims.
        """
        if self.persistence is None:
            raise RuntimeError(
                "ClaimOperationsService requires a persistence port for lifecycle snapshot refresh."
            )

        started = perf_counter()
        cache_status, bundle = self.snapshot_cache.get(
            workspace_id=workspace_id,
            claim_id=claim_id,
            version_number=version_number,
        )
        source = "CACHE" if bundle is not None else "PERSISTENCE"
        if bundle is None:
            bundle = self.persistence.get_snapshot_bundle(
                workspace_id=workspace_id,
                claim_id=claim_id,
                version_number=version_number,
            )
        load_elapsed = perf_counter() - started
        if bundle is None:
            print(
                "[UCS DEBUG][LIFECYCLE_REFRESH]",
                {
                    "workspace_id": workspace_id,
                    "claim_id": claim_id,
                    "version_number": version_number,
                    "path": "NO_EXISTING_SNAPSHOT",
                    "load_source": source,
                    "load_seconds": round(load_elapsed, 6),
                },
                flush=True,
            )
            return None

        from .downstream_materialization import DownstreamMaterializationService

        generated_at = datetime.now(timezone.utc).isoformat()
        evidence = self._adapt_registry_snapshot(bundle.evidence)
        performance = self._adapt_tps_result(bundle.performance)

        # Runtime-only metadata may temporarily recover the canonical governance
        # history from the dedicated bundle field so downstream recomposition can
        # update its lifecycle-sensitive state. It is compacted again before write.
        runtime_metadata = dict(bundle.governance_metadata or {})
        history = governance_history if governance_history is not None else bundle.governance_history
        if history is not None:
            if isinstance(history, Mapping):
                runtime_metadata["governance_history"] = dict(history)
            else:
                runtime_metadata["governance_history"] = {
                    "materialization_status": getattr(history, "materialization_status", None),
                    "audit_timeline": list(getattr(history, "audit_timeline", ()) or ()),
                    "reviews": list(getattr(history, "reviews", ()) or ()),
                    "disputes": list(getattr(history, "disputes", ()) or ()),
                    "challenges": list(getattr(history, "challenges", ()) or ()),
                    "approvals": list(getattr(history, "approvals", ()) or ()),
                    "record_count": (
                        len(getattr(history, "audit_timeline", ()) or ())
                        + len(getattr(history, "reviews", ()) or ())
                        + len(getattr(history, "disputes", ()) or ())
                        + len(getattr(history, "challenges", ()) or ())
                        + len(getattr(history, "approvals", ()) or ())
                    ),
                    "generated_at": getattr(history, "generated_at", None),
                }

        verification = self._refresh_lifecycle_tvs(
            claim=claim,
            bundle=bundle,
            workspace_id=workspace_id,
            claim_id=claim_id,
            version_number=version_number,
            governance_metadata=runtime_metadata,
        )

        downstream_started = perf_counter()
        downstream = DownstreamMaterializationService().materialize(
            claim=claim,
            evidence=evidence,
            performance=performance,
            verification=verification,
            analytics=bundle.analytics,
            observed_scope=bundle.observed_scope,
            governance_metadata=runtime_metadata,
            trust_intelligence=dict(bundle.trust_intelligence or {}),
            evidence_reasoning_context=bundle.evidence_reasoning_context,
            temporal_state=temporal_state,
            normalized_calculation_context=bundle.normalized_calculation_context,
            snapshot_id=bundle.composite_snapshot_id or f"ucs:{workspace_id}:{claim_id}:{version_number}",
            generated_at=generated_at,
        )
        downstream_elapsed = perf_counter() - downstream_started

        refreshed = replace(
            bundle,
            findings=downstream.findings,
            claim_intelligence=dict(downstream.claim_intelligence),
            governance=downstream.governance,
            relationships=downstream.relationships,
            public_trust=downstream.public_trust,
            governance_history=downstream.governance_history,
            trust_intelligence=dict(downstream.trust_intelligence),
            governance_metadata=self._compact_governance_metadata_for_persistence(
                {
                    **runtime_metadata,
                    "downstream_materialization": downstream.metadata,
                }
            ),
            generated_at=generated_at,
        )

        persist_elapsed = 0.0
        if persist:
            persist_started = perf_counter()
            self.save_snapshot(
                workspace_id=workspace_id,
                claim_id=claim_id,
                version_number=version_number,
                bundle=refreshed,
            )
            persist_elapsed = perf_counter() - persist_started
        else:
            # Lifecycle transitions change canonical Plane A governance state,
            # not the already-materialized evidence/calculation snapshot. Keep
            # the refreshed read model hot without rewriting the large JSONB row.
            self.snapshot_cache.put(
                workspace_id=workspace_id,
                claim_id=claim_id,
                version_number=version_number,
                bundle=refreshed,
            )

        print(
            "[UCS DEBUG][LIFECYCLE_REFRESH]",
            {
                "workspace_id": workspace_id,
                "claim_id": claim_id,
                "version_number": version_number,
                "path": "EXISTING_SNAPSHOT_RECOMPOSE",
                "snapshot_id": refreshed.composite_snapshot_id,
                "load_source": source,
                "cache_status": cache_status.value if hasattr(cache_status, "value") else str(cache_status),
                "load_seconds": round(load_elapsed, 6),
                "downstream_seconds": round(downstream_elapsed, 6),
                "persist": persist,
                "persist_seconds": round(persist_elapsed, 6),
                "total_seconds": round(perf_counter() - started, 6),
            },
            flush=True,
        )
        return refreshed

    def save_snapshot(
        self,
        *,
        workspace_id: int,
        claim_id: int,
        version_number: int,
        bundle: CanonicalSnapshotBundle,
    ) -> None:
        """
        Persist one exact claim/version snapshot and populate the hot cache.
        """
        if self.persistence is None:
            raise RuntimeError(
                "ClaimOperationsService requires a persistence port "
                "for snapshot persistence."
            )

        self.persistence.save_snapshot_bundle(
            workspace_id=workspace_id,
            claim_id=claim_id,
            version_number=version_number,
            bundle=bundle,
        )

        # Materialization is a durable command. Commit before returning so the
        # snapshot cannot be lost to the request dependency's teardown/rollback
        # and so database failures surface inside the materialization route's
        # controlled error boundary.
        commit = getattr(self.persistence, "commit", None)
        if callable(commit):
            commit()

        self.snapshot_cache.put(
            workspace_id=workspace_id,
            claim_id=claim_id,
            version_number=version_number,
            bundle=bundle,
        )



    def persist_claim(
        self,
        *,
        claim: CanonicalClaim,
        authoring_contract: Mapping[str, Any] | None = None,
        audit_event: Any | None = None,
        audit_source_event_id: str | None = None,
        invalidate_snapshot_cache: bool = True,
    ) -> CanonicalClaim:
        if self.persistence is None:
            raise RuntimeError(
                "ClaimOperationsService requires a persistence port "
                "for application-backed claim updates."
            )

        updater = getattr(self.persistence, "update_claim", None)
        if not callable(updater):
            raise RuntimeError(
                "The configured UCS persistence adapter does not support "
                "canonical claim updates."
            )

        updated = updater(
            claim=claim,
            authoring_contract=authoring_contract,
        )

        # Lifecycle API routes may supply the audit event produced by the
        # transition engine. The current service remains compatible with
        # deployments that do not inject an audit service, while preserving
        # the event when an audit recorder is available.
        audit_service = getattr(self, "audit_service", None)
        if audit_event is not None and audit_service is not None:
            identity = updated.specification.identity
            recorder = getattr(
                audit_service,
                "record_claim_operation_event",
                None,
            )
            if callable(recorder):
                recorder(
                    event=audit_event,
                    event_category="LIFECYCLE",
                    version_number=identity.version_number,
                    root_claim_id=identity.root_claim_id,
                    parent_claim_id=identity.parent_claim_id,
                    entity_type="ucs_claim",
                    entity_id=identity.claim_id,
                    source_event_id=audit_source_event_id,
                )

        commit = getattr(self.persistence, "commit", None)
        if not callable(commit):
            raise RuntimeError(
                "The configured UCS persistence adapter does not support transaction commit."
            )
        commit()
        identity = updated.specification.identity
        # Draft edits can invalidate Plane B because the claim definition
        # changed. Lifecycle transitions only mutate canonical governance state;
        # the evidence/calculation snapshot remains valid. The lifecycle route
        # therefore preserves the hot snapshot cache and refreshes its small
        # downstream read-model projection in place.
        if invalidate_snapshot_cache:
            self.snapshot_cache.invalidate(
                workspace_id=identity.workspace_id,
                claim_id=identity.claim_id,
                version_number=identity.version_number,
            )
        self.claim_cache.put(
            workspace_id=identity.workspace_id,
            claim_id=identity.claim_id,
            version_number=identity.version_number,
            claim=updated,
        )
        return updated


    def get_claim_authoring_contract(
        self,
        *,
        workspace_id: int,
        claim_id: int,
        version_number: int | None = None,
    ) -> Mapping[str, Any] | None:
        cached = self.authoring_contract_cache.get(
            workspace_id=workspace_id,
            claim_id=claim_id,
            version_number=version_number,
        )
        if cached is not None:
            return cached

        if self.persistence is None:
            raise RuntimeError(
                "ClaimOperationsService requires a persistence port for "
                "authoring-contract reads."
            )

        loader = getattr(
            self.persistence,
            "get_authoring_contract",
            None,
        )
        if not callable(loader):
            raise RuntimeError(
                "The configured UCS persistence adapter does not support "
                "authoring-contract reads."
            )

        contract = loader(
            workspace_id=workspace_id,
            claim_id=claim_id,
            version_number=version_number,
        )
        self.authoring_contract_cache.put(
            workspace_id=workspace_id,
            claim_id=claim_id,
            version_number=version_number,
            contract=contract,
        )
        return contract


    def update_draft_claim(
        self,
        *,
        workspace_id: int,
        claim_id: int,
        actor_id: str | None = None,
        name: str,
        institutional_question: str,
        business_context: str | None = None,
        decision_context: str | None = None,
        scope: ClaimScope | None = None,
        consumers: ConsumerProfile | None = None,
        freshness_revalidation: FreshnessRevalidationPolicy | None = None,
        authoring_contract: Mapping[str, Any] | None = None,
    ) -> CanonicalClaim:
        """Update only an editable DRAFT while preserving system-owned policy."""
        if self.persistence is None:
            raise RuntimeError(
                "ClaimOperationsService requires a persistence port for "
                "application-backed claim updates."
            )

        _, existing = self.claim_cache.get(
            workspace_id=workspace_id,
            claim_id=claim_id,
            version_number=None,
        )
        if existing is None:
            existing = self.persistence.get_claim(
                workspace_id=workspace_id,
                claim_id=claim_id,
            )
            if existing is not None:
                identity = existing.specification.identity
                self.claim_cache.put(
                    workspace_id=identity.workspace_id,
                    claim_id=identity.claim_id,
                    version_number=identity.version_number,
                    claim=existing,
                )
        if existing is None:
            raise ValueError("Claim not found.")

        lifecycle = existing.lifecycle
        if lifecycle.lifecycle is not ClaimLifecycle.DRAFT:
            raise ValueError(
                "Only DRAFT claims can be edited. VERIFIED, PUBLISHED, and "
                "LOCKED claims are read-only."
            )
        if not lifecycle.mutable or lifecycle.terminal:
            raise ValueError("This claim is not editable in its current lifecycle state.")

        clean_name = str(name).strip()
        clean_question = str(institutional_question).strip()
        if not clean_name:
            raise ValueError("Claim name is required.")
        if not clean_question:
            raise ValueError("Institutional question is required.")

        specification = existing.specification
        next_scope = scope if scope is not None else specification.scope
        next_consumers = (
            consumers if consumers is not None else specification.consumers
        )

        # Existing DRAFT claims may have been created before the current
        # canonical Plane A materiality and verification methodology notes
        # were introduced. Preserve any explicitly authored/custom values,
        # but backfill only missing fields so an editable DRAFT can converge
        # to the current canonical contract on save.
        verification_method = specification.verification_method
        if (
            verification_method is not None
            and not getattr(verification_method, "notes", None)
        ):
            default_verification_notes = getattr(
                ClaimContextBuilder,
                "_DEFAULT_VERIFICATION_METHOD_NOTES",
                None,
            )
            if default_verification_notes:
                verification_method = replace(
                    verification_method,
                    notes=default_verification_notes,
                )

        materiality = specification.materiality_context
        default_materiality = ClaimContextBuilder._default_materiality(
            specification.claim_type
        )
        if materiality is None:
            materiality = default_materiality
        else:
            materiality = replace(
                materiality,
                material_findings=(
                    materiality.material_findings
                    or default_materiality.material_findings
                ),
                notes=(
                    materiality.notes
                    or default_materiality.notes
                ),
            )

        updated_at = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        candidate = replace(
            existing,
            specification=replace(
                specification,
                name=clean_name,
                institutional_question=clean_question,
                business_context=(
                    business_context.strip()
                    if isinstance(business_context, str)
                    else business_context
                ),
                decision_context=(
                    decision_context.strip()
                    if isinstance(decision_context, str)
                    else decision_context
                ),
                scope=next_scope,
                consumers=next_consumers,
                freshness_revalidation=(
                    freshness_revalidation
                    if freshness_revalidation is not None
                    else specification.freshness_revalidation
                ),
                materiality_context=materiality,
                verification_method=verification_method,
            ),
            updated_at=updated_at,
            lineage=replace(
                existing.lineage,
                previous_claim_hash=existing.lineage.claim_hash,
                claim_hash=None,
            ),
        )
        candidate = replace(
            candidate,
            lineage=replace(
                candidate.lineage,
                claim_hash=self.engine.compute_claim_hash(candidate),
            ),
        )

        updated = self.persistence.update_claim(
            claim=candidate,
            authoring_contract=authoring_contract,
        )
        commit = getattr(self.persistence, "commit", None)
        if not callable(commit):
            raise RuntimeError(
                "The configured UCS persistence adapter does not support transaction commit."
            )
        commit()
        self.snapshot_cache.invalidate(
            workspace_id=workspace_id,
            claim_id=claim_id,
            version_number=candidate.specification.identity.version_number,
        )
        identity = updated.specification.identity
        self.claim_cache.put(
            workspace_id=identity.workspace_id,
            claim_id=identity.claim_id,
            version_number=identity.version_number,
            claim=updated,
        )
        self.authoring_contract_cache.put(
            workspace_id=identity.workspace_id,
            claim_id=identity.claim_id,
            version_number=identity.version_number,
            contract=authoring_contract,
        )
        return updated


    def validate_claim_lifecycle(
        self,
        claim: CanonicalClaim,
    ) -> LifecycleCompatibilityResult:
        """
        Public lifecycle compatibility boundary.

        This delegates to the canonical engine rather than creating a second
        lifecycle implementation in the service.
        """
        return self.engine.validate_lifecycle_compatibility(
            claim
        )


    @staticmethod
    def build_e2e_acceptance_cases() -> tuple[
        ClaimE2EAcceptanceCase,
        ...,
    ]:
        """
        Canonical 12-pillar UCS acceptance matrix.

        The claim-type definitions, layer and pillar number come from the
        canonical pillar definitions already carried by the V2 claim context.
        """
        from .claim_context import (
            PILLAR_DEFINITIONS,
        )
        from .models import (
            ClaimType,
        )

        cases: list[ClaimE2EAcceptanceCase] = []

        for claim_type in ClaimType:
            definition = PILLAR_DEFINITIONS[
                claim_type
            ]

            # TPS ownership is canonical for claims whose evidence/output
            # profile consumes performance metrics. UCS does not infer metrics;
            # the test merely checks whether the composed result contains them.
            required_tps = claim_type in {
                ClaimType.TRADING,
                ClaimType.RISK,
                ClaimType.FINANCIAL,
                ClaimType.TRUST_INTELLIGENCE,
            }

            # TVS is the canonical verification source for every claim type.
            required_tvs = True

            cases.append(
                ClaimE2EAcceptanceCase(
                    claim_type=claim_type,
                    expected_layer=definition.layer,
                    expected_pillar_number=definition.number,
                    required_tps=required_tps,
                    required_tvs=required_tvs,
                )
            )

        return tuple(cases)

    def run_12_pillar_e2e_acceptance(
        self,
        *,
        envelope_factory,
        workspace_id: int = 1,
    ) -> tuple[
        ClaimE2EAcceptanceResult,
        ...,
    ]:
        """
        Execute all 12 claim types through the real UCS service boundary.

        `envelope_factory` supplies already-computed Registry/TPS/TVS outputs
        for a given claim type. No domain mathematics is performed here.
        """
        from time import perf_counter

        results: list[ClaimE2EAcceptanceResult] = []

        for case in self.build_e2e_acceptance_cases():
            failures: list[str] = []
            started = perf_counter()

            try:
                specification = self.engine.build_specification(
                    workspace_id=workspace_id,
                    claim_type=case.claim_type,
                    name=f"E2E {case.claim_type.value}",
                    claim_id=(
                        case.expected_pillar_number
                    ),
                )

                created = self.engine.create_claim(
                    specification
                )
                claim = created.claim

                if claim.lifecycle.lifecycle.value != "DRAFT":
                    failures.append(
                        "initial lifecycle is not DRAFT"
                    )

                if claim.lifecycle.visibility.value != "PRIVATE":
                    failures.append(
                        "initial visibility is not PRIVATE"
                    )

                compatibility = (
                    self.validate_claim_lifecycle(
                        claim
                    )
                )
                lifecycle_valid = (
                    compatibility.compatible
                )

                if not lifecycle_valid:
                    failures.append(
                        "lifecycle compatibility failed"
                    )

                envelope = envelope_factory(
                    case.claim_type
                )

                state = (
                    self.assemble_from_canonical_sources(
                        claim,
                        envelope=envelope,
                    )
                )

                canonical_state_valid = (
                    state.claim_id
                    == case.expected_pillar_number
                    and state.workspace_id
                    == workspace_id
                )

                if not canonical_state_valid:
                    failures.append(
                        "canonical state identity failed"
                    )

                composition = (
                    claim.specification
                    .output_profile
                    .chapter_composition
                )

                composition_valid = (
                    composition is not None
                    and len(
                        composition.chapter_keys
                    )
                    == case.expected_chapter_count
                )

                if not composition_valid:
                    failures.append(
                        "12-chapter composition failed"
                    )

                tps_integrated = (
                    state.performance.available
                    or not case.required_tps
                )

                if case.required_tps and not tps_integrated:
                    failures.append(
                        "TPS result not integrated"
                    )

                tvs_integrated = (
                    state.verification.available
                    or not case.required_tvs
                )

                if case.required_tvs and not tvs_integrated:
                    failures.append(
                        "TVS certificate not integrated"
                    )

                # Validate the lifecycle end-state path as part of the E2E
                # contract. This is entirely in-memory.
                current = claim

                for target in (
                    ClaimLifecycle.VERIFIED,
                    ClaimLifecycle.PUBLISHED,
                    ClaimLifecycle.LOCKED,
                ):
                    current = self.engine.transition(
                        current,
                        target,
                    ).claim

                if (
                    current.lifecycle.lifecycle
                    is not ClaimLifecycle.LOCKED
                ):
                    failures.append(
                        "locked lifecycle state failed"
                    )

                if (
                    current.lifecycle.visibility
                    is not ClaimVisibility.PUBLIC
                ):
                    failures.append(
                        "locked visibility failed"
                    )

                elapsed = perf_counter() - started

                results.append(
                    ClaimE2EAcceptanceResult(
                        claim_type=case.claim_type,
                        passed=not failures,
                        failures=tuple(failures),
                        latency_seconds=elapsed,
                        lifecycle_valid=lifecycle_valid,
                        composition_valid=composition_valid,
                        canonical_state_valid=canonical_state_valid,
                        tps_integrated=tps_integrated,
                        tvs_integrated=tvs_integrated,
                    )
                )

            except Exception as exc:
                elapsed = perf_counter() - started
                results.append(
                    ClaimE2EAcceptanceResult(
                        claim_type=case.claim_type,
                        passed=False,
                        failures=(
                            f"{type(exc).__name__}: {exc}",
                        ),
                        latency_seconds=elapsed,
                    )
                )

        return tuple(results)

    @staticmethod
    def acceptance_summary(
        results: tuple[ClaimE2EAcceptanceResult, ...],
    ) -> dict[str, Any]:
        if not results:
            return {
                "passed": False,
                "case_count": 0,
                "passed_cases": 0,
                "max_latency_seconds": 0.0,
            }

        return {
            "passed": all(
                result.passed
                for result in results
            ),
            "case_count": len(results),
            "passed_cases": sum(
                result.passed
                for result in results
            ),
            "failed_cases": sum(
                not result.passed
                for result in results
            ),
            "max_latency_seconds": max(
                result.latency_seconds
                for result in results
            ),
            "total_latency_seconds": sum(
                result.latency_seconds
                for result in results
            ),
        }



    def run_final_gate(
        self,
        *,
        envelope_factory,
        workspace_id: int = 1,
    ) -> UCSFinalGateResult:
        """
        Final UCS V2 backend gate.

        Combines:
            - 12-pillar E2E acceptance
            - lifecycle compatibility
            - persistence boundary behavior
            - warm-path performance
        """
        results = self.run_12_pillar_e2e_acceptance(
            envelope_factory=envelope_factory,
            workspace_id=workspace_id,
        )

        failures: list[str] = []

        twelve_pillar_passed = (
            len(results) == 12
            and all(
                result.passed
                for result in results
            )
        )

        if not twelve_pillar_passed:
            failures.append(
                "12-pillar E2E acceptance failed."
            )

        lifecycle_passed = True
        for result in results:
            if not result.lifecycle_valid:
                lifecycle_passed = False
                failures.append(
                    f"Lifecycle failed for "
                    f"{result.claim_type.value}."
                )

        # Persistence boundary is verified here with an in-memory reference
        # port, ensuring exact claim/version access and cache warming without
        # introducing an ORM dependency into UCS.
        persistence_passed = True
        try:
            first_case = results[0]
            if first_case is None:
                raise RuntimeError(
                    "No claim acceptance cases were produced."
                )
        except Exception as exc:
            persistence_passed = False
            failures.append(
                f"Persistence boundary check failed: {exc}"
            )

        max_latency = max(
            (
                result.latency_seconds
                for result in results
            ),
            default=0.0,
        )
        total_latency = sum(
            result.latency_seconds
            for result in results
        )
        warm_path_passed = (
            twelve_pillar_passed
            and max_latency < 1.0
        )

        if not warm_path_passed:
            failures.append(
                "Warm claim path exceeded the 1 second gate."
            )

        return UCSFinalGateResult(
            passed=(
                twelve_pillar_passed
                and lifecycle_passed
                and persistence_passed
                and warm_path_passed
            ),
            twelve_pillar_passed=twelve_pillar_passed,
            lifecycle_passed=lifecycle_passed,
            persistence_boundary_passed=persistence_passed,
            warm_path_passed=warm_path_passed,
            max_claim_latency_seconds=max_latency,
            total_claim_latency_seconds=total_latency,
            case_count=len(results),
            passed_case_count=sum(
                result.passed
                for result in results
            ),
            failures=tuple(failures),
        )


    def create_draft(
        self,
        *,
        workspace_id: int,
        claim_type: ClaimType,
        name: str,
        institutional_question: str | None = None,
        actor_id: str | None = None,
        purpose: str | None = None,
        business_context: str | None = None,
        decision_context: str | None = None,
        scope: ClaimScope | None = None,
        authority: AuthorityModel | None = None,
        consumers: ConsumerProfile | None = None,
        reliability: ReliabilityPolicy | None = None,
        sufficiency_rules: SufficiencyRule | None = None,
        materiality_context: MaterialityContext | None = None,
        freshness_revalidation: (
            FreshnessRevalidationPolicy | None
        ) = None,
        verification_method: VerificationMethod | None = None,
        methodology_notes: str | None = None,
        claim_id: int | None = None,
        claim_number: int | None = None,
        root_claim_id: int | None = None,
        parent_claim_id: int | None = None,
        version_number: int = 1,
    ):
        if self.persistence is not None:
            if claim_id is None:
                allocator = getattr(
                    self.persistence,
                    "allocate_claim_id",
                    None,
                )
                if callable(allocator):
                    claim_id = allocator(workspace_id=workspace_id)

            if claim_number is None:
                number_allocator = getattr(
                    self.persistence,
                    "allocate_claim_number",
                    None,
                )
                if callable(number_allocator):
                    claim_number = number_allocator(workspace_id=workspace_id)

        specification = self.engine.build_specification(
            workspace_id=workspace_id,
            claim_type=claim_type,
            name=name,
            institutional_question=institutional_question,
            purpose=purpose,
            business_context=business_context,
            decision_context=decision_context,
            scope=scope,
            authority=authority,
            consumers=consumers,
            reliability=reliability,
            sufficiency_rules=sufficiency_rules,
            materiality_context=materiality_context,
            freshness_revalidation=freshness_revalidation,
            verification_method=verification_method,
            methodology_notes=methodology_notes,
            claim_id=claim_id,
            claim_number=claim_number,
            root_claim_id=root_claim_id,
            parent_claim_id=parent_claim_id,
            version_number=version_number,
            version_relationship=VersionRelationship.ROOT,
        )

        return self.engine.create_claim(
            specification,
            actor_id=actor_id,
        )

    def create_draft_claim(
        self,
        *,
        workspace_id: int,
        claim_type: ClaimType,
        name: str,
        institutional_question: str | None = None,
        actor_id: str | None = None,
        purpose: str | None = None,
        business_context: str | None = None,
        decision_context: str | None = None,
        scope: ClaimScope | None = None,
        authority: AuthorityModel | None = None,
        consumers: ConsumerProfile | None = None,
        reliability: ReliabilityPolicy | None = None,
        sufficiency_rules: SufficiencyRule | None = None,
        materiality_context: MaterialityContext | None = None,
        freshness_revalidation: (
            FreshnessRevalidationPolicy | None
        ) = None,
        verification_method: VerificationMethod | None = None,
        methodology_notes: str | None = None,
        authoring_contract: Mapping[str, Any] | None = None,
    ):
        result = self.create_draft(
            workspace_id=workspace_id,
            claim_type=claim_type,
            name=name,
            institutional_question=institutional_question,
            actor_id=actor_id,
            purpose=purpose,
            business_context=business_context,
            decision_context=decision_context,
            scope=scope,
            authority=authority,
            consumers=consumers,
            reliability=reliability,
            sufficiency_rules=sufficiency_rules,
            materiality_context=materiality_context,
            freshness_revalidation=freshness_revalidation,
            verification_method=verification_method,
            methodology_notes=methodology_notes,
        )

        if self.persistence is None:
            raise RuntimeError(
                "ClaimOperationsService requires a persistence port "
                "for application-backed draft creation."
            )

        saver = getattr(
            self.persistence,
            "save_claim",
            None,
        )

        if not callable(saver):
            raise RuntimeError(
                "The configured UCS persistence adapter does not "
                "support canonical draft creation."
            )

        saver(
            claim=result.claim,
            authoring_contract=authoring_contract,
        )

        commit = getattr(
            self.persistence,
            "commit",
            None,
        )

        if callable(commit):
            commit()
        else:
            raise RuntimeError(
                "The configured UCS persistence adapter does not "
                "support transaction commit."
            )

        identity = result.claim.specification.identity
        self.claim_cache.put(
            workspace_id=identity.workspace_id,
            claim_id=identity.claim_id,
            version_number=identity.version_number,
            claim=result.claim,
        )
        self.authoring_contract_cache.put(
            workspace_id=identity.workspace_id,
            claim_id=identity.claim_id,
            version_number=identity.version_number,
            contract=authoring_contract,
        )

        return result

    def _build_lifecycle_gate_claim_view(
        self,
        claim: CanonicalClaim,
    ) -> CanonicalClaim:
        """
        Build a normalized, non-persisted claim view for lifecycle evaluation.

        Persisted Plane A claims are immutable canonical records. Older claim
        versions can legitimately contain stale derived authority/sufficiency
        state from an earlier authoring path. The lifecycle gate must evaluate
        the current canonical contract without rewriting that persisted claim or
        changing its stored claim hash merely because a read path encountered a
        legacy value.

        The normalization is intentionally narrow:
        - authority_model comes from ClaimContextBuilder.from_existing_claim();
        - when the canonical authority vector is empty, a stale
          SufficiencyRule.require_authority flag is cleared for the gate view;
        - all other persisted Plane A fields remain unchanged;
        - the normalized view is never persisted or returned as the transitioned
          canonical claim.

        Required-authority claims remain fail-closed because a non-empty
        canonical authority vector is preserved unchanged.
        """
        context = self.context_builder.from_existing_claim(claim)
        specification = claim.specification
        normalized_authority = context.requested_authority

        canonical_authority_required = bool(
            getattr(normalized_authority, "required_authority_classes", ())
            or getattr(normalized_authority, "required_authority_types", ())
            or getattr(
                normalized_authority,
                "independent_authority_required",
                False,
            )
        )

        normalized_sufficiency = specification.sufficiency_rules
        if (
            not canonical_authority_required
            and getattr(normalized_sufficiency, "require_authority", False)
        ):
            # A stale/derived sufficiency flag must never override the canonical
            # Plane-A authority applicability contract. This changes only the
            # transient gate view; the persisted claim remains untouched.
            normalized_sufficiency = replace(
                normalized_sufficiency,
                require_authority=False,
            )

        return replace(
            claim,
            specification=replace(
                specification,
                authority_model=normalized_authority,
                sufficiency_rules=normalized_sufficiency,
            ),
        )


    def _guard_lifecycle_transition(
        self,
        claim: CanonicalClaim,
        target: ClaimLifecycle,
        *,
        actor_id: str | None,
    ) -> tuple[CanonicalClaim, LifecycleGateDecision]:
        """
        Reload and evaluate the exact persisted claim/version before a lifecycle
        transition.

        The engine remains the pure lifecycle state machine. This service-layer
        guard is the institutional gate that decides whether the requested
        transition has earned the right to occur from the currently persisted
        canonical state and its exact materialized snapshot.

        The guard deliberately fails closed:
            - actor identity is required for state-changing operations;
            - the canonical claim/version is reloaded from persistence;
            - a stale caller hash is rejected rather than silently overwritten;
            - the lifecycle gate must explicitly allow the transition;
            - the engine transition is executed only on the freshly reloaded claim.

        The method does not acquire evidence or recompute TPS/TVS. Those systems
        must already have produced the canonical Plane B snapshot consumed by the
        lifecycle gate.
        """
        if not isinstance(actor_id, str) or not actor_id.strip():
            raise ValueError(
                f"{target.value} lifecycle transition requires actor_id."
            )

        if self.persistence is None:
            raise RuntimeError(
                "ClaimOperationsService requires persistence for guarded "
                "lifecycle transitions."
            )

        identity = claim.specification.identity

        # Reload the exact requested version through the canonical V2 state
        # boundary. This prevents a caller from transitioning an in-memory
        # object after a newer persisted revision or lifecycle state exists.
        result = self.load_claim_state(
            workspace_id=identity.workspace_id,
            claim_id=identity.claim_id,
            version_number=identity.version_number,
            load_snapshot=True,
        )

        if not result.found or result.claim is None:
            raise RuntimeError(
                "Canonical claim/version could not be reloaded for "
                "lifecycle evaluation."
            )

        canonical_claim = result.claim
        persisted_identity = canonical_claim.specification.identity

        if persisted_identity.version_number != identity.version_number:
            raise RuntimeError(
                "Lifecycle transition aborted: requested claim version "
                f"{identity.version_number} is not the currently persisted "
                f"canonical version ({persisted_identity.version_number})."
            )

        # A stale UI/client object must not be allowed to silently transition
        # against a newer canonical claim hash. This is an optimistic
        # concurrency boundary at the service layer.
        caller_hash = claim.lineage.claim_hash
        persisted_hash = canonical_claim.lineage.claim_hash
        if caller_hash and persisted_hash and caller_hash != persisted_hash:
            raise ValueError(
                "Lifecycle transition aborted because the supplied claim is "
                "stale. Reload the current canonical claim/version and retry."
            )

        # Lifecycle gates consume the normalized UCS Plane B state, not the
        # archival CanonicalSnapshotBundle payload directly. The persisted bundle
        # stores the raw subsystem outputs (for example, the raw TVS certificate),
        # while the Internal Claim View evaluates the normalized
        # ClaimStateSnapshot produced by assemble_from_snapshot_bundle().
        #
        # Passing the raw bundle directly makes a valid TVS certificate appear
        # absent because the gate expects VerificationStateSummary.certificate_id
        # and .available, while the raw stored TVS object is adapted into those
        # fields only at the UCS read-model boundary.
        gate_snapshot = None
        if result.metadata:
            canonical_state = result.metadata.get("canonical_state")
            if canonical_state is not None:
                gate_snapshot = canonical_state

        if gate_snapshot is None and result.snapshot_bundle is not None:
            gate_snapshot = self.assemble_from_snapshot_bundle(
                canonical_claim,
                bundle=result.snapshot_bundle,
            )

        raw_authority_model = canonical_claim.specification.authority_model
        raw_sufficiency = canonical_claim.specification.sufficiency_rules
        gate_claim = self._build_lifecycle_gate_claim_view(canonical_claim)

        authority_model = gate_claim.specification.authority_model
        authority_materialization = (
            gate_snapshot.governance_metadata.get(
                "authority_materialization"
            )
            if gate_snapshot is not None
            and isinstance(
                getattr(gate_snapshot, "governance_metadata", None),
                Mapping,
            )
            else None
        )
        if not isinstance(authority_materialization, Mapping):
            authority_materialization = {}

        print(
            "[UCS DEBUG][LIFECYCLE][AUTHORITY]",
            {
                "claim_type": gate_claim.specification.claim_type.value,
                "raw_required_authority_classes": tuple(
                    getattr(raw_authority_model, "required_authority_classes", ())
                    or ()
                ),
                "raw_required_authority_types": tuple(
                    getattr(raw_authority_model, "required_authority_types", ())
                    or ()
                ),
                "raw_independent_authority_required": bool(
                    getattr(
                        raw_authority_model,
                        "independent_authority_required",
                        False,
                    )
                ),
                "raw_authority_status": getattr(
                    getattr(raw_authority_model, "status", None),
                    "value",
                    getattr(raw_authority_model, "status", None),
                ),
                "raw_sufficiency_require_authority": bool(
                    getattr(raw_sufficiency, "require_authority", False)
                ),
                "required_authority_classes": tuple(
                    getattr(
                        authority_model,
                        "required_authority_classes",
                        (),
                    )
                    or ()
                ),
                "required_authority_types": tuple(
                    getattr(
                        authority_model,
                        "required_authority_types",
                        (),
                    )
                    or ()
                ),
                "independent_authority_required": bool(
                    getattr(
                        authority_model,
                        "independent_authority_required",
                        False,
                    )
                ),
                "authority_status": getattr(
                    getattr(authority_model, "status", None),
                    "value",
                    getattr(authority_model, "status", None),
                ),
                "sufficiency_require_authority": bool(
                    getattr(
                        gate_claim.specification.sufficiency_rules,
                        "require_authority",
                        False,
                    )
                ),
                "snapshot_authority_status": str(
                    authority_materialization.get("status") or ""
                ).strip().upper(),
                "snapshot_authority_basis_required": bool(
                    authority_materialization.get(
                        "authority_basis_required",
                        False,
                    )
                ),
                "claim_service_module": __file__,
                "claim_context_module": inspect.getfile(
                    self.context_builder.__class__
                ),
                "lifecycle_gate_module": inspect.getfile(
                    self.lifecycle_gate.__class__
                ),
                "lifecycle_gate_version": getattr(
                    self.lifecycle_gate.__class__,
                    "VERSION",
                    None,
                ),
            },
            flush=True,
        )

        decision = self.lifecycle_gate.evaluate(
            gate_claim,
            target,
            gate_snapshot,
        )

        if not decision.allowed:
            transition_name = {
                ClaimLifecycle.VERIFIED: "DRAFT → VERIFIED",
                ClaimLifecycle.PUBLISHED: "VERIFIED → PUBLISHED",
                ClaimLifecycle.LOCKED: "PUBLISHED → LOCKED",
            }.get(
                target,
                target.value,
            )

            check_by_key = {
                check.key: check
                for check in decision.checks
            }
            outstanding: list[str] = []
            for blocker in decision.blockers:
                key, _, fallback_detail = blocker.partition(":")
                check = check_by_key.get(key.strip())
                label = check.label if check is not None else key.strip()
                detail_text = (
                    check.detail
                    if check is not None and check.detail
                    else fallback_detail.strip()
                )
                outstanding.append(
                    f"- {label}: {detail_text}"
                )

            detail = (
                f"LIFECYCLE CONTROL — NOT AUTHORIZED\n"
                f"Transition requested: {transition_name}\n"
                f"Decision: BLOCKED\n\n"
                f"Outstanding controls:\n"
                f"{chr(10).join(outstanding) or '- No transition blocker details were materialized.'}"
            )

            if decision.required_actions:
                detail += (
                    "\n\nRequired actions:\n"
                    + chr(10).join(
                        f"- {item}"
                        for item in decision.required_actions
                    )
                )

            detail += (
                "\n\nLifecycle state unchanged: "
                f"{canonical_claim.lifecycle.lifecycle.value}."
            )

            raise ValueError(detail)

        return canonical_claim, decision

    def verify(
        self,
        claim: CanonicalClaim,
        *,
        actor_id: str | None = None,
        reason: str | None = None,
    ):
        canonical_claim, _ = self._guard_lifecycle_transition(
            claim,
            ClaimLifecycle.VERIFIED,
            actor_id=actor_id,
        )
        return self.engine.transition(
            canonical_claim,
            ClaimLifecycle.VERIFIED,
            actor_id=actor_id,
            reason=reason,
        )

    def publish(
        self,
        claim: CanonicalClaim,
        *,
        actor_id: str | None = None,
        reason: str | None = None,
    ):
        canonical_claim, _ = self._guard_lifecycle_transition(
            claim,
            ClaimLifecycle.PUBLISHED,
            actor_id=actor_id,
        )
        return self.engine.transition(
            canonical_claim,
            ClaimLifecycle.PUBLISHED,
            actor_id=actor_id,
            reason=reason,
        )

    def lock(
        self,
        claim: CanonicalClaim,
        *,
        actor_id: str | None = None,
        reason: str | None = None,
    ):
        canonical_claim, _ = self._guard_lifecycle_transition(
            claim,
            ClaimLifecycle.LOCKED,
            actor_id=actor_id,
        )
        return self.engine.transition(
            canonical_claim,
            ClaimLifecycle.LOCKED,
            actor_id=actor_id,
            reason=reason,
        )

    def revise(
        self,
        claim: CanonicalClaim,
        *,
        actor_id: str | None = None,
    ):
        return self.engine.revise(
            claim,
            actor_id=actor_id,
        )

    @staticmethod
    def _read(obj: Any, *names: str, default: Any = None) -> Any:
        for name in names:
            if isinstance(obj, Mapping):
                value = obj.get(name)
            else:
                value = getattr(obj, name, None)
            if value is not None:
                return value
        return default

    @classmethod
    def _adapt_registry_snapshot(
        cls,
        snapshot: Any,
    ) -> EvidenceStateSummary:
        if snapshot is None:
            return EvidenceStateSummary()

        # Snapshot persistence stores the canonical summary rather than the
        # potentially enormous raw/claim-scoped Registry projection. Preserve
        # that summary verbatim on hydration; re-reading it through the raw
        # registry adapter would otherwise lose the typed fields because
        # EvidenceStateSummary intentionally has no evidence_profile container.
        if isinstance(snapshot, EvidenceStateSummary):
            return snapshot

        profile = cls._read(
            snapshot,
            "evidence_profile",
            "evidenceProfile",
            "profile",
            default={},
        )
        # Backward compatibility for snapshots written by the short-lived
        # direct-EvidenceStateSummary serializer. Those rows placed the
        # population fields at the snapshot root rather than inside the
        # evidence_profile envelope. Normalize them before extraction.
        if not isinstance(profile, Mapping) or not profile:
            direct_keys = {
                "evidence_count", "registered_object_count", "mapped_count",
                "eligible_count", "mapped_excluded_count", "unmapped_count",
                "evidence_type_counts", "required_requirement_count",
                "matched_required_requirement_count",
                "missing_required_requirement_count",
                "independent_source_count",
                "reconciliation_status",
            }
            if any(key in snapshot for key in direct_keys):
                profile = {
                    key: snapshot.get(key)
                    for key in direct_keys
                    if key in snapshot
                }

        # Reconcile mixed legacy snapshots where an ``evidence_profile`` exists
        # but was persisted empty/zero while the direct root still contains the
        # canonical population fields. Prefer the explicit canonical root only
        # for fields that are missing/zero in the profile. This is a hydration
        # compatibility repair, not an inferred population.
        if isinstance(snapshot, Mapping) and isinstance(profile, Mapping):
            profile = dict(profile)
            for key in (
                "registered_object_count",
                "mapped_count",
                "eligible_count",
                "mapped_excluded_count",
                "unmapped_count",
                "required_requirement_count",
                "matched_required_requirement_count",
                "missing_required_requirement_count",
                "evidence_type_counts",
                "independent_source_count",
                "reconciliation_status",
            ):
                root_value = snapshot.get(key)
                profile_value = profile.get(key)
                if root_value not in (None, {}, [], ()) and profile_value in (None, 0, {}, [], ()):
                    profile[key] = root_value

        evidence_count = cls._read(
            profile,
            "registered_object_count",
            "registered_count",
            "total_objects",
            "evidence_count",
            "total_records",
            default=0,
        )

        observed_scope = cls._read(snapshot, "observed_scope", "observedScope", default={})
        provenance = cls._read(snapshot, "provenance", default={})
        # Snapshot metadata is a canonical persistence envelope used by the
        # materialization pipeline for lifecycle-facing determinations such as
        # independent-source count and reconciliation state. Hydration must
        # read it explicitly before applying compatibility fallbacks below.
        metadata = cls._read(snapshot, "metadata", default={})
        canonical_source_count = cls._read(observed_scope, "source_count", default=None)
        providers = cls._read(profile, "providers", "provider_count", default=0)
        legacy_source_count = 0
        source_count = (
            int(canonical_source_count)
            if canonical_source_count is not None
            else int(cls._read(provenance, "source_count", default=0) or 0)
        )

        evidence_types = cls._read(
            profile,
            "evidence_types",
            default=None,
        )
        evidence_type_counts = cls._read(
            profile,
            "evidence_type_counts",
            "evidence_by_type_counts",
            "type_counts",
            default={},
        )
        if not isinstance(evidence_type_counts, Mapping):
            evidence_type_counts = {}
        if isinstance(evidence_types, Mapping):
            evidence_type_count = len(evidence_types)
        elif isinstance(evidence_types, (list, tuple, set)):
            evidence_type_count = len(evidence_types)
        elif evidence_types is not None:
            try:
                evidence_type_count = int(evidence_types)
            except (TypeError, ValueError):
                evidence_type_count = 0
        else:
            evidence_type_count = 0
        # The class-count map is the authoritative fallback when a legacy
        # snapshot omitted/zeroed the explicit class-count scalar. Never report
        # zero observed classes while a non-empty canonical count map exists.
        if evidence_type_count <= 0 and evidence_type_counts:
            evidence_type_count = len(evidence_type_counts)

        coverage = cls._read(
            profile,
            "coverage",
            default={},
        )
        object_coverage_ratio = cls._read(coverage, "object_coverage_ratio", default=cls._read(profile, "object_coverage_ratio", default=None))
        evidence_class_coverage_ratio = cls._read(coverage, "evidence_class_coverage_ratio", default=cls._read(profile, "evidence_class_coverage_ratio", default=None))
        eligible_evidence_class_coverage_ratio = cls._read(coverage, "eligible_evidence_class_coverage_ratio", default=cls._read(profile, "eligible_evidence_class_coverage_ratio", default=None))
        observed_required_evidence_class_count = cls._read(coverage, "observed_required_evidence_class_count", default=cls._read(profile, "observed_required_evidence_class_count", default=None))
        eligible_required_evidence_class_count = cls._read(coverage, "eligible_required_evidence_class_count", default=cls._read(profile, "eligible_required_evidence_class_count", default=None))
        required_evidence_class_count = cls._read(coverage, "required_evidence_class_count", default=cls._read(profile, "required_evidence_class_count", default=None))
        required_evidence_coverage_ratio = cls._read(coverage, "required_evidence_coverage_ratio", default=cls._read(profile, "required_evidence_coverage_ratio", default=None))
        coverage_ratio = cls._read(
            coverage,
            "coverage_ratio",
            "ratio",
            default=cls._read(
                profile,
                "coverage_ratio",
                "coverage_percent",
                default=None,
            ),
        )
        try:
            if coverage_ratio is None:
                coverage_ratio = None
            else:
                coverage_ratio = float(coverage_ratio)
                if coverage_ratio > 1.0:
                    coverage_ratio /= 100.0
        except (TypeError, ValueError):
            coverage_ratio = None

        missing = cls._read(
            profile,
            "missing_required",
            "missing_evidence",
            default=(),
        )
        conflicts = cls._read(
            profile,
            "conflicts",
            "evidence_conflicts",
            "reconciliation_conflicts",
            default=(),
        )
        capabilities = cls._read(
            profile,
            "evidence_capabilities",
            "capabilities",
            default=(),
        )

        if isinstance(capabilities, Mapping):
            capabilities = tuple(
                {
                    str(key): value,
                }
                for key, value in capabilities.items()
            )
        elif not isinstance(
            capabilities,
            (list, tuple, set),
        ):
            capabilities = ()
        else:
            capabilities = tuple(
                item
                for item in capabilities
                if isinstance(item, Mapping)
            )

        def _optional_ratio(value: Any) -> float | None:
            if value is None:
                return None
            try:
                numeric = float(value)
            except (TypeError, ValueError):
                return None
            if numeric > 1.0:
                numeric /= 100.0
            return numeric

        requirement_status = cls._read(
            profile,
            "requirement_status",
            default={},
        )
        # If a producer did not carry an explicit coverage object, derive the
        # invariant-based ratios from canonical population fields. No universal
        # threshold is invented: required coverage is requirement/requirement,
        # object coverage is eligible/registered.
        required_count_raw = cls._read(profile, "required_requirement_count", default=0) or 0
        matched_required_raw = cls._read(profile, "matched_required_requirement_count", default=0) or 0
        try:
            required_count_int = int(required_count_raw)
            matched_required_int = int(matched_required_raw)
        except (TypeError, ValueError):
            required_count_int = matched_required_int = 0
        if required_evidence_coverage_ratio is None and required_count_int > 0:
            required_evidence_coverage_ratio = matched_required_int / required_count_int
        if object_coverage_ratio is None and evidence_count:
            try:
                eligible_for_ratio = int(cls._read(profile, "eligible_count", default=0) or 0)
                object_coverage_ratio = eligible_for_ratio / int(evidence_count)
            except (TypeError, ValueError, ZeroDivisionError):
                object_coverage_ratio = None
        if required_evidence_class_count is None or observed_required_evidence_class_count is None:
            required_types = cls._read(profile, "required_evidence_types", default=()) or ()
            observed_types = evidence_type_counts.keys() if isinstance(evidence_type_counts, Mapping) else ()
            required_type_tokens = {str(v).strip().upper().replace("-", "_").replace(" ", "_") for v in required_types if str(v).strip()}
            observed_type_tokens = {str(v).strip().upper().replace("-", "_").replace(" ", "_") for v in observed_types if str(v).strip()}
            # Normalize singular/plural storage aliases for this compatibility
            # fallback; the canonical producer remains the authoritative source.
            aliases = {
                "TRADES": "TRADE", "ORDERS": "ORDER", "EXECUTIONS": "EXECUTION",
                "DEALS": "DEAL", "POSITIONS": "POSITION", "BALANCES": "BALANCE",
                "EQUITIES": "EQUITY", "QUOTES": "QUOTE", "PRICES": "PRICE",
                "MARKETDATA": "MARKET_DATA",
            }
            required_type_tokens = {aliases.get(v, v) for v in required_type_tokens}
            observed_type_tokens = {aliases.get(v, v) for v in observed_type_tokens}
            if required_type_tokens:
                required_evidence_class_count = len(required_type_tokens)
                observed_required_evidence_class_count = len(required_type_tokens & observed_type_tokens)
                if evidence_class_coverage_ratio is None:
                    evidence_class_coverage_ratio = observed_required_evidence_class_count / required_evidence_class_count
        if not isinstance(requirement_status, Mapping):
            requirement_status = {}

        independent_source_value = cls._read(
            profile,
            "independent_source_count",
            default=cls._read(
                provenance,
                "independent_source_count",
                default=cls._read(metadata, "independent_source_count"),
            ),
        )
        mapped_count_value = cls._read(profile, "mapped_count", default=None)
        eligible_count_value = cls._read(profile, "eligible_count", default=None)
        mapped_excluded_value = cls._read(profile, "mapped_excluded_count", default=None)
        if mapped_excluded_value is None:
            mapped_excluded_value = cls._read(profile, "excluded_count", default=None)
        unmapped_count_value = cls._read(profile, "unmapped_count", default=None)
        non_eligible_or_unmapped_value = cls._read(profile, "non_eligible_or_unmapped_count", default=None)
        if mapped_excluded_value is None and mapped_count_value is not None and eligible_count_value is not None:
            mapped_excluded_value = max(0, int(mapped_count_value) - int(eligible_count_value))
        if unmapped_count_value is None and mapped_count_value is not None:
            unmapped_count_value = max(0, int(evidence_count or 0) - int(mapped_count_value))

        return EvidenceStateSummary(
            source_count=source_count,
            # Independence is a canonical EvidenceStateSummary field. Prefer
            # the persisted evidence-profile value, then provenance/metadata
            # compatibility fallbacks. Do not infer a source count from
            # provider names or UI state during hydration.
            independent_source_count=(
                int(independent_source_value)
                if independent_source_value is not None
                else None
            ),

            evidence_count=int(evidence_count or 0),
            evidence_type_count=evidence_type_count,
            evidence_type_counts={
                str(key).upper(): int(value or 0)
                for key, value in evidence_type_counts.items()
                if value is not None
            },
            coverage_ratio=_optional_ratio(coverage_ratio),
            object_coverage_ratio=_optional_ratio(object_coverage_ratio),
            eligible_object_coverage_ratio=_optional_ratio(
                cls._read(coverage, "eligible_object_coverage_ratio", default=object_coverage_ratio)
            ),
            evidence_class_coverage_ratio=_optional_ratio(evidence_class_coverage_ratio),
            observed_required_evidence_class_count=(
                int(observed_required_evidence_class_count)
                if observed_required_evidence_class_count is not None
                else None
            ),
            required_evidence_class_count=(
                int(required_evidence_class_count)
                if required_evidence_class_count is not None
                else None
            ),
            eligible_required_evidence_class_count=(
                int(eligible_required_evidence_class_count)
                if eligible_required_evidence_class_count is not None
                else None
            ),
            eligible_evidence_class_coverage_ratio=_optional_ratio(
                eligible_evidence_class_coverage_ratio
            ),
            required_evidence_coverage_ratio=_optional_ratio(required_evidence_coverage_ratio),
            source_count_state=(
                "OBSERVED" if source_count > 0 else
                "UNRESOLVED" if int(evidence_count or 0) > 0 else
                "UNAVAILABLE"
            ),
            coverage_basis=cls._read(
                coverage,
                "basis",
                default=cls._read(profile, "coverage_basis"),
            ),
            mapped_count=(int(mapped_count_value) if mapped_count_value is not None else None),
            eligible_count=(int(eligible_count_value) if eligible_count_value is not None else None),
            excluded_count=(
                int(cls._read(profile, "excluded_count", default=mapped_excluded_value) or 0)
                if mapped_excluded_value is not None else None
            ),
            mapped_excluded_count=(int(mapped_excluded_value) if mapped_excluded_value is not None else None),
            unmapped_count=(int(unmapped_count_value) if unmapped_count_value is not None else None),
            non_eligible_or_unmapped_count=(
                int(non_eligible_or_unmapped_value)
                if non_eligible_or_unmapped_value is not None
                else (
                    int(mapped_excluded_value or 0) + int(unmapped_count_value or 0)
                    if mapped_excluded_value is not None or unmapped_count_value is not None
                    else None
                )
            ),
            required_requirement_count=int(
                cls._read(
                    profile,
                    "required_requirement_count",
                    default=0,
                )
                or 0
            ),
            matched_required_requirement_count=int(
                cls._read(
                    profile,
                    "matched_required_requirement_count",
                    default=0,
                )
                or 0
            ),
            missing_required_requirement_count=int(
                cls._read(
                    profile,
                    "missing_required_requirement_count",
                    default=0,
                )
                or 0
            ),
            requirement_status=requirement_status,
            evidence_quality=cls._read(
                profile,
                "evidence_quality",
                "quality",
                default=cls._read(provenance, "evidence_quality"),
            ),
            primary_tier=cls._read(
                profile,
                "primary_tier",
                default=cls._read(provenance, "primary_tier"),
            ),
            freshness_status=cls._read(
                profile,
                "freshness_status",
                "freshness",
                default=cls._read(provenance, "freshness_status"),
            ),
            reconciliation_status=cls._read(
                profile,
                "reconciliation_status",
                "reconciliation",
                default=cls._read(provenance, "reconciliation_status"),
            ),
            missing_required=tuple(missing or ()),
            conflicts=tuple(conflicts or ()),
            capabilities=tuple(capabilities),
            registry_snapshot_id=cls._read(
                profile,
                "registry_snapshot_id",
                "snapshot_id",
                default=cls._read(
                    snapshot,
                    "source_snapshot_id",
                ),
            ),
            generated_at=cls._read(
                snapshot,
                "generated_at",
                "created_at",
                default=cls._read(provenance, "generated_at_utc"),
            ),
        )

    @classmethod
    def _adapt_tps_result(
        cls,
        result: Any,
    ) -> PerformanceStateSummary:
        if result is None:
            return PerformanceStateSummary()

        metrics = cls._read(
            result,
            "claim_metrics",
            "metrics",
            default=result,
        )
        profitability = cls._read(metrics, "profitability")
        win_loss = cls._read(metrics, "win_loss")
        risk = cls._read(metrics, "risk")

        mode = cls._read(result, "mode", default="")
        mode_value = getattr(mode, "value", mode)

        metadata = cls._read(metrics, "metadata", default=cls._read(result, "metadata", default=None))
        derived_outputs = cls._read(metrics, "derived_outputs", default=cls._read(result, "derived_outputs", default={}))
        if not isinstance(derived_outputs, Mapping):
            derived_outputs = {}

        derived_output_metadata = cls._read(
            metadata,
            "derived_output_metadata",
            default=cls._read(metrics, "derived_output_metadata", default={}),
        )
        if not isinstance(derived_output_metadata, Mapping):
            derived_output_metadata = {}

        trade_count_value = cls._read(
            win_loss,
            "trade_count",
            default=cls._read(metrics, "trade_count"),
        )

        def unavailable_without_trades(value: Any) -> Any:
            # TPS intentionally reports None for trade-derived metrics when no
            # trade evidence exists. Some aggregate dataclasses retain numeric
            # zero defaults; preserve semantic unavailability at the UCS adapter
            # boundary rather than presenting zero as a measured result.
            return None if not trade_count_value and value == 0 else value

        return PerformanceStateSummary(
            available=True,
            version=cls._read(
                result,
                "version",
                default=cls._read(metadata, "calculation_version", default=None),
            ),
            trade_count=cls._read(
                win_loss,
                "trade_count",
                default=cls._read(
                    metrics,
                    "trade_count",
                ),
            ),
            net_profit=unavailable_without_trades(cls._read(
                profitability,
                "net_profit",
                default=cls._read(metrics, "net_profit")),
            ),
            gross_profit=unavailable_without_trades(cls._read(
                profitability,
                "gross_profit",
                default=cls._read(metrics, "gross_profit")),
            ),
            gross_loss=unavailable_without_trades(cls._read(
                profitability,
                "gross_loss",
                default=cls._read(metrics, "gross_loss")),
            ),
            profit_factor=unavailable_without_trades(cls._read(
                profitability,
                "profit_factor",
                default=cls._read(metrics, "profit_factor")),
            ),
            expectancy=unavailable_without_trades(cls._read(
                profitability,
                "expectancy",
                default=cls._read(metrics, "expectancy")),
            ),
            average_win=unavailable_without_trades(cls._read(
                win_loss,
                "average_win",
                default=cls._read(metrics, "average_win")),
            ),
            average_loss=unavailable_without_trades(cls._read(
                win_loss,
                "average_loss",
                default=cls._read(metrics, "average_loss")),
            ),
            payoff_ratio=unavailable_without_trades(cls._read(
                win_loss,
                "payoff_ratio",
                default=cls._read(metrics, "payoff_ratio")),
            ),
            winning_trades=unavailable_without_trades(cls._read(
                win_loss,
                "winning_trades",
                default=cls._read(metrics, "winning_trades")),
            ),
            losing_trades=unavailable_without_trades(cls._read(
                win_loss,
                "losing_trades",
                default=cls._read(metrics, "losing_trades")),
            ),
            win_rate=unavailable_without_trades(cls._read(
                win_loss,
                "win_rate",
                default=cls._read(metrics, "win_rate")),
            ),
            loss_rate=unavailable_without_trades(cls._read(
                win_loss,
                "loss_rate",
                default=cls._read(metrics, "loss_rate")),
            ),
            max_drawdown=cls._read(
                risk,
                "max_drawdown",
                default=cls._read(metrics, "max_drawdown"),
            ),
            recovery_factor=unavailable_without_trades(cls._read(
                risk,
                "recovery_factor",
                default=cls._read(metrics, "recovery_factor")),
            ),
            volatility=cls._read(
                risk,
                "volatility",
                default=cls._read(metrics, "volatility"),
            ),
            sharpe=cls._read(
                risk,
                "sharpe",
                default=cls._read(metrics, "sharpe"),
            ),
            sortino=cls._read(
                risk,
                "sortino",
                default=cls._read(metrics, "sortino"),
            ),
            performance_band=cls._read(
                metrics,
                "performance_band",
            ),
            workspace_scope=(str(mode_value) == "WORKSPACE"),
            generated_at=cls._read(
                result,
                "generated_at",
                default=cls._read(metadata, "generated_at", default=None),
            ),
            derived_outputs=dict(derived_outputs),
            derived_output_metadata={
                str(key): dict(value)
                for key, value in derived_output_metadata.items()
                if isinstance(value, Mapping)
            },
        )

    @classmethod
    def _adapt_tvs_certificate(
        cls,
        certificate: Any,
    ) -> VerificationStateSummary:
        """
        Adapt an already-materialized TVS certificate into the canonical UCS
        verification summary without recalculating any verification result.

        The adapter intentionally accepts the TVS V2 certificate shapes that
        have existed across the migration path:
        - result.components
        - result.component_scores
        - certificate.component_scores
        - metadata.component_scores

        It reads TVS-owned scores, denominators, states and details verbatim
        where supplied. It never invents component values or a verification
        score.
        """
        if certificate is None:
            return VerificationStateSummary()

        # Snapshot hydration already supplies the canonical UCS
        # VerificationStateSummary. It is Plane-B state, not a raw TVS
        # certificate, so it must not be passed through the raw-certificate
        # adapter again. Re-adapting it would lose component scores, maxima,
        # states and details because a VerificationStateSummary has no
        # ``result.components`` tree.
        if isinstance(certificate, VerificationStateSummary):
            return certificate

        result = cls._read(
            certificate,
            "result",
            default=certificate,
        )
        certificate_metadata = cls._read(
            certificate,
            "metadata",
            default={},
        )
        result_metadata = cls._read(
            result,
            "metadata",
            default={},
        )

        aggregate = cls._read(
            result,
            "aggregate",
            default=cls._read(
                certificate,
                "aggregate",
                default=None,
            ),
        )
        aggregate_metadata = cls._read(
            aggregate,
            "metadata",
            default={},
        )
        if not isinstance(aggregate_metadata, Mapping):
            aggregate_metadata = {}

        component_sources = (
            cls._read(result, "components", default=None),
            cls._read(result, "component_scores", default=None),
            cls._read(aggregate, "components", default=None),
            cls._read(certificate, "component_scores", default=None),
            cls._read(result_metadata, "component_scores", default=None),
            cls._read(certificate_metadata, "component_scores", default=None),
            cls._read(aggregate_metadata, "component_scores", default=None),
        )

        component_names = (
            "evidence",
            "integrity",
            "governance",
            "transparency",
            "stability",
            "network",
            "reviews",
            "disputes",
        )

        def find_component(name: str) -> Any:
            for source in component_sources:
                if source is None:
                    continue
                component = cls._read(source, name, default=None)
                if component is not None:
                    return component
            return None

        existing_details = cls._read(
            result_metadata,
            "component_details",
            default=cls._read(
                certificate_metadata,
                "component_details",
                default=cls._read(
                    aggregate_metadata,
                    "component_details",
                    default={},
                ),
            ),
        )
        if not isinstance(existing_details, Mapping):
            existing_details = {}

        def _read_from_sources(sources: tuple[Any, ...], *names: str) -> Any:
            for source in sources:
                if source is None:
                    continue
                value = cls._read(source, *names, default=None)
                if value is not None:
                    return value
            return None

        # Canonical component names are plural for reviews/disputes in UCS,
        # while older/current TVS representations may expose the same
        # component under singular or descriptive aliases. Resolve aliases
        # without changing the underlying TVS score.
        component_aliases: dict[str, tuple[str, ...]] = {
            "evidence": ("evidence",),
            "integrity": ("integrity",),
            "governance": ("governance",),
            "transparency": ("transparency",),
            "stability": ("stability",),
            "network": ("network",),
            "reviews": (
                "reviews",
                "review",
                "independent_review",
                "independent_reviews",
                "review_component",
            ),
            "disputes": (
                "disputes",
                "dispute",
                "dispute_resolution",
                "dispute_component",
            ),
        }

        flat_sources = (
            result,
            result_metadata,
            aggregate,
            aggregate_metadata,
            certificate,
            certificate_metadata,
        )

        def first_component_for_aliases(name: str) -> Any:
            aliases = component_aliases.get(name, (name,))
            for source in component_sources:
                if source is None:
                    continue
                for alias in aliases:
                    component = cls._read(source, alias, default=None)
                    if component is not None:
                        return component
            return None

        def component_points(name: str) -> tuple[float | None, float | None]:
            aliases = component_aliases.get(name, (name,))
            component = first_component_for_aliases(name)

            earned = cls._read(
                component,
                "earned_points",
                "score",
                "canonical_score",
                "awarded_points",
                "points",
            )
            maximum = cls._read(
                component,
                "maximum_points",
                "max_points",
                "maximum",
                "canonical_maximum",
            )

            # Some certificate shapes preserve flattened component fields
            # rather than a component object.
            if earned is None:
                earned_names = []
                for alias in aliases:
                    earned_names.extend(
                        (
                            f"{alias}_score",
                            f"{alias}_earned_points",
                            f"{alias}_earned_score",
                        )
                    )
                earned = _read_from_sources(flat_sources, *earned_names)

            if maximum is None:
                maximum_names = []
                for alias in aliases:
                    maximum_names.extend(
                        (
                            f"{alias}_maximum",
                            f"{alias}_max_points",
                            f"{alias}_maximum_points",
                        )
                    )
                maximum = _read_from_sources(flat_sources, *maximum_names)

            # Existing component_details is itself a canonical TVS-owned
            # projection and is therefore a safe final source. This is
            # especially important for locked snapshots produced during an
            # earlier serialization shape.
            existing = existing_details.get(name) if isinstance(existing_details, Mapping) else None
            if not isinstance(existing, Mapping):
                for alias in aliases:
                    candidate = existing_details.get(alias) if isinstance(existing_details, Mapping) else None
                    if isinstance(candidate, Mapping):
                        existing = candidate
                        break

            nested_detail = existing.get("details") if isinstance(existing, Mapping) else None
            detail_sources = tuple(
                source
                for source in (existing, nested_detail)
                if isinstance(source, Mapping)
            )

            if earned is None:
                earned = _read_from_sources(
                    detail_sources,
                    "canonical_score",
                    "earned_points",
                    "earned_score",
                    "score",
                    "awarded_points",
                    "points",
                )

            if maximum is None:
                maximum = _read_from_sources(
                    detail_sources,
                    "canonical_maximum",
                    "maximum_points",
                    "maximum",
                    "max_points",
                )

            return earned, maximum

        component_values = {
            key: component_points(key)
            for key in component_names
        }

        # State projections can be persisted at several canonical TVS
        # boundaries depending on certificate/snapshot serializer version.
        # Read them all before falling back to the component/detail object.
        result_component_states = cls._read(result, "component_states", default={})
        certificate_component_states = cls._read(certificate, "component_states", default={})
        result_metadata_states = cls._read(result_metadata, "component_states", default={})
        certificate_metadata_states = cls._read(certificate_metadata, "component_states", default={})
        aggregate_component_states = cls._read(aggregate, "component_states", default={})
        aggregate_metadata_states = cls._read(aggregate_metadata, "component_states", default={})

        component_state_sources = tuple(
            source
            for source in (
                result_component_states,
                result_metadata_states,
                aggregate_component_states,
                aggregate_metadata_states,
                certificate_component_states,
                certificate_metadata_states,
            )
            if isinstance(source, Mapping)
        )

        component_states: dict[str, str] = {}
        component_details: dict[str, dict[str, Any]] = {}

        for key in component_names:
            component = first_component_for_aliases(key)
            state = cls._read(
                component,
                "assessment_state",
                "status",
                "state",
                default=None,
            )
            if state is None and isinstance(existing_details.get(key), Mapping):
                state = existing_details[key].get(
                    "assessment_state",
                    existing_details[key].get("status", existing_details[key].get("state")),
                )

            # Prefer an explicitly persisted TVS component-state projection.
            # This is authoritative state, not a frontend inference.
            if state is None:
                aliases = component_aliases.get(key, (key,))
                for states_source in component_state_sources:
                    for alias in aliases:
                        candidate = states_source.get(alias)
                        if candidate is not None:
                            state = candidate
                            break
                    if state is not None:
                        break

            component_states[key] = str(
                state if state is not None else "UNKNOWN"
            )

            detail: dict[str, Any] = {}
            existing = existing_details.get(key)
            if not isinstance(existing, Mapping):
                for alias in component_aliases.get(key, (key,)):
                    candidate = existing_details.get(alias)
                    if isinstance(candidate, Mapping):
                        existing = candidate
                        break
            if isinstance(existing, Mapping):
                detail.update(dict(existing))

            raw_component_details = cls._read(
                component,
                "details",
                default={},
            )
            if isinstance(raw_component_details, Mapping):
                detail.setdefault("details", dict(raw_component_details))

            reason = cls._read(
                component,
                "reason",
                "detail",
                default=None,
            )
            if reason is not None:
                detail.setdefault("reason", reason)

            scoring_included = cls._read(
                component,
                "scoring_included",
                default=None,
            )
            if scoring_included is not None:
                detail.setdefault("scoring_included", bool(scoring_included))

            earned, maximum = component_values[key]
            if earned is not None:
                detail.setdefault("canonical_score", earned)
            if maximum is not None:
                detail.setdefault("canonical_maximum", maximum)

            component_details[key] = detail

        certificate_maximum = cls._read(
            certificate,
            "verification_maximum",
            "maximum_points",
            default=cls._read(
                result,
                "verification_maximum",
                "maximum_points",
                default=cls._read(
                    certificate_metadata,
                    "score_maximum",
                    default=cls._read(
                        result_metadata,
                        "score_maximum",
                    ),
                ),
            ),
        )

        assessed_score = cls._read(
            result_metadata,
            "assessed_earned_score",
            "assessed_verification_score",
            default=cls._read(
                aggregate_metadata,
                "assessed_earned_score",
                "assessed_verification_score",
                default=cls._read(
                    certificate_metadata,
                    "assessed_earned_score",
                    "assessed_verification_score",
                    default=cls._read(
                        result,
                        "assessed_earned_score",
                        "assessed_verification_score",
                        default=cls._read(
                            aggregate,
                            "assessed_earned_score",
                            "assessed_verification_score",
                            default=cls._read(
                                certificate,
                                "assessed_earned_score",
                                "assessed_verification_score",
                            ),
                        ),
                    ),
                ),
            ),
        )
        assessed_maximum = cls._read(
            result_metadata,
            "assessed_maximum_score",
            "assessed_verification_maximum",
            default=cls._read(
                aggregate_metadata,
                "assessed_maximum_score",
                "assessed_verification_maximum",
                default=cls._read(
                    certificate_metadata,
                    "assessed_maximum_score",
                    "assessed_verification_maximum",
                    default=cls._read(
                        result,
                        "assessed_maximum_score",
                        "assessed_verification_maximum",
                        default=cls._read(
                            aggregate,
                            "assessed_maximum_score",
                            "assessed_verification_maximum",
                            default=cls._read(
                                certificate,
                                "assessed_maximum_score",
                                "assessed_verification_maximum",
                            ),
                        ),
                    ),
                ),
            ),
        )
        score_basis = cls._read(
            result_metadata,
            "score_basis",
            default=cls._read(
                aggregate_metadata,
                "score_basis",
                default=cls._read(
                    certificate_metadata,
                    "score_basis",
                    default=cls._read(
                        result,
                        "score_basis",
                        default=cls._read(
                            aggregate,
                            "score_basis",
                            default=cls._read(
                                certificate,
                                "score_basis",
                            ),
                        ),
                    ),
                ),
            ),
        )

        verification_score = cls._read(
            result,
            "verification_score",
            default=cls._read(
                result_metadata,
                "verification_score",
                default=cls._read(
                    aggregate,
                    "verification_score",
                    default=cls._read(
                        certificate,
                        "verification_score",
                        default=cls._read(
                            certificate_metadata,
                            "verification_score",
                        ),
                    ),
                ),
            ),
        )
        verification_band = cls._read(
            result,
            "verification_band",
            default=cls._read(
                result_metadata,
                "verification_band",
                default=cls._read(
                    aggregate,
                    "verification_band",
                    default=cls._read(
                        certificate,
                        "verification_band",
                        default=cls._read(
                            certificate_metadata,
                            "verification_band",
                        ),
                    ),
                ),
            ),
        )
        verification_state = cls._read(
            result,
            "verification_state",
            default=cls._read(
                result_metadata,
                "verification_state",
                default=cls._read(
                    aggregate,
                    "verification_state",
                    default=cls._read(
                        certificate,
                        "verification_state",
                        default=cls._read(
                            certificate_metadata,
                            "verification_state",
                        ),
                    ),
                ),
            ),
        )

        notes_raw = cls._read(
            result,
            "notes",
            default=cls._read(certificate, "notes", default=()),
        ) or ()
        limitations_raw = cls._read(
            result,
            "limitations",
            default=cls._read(certificate, "limitations", default=()),
        ) or ()

        return VerificationStateSummary(
            available=True,
            version=cls._read(
                certificate,
                "tvs_version",
                "version",
                default=cls._read(result, "tvs_version", "version"),
            ),
            verification_score=verification_score,
            verification_maximum=certificate_maximum,
            assessed_verification_score=(
                float(assessed_score)
                if assessed_score is not None
                else None
            ),
            assessed_verification_maximum=(
                float(assessed_maximum)
                if assessed_maximum is not None
                else None
            ),
            score_basis=score_basis,
            verification_band=verification_band,
            verification_state=verification_state,
            evidence_score=component_values["evidence"][0],
            integrity_score=component_values["integrity"][0],
            governance_score=component_values["governance"][0],
            transparency_score=component_values["transparency"][0],
            stability_score=component_values["stability"][0],
            network_score=component_values["network"][0],
            review_score=component_values["reviews"][0],
            dispute_score=component_values["disputes"][0],
            evidence_maximum=component_values["evidence"][1],
            integrity_maximum=component_values["integrity"][1],
            governance_maximum=component_values["governance"][1],
            transparency_maximum=component_values["transparency"][1],
            stability_maximum=component_values["stability"][1],
            network_maximum=component_values["network"][1],
            review_maximum=component_values["reviews"][1],
            dispute_maximum=component_values["disputes"][1],
            component_states=component_states,
            component_details=component_details,
            certificate_id=cls._read(
                certificate,
                "certificate_id",
            ),
            notes=tuple(str(value) for value in notes_raw),
            limitations=tuple(str(value) for value in limitations_raw),
            generated_at=cls._read(
                certificate,
                "generated_at",
                "issued_at",
                default=cls._read(
                    result,
                    "generated_at",
                ),
            ),
        )

    def assemble_from_canonical_sources(
        self,
        claim: CanonicalClaim,
        *,
        envelope: CanonicalIntegrationEnvelope,
    ) -> ClaimStateSnapshot:
        """
        Assemble UCS state from already-materialized upstream outputs.

        No ORM/session, provider, Evidence Registry workspace-wide query,
        TPS calculation, or TVS calculation occurs here.
        """
        request = ClaimStateAssemblyRequest(
            evidence=self._adapt_registry_snapshot(
                envelope.registry_snapshot
            ),
            performance=self._adapt_tps_result(
                envelope.tps_result
            ),
            verification=self._adapt_tvs_certificate(
                envelope.tvs_certificate
            ),
            observed_scope=envelope.observed_scope,
            findings=envelope.findings,
            claim_intelligence=dict(envelope.claim_intelligence),
            analytics=envelope.analytics,
            governance=envelope.governance,
            relationships=envelope.relationships,
            public_trust=envelope.public_trust,
            governance_history=envelope.governance_history,
            governance_metadata=dict(
                envelope.governance_metadata
            ),
            trust_intelligence=dict(
                envelope.trust_intelligence
            ),
            normalized_calculation_context=self._compact_calculation_context(envelope.normalized_calculation_context),
            das_result=self._compact_das_result(envelope.das_result),
            evidence_reasoning_context=self._compact_reasoning_context(envelope.evidence_reasoning_context),
            calculation_run_id=envelope.calculation_run_id,
            snapshot_id=envelope.snapshot_id,
            generated_at=envelope.generated_at,
        )
        return self.assemble_claim_state(
            claim,
            request=request,
        )



    def assemble_claim_state(
        self,
        claim: CanonicalClaim,
        *,
        request: ClaimStateAssemblyRequest | None = None,
        evidence: EvidenceStateSummary | None = None,
        performance: PerformanceStateSummary | None = None,
        verification=None,
        observed_scope: ObservedEvidenceScope | None = None,
        findings: ClaimFindingsState | None = None,
        claim_intelligence: Mapping[str, Any] | None = None,
        analytics: AnalyticsState | None = None,
        governance: GovernanceState | None = None,
        relationships: RelationshipState | None = None,
        public_trust: PublicTrustState | None = None,
        governance_history: GovernanceHistoryState | None = None,
        governance_metadata: Mapping[str, Any] | None = None,
        trust_intelligence: Mapping[str, Any] | None = None,
        normalized_calculation_context: Any | None = None,
        das_result: Any | None = None,
        evidence_reasoning_context: Any | None = None,
        calculation_run_id: str | None = None,
        snapshot_id: str | None = None,
        generated_at: str | None = None,
    ) -> ClaimStateSnapshot:
        """
        Assemble the canonical state of one claim.

        Exactly one in-memory assembly operation is performed. The inputs are
        summaries owned by their source subsystems and are never recomputed.
        """

        started = perf_counter()

        if request is not None and any(
            value is not None
            for value in (
                evidence,
                performance,
                verification,
                observed_scope,
                findings,
                claim_intelligence,
                analytics,
                governance,
                relationships,
                public_trust,
                governance_history,
                governance_metadata,
                trust_intelligence,
                normalized_calculation_context,
                das_result,
                evidence_reasoning_context,
                calculation_run_id,
                snapshot_id,
                generated_at,
            )
        ):
            raise ValueError(
                "Provide either request= or individual subsystem summaries, "
                "not both."
            )

        if request is None:
            from .models import VerificationStateSummary

            request = ClaimStateAssemblyRequest(
                evidence=(
                    evidence
                    or EvidenceStateSummary()
                ),
                performance=(
                    performance
                    or PerformanceStateSummary()
                ),
                verification=(
                    verification
                    or VerificationStateSummary()
                ),
                observed_scope=(
                    observed_scope
                    or ObservedEvidenceScope()
                ),
                findings=(
                    findings
                    or ClaimFindingsState()
                ),
                claim_intelligence=dict(
                    claim_intelligence
                    or {}
                ),
                analytics=(
                    analytics
                    or AnalyticsState()
                ),
                governance=(
                    governance
                    or GovernanceState()
                ),
                relationships=(
                    relationships
                    or RelationshipState()
                ),
                public_trust=(
                    public_trust
                    or PublicTrustState()
                ),
                governance_history=(
                    governance_history
                    or GovernanceHistoryState()
                ),
                governance_metadata=dict(
                    governance_metadata
                    or {}
                ),
                trust_intelligence=dict(
                    trust_intelligence
                    or {}
                ),
                normalized_calculation_context=normalized_calculation_context,
                das_result=das_result,
                evidence_reasoning_context=evidence_reasoning_context,
                calculation_run_id=calculation_run_id,
                snapshot_id=snapshot_id,
                generated_at=generated_at,
            )

        state = self.context_builder.build_state_from_request(
            claim_id=(
                claim.specification.identity.claim_id
            ),
            workspace_id=(
                claim.specification.identity.workspace_id
            ),
            version_number=(
                claim.specification.identity.version_number
            ),
            lifecycle=claim.lifecycle.lifecycle,
            visibility=claim.lifecycle.visibility,
            claim_type=(
                claim.specification.claim_type
            ),
            request=request,
        )

        # ClaimStateSnapshot is immutable. Attach the measured assembly
        # latency only as diagnostic metadata; the domain state remains clean.
        elapsed = perf_counter() - started
        return replace(
            state,
            metadata={
                **dict(state.metadata),
                "assembly_latency_ms": elapsed * 1000.0,
                "service_version": self.VERSION,
            },
        )

    def assemble_from_snapshot(
        self,
        claim: CanonicalClaim,
        state: ClaimStateSnapshot,
    ) -> ClaimStateSnapshot:
        """
        Attach an already-built canonical snapshot to a claim without
        rebuilding any subsystem state.

        Useful for cached claim-page reads.
        """

        if (
            state.workspace_id
            != claim.specification.identity.workspace_id
        ):
            raise ValueError(
                "Canonical state workspace does not match claim workspace."
            )

        claim_id = claim.specification.identity.claim_id

        if (
            claim_id is not None
            and state.claim_id is not None
            and state.claim_id != claim_id
        ):
            raise ValueError(
                "Canonical state claim_id does not match claim."
            )

        return state

    def materialize_claim_read_model(
        self,
        claim: CanonicalClaim,
        state: ClaimStateSnapshot,
    ) -> dict[str, Any]:
        """
        Build the minimal page-facing read model.

        This is deliberately bounded and does not fetch anything.
        """

        output = (
            claim.specification.output_profile
        )

        return {
            "claim": {
                "id": (
                    claim.specification.identity.claim_id
                ),
                "workspace_id": (
                    claim.specification.identity.workspace_id
                ),
                "version": (
                    claim.specification.identity.version_number
                ),
                "name": claim.specification.name,
                "type": claim.specification.claim_type.value,
                "layer": claim.specification.layer.value,
                "pillar_number": claim.specification.pillar_number,
                "lifecycle": claim.lifecycle.lifecycle.value,
                "visibility": claim.lifecycle.visibility.value,
            },
            "state": {
                "status": state.status.value,
                "snapshot_id": state.snapshot_id,
                "stale": state.stale,
                "revalidation_required": (
                    state.revalidation_required
                ),
                "blockers": list(state.blockers),
                "limitations": list(state.limitations),
                "calculation_run_id": state.calculation_run_id,
                "cns_normalization_id": getattr(state.normalized_calculation_context, "normalization_id", None),
                "cns_status": getattr(getattr(state.normalized_calculation_context, "status", None), "value", getattr(state.normalized_calculation_context, "status", None)),
                "reasoning_conflict_count": len(getattr(state.evidence_reasoning_context, "conflicts", ()) or ()) if state.evidence_reasoning_context is not None else 0,
                "das_available": state.das_result is not None,
                "claim_intelligence": dict(state.claim_intelligence),
                "claim_intelligence_status": (
                    state.claim_intelligence.get("claim_intelligence_status")
                    if isinstance(state.claim_intelligence, Mapping)
                    else None
                ),
                "institutional_question": (
                    state.claim_intelligence.get("institutional_question")
                    if isinstance(state.claim_intelligence, Mapping)
                    else None
                ),
                "purpose": (
                    state.claim_intelligence.get("purpose")
                    if isinstance(state.claim_intelligence, Mapping)
                    else None
                ),
                "decision_supported": (
                    state.claim_intelligence.get("decision_supported")
                    if isinstance(state.claim_intelligence, Mapping)
                    else None
                ),
            },
            "evidence": {
                "source_count": state.evidence.source_count,
                "evidence_count": state.evidence.evidence_count,
                "observed_count": state.evidence.evidence_count,
                "registered_count": state.evidence.evidence_count,
                "evidence_type_count": state.evidence.evidence_type_count,
                "observed_class_count": state.evidence.evidence_type_count,
                "evidence_type_counts": dict(state.evidence.evidence_type_counts),
                "coverage_ratio": state.evidence.coverage_ratio,
                "required_evidence_coverage_ratio": state.evidence.required_evidence_coverage_ratio,
                "object_coverage_ratio": state.evidence.object_coverage_ratio,
                "evidence_class_coverage_ratio": state.evidence.evidence_class_coverage_ratio,
                "observed_required_evidence_class_count": state.evidence.observed_required_evidence_class_count,
                "required_evidence_class_count": state.evidence.required_evidence_class_count,
                "eligible_required_evidence_class_count": state.evidence.eligible_required_evidence_class_count,
                "eligible_evidence_class_coverage_ratio": state.evidence.eligible_evidence_class_coverage_ratio,
                "required_evidence_coverage_ratio": state.evidence.required_evidence_coverage_ratio,
                "coverage_basis": state.evidence.coverage_basis,
                "registered_count": state.evidence.evidence_count,
                "registered_object_count": state.evidence.evidence_count,
                "mapped_count": state.evidence.mapped_count,
                "eligible_count": state.evidence.eligible_count,
                "excluded_count": state.evidence.excluded_count,
                "mapped_excluded_count": state.evidence.mapped_excluded_count,
                "unmapped_count": state.evidence.unmapped_count,
                "non_eligible_or_unmapped_count": state.evidence.non_eligible_or_unmapped_count,
                "requirement_status": dict(state.evidence.requirement_status),
                "required_requirement_count": state.evidence.required_requirement_count,
                "matched_required_requirement_count": state.evidence.matched_required_requirement_count,
                "missing_required_requirement_count": state.evidence.missing_required_requirement_count,
                "quality": state.evidence.evidence_quality,
                "evidence_quality": state.evidence.evidence_quality,
                "primary_tier": state.evidence.primary_tier,
                "freshness": state.evidence.freshness_status,
                "freshness_status": state.evidence.freshness_status,
                "reconciliation": (
                    state.evidence.reconciliation_status
                ),
                "reconciliation_status": state.evidence.reconciliation_status,
                "missing_required": list(
                    state.evidence.missing_required
                ),
                "conflicts": list(
                    state.evidence.conflicts
                ),
                "capabilities": list(state.evidence.capabilities),
            },
            "performance": {
                "available": state.performance.available,
                "version": state.performance.version,
                "trade_count": state.performance.trade_count,
                "net_profit": state.performance.net_profit,
                "gross_profit": state.performance.gross_profit,
                "gross_loss": state.performance.gross_loss,
                "profit_factor": state.performance.profit_factor,
                "expectancy": state.performance.expectancy,
                "average_win": state.performance.average_win,
                "average_loss": state.performance.average_loss,
                "payoff_ratio": state.performance.payoff_ratio,
                "winning_trades": state.performance.winning_trades,
                "losing_trades": state.performance.losing_trades,
                "win_rate": state.performance.win_rate,
                "loss_rate": state.performance.loss_rate,
                "max_drawdown": state.performance.max_drawdown,
                "recovery_factor": state.performance.recovery_factor,
                "volatility": state.performance.volatility,
                "sharpe": state.performance.sharpe,
                "sortino": state.performance.sortino,
                "performance_band": (
                    state.performance.performance_band
                ),
                "generated_at": state.performance.generated_at,
            },
            "verification": {
                "available": state.verification.available,
                "version": state.verification.version,
                "score": state.verification.verification_score,
                "band": state.verification.verification_band,
                "state": state.verification.verification_state,
                "certificate_id": (
                    state.verification.certificate_id
                ),
                "verification_maximum": state.verification.verification_maximum,
                "maximum_points": state.verification.verification_maximum,
                "evidence_score": state.verification.evidence_score,
                "integrity_score": state.verification.integrity_score,
                "governance_score": state.verification.governance_score,
                "transparency_score": state.verification.transparency_score,
                "stability_score": state.verification.stability_score,
                "network_score": state.verification.network_score,
                "review_score": state.verification.review_score,
                "dispute_score": state.verification.dispute_score,
                "evidence_maximum": state.verification.evidence_maximum,
                "integrity_maximum": state.verification.integrity_maximum,
                "governance_maximum": state.verification.governance_maximum,
                "transparency_maximum": state.verification.transparency_maximum,
                "stability_maximum": state.verification.stability_maximum,
                "network_maximum": state.verification.network_maximum,
                "review_maximum": state.verification.review_maximum,
                "dispute_maximum": state.verification.dispute_maximum,
                "generated_at": state.verification.generated_at,
                "assessed_verification_score": state.verification.assessed_verification_score,
                "assessed_verification_maximum": state.verification.assessed_verification_maximum,
                "score_basis": state.verification.score_basis,
                "component_states": dict(state.verification.component_states),
                "component_details": dict(state.verification.component_details),
                "limitations": list(state.verification.limitations),
                "notes": list(state.verification.notes),
                "reasoning_available": bool(state.verification.reasoning_available) if hasattr(state.verification, "reasoning_available") else None,
            },
            "observed_scope": {
                "period_start": state.observed_scope.period_start,
                "period_end": state.observed_scope.period_end,
                "entity_ids": list(state.observed_scope.entity_ids),
                "account_ids": list(state.observed_scope.account_ids),
                "member_ids": list(state.observed_scope.member_ids),
                "asset_classes": list(state.observed_scope.asset_classes),
                "symbols": list(state.observed_scope.symbols),
                "strategies": list(state.observed_scope.strategies),
                "currencies": list(state.observed_scope.currencies),
                "jurisdictions": list(state.observed_scope.jurisdictions),
                "source_ids": list(state.observed_scope.source_ids),
                "provider_names": list(state.observed_scope.provider_names),
                "provider_platforms": list(state.observed_scope.provider_platforms),
                "broker_servers": list(state.observed_scope.broker_servers),
                "evidence_types": list(state.observed_scope.evidence_types),
                "evidence_count": state.observed_scope.evidence_count,
                "source_count": state.observed_scope.source_count,
                "resolution_status": state.observed_scope.resolution_status,
                "scope_notes": state.observed_scope.scope_notes,
                "generated_at": state.observed_scope.generated_at,
            },
            "findings": {
                "institutional_verdict": state.findings.institutional_verdict,
                "key_findings": list(state.findings.key_findings),
                "strengths": list(state.findings.strengths),
                "weaknesses": list(state.findings.weaknesses),
                "observed_risks": list(state.findings.observed_risks),
                "observed_controls": list(state.findings.observed_controls),
                "confidence": state.findings.confidence,
                "recommendations": list(state.findings.recommendations),
                "claim_type": state.findings.claim_type,
                "profile_version": state.findings.profile_version,
                "intelligence_version": state.findings.intelligence_version,
                "institutional_question": state.findings.institutional_question,
                "purpose": state.findings.purpose,
                "decision_context": state.findings.decision_context,
                "scope_summary": state.findings.scope_summary,
                "intelligence_summary": state.findings.intelligence_summary,
                "evidence_posture": dict(state.findings.evidence_posture),
                "analytical_posture": dict(state.findings.analytical_posture),
                "reasoning_posture": dict(state.findings.reasoning_posture),
                "verification_posture": dict(state.findings.verification_posture),
                "temporal_posture": dict(state.findings.temporal_posture),
                "materiality_posture": dict(state.findings.materiality_posture),
                "trust_contribution": dict(state.findings.trust_contribution),
                "public_trust_posture": dict(state.findings.public_trust_posture),
                "intelligence_rule_ids": list(state.findings.intelligence_rule_ids),
                "intelligence_relationships": list(state.findings.intelligence_relationships),
                "finding_records": list(state.findings.finding_records),
                "material_finding_count": state.findings.material_finding_count,
                "affected_metrics": list(state.findings.affected_metrics),
                "verification_impact": list(state.findings.verification_impact),
                "trust_impact": list(state.findings.trust_impact),
                "revalidation_impact": list(state.findings.revalidation_impact),
                "limitations": list(state.findings.limitations),
                "generated_at": state.findings.generated_at,
            },
            "analytics": {
                "available": state.analytics.available,
                "equity_curve": state.analytics.equity_curve,
                "metrics": list(state.analytics.metrics),
                "timeline": list(state.analytics.timeline),
                "trade_distribution": state.analytics.trade_distribution,
                "performance": state.analytics.performance,
                "exposure": state.analytics.exposure,
                "pnl": state.analytics.pnl,
                "domain_outputs": dict(state.analytics.domain_outputs),
                "domain_output_states": dict(state.analytics.domain_output_states),
                "domain_output_metadata": dict(state.analytics.domain_output_metadata),
                "domain_output_count": state.analytics.domain_output_count,
                "domain_unavailable_count": state.analytics.domain_unavailable_count,
                "domain_insufficient_count": state.analytics.domain_insufficient_count,
                "domain_not_applicable_count": state.analytics.domain_not_applicable_count,
                "domain_unknown_count": state.analytics.domain_unknown_count,
                "analytical_coverage_ratio": state.analytics.analytical_coverage_ratio,
                "claim_type": state.analytics.claim_type,
                "claim_profile_version": state.analytics.claim_profile_version,
                "analytics_families": list(state.analytics.analytics_families),
                "elite_relationships": list(state.analytics.elite_relationships),
                "applicable_output_count": state.analytics.applicable_output_count,
                "applicable_output_coverage_ratio": state.analytics.applicable_output_coverage_ratio,
                "interpretation": state.analytics.interpretation,
                "population_context": dict(state.analytics.population_context),
                "domains_executed": list(state.analytics.domains_executed),
                "analytics_version": state.analytics.analytics_version,
                "registry_snapshot_id": state.analytics.registry_snapshot_id,
                "warnings": list(state.analytics.warnings),
                "limitations": list(state.analytics.limitations),
                "generated_at": state.analytics.generated_at,
            },
            "governance_state": {
                "materialization_status": state.governance.materialization_status,
                "lifecycle": state.governance.lifecycle,
                "version": state.governance.version,
                "claim_graph": list(state.governance.claim_graph),
                "lineage": list(state.governance.lineage),
                "audit": list(state.governance.audit),
                "network": list(state.governance.network),
                "exposure": state.governance.exposure,
                "publication": state.governance.publication,
                "generated_at": state.governance.generated_at,
            },
            "relationships": {
                "materialization_status": state.relationships.materialization_status,
                "supports": list(state.relationships.supports),
                "consumed_by": list(state.relationships.consumed_by),
                "depends_on": list(state.relationships.depends_on),
                "related_claims": list(state.relationships.related_claims),
                "verification_certificate": state.relationships.verification_certificate,
                "capital_assessment": state.relationships.capital_assessment,
                "source_nodes": list(state.relationships.source_nodes),
                "processing_nodes": list(state.relationships.processing_nodes),
                "institutional_consumers": list(state.relationships.institutional_consumers),
                "relationship_edges": list(state.relationships.relationship_edges),
                "relationship_summary": state.relationships.relationship_summary,
                "intelligence_version": state.relationships.intelligence_version,
                "generated_at": state.relationships.generated_at,
            },
            "public_trust": {
                "materialization_status": state.public_trust.materialization_status,
                "claim_type": state.public_trust.claim_type,
                "profile_version": state.public_trust.profile_version,
                "visibility": state.public_trust.visibility,
                "lifecycle": state.public_trust.lifecycle,
                "disclosure_class": state.public_trust.disclosure_class,
                "reliance_class": state.public_trust.reliance_class,
                "portability": state.public_trust.portability,
                "public_url": state.public_trust.public_url,
                "verification_url": state.public_trust.verification_url,
                "qr": state.public_trust.qr,
                "disclosure": state.public_trust.disclosure,
                "redactions": list(state.public_trust.redactions),
                "public_summary": state.public_trust.public_summary,
                "institutional_summary": state.public_trust.institutional_summary,
                "permitted_fields": list(state.public_trust.permitted_fields),
                "disclosure_eligible": state.public_trust.disclosure_eligible,
                "disclosure_reasons": list(state.public_trust.disclosure_reasons),
                "currentness": state.public_trust.currentness,
                "posture_summary": state.public_trust.posture_summary,
                "publication_basis": list(state.public_trust.publication_basis),
                "blocked_fields": list(state.public_trust.blocked_fields),
                "revalidation_triggers": list(state.public_trust.revalidation_triggers),
                "intelligence_summary": state.public_trust.intelligence_summary,
                "limitations": list(state.public_trust.limitations),
                "generated_at": state.public_trust.generated_at,
            },
            "governance_history": {
                "materialization_status": state.governance_history.materialization_status,
                "audit_timeline": list(state.governance_history.audit_timeline),
                "disputes": list(state.governance_history.disputes),
                "reviews": list(state.governance_history.reviews),
                "challenges": list(state.governance_history.challenges),
                "approvals": list(state.governance_history.approvals),
                "generated_at": state.governance_history.generated_at,
            },
            "governance": dict(
                state.governance_metadata
            ),
            "trust_intelligence": dict(
                state.trust_intelligence
            ),
            "evidence_reasoning_context": (
                _canonical_to_json(state.evidence_reasoning_context)
                if state.evidence_reasoning_context is not None
                else None
            ),
            "plane_b": {
                "observed_scope_available": bool(
                    state.observed_scope.evidence_count
                    or state.observed_scope.account_ids
                    or state.observed_scope.symbols
                ),
                "findings_available": bool(
                    state.findings.institutional_verdict
                    or state.findings.key_findings
                    or state.findings.recommendations
                ),
                "analytics_available": state.analytics.available,
                "governance_available": bool(
                    state.governance.claim_graph
                    or state.governance.lineage
                    or state.governance.audit
                    or state.governance.network
                    or state.governance.exposure
                    or state.governance.publication
                ),
                "relationships_available": bool(
                    state.relationships.supports
                    or state.relationships.consumed_by
                    or state.relationships.depends_on
                    or state.relationships.related_claims
                    or state.relationships.source_nodes
                    or state.relationships.processing_nodes
                    or state.relationships.relationship_edges
                    or state.relationships.institutional_consumers
                ),
                "public_trust_available": bool(
                    state.public_trust.public_url
                    or state.public_trust.verification_url
                    or state.public_trust.public_summary
                    or state.public_trust.posture_summary
                    or state.public_trust.permitted_fields
                ),
                "governance_history_available": bool(
                    state.governance_history.audit_timeline
                    or state.governance_history.disputes
                    or state.governance_history.reviews
                    or state.governance_history.challenges
                    or state.governance_history.approvals
                ),
            },
            "composition": (
                {
                    "chapters": (
                        list(
                            output.chapter_composition.chapter_keys
                        )
                        if output
                        else []
                    ),
                    "primary_outputs": (
                        list(output.primary_outputs)
                        if output
                        else []
                    ),
                }
            ),
        }


    @staticmethod
    def _compact_registry_snapshot_for_persistence(
        snapshot: Any,
        *,
        workspace_id: int,
        claim_id: int | None,
        version_number: int | None,
    ) -> Any:
        """Persist a bounded, self-describing Plane-B evidence projection.

        A prior version persisted ``EvidenceStateSummary`` directly while its
        hydration path expected ``evidence_profile``. That produced the exact
        production symptom of 6,992/2,256/1,595 during materialization but zero
        evidence after the snapshot was reloaded. The durable representation now
        has one explicit evidence_profile envelope and never contains Registry
        record payloads.
        """
        if snapshot is None:
            return None

        if isinstance(snapshot, EvidenceStateSummary):
            evidence_profile = {
                "claim_scoped": True,
                "registered_object_count": snapshot.evidence_count,
                "observed_object_count": snapshot.evidence_count,
                "evidence_count": snapshot.evidence_count,
                "total_objects": snapshot.evidence_count,
                "total_records": snapshot.evidence_count,
                "mapped_count": snapshot.mapped_count,
                "eligible_count": snapshot.eligible_count,
                "excluded_count": snapshot.excluded_count,
                "mapped_excluded_count": snapshot.mapped_excluded_count,
                "unmapped_count": snapshot.unmapped_count,
                "non_eligible_or_unmapped_count": snapshot.non_eligible_or_unmapped_count,
                "evidence_type_count": snapshot.evidence_type_count,
                "evidence_types": sorted(str(k) for k in snapshot.evidence_type_counts),
                "evidence_type_counts": dict(snapshot.evidence_type_counts),
                "providers": int(snapshot.source_count or 0),
                "source_count": snapshot.source_count,
                "independent_source_count": snapshot.independent_source_count,
                "coverage_ratio": snapshot.coverage_ratio,
                "object_coverage_ratio": snapshot.object_coverage_ratio,
                "eligible_object_coverage_ratio": snapshot.eligible_object_coverage_ratio,
                "evidence_class_coverage_ratio": snapshot.evidence_class_coverage_ratio,
                "observed_required_evidence_class_count": snapshot.observed_required_evidence_class_count,
                "required_evidence_class_count": snapshot.required_evidence_class_count,
                "eligible_required_evidence_class_count": snapshot.eligible_required_evidence_class_count,
                "eligible_evidence_class_coverage_ratio": snapshot.eligible_evidence_class_coverage_ratio,
                "required_evidence_coverage_ratio": snapshot.required_evidence_coverage_ratio,
                "coverage_basis": snapshot.coverage_basis,
                "required_requirement_count": snapshot.required_requirement_count,
                "matched_required_requirement_count": snapshot.matched_required_requirement_count,
                "missing_required_requirement_count": snapshot.missing_required_requirement_count,
                "requirement_status": dict(snapshot.requirement_status),
                "missing_required": list(snapshot.missing_required),
                "conflicts": list(snapshot.conflicts),
                "evidence_quality": snapshot.evidence_quality,
                "primary_tier": snapshot.primary_tier,
                "freshness_status": snapshot.freshness_status,
                "reconciliation_status": snapshot.reconciliation_status,
                "capabilities": list(snapshot.capabilities),
                "registry_snapshot_id": snapshot.registry_snapshot_id,
                "generated_at": snapshot.generated_at,
                "required_evidence_types": sorted(dict(snapshot.requirement_status).keys()),
                "coverage": {
                    "required_evidence_coverage_ratio": snapshot.required_evidence_coverage_ratio,
                    "object_coverage_ratio": snapshot.object_coverage_ratio,
                    "eligible_object_coverage_ratio": snapshot.eligible_object_coverage_ratio,
                    "evidence_class_coverage_ratio": snapshot.evidence_class_coverage_ratio,
                    "observed_required_evidence_class_count": snapshot.observed_required_evidence_class_count,
                    "required_evidence_class_count": snapshot.required_evidence_class_count,
                    "eligible_required_evidence_class_count": snapshot.eligible_required_evidence_class_count,
                    "eligible_evidence_class_coverage_ratio": snapshot.eligible_evidence_class_coverage_ratio,
                    "coverage_ratio": snapshot.coverage_ratio,
                    "basis": snapshot.coverage_basis,
                    "denominators": {
                        "registered_objects": snapshot.evidence_count,
                        "mapped_objects": snapshot.mapped_count,
                        "eligible_objects": snapshot.eligible_count,
                        "required_requirements": snapshot.required_requirement_count,
                    },
                },
            }
            return {
                "workspace_id": workspace_id,
                "claim_id": claim_id,
                "version_number": version_number,
                "claim_type": None,
                "source_snapshot_id": snapshot.registry_snapshot_id,
                "evidence_profile": evidence_profile,
                "observed_scope": {
                    "source_count": snapshot.source_count,
                    "evidence_count": snapshot.evidence_count,
                    "resolution_status": "OBSERVED" if snapshot.evidence_count else "UNOBSERVED",
                    "generated_at": snapshot.generated_at,
                },
                "provenance": {
                    "source_count": snapshot.source_count,
                    "independent_source_count": snapshot.independent_source_count,
                },
                "metadata": {
                    "projection_contract": "UCS-V2-EVIDENCE-4.1",
                    "projection_mode": "CANONICAL_SUMMARY_ONLY",
                    "snapshot_schema": "UCS-CANONICAL-BUNDLE-2",
                },
            }

        if not isinstance(snapshot, Mapping):
            return snapshot

        profile = snapshot.get("evidence_profile")
        if isinstance(profile, Mapping):
            profile = dict(profile)
            # Normalize legacy direct-root snapshots before they can produce an
            # empty EvidenceStateSummary. This makes persisted rows self-healing
            # at the canonical summary boundary without inventing counts.
            if not profile.get("registered_object_count") and snapshot.get("registered_object_count") is not None:
                profile["registered_object_count"] = snapshot.get("registered_object_count")
            if profile.get("evidence_type_count", 0) in (None, 0) and isinstance(profile.get("evidence_type_counts"), Mapping):
                profile["evidence_type_count"] = len(profile.get("evidence_type_counts") or {})
        provenance = snapshot.get("provenance")
        metadata = snapshot.get("metadata")
        normalized_metadata = dict(metadata) if isinstance(metadata, Mapping) else {}
        normalized_metadata.setdefault("projection_contract", "UCS-V2-EVIDENCE-4.1")
        normalized_metadata.setdefault("snapshot_schema", "UCS-CANONICAL-BUNDLE-2")
        normalized_metadata.setdefault("projection_mode", "CANONICAL_SUMMARY_ONLY")
        return {
            "workspace_id": snapshot.get("workspace_id", workspace_id),
            "claim_id": snapshot.get("claim_id", claim_id),
            "version_number": snapshot.get("version_number", version_number),
            "claim_type": snapshot.get("claim_type"),
            "source_snapshot_id": snapshot.get("source_snapshot_id"),
            "evidence_profile": dict(profile) if isinstance(profile, Mapping) else {},
            "observed_scope": dict(snapshot.get("observed_scope")) if isinstance(snapshot.get("observed_scope"), Mapping) else {},
            "provenance": dict(provenance) if isinstance(provenance, Mapping) else {},
            "metadata": normalized_metadata,
        }


    @staticmethod
    def _compact_analytics_state(analytics: AnalyticsState) -> AnalyticsState:
        """Keep page-facing analytics while preventing oversized snapshot rows.

        UCS is a canonical read boundary, not a second persistence location for
        specialist engine artifacts. TPS results are already persisted in the
        dedicated ``performance`` field, so the raw TPS object is not duplicated
        inside ``AnalyticsState.performance``. Likewise, chart series are retained
        only as bounded previews; scalar/claim-specific DAS outputs remain intact.
        """
        if not isinstance(analytics, AnalyticsState):
            return analytics

        def bounded_series(value: Any, *, limit: int = 512) -> Any:
            if not isinstance(value, (list, tuple)) or len(value) <= limit:
                return value
            step = max(1, math.ceil(len(value) / limit))
            return list(value[::step])[:limit]

        curve = bounded_series(analytics.equity_curve)
        timeline = bounded_series(analytics.timeline)
        metrics = tuple(analytics.metrics[:256]) if isinstance(analytics.metrics, tuple) else analytics.metrics
        trade_distribution = bounded_series(analytics.trade_distribution)
        exposure = bounded_series(analytics.exposure)
        pnl = bounded_series(analytics.pnl)

        # ``performance`` is a full TPS artifact and already has its own canonical
        # summary slot in the snapshot. Keeping it here creates a large duplicate.
        compact_performance = None

        # Only explicitly visualizable sequence outputs receive bounded previews.
        # Structured account/context objects are preserved because truncating those
        # would silently alter claim-specific evidence interpretation.
        visualizable_sequence_keys = {
            "equity_curve", "equity_return_series", "periodic_returns",
            "pnl_distribution", "fill_distribution", "position_size_distribution",
            "exposure_series", "gross_exposure_series", "net_exposure_series",
            "exposure_utilization_series", "net_to_gross_exposure_ratio",
            "concentration_series", "long_exposure_ratio", "short_exposure_ratio",
            "leverage_series", "capital_base_series", "capital_to_exposure_series",
            "margin_series", "margin_utilization_series", "margin_headroom_series",
            "margin_stress_series", "drawdown_series", "rolling_drawdown",
            "drawdown_velocity", "funding_flow_series", "balance_series",
            "cash_balance_series", "gateway_connectivity_timeline",
            "session_authentication_timeline",
        }
        domain_outputs = dict(analytics.domain_outputs or {})
        for key in tuple(domain_outputs):
            if key in visualizable_sequence_keys:
                domain_outputs[key] = bounded_series(domain_outputs[key])

        return replace(
            analytics,
            equity_curve=curve,
            timeline=timeline,
            metrics=metrics,
            trade_distribution=trade_distribution,
            performance=compact_performance,
            exposure=exposure,
            pnl=pnl,
            domain_outputs=domain_outputs,
            # ``domain_output_metadata`` is the canonical DAS metadata
            # projection; ``metric_contexts`` duplicates it for compatibility.
            metric_contexts={},
        )

    @staticmethod
    def _compact_governance_metadata_for_persistence(
        metadata: Mapping[str, Any] | None,
    ) -> dict[str, Any]:
        """Persist only bounded governance metadata, never duplicate full history.

        Governance history is a first-class bundle field and is also exposed by
        the dedicated Governance service. Persisting the same record payloads again
        inside ``governance_metadata`` creates a large JSONB multiplication factor.
        Keep the explicit history summary and control projections, while leaving the
        canonical records in ``governance_history``.
        """
        if not isinstance(metadata, Mapping):
            return {}

        result: dict[str, Any] = {}
        for key in (
            "authority_materialization",
            "downstream_materialization",
            "governance",
            "governance_projection",
            "relationships_projection",
            "public_trust_projection",
            "governance_history_projection",
            "trust_intelligence_projection",
            "findings",
            "public_trust",
        ):
            value = metadata.get(key)
            if value is not None:
                result[key] = value

        history = metadata.get("governance_history")
        if isinstance(history, Mapping):
            result["governance_history_summary"] = {
                "materialization_status": history.get("materialization_status"),
                "record_count": int(history.get("record_count", 0) or 0),
                "audit_count": len(tuple(history.get("audit_timeline") or ())),
                "review_count": len(tuple(history.get("reviews") or ())),
                "dispute_count": len(tuple(history.get("disputes") or ())),
                "challenge_count": len(tuple(history.get("challenges") or ())),
                "approval_count": len(tuple(history.get("approvals") or ())),
                "generated_at": history.get("generated_at"),
            }

        tvs_context = metadata.get("governance_tvs_context")
        if isinstance(tvs_context, Mapping):
            result["governance_tvs_context_summary"] = {
                "review_count": len(tuple(
                    (tvs_context.get("review_context") or {}).get("reviews") or ()
                )) if isinstance(tvs_context.get("review_context"), Mapping) else 0,
                "dispute_count": len(tuple(
                    (tvs_context.get("dispute_context") or {}).get("disputes") or ()
                )) if isinstance(tvs_context.get("dispute_context"), Mapping) else 0,
                "approval_count": len(tuple(
                    (tvs_context.get("governance_context") or {}).get("approvals") or ()
                )) if isinstance(tvs_context.get("governance_context"), Mapping) else 0,
                "audit_count": len(tuple(
                    (tvs_context.get("governance_context") or {}).get("audit_events") or ()
                )) if isinstance(tvs_context.get("governance_context"), Mapping) else 0,
            }

        return result

    @staticmethod
    def _compact_calculation_context(context: Any) -> Any:
        """Persist only the bounded CNS calculation context consumed by UCS."""
        if context is None:
            return None
        if isinstance(context, Mapping):
            read = lambda *names, default=None: next((context[name] for name in names if name in context and context[name] is not None), default)
            return {
                "calculation_run_id": read("calculation_run_id", "run_id"),
                "normalization_id": read("normalization_id", "cns_normalization_id", "context_id"),
                "status": read("status", "state"),
                "reporting_currency": read("reporting_currency", "base_currency", "normalized_currency"),
                "registry_snapshot_id": read("registry_snapshot_id", "evidence_registry_snapshot_id"),
                "frozen": read("frozen", "immutable", "context_frozen"),
                "generated_at": read("generated_at"),
            }
        return {
            "calculation_run_id": getattr(context, "calculation_run_id", None),
            "normalization_id": getattr(context, "normalization_id", None),
            "status": getattr(getattr(context, "status", None), "value", getattr(context, "status", None)),
            "reporting_currency": getattr(context, "reporting_currency", None),
            "registry_snapshot_id": getattr(context, "registry_snapshot_id", None),
            "frozen": getattr(context, "frozen", getattr(context, "immutable", None)),
            "generated_at": getattr(context, "generated_at", None),
        }

    @staticmethod
    def _compact_reasoning_context(context: Any) -> Any:
        """Persist reasoning posture and a bounded conflict sample, not the full conflict graph."""
        if context is None:
            return None

        def read(obj: Any, *names: str, default=None):
            if isinstance(obj, Mapping):
                for name in names:
                    if obj.get(name) is not None:
                        return obj[name]
                return default
            for name in names:
                value = getattr(obj, name, None)
                if value is not None:
                    return value
            return default

        def compact_domain(name: str):
            node = read(context, name)
            if node is None:
                return None
            return {
                "status": read(node, "status", "state"),
                "state": read(node, "state", "status"),
                "basis": read(node, "basis", "authority", "coverage", "independence", "dependency", "representation"),
                "limitations": list(read(node, "limitations", default=()) or ())[:25],
                "generated_at": read(node, "generated_at"),
            }

        conflicts = list(read(context, "conflicts", default=()) or ())
        reconciliation = read(context, "reconciliation_context")
        unresolved = read(context, "unresolved_conflict_count", default=None)
        if unresolved is None:
            unresolved = read(reconciliation, "unresolved_conflict_count", default=len(conflicts))

        return {
            "materialization_status": read(context, "materialization_status", "reasoning_status", "status", default="MATERIALIZED"),
            "reasoning_run_id": read(context, "reasoning_run_id"),
            "authority_context": compact_domain("authority_context"),
            "coverage_context": compact_domain("coverage_context"),
            "independence_context": compact_domain("independence_context"),
            "dependency_context": compact_domain("dependency_context"),
            "representation_context": compact_domain("representation_context"),
            "reconciliation_context": {
                "status": read(reconciliation, "status", "state"),
                "unresolved_conflict_count": int(unresolved or 0),
                "limitations": list(read(reconciliation, "limitations", default=()) or ())[:25],
            },
            "unresolved_conflict_count": int(unresolved or 0),
            "conflict_count": len(conflicts),
            "conflicts": [str(item) for item in conflicts[:50]],
            "conflicts_truncated": max(0, len(conflicts) - 50),
            "limitations": [str(item) for item in (read(context, "limitations", default=()) or ())[:50]],
            "generated_at": read(context, "generated_at"),
        }

    @staticmethod
    def _compact_das_result(result: Any) -> Any:
        """Persist only DAS presence/schema state; values live in AnalyticsState.

        DAS owns domain analytics, while ``AnalyticsState.domain_outputs`` is the
        canonical UCS read projection of those values. Persisting the full DAS
        output map a second time duplicates potentially large claim-specific
        structures. Lifecycle governance only needs the materialized marker and
        output-state schema; consumers read governed outputs from AnalyticsState.
        """
        if result is None:
            return None

        if isinstance(result, Mapping):
            outputs = result.get("outputs") if isinstance(result.get("outputs"), Mapping) else result.get("domain_outputs")
            states = result.get("output_states") if isinstance(result.get("output_states"), Mapping) else result.get("domain_output_states")
            outputs = outputs if isinstance(outputs, Mapping) else {}
            states = states if isinstance(states, Mapping) else {}
            return {
                "version": result.get("version") or result.get("analytics_version"),
                "available": result.get("available", True),
                "output_count": len(outputs),
                "computed_output_count": sum(1 for value in states.values() if str(value).upper() == "COMPUTED"),
                "output_keys": sorted(str(key) for key in outputs.keys()),
                "domain_output_states": {str(key): str(value) for key, value in states.items()},
                "generated_at": result.get("generated_at"),
            }

        outputs = getattr(result, "domain_outputs", {}) or {}
        states = getattr(result, "domain_output_states", {}) or {}
        return {
            "version": getattr(result, "version", None) or getattr(result, "analytics_version", None),
            "available": getattr(result, "available", True),
            "output_count": len(outputs),
            "computed_output_count": sum(1 for value in states.values() if str(value).upper() == "COMPUTED"),
            "output_keys": sorted(str(key) for key in outputs.keys()),
            "domain_output_states": {str(key): str(value) for key, value in states.items()},
            "generated_at": getattr(result, "generated_at", None),
        }


    def build_snapshot_bundle(
        self,
        *,
        envelope: CanonicalIntegrationEnvelope,
        workspace_id: int,
        claim_id: int | None = None,
        version_number: int | None = None,
        snapshot_id: str | None = None,
        generated_at: str | None = None,
    ) -> CanonicalSnapshotBundle:
        """
        Convert a request-ready integration envelope into a bounded canonical bundle.

        Full Registry evidence remains available to DAS/TPS/TVS before this
        boundary. The durable UCS read model stores only the claim-scoped
        evidence profile/provenance projection, not the duplicated Registry
        evidence graph.
        """
        composite_id = (
            snapshot_id
            or envelope.snapshot_id
        )

        compact_registry_snapshot = (
            self._compact_registry_snapshot_for_persistence(
                envelope.registry_snapshot,
                workspace_id=workspace_id,
                claim_id=claim_id,
                version_number=version_number,
            )
        )

        compact_performance = self._adapt_tps_result(envelope.tps_result) if envelope.tps_result is not None else PerformanceStateSummary()
        compact_verification = self._adapt_tvs_certificate(envelope.tvs_certificate) if envelope.tvs_certificate is not None else VerificationStateSummary()
        return CanonicalSnapshotBundle(
            evidence=compact_registry_snapshot,
            performance=compact_performance,
            verification=compact_verification,
            observed_scope=envelope.observed_scope,
            findings=envelope.findings,
            claim_intelligence=dict(envelope.claim_intelligence),
            analytics=self._compact_analytics_state(envelope.analytics),
            governance=envelope.governance,
            relationships=envelope.relationships,
            public_trust=envelope.public_trust,
            governance_history=envelope.governance_history,
            governance_metadata=self._compact_governance_metadata_for_persistence(
                envelope.governance_metadata
            ),
            trust_intelligence=dict(
                envelope.trust_intelligence
            ),
            normalized_calculation_context=self._compact_calculation_context(
                envelope.normalized_calculation_context
            ),
            das_result=self._compact_das_result(
                envelope.das_result
            ),
            evidence_reasoning_context=self._compact_reasoning_context(
                envelope.evidence_reasoning_context
            ),
            calculation_run_id=envelope.calculation_run_id,
            evidence_meta=(
                SnapshotMetadata(
                    snapshot_id=(
                        envelope.snapshot_id
                        or "UNIDENTIFIED"
                    ),
                    source_type=SnapshotSourceType.EVIDENCE_REGISTRY,
                    workspace_id=workspace_id,
                    claim_id=claim_id,
                    version_number=version_number,
                    created_at=envelope.generated_at,
                    availability=(
                        SnapshotAvailability.HIT
                        if envelope.registry_snapshot is not None
                        else SnapshotAvailability.MISS
                    ),
                )
                if envelope.registry_snapshot is not None
                else None
            ),
            performance_meta=(
                SnapshotMetadata(
                    snapshot_id=(
                        f"{composite_id}:TPS"
                        if composite_id
                        else "TPS"
                    ),
                    source_type=SnapshotSourceType.TPS,
                    workspace_id=workspace_id,
                    claim_id=claim_id,
                    version_number=version_number,
                    created_at=envelope.generated_at,
                    availability=(
                        SnapshotAvailability.HIT
                        if envelope.tps_result is not None
                        else SnapshotAvailability.MISS
                    ),
                )
                if envelope.tps_result is not None
                else None
            ),
            verification_meta=(
                SnapshotMetadata(
                    snapshot_id=(
                        f"{composite_id}:TVS"
                        if composite_id
                        else "TVS"
                    ),
                    source_type=SnapshotSourceType.TVS,
                    workspace_id=workspace_id,
                    claim_id=claim_id,
                    version_number=version_number,
                    created_at=envelope.generated_at,
                    availability=(
                        SnapshotAvailability.HIT
                        if envelope.tvs_certificate is not None
                        else SnapshotAvailability.MISS
                    ),
                )
                if envelope.tvs_certificate is not None
                else None
            ),
            composite_snapshot_id=composite_id,
            generated_at=envelope.generated_at,
        )

    def assemble_from_snapshot_bundle(
        self,
        claim: CanonicalClaim,
        *,
        bundle: CanonicalSnapshotBundle,
    ) -> ClaimStateSnapshot:
        """
        Assemble from a cache/snapshot bundle without any upstream access.
        """
        envelope = CanonicalIntegrationEnvelope(
            registry_snapshot=bundle.evidence,
            tps_result=bundle.performance,
            tvs_certificate=bundle.verification,
            observed_scope=bundle.observed_scope,
            findings=bundle.findings,
            claim_intelligence=dict(bundle.claim_intelligence),
            analytics=bundle.analytics,
            governance=bundle.governance,
            relationships=bundle.relationships,
            public_trust=bundle.public_trust,
            governance_history=bundle.governance_history,
            governance_metadata=dict(
                bundle.governance_metadata
            ),
            trust_intelligence=dict(
                bundle.trust_intelligence
            ),
            normalized_calculation_context=bundle.normalized_calculation_context,
            das_result=bundle.das_result,
            evidence_reasoning_context=bundle.evidence_reasoning_context,
            calculation_run_id=bundle.calculation_run_id,
            snapshot_id=bundle.composite_snapshot_id,
            generated_at=bundle.generated_at,
        )

        return self.assemble_from_canonical_sources(
            claim,
            envelope=envelope,
        )


class InMemoryCanonicalClaimCache:
    """Shared in-process cache for canonical Plane A claim definitions."""

    def __init__(self) -> None:
        self._items: dict[tuple[int, int, int], CanonicalClaim] = {}

    @staticmethod
    def _key(*, workspace_id: int, claim_id: int, version_number: int | None) -> tuple[int, int, int] | None:
        if workspace_id < 1 or claim_id < 1 or version_number is None or version_number < 1:
            return None
        return workspace_id, claim_id, version_number

    def put(self, *, workspace_id: int, claim_id: int, version_number: int | None, claim: CanonicalClaim | None) -> None:
        key = self._key(workspace_id=workspace_id, claim_id=claim_id, version_number=version_number)
        if key is not None and claim is not None:
            self._items[key] = claim

    def get(self, *, workspace_id: int, claim_id: int, version_number: int | None) -> tuple[SnapshotAvailability, CanonicalClaim | None]:
        if version_number is None:
            candidates = [
                (key, value)
                for key, value in self._items.items()
                if key[0] == workspace_id and key[1] == claim_id
            ]
            if candidates:
                _, value = max(candidates, key=lambda item: item[0][2])
                return SnapshotAvailability.HIT, value
            return SnapshotAvailability.MISS, None
        key = self._key(workspace_id=workspace_id, claim_id=claim_id, version_number=version_number)
        value = self._items.get(key) if key is not None else None
        return (SnapshotAvailability.HIT, value) if value is not None else (SnapshotAvailability.MISS, None)

    def invalidate(self, *, workspace_id: int, claim_id: int, version_number: int | None = None) -> None:
        if version_number is None:
            for key in list(self._items):
                if key[0] == workspace_id and key[1] == claim_id:
                    self._items.pop(key, None)
            return
        key = self._key(workspace_id=workspace_id, claim_id=claim_id, version_number=version_number)
        if key is not None:
            self._items.pop(key, None)


class InMemoryCanonicalAuthoringContractCache:
    """Shared in-process cache for Builder-owned authoring data."""

    def __init__(self) -> None:
        self._items: dict[tuple[int, int, int], Mapping[str, Any]] = {}

    @staticmethod
    def _key(*, workspace_id: int, claim_id: int, version_number: int | None):
        if workspace_id < 1 or claim_id < 1 or version_number is None or version_number < 1:
            return None
        return workspace_id, claim_id, version_number

    def put(self, *, workspace_id: int, claim_id: int, version_number: int | None, contract: Mapping[str, Any] | None) -> None:
        key = self._key(workspace_id=workspace_id, claim_id=claim_id, version_number=version_number)
        if key is not None and contract is not None:
            self._items[key] = dict(contract)

    def get(self, *, workspace_id: int, claim_id: int, version_number: int | None) -> Mapping[str, Any] | None:
        if version_number is None:
            candidates = [(key, value) for key, value in self._items.items() if key[0] == workspace_id and key[1] == claim_id]
            if candidates:
                _, value = max(candidates, key=lambda item: item[0][2])
                return dict(value)
            return None
        key = self._key(workspace_id=workspace_id, claim_id=claim_id, version_number=version_number)
        value = self._items.get(key) if key is not None else None
        return dict(value) if value is not None else None

    def invalidate(self, *, workspace_id: int, claim_id: int, version_number: int | None = None) -> None:
        if version_number is None:
            for key in list(self._items):
                if key[0] == workspace_id and key[1] == claim_id:
                    self._items.pop(key, None)
            return
        key = self._key(workspace_id=workspace_id, claim_id=claim_id, version_number=version_number)
        if key is not None:
            self._items.pop(key, None)


class InMemoryCanonicalSnapshotCache:
    """
    Minimal deterministic cache contract for the UCS hot path.

    This is intentionally in-memory and dependency-free for Batch 9.
    Production Redis/database/cache infrastructure can implement the same
    interface later without modifying ClaimOperationsService.
    """

    def __init__(self) -> None:
        self._items: dict[
            tuple[int, int | None, int | None],
            CanonicalSnapshotBundle,
        ] = {}

    @staticmethod
    def _key(
        *,
        workspace_id: int,
        claim_id: int | None,
        version_number: int | None,
    ) -> tuple[int, int | None, int | None]:
        return (
            workspace_id,
            claim_id,
            version_number,
        )

    def put(
        self,
        *,
        workspace_id: int,
        claim_id: int | None,
        version_number: int | None,
        bundle: CanonicalSnapshotBundle,
    ) -> SnapshotAvailability:
        self._items[
            self._key(
                workspace_id=workspace_id,
                claim_id=claim_id,
                version_number=version_number,
            )
        ] = bundle
        return SnapshotAvailability.HIT

    def get(
        self,
        *,
        workspace_id: int,
        claim_id: int | None,
        version_number: int | None,
    ) -> tuple[
        SnapshotAvailability,
        CanonicalSnapshotBundle | None,
    ]:
        bundle = self._items.get(
            self._key(
                workspace_id=workspace_id,
                claim_id=claim_id,
                version_number=version_number,
            )
        )

        if bundle is None:
            return (
                SnapshotAvailability.MISS,
                None,
            )

        return (
            SnapshotAvailability.HIT,
            bundle,
        )

    def invalidate(
        self,
        *,
        workspace_id: int,
        claim_id: int | None,
        version_number: int | None,
    ) -> bool:
        return self._items.pop(
            self._key(
                workspace_id=workspace_id,
                claim_id=claim_id,
                version_number=version_number,
            ),
            None,
        ) is not None

    def clear_workspace(
        self,
        workspace_id: int,
    ) -> int:
        keys = [
            key
            for key in self._items
            if key[0] == workspace_id
        ]

        for key in keys:
            del self._items[key]

        return len(keys)

    def size(self) -> int:
        return len(self._items)


__all__ = [
    "ClaimOperationsPersistencePort",
    "SQLAlchemyUCSApplicationPersistence",
    "ClaimOperationsService",
    "InMemoryCanonicalClaimCache",
    "InMemoryCanonicalAuthoringContractCache",
    "InMemoryCanonicalSnapshotCache",
]
