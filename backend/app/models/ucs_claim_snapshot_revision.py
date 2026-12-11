from __future__ import annotations

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    and_,
    cast,
    func,
    literal,
    select,
    union_all,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.types import JSON

from app.core.db import Base
from app.models.ucs_claim import UCSClaim
from app.models.ucs_claim_snapshot import UCSClaimSnapshot


# JSON remains usable by SQLite-based unit fixtures while PostgreSQL stores JSONB.
_JSON_DOCUMENT = JSON().with_variant(JSONB, "postgresql")


class UCSClaimSnapshotRequest(Base):
    """Durable reservation/current state for one caller-intended operation.

    The raw Idempotency-Key is never persisted. The key digest and semantic
    request digest are immutable; status/lease/result fields are the mutable
    request state. Every state transition is also recorded in the append-only
    request-event relation.
    """

    __tablename__ = "ucs_claim_snapshot_requests"

    id = Column(String(36), primary_key=True)
    workspace_id = Column(Integer, nullable=False, index=True)
    claim_id = Column(BigInteger, nullable=False, index=True)
    version_number = Column(Integer, nullable=False)
    operation_code = Column(String(32), nullable=False)
    idempotency_key_sha256 = Column(String(64), nullable=False)
    request_sha256 = Column(String(64), nullable=False)
    operation_id = Column(String(36), nullable=False, unique=True)
    requested_by_user_id = Column(BigInteger, nullable=True)

    status = Column(String(16), nullable=False, default="QUEUED")
    attempt_count = Column(Integer, nullable=False, default=0)
    lease_owner = Column(String(36), nullable=True)
    lease_expires_at = Column(DateTime(timezone=True), nullable=True)
    snapshot_revision_id = Column(String(36), nullable=True)
    failure_code = Column(String(96), nullable=True)

    requested_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    started_at = Column(DateTime(timezone=True), nullable=True)
    completed_at = Column(DateTime(timezone=True), nullable=True)
    updated_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())

    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "operation_code",
            "idempotency_key_sha256",
            name="uq_ucs_snapshot_request_workspace_operation_key",
        ),
        UniqueConstraint(
            "id", "workspace_id", "claim_id", "version_number",
            name="uq_ucs_snapshot_request_scope_identity",
        ),
        UniqueConstraint(
            "id", "workspace_id", "claim_id", "version_number", "operation_id",
            name="uq_ucs_snapshot_request_full_identity",
        ),
        ForeignKeyConstraint(
            ["snapshot_revision_id", "id", "workspace_id", "claim_id", "version_number", "operation_id"],
            [
                "ucs_claim_snapshot_revisions.snapshot_revision_id",
                "ucs_claim_snapshot_revisions.request_id",
                "ucs_claim_snapshot_revisions.workspace_id",
                "ucs_claim_snapshot_revisions.claim_id",
                "ucs_claim_snapshot_revisions.version_number",
                "ucs_claim_snapshot_revisions.operation_id",
            ],
            ondelete="RESTRICT",
            deferrable=True,
            initially="DEFERRED",
            use_alter=True,
            name="fk_ucs_snapshot_request_revision_identity",
        ),
        CheckConstraint(
            "(status = 'COMPLETED' AND snapshot_revision_id IS NOT NULL AND completed_at IS NOT NULL) OR (status <> 'COMPLETED' AND snapshot_revision_id IS NULL)",
            name="ck_ucs_snapshot_request_completed_has_revision",
        ),
        CheckConstraint("workspace_id > 0", name="ck_ucs_snapshot_request_workspace_positive"),
        CheckConstraint("claim_id > 0", name="ck_ucs_snapshot_request_claim_positive"),
        CheckConstraint("version_number > 0", name="ck_ucs_snapshot_request_version_positive"),
        CheckConstraint("attempt_count >= 0", name="ck_ucs_snapshot_request_attempt_nonnegative"),
        CheckConstraint(
            "operation_code IN ('MATERIALIZE', 'LIFECYCLE_VERIFY', 'LIFECYCLE_PUBLISH', 'LIFECYCLE_LOCK')",
            name="ck_ucs_snapshot_request_operation_code",
        ),
        CheckConstraint(
            "status IN ('QUEUED', 'RUNNING', 'COMPLETED', 'FAILED')",
            name="ck_ucs_snapshot_request_status",
        ),
        CheckConstraint(
            "idempotency_key_sha256 ~ '^[0-9a-f]{64}$'",
            name="ck_ucs_snapshot_request_key_sha256",
        ),
        CheckConstraint(
            "request_sha256 ~ '^[0-9a-f]{64}$'",
            name="ck_ucs_snapshot_request_semantic_sha256",
        ),
        Index(
            "ix_ucs_snapshot_request_workspace_claim_status",
            "workspace_id",
            "claim_id",
            "version_number",
            "status",
        ),
    )


class UCSClaimSnapshotRevision(Base):
    """One complete, append-only materialization of an exact UCS claim version.

    ``snapshot_revision_id`` is the durable immutable revision identity.
    ``composite_snapshot_id`` continues to identify the composite materialized
    inputs and is deliberately a separate field. The source claim hash records
    the canonical claim definition at write time; it is not a bundle digest.
    """

    __tablename__ = "ucs_claim_snapshot_revisions"

    snapshot_revision_id = Column(String(36), primary_key=True)
    workspace_id = Column(Integer, nullable=False, index=True)
    claim_id = Column(BigInteger, nullable=False, index=True)
    version_number = Column(Integer, nullable=False)
    revision_number = Column(Integer, nullable=False)

    request_id = Column(String(36), nullable=False, unique=True)
    operation_id = Column(String(36), nullable=False, index=True)
    composite_snapshot_id = Column(String(255), nullable=False)
    source_claim_hash = Column(String(128), nullable=False)

    supersedes_snapshot_revision_id = Column(String(36), nullable=True)
    supersedes_composite_snapshot_id = Column(String(255), nullable=True)

    evidence_snapshot_id = Column(String(255), nullable=True)
    performance_snapshot_id = Column(String(255), nullable=True)
    verification_snapshot_id = Column(String(255), nullable=True)
    generated_at = Column(DateTime(timezone=True), nullable=True)
    recorded_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())

    bundle_json = Column(_JSON_DOCUMENT, nullable=False)
    trust_projection_json = Column(_JSON_DOCUMENT, nullable=True)
    public_claim_directory_projection_json = Column(_JSON_DOCUMENT, nullable=True)
    data_governance_context_json = Column(_JSON_DOCUMENT, nullable=True)

    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "claim_id",
            "version_number",
            "revision_number",
            name="uq_ucs_snapshot_revision_workspace_claim_version_number",
        ),
        UniqueConstraint(
            "snapshot_revision_id", "workspace_id", "claim_id", "version_number",
            name="uq_ucs_snapshot_revision_scoped_identity",
        ),
        UniqueConstraint(
            "snapshot_revision_id", "request_id", "workspace_id", "claim_id",
            "version_number", "operation_id",
            name="uq_ucs_snapshot_revision_request_full_identity",
        ),
        ForeignKeyConstraint(
            ["request_id", "workspace_id", "claim_id", "version_number", "operation_id"],
            [
                "ucs_claim_snapshot_requests.id",
                "ucs_claim_snapshot_requests.workspace_id",
                "ucs_claim_snapshot_requests.claim_id",
                "ucs_claim_snapshot_requests.version_number",
                "ucs_claim_snapshot_requests.operation_id",
            ],
            ondelete="RESTRICT",
            name="fk_ucs_snapshot_revision_request_scope",
        ),
        ForeignKeyConstraint(
            ["supersedes_snapshot_revision_id", "workspace_id", "claim_id", "version_number"],
            [
                "ucs_claim_snapshot_revisions.snapshot_revision_id",
                "ucs_claim_snapshot_revisions.workspace_id",
                "ucs_claim_snapshot_revisions.claim_id",
                "ucs_claim_snapshot_revisions.version_number",
            ],
            ondelete="RESTRICT",
            name="fk_ucs_snapshot_revision_supersedes_scope",
        ),
        UniqueConstraint(
            "workspace_id",
            "composite_snapshot_id",
            name="uq_ucs_snapshot_revision_workspace_composite_id",
        ),
        CheckConstraint("workspace_id > 0", name="ck_ucs_snapshot_revision_workspace_positive"),
        CheckConstraint("claim_id > 0", name="ck_ucs_snapshot_revision_claim_positive"),
        CheckConstraint("version_number > 0", name="ck_ucs_snapshot_revision_version_positive"),
        CheckConstraint("revision_number > 0", name="ck_ucs_snapshot_revision_number_positive"),
        CheckConstraint(
            "supersedes_snapshot_revision_id IS NULL OR supersedes_snapshot_revision_id <> snapshot_revision_id",
            name="ck_ucs_snapshot_revision_not_self_superseding",
        ),
        CheckConstraint(
            "source_claim_hash ~ '^[0-9a-fA-F]{64}$'",
            name="ck_ucs_snapshot_revision_source_claim_hash",
        ),
        Index(
            "ix_ucs_snapshot_revision_current_lookup",
            "workspace_id",
            "claim_id",
            "version_number",
            "revision_number",
        ),
        Index(
            "ix_ucs_snapshot_revision_exact_composite",
            "workspace_id",
            "claim_id",
            "version_number",
            "composite_snapshot_id",
        ),
    )


class UCSClaimSnapshotRequestEvent(Base):
    """Append-only audit event for a durable snapshot request state transition."""

    __tablename__ = "ucs_claim_snapshot_request_events"

    event_id = Column(String(36), primary_key=True)
    request_id = Column(String(36), nullable=False)
    workspace_id = Column(Integer, nullable=False, index=True)
    claim_id = Column(BigInteger, nullable=False)
    version_number = Column(Integer, nullable=False)
    operation_id = Column(String(36), nullable=False)
    sequence_number = Column(Integer, nullable=False)
    event_type = Column(String(48), nullable=False)
    actor_user_id = Column(BigInteger, nullable=True)
    event_payload_json = Column(_JSON_DOCUMENT, nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())

    __table_args__ = (
        UniqueConstraint(
            "request_id",
            "sequence_number",
            name="uq_ucs_snapshot_request_event_sequence",
        ),
        ForeignKeyConstraint(
            ["request_id", "workspace_id", "claim_id", "version_number", "operation_id"],
            [
                "ucs_claim_snapshot_requests.id",
                "ucs_claim_snapshot_requests.workspace_id",
                "ucs_claim_snapshot_requests.claim_id",
                "ucs_claim_snapshot_requests.version_number",
                "ucs_claim_snapshot_requests.operation_id",
            ],
            ondelete="RESTRICT",
            name="fk_ucs_snapshot_request_event_scope",
        ),
        CheckConstraint("workspace_id > 0", name="ck_ucs_snapshot_request_event_workspace_positive"),
        CheckConstraint("claim_id > 0", name="ck_ucs_snapshot_request_event_claim_positive"),
        CheckConstraint("version_number > 0", name="ck_ucs_snapshot_request_event_version_positive"),
        CheckConstraint("sequence_number > 0", name="ck_ucs_snapshot_request_event_sequence_positive"),
        Index(
            "ix_ucs_snapshot_request_event_workspace_request",
            "workspace_id",
            "request_id",
            "sequence_number",
        ),
    )



# Read-only current-revision projection.
#
# This selectable deliberately resolves the latest revision first and only then
# compares its captured source hash with the canonical current claim hash.
# It has no legacy-table fallback: legacy rows remain exact-reference-only and
# are not asserted to be current without historical source-hash provenance.
_revision_table = UCSClaimSnapshotRevision.__table__
_claim_table = UCSClaim.__table__

_latest_revision_by_claim = (
    select(
        _revision_table.c.workspace_id.label("workspace_id"),
        _revision_table.c.claim_id.label("claim_id"),
        _revision_table.c.version_number.label("version_number"),
        func.max(_revision_table.c.revision_number).label("latest_revision_number"),
    )
    .group_by(
        _revision_table.c.workspace_id,
        _revision_table.c.claim_id,
        _revision_table.c.version_number,
    )
    .subquery("ucs_claim_snapshot_latest_revision")
)

_current_revision_select = (
    select(
        *(
            _revision_table.c[name]
            for name in (
                "snapshot_revision_id",
                "workspace_id",
                "claim_id",
                "version_number",
                "revision_number",
                "request_id",
                "operation_id",
                "composite_snapshot_id",
                "source_claim_hash",
                "supersedes_snapshot_revision_id",
                "supersedes_composite_snapshot_id",
                "evidence_snapshot_id",
                "performance_snapshot_id",
                "verification_snapshot_id",
                "generated_at",
                "recorded_at",
                "bundle_json",
                "trust_projection_json",
                "public_claim_directory_projection_json",
                "data_governance_context_json",
            )
        ),
        literal("REVISION").label("source_relation"),
        literal("CURRENT_HASH_MATCH").label("provenance_status"),
        literal(True).label("is_current"),
    )
    .select_from(
        _revision_table.join(
            _latest_revision_by_claim,
            and_(
                _revision_table.c.workspace_id
                == _latest_revision_by_claim.c.workspace_id,
                _revision_table.c.claim_id
                == _latest_revision_by_claim.c.claim_id,
                _revision_table.c.version_number
                == _latest_revision_by_claim.c.version_number,
                _revision_table.c.revision_number
                == _latest_revision_by_claim.c.latest_revision_number,
            ),
        ).join(
            _claim_table,
            and_(
                _claim_table.c.workspace_id == _revision_table.c.workspace_id,
                _claim_table.c.id == _revision_table.c.claim_id,
                _claim_table.c.version_number == _revision_table.c.version_number,
            ),
        )
    )
    .where(
        func.lower(_revision_table.c.source_claim_hash)
        == func.lower(_claim_table.c.claim_hash)
    )
    .subquery("ucs_claim_snapshot_current")
)


class UCSClaimSnapshotCurrent(Base):
    """Read-only projection of the latest source-hash-current snapshot revision.

    The mapped selectable is intentionally not a physical table and is not
    included in schema creation. It never reads from ``ucs_claim_snapshots``.
    Consumers must use ``resolve_exact_snapshot`` for exact historical
    references, including LEGACY_UNVERIFIED legacy snapshots.
    """

    __table__ = _current_revision_select
    __mapper_args__ = {
        "primary_key": [_current_revision_select.c.snapshot_revision_id],
    }


# Compatibility/availability read model. It exposes a single exact-version row
# when a current immutable revision exists, or a legacy row only when no
# immutable revision has ever been appended for that exact workspace/claim/version.
# A stale latest revision deliberately suppresses the legacy branch: there is no
# downgrade to an older revision or mutable legacy snapshot.
_legacy_table = UCSClaimSnapshot.__table__
_null_string = lambda size: cast(literal(None), String(size))
_null_integer = cast(literal(None), Integer)
_null_bigint = cast(literal(None), BigInteger)
_null_datetime = cast(literal(None), DateTime(timezone=True))

_available_revision = select(
    _null_bigint.label("id"),
    _revision_table.c.snapshot_revision_id,
    _revision_table.c.workspace_id,
    _revision_table.c.claim_id,
    _revision_table.c.version_number,
    _revision_table.c.revision_number,
    _revision_table.c.request_id,
    _revision_table.c.operation_id,
    _revision_table.c.composite_snapshot_id,
    _revision_table.c.source_claim_hash,
    _revision_table.c.supersedes_snapshot_revision_id,
    _revision_table.c.supersedes_composite_snapshot_id,
    _revision_table.c.evidence_snapshot_id,
    _revision_table.c.performance_snapshot_id,
    _revision_table.c.verification_snapshot_id,
    _revision_table.c.generated_at,
    _revision_table.c.recorded_at,
    _revision_table.c.bundle_json,
    _revision_table.c.trust_projection_json,
    _revision_table.c.public_claim_directory_projection_json,
    _revision_table.c.data_governance_context_json,
    literal("REVISION").label("source_relation"),
    literal("CURRENT_HASH_MATCH").label("provenance_status"),
    literal(True).label("is_current"),
    _claim_table.c.claim_hash.label("current_claim_hash"),
).select_from(
    _revision_table.join(
        _latest_revision_by_claim,
        and_(
            _revision_table.c.workspace_id == _latest_revision_by_claim.c.workspace_id,
            _revision_table.c.claim_id == _latest_revision_by_claim.c.claim_id,
            _revision_table.c.version_number == _latest_revision_by_claim.c.version_number,
            _revision_table.c.revision_number == _latest_revision_by_claim.c.latest_revision_number,
        ),
    ).join(
        _claim_table,
        and_(
            _claim_table.c.workspace_id == _revision_table.c.workspace_id,
            _claim_table.c.id == _revision_table.c.claim_id,
            _claim_table.c.version_number == _revision_table.c.version_number,
        ),
    )
).where(
    func.lower(_revision_table.c.source_claim_hash) == func.lower(_claim_table.c.claim_hash)
)

_available_legacy = select(
    _legacy_table.c.id,
    _null_string(36).label("snapshot_revision_id"),
    _legacy_table.c.workspace_id,
    _legacy_table.c.claim_id,
    _legacy_table.c.version_number,
    _null_integer.label("revision_number"),
    _null_string(36).label("request_id"),
    _null_string(36).label("operation_id"),
    _legacy_table.c.composite_snapshot_id,
    _null_string(128).label("source_claim_hash"),
    _null_string(36).label("supersedes_snapshot_revision_id"),
    _null_string(255).label("supersedes_composite_snapshot_id"),
    _legacy_table.c.evidence_snapshot_id,
    _legacy_table.c.performance_snapshot_id,
    _legacy_table.c.verification_snapshot_id,
    _legacy_table.c.generated_at,
    _null_datetime.label("recorded_at"),
    _legacy_table.c.bundle_json,
    _legacy_table.c.trust_projection_json,
    _legacy_table.c.public_claim_directory_projection_json,
    _legacy_table.c.data_governance_context_json,
    literal("LEGACY").label("source_relation"),
    literal("LEGACY_HASH_UNVERIFIED").label("provenance_status"),
    literal(False).label("is_current"),
    _claim_table.c.claim_hash.label("current_claim_hash"),
).select_from(
    _legacy_table.join(
        _claim_table,
        and_(
            _claim_table.c.workspace_id == _legacy_table.c.workspace_id,
            _claim_table.c.id == _legacy_table.c.claim_id,
            _claim_table.c.version_number == _legacy_table.c.version_number,
        ),
    )
).where(
    ~select(literal(1)).select_from(_revision_table).where(
        and_(
            _revision_table.c.workspace_id == _legacy_table.c.workspace_id,
            _revision_table.c.claim_id == _legacy_table.c.claim_id,
            _revision_table.c.version_number == _legacy_table.c.version_number,
        )
    ).exists()
)

_available_snapshot_select = union_all(
    _available_revision,
    _available_legacy,
).subquery("ucs_claim_snapshot_available")


class UCSClaimSnapshotAvailable(Base):
    """Available exact-version snapshot with explicit hash provenance.

    Current immutable revisions are selected only after checking the latest
    revision against the live canonical claim hash. Legacy rows are exposed as
    LEGACY_HASH_UNVERIFIED only for exact versions with no revision history.
    """

    __table__ = _available_snapshot_select
    __mapper_args__ = {
        "primary_key": [
            _available_snapshot_select.c.workspace_id,
            _available_snapshot_select.c.claim_id,
            _available_snapshot_select.c.version_number,
        ],
    }


__all__ = [
    "UCSClaimSnapshotRequest",
    "UCSClaimSnapshotRevision",
    "UCSClaimSnapshotRequestEvent",
    "UCSClaimSnapshotCurrent",
    "UCSClaimSnapshotAvailable",
]
