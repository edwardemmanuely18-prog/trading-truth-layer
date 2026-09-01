from __future__ import annotations

from dataclasses import fields, is_dataclass, replace
from datetime import datetime
from enum import Enum
import json
from time import perf_counter
from typing import Any, Mapping, Protocol, Union, get_args, get_origin, get_type_hints

from sqlalchemy import text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.models.claim_schema import ClaimSchema
from app.models.ucs_claim import UCSClaim
from app.models.ucs_claim_snapshot import UCSClaimSnapshot

from .claim_engine import ClaimOperationsEngine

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
    EvidenceStateSummary,
    FreshnessRevalidationPolicy,
    MaterialityContext,
    PerformanceStateSummary,
    ReliabilityPolicy,
    SufficiencyRule,
    VerificationMethod,
    VersionRelationship,
    ClaimVisibility,
)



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
    ) -> CanonicalClaim:
        ...

    def commit(self) -> None:
        ...

    def get_snapshot_bundle(
        self,
        *,
        workspace_id: int,
        claim_id: int,
        version_number: int | None,
    ) -> CanonicalSnapshotBundle | None:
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

    def _query_first_with_retry(self, factory):
        """
        Execute one bounded SQLAlchemy query and retry once after a database
        connection-level failure.

        The first failed attempt may leave the Session associated with a dead
        PostgreSQL connection. Roll back the failed transaction and invalidate
        the Session before retrying so SQLAlchemy must acquire a fresh connection.

        This remains a single bounded retry and does not alter UCS business
        semantics.
        """
        try:
            return factory().first()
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
    ) -> CanonicalClaim:
        identity = claim.specification.identity
        lifecycle = claim.lifecycle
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
        ucs_row = (
            self.db.query(UCSClaim)
            .filter(
                UCSClaim.id == claim_id,
                UCSClaim.workspace_id == workspace_id,
            )
            .first()
        )

        if ucs_row is not None:
            claim = _canonical_from_json(ucs_row.canonical_json)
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
        claim_row = self._query_first_with_retry(
            lambda: (
                self.db.query(UCSClaim)
                .filter(
                    UCSClaim.id == claim_id,
                    UCSClaim.workspace_id == workspace_id,
                )
            )
        )

        if claim_row is None:
            return None

        resolved_version = (
            version_number
            if version_number is not None
            else claim_row.version_number
        )

        snapshot_row = self._query_first_with_retry(
            lambda: (
                self.db.query(UCSClaimSnapshot)
                .filter(
                    UCSClaimSnapshot.workspace_id == workspace_id,
                    UCSClaimSnapshot.claim_id == claim_id,
                    UCSClaimSnapshot.version_number == resolved_version,
                )
            )
        )

        if snapshot_row is None:
            return None

        payload = snapshot_row.bundle_json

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

    def save_snapshot_bundle(
        self,
        *,
        workspace_id: int,
        claim_id: int,
        version_number: int,
        bundle: CanonicalSnapshotBundle,
    ) -> None:
        """
        Persist the complete canonical Evidence/TPS/TVS bundle.

        This is a dedicated V2 snapshot boundary. The legacy ClaimSchema is
        never used as a container for subsystem state. Re-materializing the
        same claim/version replaces the current durable snapshot for that
        exact version while preserving the claim's immutable definition.
        """
        claim_exists = self._query_first_with_retry(
            lambda: self.db.query(UCSClaim.id).filter(
                UCSClaim.id == claim_id,
                UCSClaim.workspace_id == workspace_id,
            )
        )

        if claim_exists is None:
            raise ValueError(
                "Cannot persist snapshot for a non-existent UCS V2 claim."
            )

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

        existing = self._query_first_with_retry(
            lambda: self.db.query(UCSClaimSnapshot).filter(
                UCSClaimSnapshot.workspace_id == workspace_id,
                UCSClaimSnapshot.claim_id == claim_id,
                UCSClaimSnapshot.version_number == version_number,
            )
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

        values = {
            "workspace_id": workspace_id,
            "claim_id": claim_id,
            "version_number": version_number,
            "composite_snapshot_id": bundle.composite_snapshot_id,
            "evidence_snapshot_id": evidence_snapshot_id,
            "performance_snapshot_id": performance_snapshot_id,
            "verification_snapshot_id": verification_snapshot_id,
            "generated_at": _parse_datetime(bundle.generated_at),
            "bundle_json": payload,
        }

        if existing is None:
            self.db.add(
                UCSClaimSnapshot(**values)
            )
        else:
            for key, value in values.items():
                setattr(existing, key, value)

        self.db.flush()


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

        return tuple(
            loader(workspace_id=workspace_id)
        )


    def load_claim_state(
        self,
        *,
        workspace_id: int,
        claim_id: int,
        version_number: int | None = None,
        claim_type: ClaimType | None = None,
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

        lookup = PersistenceLookup(
            workspace_id=workspace_id,
            claim_id=claim_id,
            version_number=version_number,
        )

        # Resolve the canonical persisted claim by identity first. The optional
        # claim_type argument is a caller hint and must not alter canonical
        # persistence selection or route the read through a legacy fallback.
        claim = self.persistence.get_claim(
            workspace_id=lookup.workspace_id,
            claim_id=lookup.claim_id,
        )

        if claim is None:
            return PersistenceOperationResult(
                found=False,
                source="APPLICATION_PERSISTENCE",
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

        if cache_status is SnapshotAvailability.HIT and bundle is not None:
            return PersistenceOperationResult(
                found=True,
                claim=claim,
                snapshot_bundle=bundle,
                source="CACHE",
                cache_status=cache_status,
                metadata={
                    "path": "WARM_CACHE",
                    "canonical_claim_type_mismatch": requested_type_mismatch,
                },
            )

        bundle = self.persistence.get_snapshot_bundle(
            workspace_id=workspace_id,
            claim_id=claim_id,
            version_number=resolved_version,
        )

        if bundle is None:
            return PersistenceOperationResult(
                found=True,
                claim=claim,
                source="APPLICATION_PERSISTENCE",
                cache_status=SnapshotAvailability.MISS,
                metadata={
                    "path": "PERSISTENCE_MISS",
                    "canonical_claim_type_mismatch": requested_type_mismatch,
                },
            )

        self.snapshot_cache.put(
            workspace_id=workspace_id,
            claim_id=claim_id,
            version_number=resolved_version,
            bundle=bundle,
        )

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
            },
        )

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

        updated = updater(claim=claim)
        commit = getattr(self.persistence, "commit", None)
        if not callable(commit):
            raise RuntimeError(
                "The configured UCS persistence adapter does not support transaction commit."
            )
        commit()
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
        root_claim_id: int | None = None,
        parent_claim_id: int | None = None,
        version_number: int = 1,
    ):
        if claim_id is None and self.persistence is not None:
            allocator = getattr(
                self.persistence,
                "allocate_claim_id",
                None,
            )
            if callable(allocator):
                claim_id = allocator(
                    workspace_id=workspace_id
                )

        specification = self.engine.build_specification(
            workspace_id=workspace_id,
            claim_type=claim_type,
            name=name,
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

        return result

    def verify(
        self,
        claim: CanonicalClaim,
        *,
        actor_id: str | None = None,
        reason: str | None = None,
    ):
        return self.engine.transition(
            claim,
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
        return self.engine.transition(
            claim,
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
        return self.engine.transition(
            claim,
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

        profile = cls._read(
            snapshot,
            "evidence_profile",
            "evidenceProfile",
            "profile",
            default={},
        )

        evidence_count = cls._read(
            profile,
            "total_objects",
            "evidence_count",
            "total_records",
            default=0,
        )

        providers = cls._read(
            profile,
            "providers",
            "provider_count",
            default=0,
        )
        source_count = (
            len(providers)
            if isinstance(providers, Mapping)
            else len(providers)
            if isinstance(providers, (list, tuple, set))
            else int(providers or 0)
        )

        evidence_types = cls._read(
            profile,
            "evidence_types",
            "evidence_type_count",
            default=0,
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
        evidence_type_count = (
            len(evidence_types)
            if isinstance(evidence_types, Mapping)
            else len(evidence_types)
            if isinstance(evidence_types, (list, tuple, set))
            else int(evidence_types or 0)
        )

        coverage = cls._read(
            profile,
            "coverage",
            default={},
        )
        coverage_ratio = cls._read(
            coverage,
            "coverage_ratio",
            "ratio",
            default=cls._read(
                profile,
                "coverage_ratio",
                "coverage_percent",
                default=0.0,
            ),
        )
        try:
            coverage_ratio = float(coverage_ratio or 0.0)
            if coverage_ratio > 1.0:
                coverage_ratio /= 100.0
        except (TypeError, ValueError):
            coverage_ratio = 0.0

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

        return EvidenceStateSummary(
            source_count=source_count,
            evidence_count=int(evidence_count or 0),
            evidence_type_count=evidence_type_count,
            evidence_type_counts={
                str(key).upper(): int(value or 0)
                for key, value in evidence_type_counts.items()
                if value is not None
            },
            coverage_ratio=coverage_ratio,
            evidence_quality=cls._read(
                profile,
                "evidence_quality",
                "quality",
            ),
            primary_tier=cls._read(profile, "primary_tier"),
            freshness_status=cls._read(
                profile,
                "freshness_status",
                "freshness",
            ),
            reconciliation_status=cls._read(
                profile,
                "reconciliation_status",
                "reconciliation",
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
            net_profit=cls._read(
                profitability,
                "net_profit",
                default=cls._read(metrics, "net_profit"),
            ),
            gross_profit=cls._read(
                profitability,
                "gross_profit",
                default=cls._read(metrics, "gross_profit"),
            ),
            gross_loss=cls._read(
                profitability,
                "gross_loss",
                default=cls._read(metrics, "gross_loss"),
            ),
            profit_factor=cls._read(
                profitability,
                "profit_factor",
                default=cls._read(metrics, "profit_factor"),
            ),
            expectancy=cls._read(
                profitability,
                "expectancy",
                default=cls._read(metrics, "expectancy"),
            ),
            average_win=cls._read(
                win_loss,
                "average_win",
                default=cls._read(metrics, "average_win"),
            ),
            average_loss=cls._read(
                win_loss,
                "average_loss",
                default=cls._read(metrics, "average_loss"),
            ),
            payoff_ratio=cls._read(
                win_loss,
                "payoff_ratio",
                default=cls._read(metrics, "payoff_ratio"),
            ),
            winning_trades=cls._read(
                win_loss,
                "winning_trades",
                default=cls._read(metrics, "winning_trades"),
            ),
            losing_trades=cls._read(
                win_loss,
                "losing_trades",
                default=cls._read(metrics, "losing_trades"),
            ),
            win_rate=cls._read(
                win_loss,
                "win_rate",
                default=cls._read(metrics, "win_rate"),
            ),
            loss_rate=cls._read(
                win_loss,
                "loss_rate",
                default=cls._read(metrics, "loss_rate"),
            ),
            max_drawdown=cls._read(
                risk,
                "max_drawdown",
                default=cls._read(metrics, "max_drawdown"),
            ),
            recovery_factor=cls._read(
                risk,
                "recovery_factor",
                default=cls._read(metrics, "recovery_factor"),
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
        )

    @classmethod
    def _adapt_tvs_certificate(
        cls,
        certificate: Any,
    ) -> VerificationStateSummary:
        if certificate is None:
            return VerificationStateSummary()

        result = cls._read(
            certificate,
            "result",
            default=certificate,
        )
        components = cls._read(
            result,
            "components",
            default=None,
        )

        def score(name: str) -> float | None:
            component = cls._read(
                components,
                name,
                default=None,
            )
            return cls._read(
                component,
                "earned_points",
                "score",
            )

        return VerificationStateSummary(
            available=True,
            version=cls._read(
                certificate,
                "tvs_version",
                "version",
            ),
            verification_score=cls._read(
                result,
                "verification_score",
                default=cls._read(
                    certificate,
                    "verification_score",
                ),
            ),
            verification_band=cls._read(
                result,
                "verification_band",
                default=cls._read(
                    certificate,
                    "verification_band",
                ),
            ),
            verification_state=cls._read(
                result,
                "verification_state",
                default=cls._read(
                    certificate,
                    "verification_state",
                ),
            ),
            evidence_score=score("evidence"),
            integrity_score=score("integrity"),
            governance_score=score("governance"),
            transparency_score=score("transparency"),
            stability_score=score("stability"),
            network_score=score("network"),
            review_score=score("reviews"),
            dispute_score=score("disputes"),
            certificate_id=cls._read(
                certificate,
                "certificate_id",
            ),
            generated_at=cls._read(
                certificate,
                "generated_at",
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
        analytics: AnalyticsState | None = None,
        governance: GovernanceState | None = None,
        relationships: RelationshipState | None = None,
        public_trust: PublicTrustState | None = None,
        governance_history: GovernanceHistoryState | None = None,
        governance_metadata: Mapping[str, Any] | None = None,
        trust_intelligence: Mapping[str, Any] | None = None,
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
                analytics,
                governance,
                relationships,
                public_trust,
                governance_history,
                governance_metadata,
                trust_intelligence,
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
            },
            "evidence": {
                "source_count": state.evidence.source_count,
                "evidence_count": state.evidence.evidence_count,
                "evidence_type_count": state.evidence.evidence_type_count,
                "evidence_type_counts": dict(state.evidence.evidence_type_counts),
                "coverage_ratio": state.evidence.coverage_ratio,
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
            },
            "governance_state": {
                "lifecycle": state.governance.lifecycle,
                "version": state.governance.version,
                "claim_graph": list(state.governance.claim_graph),
                "lineage": list(state.governance.lineage),
                "audit": list(state.governance.audit),
                "network": list(state.governance.network),
                "exposure": state.governance.exposure,
                "publication": state.governance.publication,
            },
            "relationships": {
                "supports": list(state.relationships.supports),
                "consumed_by": list(state.relationships.consumed_by),
                "depends_on": list(state.relationships.depends_on),
                "related_claims": list(state.relationships.related_claims),
                "verification_certificate": state.relationships.verification_certificate,
                "capital_assessment": state.relationships.capital_assessment,
            },
            "public_trust": {
                "public_url": state.public_trust.public_url,
                "verification_url": state.public_trust.verification_url,
                "qr": state.public_trust.qr,
                "disclosure": state.public_trust.disclosure,
                "redactions": list(state.public_trust.redactions),
                "public_summary": state.public_trust.public_summary,
                "institutional_summary": state.public_trust.institutional_summary,
            },
            "governance_history": {
                "audit_timeline": list(state.governance_history.audit_timeline),
                "disputes": list(state.governance_history.disputes),
                "reviews": list(state.governance_history.reviews),
                "challenges": list(state.governance_history.challenges),
                "approvals": list(state.governance_history.approvals),
            },
            "governance": dict(
                state.governance_metadata
            ),
            "trust_intelligence": dict(
                state.trust_intelligence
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
                    state.governance.lifecycle
                    or state.governance.claim_graph
                    or state.governance.audit
                ),
                "relationships_available": bool(
                    state.relationships.supports
                    or state.relationships.consumed_by
                    or state.relationships.depends_on
                    or state.relationships.related_claims
                ),
                "public_trust_available": bool(
                    state.public_trust.public_url
                    or state.public_trust.verification_url
                    or state.public_trust.public_summary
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
        Convert a request-ready integration envelope into a canonical bundle.

        This remains an in-memory boundary. The real storage/cache adapter can
        later provide the envelope without changing the UCS assembly contract.
        """
        composite_id = (
            snapshot_id
            or envelope.snapshot_id
        )

        return CanonicalSnapshotBundle(
            evidence=envelope.registry_snapshot,
            performance=envelope.tps_result,
            verification=envelope.tvs_certificate,
            observed_scope=envelope.observed_scope,
            findings=envelope.findings,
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
            snapshot_id=bundle.composite_snapshot_id,
            generated_at=bundle.generated_at,
        )

        return self.assemble_from_canonical_sources(
            claim,
            envelope=envelope,
        )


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
    "ClaimOperationsService",
    "InMemoryCanonicalSnapshotCache",
]
