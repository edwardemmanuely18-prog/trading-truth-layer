from datetime import datetime, timezone

from app.services.institutional_evidence_connectivity.integrations.institutional_source_acquisition import (
    InstitutionalSourceAcquisitionHandler,
)


def make_handler(clock):
    return InstitutionalSourceAcquisitionHandler(
        connection_resolver=lambda *_args: None,
        raw_evidence_adapter=None,
        clock=clock,
    )


def test_explicit_none_clock_uses_default_utc_clock():
    handler = make_handler(None)

    assert callable(handler.clock)
    now = handler.clock()
    assert isinstance(now, datetime)
    assert now.tzinfo is not None
    assert now.utcoffset() == timezone.utc.utcoffset(now)


def test_injected_clock_is_preserved():
    sentinel = datetime(2026, 10, 16, 12, 0, tzinfo=timezone.utc)
    clock = lambda: sentinel

    handler = make_handler(clock)

    assert handler.clock is clock
    assert handler.clock() is sentinel
