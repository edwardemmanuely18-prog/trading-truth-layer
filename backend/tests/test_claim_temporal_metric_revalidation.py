from datetime import datetime, timedelta, timezone

from app.api.routes.iec_general_acquisition import _is_new_source_metric_registry_receipt


def test_temporal_hook_distinguishes_new_registry_receipt_from_old_replay() -> None:
    started = datetime(2026, 10, 22, 10, 0, tzinfo=timezone.utc)
    assert _is_new_source_metric_registry_receipt(
        {"registered_at": started + timedelta(seconds=1)}, started
    ) is True
    assert _is_new_source_metric_registry_receipt(
        {"registered_at": started - timedelta(days=1)}, started
    ) is False
    assert _is_new_source_metric_registry_receipt(
        {"registered_at": "2026-10-22T10:00:01Z"}, started
    ) is False
