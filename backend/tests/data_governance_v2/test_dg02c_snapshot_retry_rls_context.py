from __future__ import annotations

from sqlalchemy import create_engine, event, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

import app.core.rls_context as rls_context
from app.services.claim_operations_v2.claim_service import (
    SQLAlchemyUCSApplicationPersistence,
)


class _TrackedSession(Session):
    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self.lifecycle: list[str] = []

    def rollback(self) -> None:
        self.lifecycle.append("rollback")
        super().rollback()

    def invalidate(self) -> None:
        self.lifecycle.append("invalidate")
        super().invalidate()


def test_snapshot_retry_dispatches_after_begin_again_after_session_invalidation(
    monkeypatch,
) -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    hook_observations: list[dict] = []
    attempts: list[int] = []

    # app.core.db registers this listener on SQLAlchemy's base Session.
    # _TrackedSession inherits it; do not register it a second time here.
    assert event.contains(
        Session,
        "after_begin",
        rls_context.apply_rls_context_after_begin,
    )

    def capture_context_without_database_guc(connection, values) -> bool:
        # The real SQLAlchemy event supplies its live SQLite Connection.
        # Capture context instead of issuing PostgreSQL-specific set_config.
        hook_observations.append(
            {
                "dialect": connection.dialect.name,
                "user_id": values["user_id"],
                "workspace_id": values["workspace_id"],
            }
        )
        return True

    monkeypatch.setattr(
        rls_context,
        "apply_rls_context",
        capture_context_without_database_guc,
    )

    session = _TrackedSession(bind=engine)
    session.info[rls_context.RLS_CONTEXT_INFO_KEY] = {
        "user_id": "17",
        "workspace_id": "42",
    }

    persistence = SQLAlchemyUCSApplicationPersistence(session)

    def simulate_snapshot_attempt(
        statement,
        *,
        attempt: int,
        diagnostic_context=None,
    ) -> None:
        # This starts a real SQLAlchemy outer transaction. The registered
        # after_begin listener is dispatched automatically.
        result = session.execute(text("SELECT 1"))
        assert result.scalar_one() == 1
        result.close()

        attempts.append(attempt)

        if attempt == 1:
            raise OperationalError(
                "synthetic snapshot UPSERT",
                {},
                RuntimeError("synthetic transient connection failure"),
            )

    monkeypatch.setattr(
        persistence,
        "_execute_snapshot_upsert_attempt",
        simulate_snapshot_attempt,
    )

    try:
        persistence._execute_with_retry(
            object(),
            label="UPSERT_SNAPSHOT_BUNDLE",
        )

        assert attempts == [1, 2]
        assert session.lifecycle == ["rollback", "invalidate"]

        # One registered listener dispatch per new outer transaction.
        assert len(hook_observations) == 2
        assert all(item["dialect"] == "sqlite" for item in hook_observations)
        assert all(item["user_id"] == "17" for item in hook_observations)
        assert all(item["workspace_id"] == "42" for item in hook_observations)

        current = rls_context.context_values(session)
        assert current["user_id"] == "17"
        assert current["workspace_id"] == "42"
    finally:
        session.close()
        engine.dispose()