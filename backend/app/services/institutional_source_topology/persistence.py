"""
SQLAlchemy persistence for Institutional Source Topology workspace accounts.

The repository stores account identity/topology state only. Credentials remain
owned by Provider Connections; evidence remains owned by the Evidence Registry.
"""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import (
    Column,
    DateTime,
    Integer,
    JSON,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Session

from app.core.db import Base, SessionLocal

from .models import (
    AccountBindingState,
    AccountIdentityState,
    AccountSourceBinding,
    AccountSourceType,
    WorkspaceAccount,
    utcnow,
)


def _as_utc(value: datetime | None) -> datetime | None:
    """
    Normalize datetimes to timezone-aware UTC.

    Database drivers may return TIMESTAMP WITHOUT TIME ZONE values as naive
    datetimes while domain observations may use timezone-aware UTC datetimes.
    Normalize both sides before comparison and before persistence.
    """
    if value is None:
        return None

    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)

    return value.astimezone(timezone.utc)


class WorkspaceAccountModel(Base):
    __tablename__ = "workspace_accounts"

    workspace_account_id = Column(String, primary_key=True, index=True)
    workspace_id = Column(Integer, nullable=False, index=True)
    account_key = Column(String, nullable=False)
    provider_id = Column(String(128), nullable=False, index=True)
    provider_name = Column(String(255), nullable=False)
    platform = Column(String(255), nullable=True)
    environment = Column(String(64), nullable=False, index=True)
    provider_account_id = Column(String(512), nullable=False, index=True)
    account_name = Column(String(255), nullable=True)
    account_type = Column(String(128), nullable=True)
    currency = Column(String(32), nullable=True)
    identity_state = Column(String(32), nullable=False, default=AccountIdentityState.UNKNOWN.value, index=True)
    first_seen_at = Column(DateTime(timezone=True), nullable=False)
    last_seen_at = Column(DateTime(timezone=True), nullable=False, index=True)
    metadata_json = Column(JSON, nullable=False, default=dict)
    created_at = Column(DateTime(timezone=True), nullable=False)
    updated_at = Column(DateTime(timezone=True), nullable=False)

    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "account_key",
            name="uq_workspace_account_key",
        ),
        UniqueConstraint(
            "workspace_id",
            "workspace_account_id",
            name="uq_workspace_account_workspace_id",
        ),
    )


class WorkspaceAccountSourceBindingModel(Base):
    __tablename__ = "workspace_account_source_bindings"

    binding_id = Column(String, primary_key=True, index=True)
    workspace_id = Column(Integer, nullable=False, index=True)
    workspace_account_id = Column(
        String,
        nullable=False,
        index=True,
    )
    source_type = Column(String(64), nullable=False, index=True)
    source_id = Column(String(512), nullable=False)
    provider_connection_id = Column(String(255), nullable=True, index=True)
    psc_id = Column(String(255), nullable=True, index=True)
    state = Column(String(32), nullable=False, default=AccountBindingState.ACTIVE.value, index=True)
    first_observed_at = Column(DateTime(timezone=True), nullable=False)
    last_observed_at = Column(DateTime(timezone=True), nullable=False, index=True)
    metadata_json = Column(JSON, nullable=False, default=dict)

    __table_args__ = (
        UniqueConstraint(
            "workspace_account_id",
            "source_type",
            "source_id",
            name="uq_workspace_account_source",
        ),
    )


_ACCOUNT_IDENTITY_LOCK_SQL = text(
    "SELECT pg_advisory_xact_lock(hashtextextended(:lock_key, 0))"
)


class WorkspaceAccountRepository:
    def __init__(self, session_factory=SessionLocal) -> None:
        self.session_factory = session_factory

    def _session(self) -> Session:
        return self.session_factory()

    @staticmethod
    def _lock_account_identity(db: Session, workspace_id: int, account_key: str) -> None:
        """Serialize all PostgreSQL writers for one workspace account identity."""
        bind = db.get_bind()
        if bind is not None and getattr(getattr(bind, "dialect", None), "name", None) == "postgresql":
            db.execute(
                _ACCOUNT_IDENTITY_LOCK_SQL,
                {"lock_key": f"ttl.workspace_account:{int(workspace_id)}:{account_key}"},
            )

    @staticmethod
    def _account_from_model(row: WorkspaceAccountModel) -> WorkspaceAccount:
        return WorkspaceAccount(
            workspace_account_id=row.workspace_account_id,
            workspace_id=int(row.workspace_id),
            account_key=row.account_key,
            provider_id=row.provider_id,
            provider_name=row.provider_name,
            platform=row.platform,
            environment=row.environment,
            provider_account_id=row.provider_account_id,
            account_name=row.account_name,
            account_type=row.account_type,
            currency=row.currency,
            identity_state=AccountIdentityState(row.identity_state),
            first_seen_at=_as_utc(row.first_seen_at),
            last_seen_at=_as_utc(row.last_seen_at),
            metadata=dict(row.metadata_json or {}),
            created_at=_as_utc(row.created_at),
            updated_at=_as_utc(row.updated_at),
        )

    @staticmethod
    def _binding_from_model(row: WorkspaceAccountSourceBindingModel) -> AccountSourceBinding:
        return AccountSourceBinding(
            binding_id=row.binding_id,
            workspace_id=int(row.workspace_id),
            workspace_account_id=row.workspace_account_id,
            source_type=AccountSourceType(row.source_type),
            source_id=row.source_id,
            provider_connection_id=row.provider_connection_id,
            psc_id=row.psc_id,
            state=AccountBindingState(row.state),
            first_observed_at=_as_utc(row.first_observed_at),
            last_observed_at=_as_utc(row.last_observed_at),
            metadata=dict(row.metadata_json or {}),
        )

    def get_by_account_key(self, workspace_id: int, account_key: str) -> WorkspaceAccount | None:
        db = self._session()
        try:
            row = (
                db.query(WorkspaceAccountModel)
                .filter(
                    WorkspaceAccountModel.workspace_id == workspace_id,
                    WorkspaceAccountModel.account_key == account_key,
                )
                .first()
            )
            return self._account_from_model(row) if row else None
        finally:
            db.close()

    def count_workspace_accounts(self, workspace_id: int) -> int:
        db = self._session()
        try:
            return int(
                db.query(WorkspaceAccountModel)
                .filter(WorkspaceAccountModel.workspace_id == workspace_id)
                .count()
            )
        finally:
            db.close()

    def list_workspace_accounts(
        self,
        workspace_id: int,
        *,
        offset: int = 0,
        limit: int | None = None,
        workspace_account_id: str | None = None,
        workspace_account_ids: list[str] | None = None,
        db: Session | None = None,
    ) -> list[WorkspaceAccount]:
        """Read workspace accounts, optionally using the caller's authorized Session.

        Claim materialization may already hold a verified workspace-scoped
        SQLAlchemy Session. Reusing it keeps this topology lookup inside the
        same RLS context instead of opening an unscoped repository Session.
        The caller retains ownership when db is supplied.
        """
        if offset < 0 or (limit is not None and limit < 1):
            raise ValueError("Workspace account pagination values are invalid.")
        owns_session = db is None
        session = db if db is not None else self._session()
        try:
            query = session.query(WorkspaceAccountModel).filter(
                WorkspaceAccountModel.workspace_id == workspace_id
            )
            if workspace_account_id and workspace_account_ids is not None:
                raise ValueError("Specify one workspace-account filter, not both.")
            if workspace_account_id:
                query = query.filter(
                    WorkspaceAccountModel.workspace_account_id == workspace_account_id
                )
            elif workspace_account_ids is not None:
                normalized_ids = tuple(dict.fromkeys(
                    str(value).strip()
                    for value in workspace_account_ids
                    if str(value).strip()
                ))
                if not normalized_ids:
                    return []
                query = query.filter(
                    WorkspaceAccountModel.workspace_account_id.in_(normalized_ids)
                )
            query = query.order_by(
                WorkspaceAccountModel.provider_name.asc(),
                WorkspaceAccountModel.provider_account_id.asc(),
                WorkspaceAccountModel.workspace_account_id.asc(),
            ).offset(offset)
            if limit is not None:
                query = query.limit(limit)
            rows = query.all()
            return [self._account_from_model(row) for row in rows]
        finally:
            if owns_session:
                session.close()

    def list_bindings(
        self,
        workspace_id: int,
        workspace_account_id: str | None = None,
        workspace_account_ids: list[str] | None = None,
        *,
        db: Session | None = None,
    ) -> list[AccountSourceBinding]:
        """Read source bindings using an optional caller-owned authorized Session."""
        owns_session = db is None
        session = db if db is not None else self._session()
        try:
            query = session.query(WorkspaceAccountSourceBindingModel).filter(
                WorkspaceAccountSourceBindingModel.workspace_id == workspace_id
            )
            if workspace_account_id:
                query = query.filter(
                    WorkspaceAccountSourceBindingModel.workspace_account_id == workspace_account_id
                )
            elif workspace_account_ids is not None:
                if not workspace_account_ids:
                    return []
                query = query.filter(
                    WorkspaceAccountSourceBindingModel.workspace_account_id.in_(workspace_account_ids)
                )
            rows = query.order_by(
                WorkspaceAccountSourceBindingModel.last_observed_at.desc()
            ).all()
            return [self._binding_from_model(row) for row in rows]
        finally:
            if owns_session:
                session.close()

    def upsert_observation(
        self,
        *,
        account: WorkspaceAccount,
        binding: AccountSourceBinding,
    ) -> WorkspaceAccount:
        if binding.workspace_id != account.workspace_id:
            raise ValueError(
                "Institutional account and source binding must belong to the same workspace."
            )

        db = self._session()
        try:
            # The advisory lock closes the missing-row race in read-before-insert.
            # The unique constraint remains the durable final integrity guard.
            self._lock_account_identity(db, account.workspace_id, account.account_key)

            # Resolve an existing canonical row using both identity dimensions.
            # This makes reconciliation idempotent even when an earlier run
            # persisted the canonical primary key before failing later.
            row_by_id = (
                db.query(WorkspaceAccountModel)
                .filter(
                    WorkspaceAccountModel.workspace_id == account.workspace_id,
                    WorkspaceAccountModel.workspace_account_id
                    == account.workspace_account_id,
                )
                .with_for_update()
                .first()
            )

            row_by_key = (
                db.query(WorkspaceAccountModel)
                .filter(
                    WorkspaceAccountModel.workspace_id == account.workspace_id,
                    WorkspaceAccountModel.account_key == account.account_key,
                )
                .with_for_update()
                .first()
            )

            # If both lookups resolve, they must represent the same canonical
            # row. Otherwise the registry contains a genuine identity conflict
            # that must not be silently merged.
            if row_by_id is not None and row_by_key is not None:
                if row_by_id.workspace_account_id != row_by_key.workspace_account_id:
                    raise ValueError(
                        "Institutional account identity conflict: "
                        f"workspace_account_id={account.workspace_account_id!r} "
                        "and account_key resolve to different persisted rows."
                    )

            row = row_by_id or row_by_key

            if row is None:
                created_at = _as_utc(account.created_at)
                updated_at = _as_utc(account.updated_at) or created_at

                row = WorkspaceAccountModel(
                    workspace_account_id=account.workspace_account_id,
                    workspace_id=account.workspace_id,
                    account_key=account.account_key,
                    provider_id=account.provider_id,
                    provider_name=account.provider_name,
                    platform=account.platform,
                    environment=account.environment,
                    provider_account_id=account.provider_account_id,
                    account_name=account.account_name,
                    account_type=account.account_type,
                    currency=account.currency,
                    identity_state=account.identity_state.value,
                    first_seen_at=_as_utc(account.first_seen_at),
                    last_seen_at=_as_utc(account.last_seen_at),
                    metadata_json=dict(account.metadata),
                    created_at=created_at,
                    updated_at=updated_at,
                )
                db.add(row)
            else:
                # Reuse the persisted canonical row. This is the important
                # duplicate-key fix: the registry is keyed by
                # workspace_account_id, so finding that key means INSERT must
                # never be attempted again.
                row.account_key = account.account_key
                row.provider_id = account.provider_id or row.provider_id
                row.provider_name = account.provider_name or row.provider_name
                row.platform = account.platform or row.platform
                row.account_name = account.account_name or row.account_name
                row.account_type = account.account_type or row.account_type
                row.currency = account.currency or row.currency
                row.environment = account.environment or row.environment
                row.provider_account_id = account.provider_account_id or row.provider_account_id

                row_first_seen_at = _as_utc(row.first_seen_at)
                account_first_seen_at = _as_utc(account.first_seen_at)
                if row_first_seen_at is None:
                    row.first_seen_at = account_first_seen_at
                elif account_first_seen_at is None:
                    row.first_seen_at = row_first_seen_at
                else:
                    row.first_seen_at = min(
                        row_first_seen_at,
                        account_first_seen_at,
                    )

                row_last_seen_at = _as_utc(row.last_seen_at)
                account_last_seen_at = _as_utc(account.last_seen_at)
                if row_last_seen_at is None:
                    row.last_seen_at = account_last_seen_at
                elif account_last_seen_at is None:
                    row.last_seen_at = row_last_seen_at
                else:
                    row.last_seen_at = max(
                        row_last_seen_at,
                        account_last_seen_at,
                    )

                row.updated_at = _as_utc(account.updated_at) or _as_utc(row.updated_at)

                existing_meta = dict(row.metadata_json or {})
                provider_aliases = set(existing_meta.get("provider_id_observed_aliases") or ())
                provider_aliases.update(account.metadata.get("provider_id_observed_aliases") or ())
                environment_aliases = set(existing_meta.get("environment_observed_aliases") or ())
                environment_aliases.update(account.metadata.get("environment_observed_aliases") or ())
                existing_meta.update(account.metadata)
                if provider_aliases:
                    existing_meta["provider_id_observed_aliases"] = sorted(provider_aliases)
                if environment_aliases:
                    existing_meta["environment_observed_aliases"] = sorted(environment_aliases)
                row.metadata_json = existing_meta

                # A revocation is not undone by a routine observation. VERIFIED
                # remains strongest positive evidence; explicit source deletion
                # may move it to STALE, and a later verified observation may
                # re-establish it through the normal observation path.
                existing_state = AccountIdentityState(row.identity_state)
                if existing_state != AccountIdentityState.REVOKED:
                    if account.identity_state == AccountIdentityState.REVOKED:
                        row.identity_state = AccountIdentityState.REVOKED.value
                    elif (
                        account.environment == "unknown"
                        and account.identity_state == AccountIdentityState.UNKNOWN
                    ):
                        row.identity_state = AccountIdentityState.UNKNOWN.value
                    elif existing_state != AccountIdentityState.VERIFIED:
                        row.identity_state = account.identity_state.value

            # Bind the evidence/source relationship to the persisted canonical
            # account ID, not merely the incoming observation's ID.
            canonical_account_id = row.workspace_account_id

            binding_row = (
                db.query(WorkspaceAccountSourceBindingModel)
                .filter(
                    WorkspaceAccountSourceBindingModel.workspace_id == account.workspace_id,
                    WorkspaceAccountSourceBindingModel.workspace_account_id
                    == canonical_account_id,
                    WorkspaceAccountSourceBindingModel.source_type
                    == binding.source_type.value,
                    WorkspaceAccountSourceBindingModel.source_id
                    == binding.source_id,
                )
                .first()
            )

            if binding_row is None:
                db.add(
                    WorkspaceAccountSourceBindingModel(
                        binding_id=binding.binding_id,
                        workspace_id=binding.workspace_id,
                        workspace_account_id=canonical_account_id,
                        source_type=binding.source_type.value,
                        source_id=binding.source_id,
                        provider_connection_id=binding.provider_connection_id,
                        psc_id=binding.psc_id,
                        state=binding.state.value,
                        first_observed_at=_as_utc(binding.first_observed_at),
                        last_observed_at=_as_utc(binding.last_observed_at),
                        metadata_json=dict(binding.metadata),
                    )
                )
            else:
                binding_last_observed_at = _as_utc(binding_row.last_observed_at)
                observation_last_observed_at = _as_utc(binding.last_observed_at)

                if binding_last_observed_at is None:
                    binding_row.last_observed_at = observation_last_observed_at
                elif observation_last_observed_at is None:
                    binding_row.last_observed_at = binding_last_observed_at
                else:
                    binding_row.last_observed_at = max(
                        binding_last_observed_at,
                        observation_last_observed_at,
                    )

                existing_binding_state = AccountBindingState(binding_row.state)
                requested_binding_state = binding.state
                # Revocation is a terminal governance decision. Ordinary source
                # observations may reactivate INACTIVE/EXPIRED bindings, but
                # must never silently undo an explicit REVOKED state.
                effective_binding_state = (
                    AccountBindingState.REVOKED
                    if existing_binding_state == AccountBindingState.REVOKED
                    else requested_binding_state
                )
                binding_row.state = effective_binding_state.value
                binding_row.provider_connection_id = (
                    binding.provider_connection_id
                    or binding_row.provider_connection_id
                )
                binding_row.psc_id = binding.psc_id or binding_row.psc_id
                existing_meta = dict(binding_row.metadata_json or {})
                existing_events = list(existing_meta.get("lifecycle_events") or ())
                incoming_meta = dict(binding.metadata)
                existing_meta.update(incoming_meta)
                if effective_binding_state != existing_binding_state:
                    lifecycle_event = (
                        "BINDING_REACTIVATED"
                        if effective_binding_state == AccountBindingState.ACTIVE
                        else "BINDING_REVOKED"
                        if effective_binding_state == AccountBindingState.REVOKED
                        else "BINDING_STATE_CHANGED"
                    )
                    lifecycle_at = (
                        _as_utc(binding.last_observed_at) or utcnow()
                    ).isoformat()
                    existing_events.append({
                        "event": lifecycle_event,
                        "from_state": existing_binding_state.value,
                        "to_state": effective_binding_state.value,
                        "occurred_at": lifecycle_at,
                        "reason": "Source observation updated the binding lifecycle.",
                    })
                    lifecycle = dict(existing_meta.get("lifecycle") or {})
                    lifecycle.update({
                        "state": effective_binding_state.value,
                        "changed_at": lifecycle_at,
                        "reason": "Source observation updated the binding lifecycle.",
                    })
                    existing_meta["lifecycle"] = lifecycle
                if existing_events:
                    existing_meta["lifecycle_events"] = existing_events
                binding_row.metadata_json = existing_meta

            db.commit()
            db.refresh(row)
            return self._account_from_model(row)
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def deactivate_connection_bindings(
        self,
        *,
        workspace_id: int,
        provider_connection_id: str,
        db: Session | None = None,
        reason: str = "Provider Connection deleted.",
    ) -> dict[str, int]:
        """Deactivate bindings only after an explicit owning-connection deletion.

        Evidence Registry backfill bindings are retained as historical provenance
        and are not treated as active provider authority. An account becomes
        STALE only when it has no remaining active Provider Connection or PSC
        binding. This method is idempotent and never deletes account history.
        """
        owns_session = db is None
        session = db if db is not None else self._session()
        normalized_workspace_id = int(workspace_id)
        normalized_connection_id = str(provider_connection_id)
        now = utcnow()
        affected_ids: set[str] = set()
        try:
            # Read candidate account IDs without row locks, then acquire identity
            # advisory locks in deterministic order before locking/updating rows.
            candidate_rows = (
                session.query(WorkspaceAccountSourceBindingModel)
                .filter(
                    WorkspaceAccountSourceBindingModel.workspace_id == normalized_workspace_id,
                    WorkspaceAccountSourceBindingModel.provider_connection_id == normalized_connection_id,
                    WorkspaceAccountSourceBindingModel.state == AccountBindingState.ACTIVE.value,
                )
                .all()
            )
            affected_ids = {str(row.workspace_account_id) for row in candidate_rows}
            if not affected_ids:
                if owns_session:
                    session.commit()
                return {"bindings_deactivated": 0, "accounts_staled": 0}

            accounts = (
                session.query(WorkspaceAccountModel)
                .filter(
                    WorkspaceAccountModel.workspace_id == normalized_workspace_id,
                    WorkspaceAccountModel.workspace_account_id.in_(sorted(affected_ids)),
                )
                .all()
            )
            account_by_id = {str(row.workspace_account_id): row for row in accounts}
            for account_id in sorted(affected_ids):
                account_row = account_by_id.get(account_id)
                if account_row is not None:
                    self._lock_account_identity(
                        session,
                        normalized_workspace_id,
                        account_row.account_key,
                    )

            binding_rows = (
                session.query(WorkspaceAccountSourceBindingModel)
                .filter(
                    WorkspaceAccountSourceBindingModel.workspace_id == normalized_workspace_id,
                    WorkspaceAccountSourceBindingModel.provider_connection_id == normalized_connection_id,
                    WorkspaceAccountSourceBindingModel.state == AccountBindingState.ACTIVE.value,
                )
                .with_for_update()
                .all()
            )
            deactivated_at = now.isoformat()
            for binding_row in binding_rows:
                previous_state = AccountBindingState(binding_row.state)
                binding_row.state = AccountBindingState.INACTIVE.value
                metadata = dict(binding_row.metadata_json or {})
                lifecycle_events = list(metadata.get("lifecycle_events") or ())
                lifecycle_events.append({
                    "event": "BINDING_DEACTIVATED",
                    "from_state": previous_state.value,
                    "to_state": AccountBindingState.INACTIVE.value,
                    "occurred_at": deactivated_at,
                    "reason": str(reason),
                    "provider_connection_id": normalized_connection_id,
                })
                lifecycle = dict(metadata.get("lifecycle") or {})
                lifecycle.update({
                    "state": AccountBindingState.INACTIVE.value,
                    "reason": str(reason),
                    "changed_at": deactivated_at,
                    "provider_connection_id": normalized_connection_id,
                })
                metadata["lifecycle"] = lifecycle
                metadata["lifecycle_events"] = lifecycle_events
                binding_row.metadata_json = metadata

            staled = 0
            authoritative_types = (
                AccountSourceType.PROVIDER_CONNECTION.value,
                AccountSourceType.PROVIDER_SOURCE_CONTEXT.value,
            )
            for account_id in sorted(affected_ids):
                account_row = account_by_id.get(account_id)
                if account_row is None:
                    continue
                remaining = (
                    session.query(WorkspaceAccountSourceBindingModel)
                    .filter(
                        WorkspaceAccountSourceBindingModel.workspace_id == normalized_workspace_id,
                        WorkspaceAccountSourceBindingModel.workspace_account_id == account_id,
                        WorkspaceAccountSourceBindingModel.source_type.in_(authoritative_types),
                        WorkspaceAccountSourceBindingModel.state == AccountBindingState.ACTIVE.value,
                    )
                    .count()
                )
                current_state = AccountIdentityState(account_row.identity_state)
                if remaining == 0 and current_state in {
                    AccountIdentityState.VERIFIED,
                    AccountIdentityState.DISCOVERED,
                }:
                    account_row.identity_state = AccountIdentityState.STALE.value
                    account_row.updated_at = now
                    staled += 1

            session.commit()
            return {
                "bindings_deactivated": len(binding_rows),
                "accounts_staled": staled,
            }
        except Exception:
            session.rollback()
            raise
        finally:
            if owns_session:
                session.close()


workspace_account_repository = WorkspaceAccountRepository()


__all__ = [
    "WorkspaceAccountModel",
    "WorkspaceAccountRepository",
    "WorkspaceAccountSourceBindingModel",
    "workspace_account_repository",
]
