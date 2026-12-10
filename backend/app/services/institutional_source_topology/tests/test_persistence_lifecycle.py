from datetime import datetime, timezone

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.db import Base
from app.services.institutional_source_topology.models import (
    AccountBindingState,
    AccountIdentityState,
    AccountObservation,
    AccountSourceType,
)
from app.services.institutional_source_topology.persistence import (
    WorkspaceAccountModel,
    WorkspaceAccountRepository,
    WorkspaceAccountSourceBindingModel,
)
from app.services.institutional_source_topology.service import InstitutionalAccountTopologyService


def _repository():
    engine = create_engine("sqlite:///:memory:")
    WorkspaceAccountModel.__table__.create(engine)
    WorkspaceAccountSourceBindingModel.__table__.create(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    return engine, WorkspaceAccountRepository(session_factory=factory)


def _observation(*, connection_id: str, account_id: str = "5053586340"):
    return AccountObservation(
        workspace_id=7,
        provider_id="MetaTrader 5",
        provider_name="MetaTrader 5",
        environment="demo",
        provider_account_id=account_id,
        identity_state=AccountIdentityState.VERIFIED,
        provider_connection_id=connection_id,
        source_type=AccountSourceType.PROVIDER_CONNECTION,
        source_id=connection_id,
        observed_at=datetime(2026, 12, 1, tzinfo=timezone.utc),
    )


def test_connection_delete_deactivates_only_its_binding_and_preserves_other_source():
    engine, repository = _repository()
    try:
        service = InstitutionalAccountTopologyService(repository=repository)
        first = service.observe(_observation(connection_id="conn-a"))
        service.observe(_observation(connection_id="conn-b"))

        result = repository.deactivate_connection_bindings(
            workspace_id=7,
            provider_connection_id="conn-a",
            reason="test deletion",
        )
        assert result == {"bindings_deactivated": 1, "accounts_staled": 0}

        bindings = repository.list_bindings(7, first.workspace_account_id)
        states = {item.source_id: item.state for item in bindings}
        assert states["conn-a"] == AccountBindingState.INACTIVE
        assert states["conn-b"] == AccountBindingState.ACTIVE
        account = next(
            item for item in repository.list_workspace_accounts(7)
            if item.workspace_account_id == first.workspace_account_id
        )
        assert account.identity_state == AccountIdentityState.VERIFIED
    finally:
        engine.dispose()


def test_last_authoritative_binding_deletion_marks_account_stale_but_keeps_backfill():
    engine, repository = _repository()
    try:
        service = InstitutionalAccountTopologyService(repository=repository)
        account = service.observe(_observation(connection_id="conn-a"))
        backfill = AccountObservation(
            workspace_id=7,
            provider_id="MetaTrader 5",
            provider_name="MetaTrader 5",
            environment="demo",
            provider_account_id="5053586340",
            identity_state=AccountIdentityState.DISCOVERED,
            source_type=AccountSourceType.EVIDENCE_REGISTRY_BACKFILL,
            source_id="workspace:7",
            observed_at=datetime(2026, 12, 1, tzinfo=timezone.utc),
        )
        service.observe(backfill)

        result = repository.deactivate_connection_bindings(
            workspace_id=7,
            provider_connection_id="conn-a",
            reason="test deletion",
        )
        assert result == {"bindings_deactivated": 1, "accounts_staled": 1}

        bindings = repository.list_bindings(7, account.workspace_account_id)
        states = {(item.source_type, item.source_id): item.state for item in bindings}
        assert states[(AccountSourceType.PROVIDER_CONNECTION, "conn-a")] == AccountBindingState.INACTIVE
        assert states[(AccountSourceType.EVIDENCE_REGISTRY_BACKFILL, "workspace:7")] == AccountBindingState.ACTIVE
        persisted = next(
            item for item in repository.list_workspace_accounts(7)
            if item.workspace_account_id == account.workspace_account_id
        )
        assert persisted.identity_state == AccountIdentityState.STALE
    finally:
        engine.dispose()


def test_deactivation_is_idempotent():
    engine, repository = _repository()
    try:
        InstitutionalAccountTopologyService(repository=repository).observe(
            _observation(connection_id="conn-a")
        )
        first = repository.deactivate_connection_bindings(
            workspace_id=7,
            provider_connection_id="conn-a",
        )
        second = repository.deactivate_connection_bindings(
            workspace_id=7,
            provider_connection_id="conn-a",
        )
        assert first == {"bindings_deactivated": 1, "accounts_staled": 1}
        assert second == {"bindings_deactivated": 0, "accounts_staled": 0}
    finally:
        engine.dispose()



def test_provider_alias_observations_resolve_to_one_workspace_account_and_preserve_aliases():
    engine, repository = _repository()
    try:
        service = InstitutionalAccountTopologyService(repository=repository)
        first = service.observe(AccountObservation(
            workspace_id=7,
            provider_id="Interactive Brokers",
            provider_name="Interactive Brokers",
            environment="DEMO",
            provider_account_id="DUP986794",
            identity_state=AccountIdentityState.DISCOVERED,
            provider_connection_id="ibkr-a",
            source_type=AccountSourceType.PROVIDER_CONNECTION,
            source_id="ibkr-a",
        ))
        second = service.observe(AccountObservation(
            workspace_id=7,
            provider_id="interactive_brokers",
            provider_name="interactive_brokers",
            environment="demo",
            provider_account_id="DUP986794",
            identity_state=AccountIdentityState.VERIFIED,
            provider_connection_id="ibkr-b",
            source_type=AccountSourceType.PROVIDER_CONNECTION,
            source_id="ibkr-b",
        ))
        assert first.workspace_account_id == second.workspace_account_id
        accounts = repository.list_workspace_accounts(7)
        assert len(accounts) == 1
        assert accounts[0].provider_id == "interactive_brokers"
        assert set(accounts[0].metadata["provider_id_observed_aliases"]) == {
            "Interactive Brokers", "interactive_brokers"
        }
        assert len(repository.list_bindings(7, first.workspace_account_id)) == 2
    finally:
        engine.dispose()


def test_verified_connection_with_unknown_environment_is_not_verified_as_account():
    engine, repository = _repository()
    try:
        service = InstitutionalAccountTopologyService(repository=repository)
        account = service.observe(AccountObservation(
            workspace_id=7,
            provider_id="MetaTrader 5",
            provider_name="MetaTrader 5",
            environment="unknown",
            provider_account_id="5053586340",
            identity_state=AccountIdentityState.VERIFIED,
            provider_connection_id="mt5-unknown-env",
            source_type=AccountSourceType.PROVIDER_CONNECTION,
            source_id="mt5-unknown-env",
        ))
        assert account.environment == "unknown"
        assert account.identity_state == AccountIdentityState.UNKNOWN
    finally:
        engine.dispose()


def test_postgres_identity_lock_is_workspace_and_key_scoped():
    class Dialect:
        name = "postgresql"

    class Bind:
        dialect = Dialect()

    class FakeSession:
        def __init__(self):
            self.calls = []

        def get_bind(self):
            return Bind()

        def execute(self, statement, params):
            self.calls.append((str(statement), params))

    _engine, repository = _repository()
    try:
        db = FakeSession()
        repository._lock_account_identity(db, 7, "7|metatrader_5|demo|5053586340")
        assert len(db.calls) == 1
        assert "pg_advisory_xact_lock" in db.calls[0][0]
        assert db.calls[0][1]["lock_key"] == "ttl.workspace_account:7:7|metatrader_5|demo|5053586340"
    finally:
        _engine.dispose()


def test_reobserved_inactive_binding_reactivates_with_lifecycle_lineage():
    engine, repository = _repository()
    try:
        service = InstitutionalAccountTopologyService(repository=repository)
        account = service.observe(_observation(connection_id="conn-a"))
        repository.deactivate_connection_bindings(
            workspace_id=7,
            provider_connection_id="conn-a",
            reason="operator disconnected source",
        )

        service.observe(_observation(connection_id="conn-a"))
        binding = next(
            item for item in repository.list_bindings(7, account.workspace_account_id)
            if item.source_id == "conn-a"
        )
        assert binding.state == AccountBindingState.ACTIVE
        events = binding.metadata["lifecycle_events"]
        assert [event["event"] for event in events] == [
            "BINDING_DEACTIVATED", "BINDING_REACTIVATED"
        ]
        assert events[-1]["from_state"] == "INACTIVE"
        assert events[-1]["to_state"] == "ACTIVE"
        assert binding.metadata["lifecycle"]["state"] == "ACTIVE"
    finally:
        engine.dispose()


def test_reobserved_revoked_binding_and_account_are_not_silently_reactivated():
    engine, repository = _repository()
    try:
        service = InstitutionalAccountTopologyService(repository=repository)
        account = service.observe(_observation(connection_id="conn-a"))
        session = repository._session()
        try:
            account_row = session.query(WorkspaceAccountModel).filter_by(
                workspace_account_id=account.workspace_account_id
            ).one()
            binding_row = session.query(WorkspaceAccountSourceBindingModel).filter_by(
                workspace_account_id=account.workspace_account_id,
                source_id="conn-a",
            ).one()
            account_row.identity_state = AccountIdentityState.REVOKED.value
            binding_row.state = AccountBindingState.REVOKED.value
            session.commit()
        finally:
            session.close()

        service.observe(_observation(connection_id="conn-a"))
        persisted = next(
            item for item in repository.list_workspace_accounts(7)
            if item.workspace_account_id == account.workspace_account_id
        )
        binding = next(
            item for item in repository.list_bindings(7, account.workspace_account_id)
            if item.source_id == "conn-a"
        )
        assert persisted.identity_state == AccountIdentityState.REVOKED
        assert binding.state == AccountBindingState.REVOKED
    finally:
        engine.dispose()
