from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from sqlalchemy import event
from sqlalchemy.orm import Session

from app.core.temporal_context import (
    _UTC_LOCAL_TIMEZONE_SQL,
    apply_temporal_context_after_begin,
    register_temporal_session_hook,
)


class RecordingConnection:
    def __init__(self, dialect_name: str) -> None:
        self.dialect = SimpleNamespace(name=dialect_name)
        self.statements: list[str] = []

    def exec_driver_sql(self, statement: str) -> None:
        self.statements.append(statement)


def test_outer_postgresql_transaction_sets_utc_transaction_locally() -> None:
    connection = RecordingConnection("postgresql")

    apply_temporal_context_after_begin(
        session=SimpleNamespace(),
        transaction=SimpleNamespace(parent=None),
        connection=connection,
    )

    assert connection.statements == [_UTC_LOCAL_TIMEZONE_SQL]


def test_nested_transaction_does_not_reapply_temporal_context() -> None:
    connection = RecordingConnection("postgresql")

    apply_temporal_context_after_begin(
        session=SimpleNamespace(),
        transaction=SimpleNamespace(parent=object()),
        connection=connection,
    )

    assert connection.statements == []


def test_non_postgresql_connection_is_unchanged() -> None:
    connection = RecordingConnection("sqlite")

    apply_temporal_context_after_begin(
        session=SimpleNamespace(),
        transaction=SimpleNamespace(parent=None),
        connection=connection,
    )

    assert connection.statements == []


def test_temporal_hook_registration_is_idempotent() -> None:
    from app.core.temporal_context import apply_temporal_context_after_begin

    was_registered = event.contains(
        Session, "after_begin", apply_temporal_context_after_begin
    )
    try:
        register_temporal_session_hook()
        register_temporal_session_hook()
        assert event.contains(
            Session, "after_begin", apply_temporal_context_after_begin
        )
    finally:
        if not was_registered and event.contains(
            Session, "after_begin", apply_temporal_context_after_begin
        ):
            event.remove(
                Session, "after_begin", apply_temporal_context_after_begin
            )


def test_core_engine_keeps_existing_rls_hook_and_registers_temporal_hook() -> None:
    backend_root = Path(__file__).resolve().parents[1]
    source = (backend_root / "app" / "core" / "db.py").read_text(encoding="utf-8")

    assert "register_temporal_session_hook" in source
    assert "register_temporal_session_hook()" in source
    assert (
        'event.listen(SQLAlchemySession, "after_begin", apply_rls_context_after_begin)'
        in source
    )
    for role in (
        "ttl_app_runtime",
        "ttl_market_environment_worker",
        "ttl_iec_dispatcher",
        "ttl_billing_processor_worker",
    ):
        assert role in source
    assert "SELECT current_user" in source


def test_dedicated_currency_writer_registers_the_same_temporal_hook() -> None:
    backend_root = Path(__file__).resolve().parents[1]
    source = (
        backend_root
        / "app"
        / "services"
        / "currency"
        / "currency_sync_worker.py"
    ).read_text(encoding="utf-8")

    assert "CURRENCY_SYNC_DATABASE_URL" in source
    assert "ttl_currency_writer" in source
    assert "from app.core.temporal_context import register_temporal_session_hook" in source
    assert "register_temporal_session_hook()" in source
    assert source.index("register_temporal_session_hook()") < source.index(
        "engine = create_engine(url, pool_pre_ping=True, future=True)"
    )
