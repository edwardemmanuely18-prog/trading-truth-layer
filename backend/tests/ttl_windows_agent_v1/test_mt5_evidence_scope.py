from types import SimpleNamespace

from app.mt5_evidence_scope import apply_mt5_evidence_scope


def _evidence_package():
    return SimpleNamespace(
        terminal=object(),
        user=object(),
        broker=object(),
        server=object(),
        account=object(),
        balance=object(),
        equity=object(),
        margin=object(),
        buying_power=object(),
        history=object(),
        symbols=[object()],
        prices=[object()],
        orders=[object()],
        deals=[object()],
        trades=[object()],
        positions=[object()],
        activities=[object()],
        executions=[object()],
    )


def test_mt5_agent_evidence_scope_removes_unselected_and_unsupported_families():
    package = _evidence_package()

    scoped = apply_mt5_evidence_scope(
        package,
        {"deals", "account", "user", "activity"},
    )

    assert scoped.account is package.account
    assert scoped.deals == package.deals
    assert scoped.terminal is None
    assert scoped.user is None
    assert scoped.broker is None
    assert scoped.server is None
    assert scoped.balance is None
    assert scoped.equity is None
    assert scoped.margin is None
    assert scoped.buying_power is None
    assert scoped.history is None
    assert scoped.symbols == []
    assert scoped.prices == []
    assert scoped.orders == []
    assert scoped.trades == []
    assert scoped.positions == []
    assert scoped.activities == []
    assert scoped.executions == []


def test_mt5_agent_deals_do_not_implicitly_emit_reconstructed_trades():
    package = _evidence_package()

    scoped = apply_mt5_evidence_scope(package, {"deals"})

    assert scoped.deals == package.deals
    assert scoped.trades == []
    assert scoped.account is None