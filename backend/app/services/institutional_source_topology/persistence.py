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
)
from sqlalchemy.orm import Session

from app.core.db import Base, SessionLocal

from .models import (
    AccountBindingState,
    AccountIdentityState,
    AccountSourceBinding,
    AccountSourceType,
    WorkspaceAccount,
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


class WorkspaceAccountRepository:
    def __init__(self, session_factory=SessionLocal) -> None:
        self.session_factory = session_factory

    def _session(self) -> Session:
        return self.session_factory()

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

    def list_workspace_accounts(self, workspace_id: int) -> list[WorkspaceAccount]:
        db = self._session()
        try:
            rows = (
                db.query(WorkspaceAccountModel)
                .filter(WorkspaceAccountModel.workspace_id == workspace_id)
                .order_by(
                    WorkspaceAccountModel.provider_name.asc(),
                    WorkspaceAccountModel.provider_account_id.asc(),
                )
                .all()
            )
            return [self._account_from_model(row) for row in rows]
        finally:
            db.close()

    def list_bindings(
        self,
        workspace_id: int,
        workspace_account_id: str | None = None,
    ) -> list[AccountSourceBinding]:
        db = self._session()
        try:
            query = db.query(WorkspaceAccountSourceBindingModel).filter(
                WorkspaceAccountSourceBindingModel.workspace_id == workspace_id
            )
            if workspace_account_id:
                query = query.filter(
                    WorkspaceAccountSourceBindingModel.workspace_account_id == workspace_account_id
                )
            rows = query.order_by(
                WorkspaceAccountSourceBindingModel.last_observed_at.desc()
            ).all()
            return [self._binding_from_model(row) for row in rows]
        finally:
            db.close()

    def upsert_observation(
        self,
        *,
        account: WorkspaceAccount,
        binding: AccountSourceBinding,
    ) -> WorkspaceAccount:
        db = self._session()
        try:
            # Resolve an existing canonical row using both identity dimensions.
            # This makes reconciliation idempotent even when an earlier run
            # persisted the canonical primary key before failing later.
            row_by_id = (
                db.query(WorkspaceAccountModel)
                .filter(
                    WorkspaceAccountModel.workspace_account_id
                    == account.workspace_account_id,
                )
                .first()
            )

            row_by_key = (
                db.query(WorkspaceAccountModel)
                .filter(
                    WorkspaceAccountModel.workspace_id == account.workspace_id,
                    WorkspaceAccountModel.account_key == account.account_key,
                )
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
                existing_meta.update(account.metadata)
                row.metadata_json = existing_meta

                # VERIFIED is the strongest positive identity state. A later
                # observational backfill must not downgrade it.
                existing_state = AccountIdentityState(row.identity_state)
                if existing_state != AccountIdentityState.VERIFIED:
                    row.identity_state = account.identity_state.value

            # Bind the evidence/source relationship to the persisted canonical
            # account ID, not merely the incoming observation's ID.
            canonical_account_id = row.workspace_account_id

            binding_row = (
                db.query(WorkspaceAccountSourceBindingModel)
                .filter(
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

                binding_row.state = binding.state.value
                binding_row.provider_connection_id = (
                    binding.provider_connection_id
                    or binding_row.provider_connection_id
                )
                binding_row.psc_id = binding.psc_id or binding_row.psc_id
                existing_meta = dict(binding_row.metadata_json or {})
                existing_meta.update(binding.metadata)
                binding_row.metadata_json = existing_meta

            db.commit()
            db.refresh(row)
            return self._account_from_model(row)
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()


workspace_account_repository = WorkspaceAccountRepository()


__all__ = [
    "WorkspaceAccountModel",
    "WorkspaceAccountRepository",
    "WorkspaceAccountSourceBindingModel",
    "workspace_account_repository",
]
