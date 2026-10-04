from dataclasses import replace
from provider_source_context.models.domain import ProviderSourceContext, SourceIdentity
from provider_source_context.models.enums import PSCState, SourceRole
from provider_source_context.provenance import context_snapshot_hash


def _context():
    return ProviderSourceContext(
        psc_id="psc:test",
        workspace_id=1,
        source_key="1|binance|Binance|live|conn",
        source_identity=SourceIdentity(
            provider_id="binance",
            provider_name="Binance",
            vendor="Binance",
            system_name="Binance",
            environment="live",
        ),
        source_role=SourceRole.TRADING,
        state=PSCState.DRAFT,
    )


def test_snapshot_hash_is_deterministic():
    context = _context()
    assert context_snapshot_hash(context) == context_snapshot_hash(context)


def test_state_change_changes_hash():
    first = _context()
    second = replace(first, state=PSCState.DISCOVERING)
    assert context_snapshot_hash(first) != context_snapshot_hash(second)
