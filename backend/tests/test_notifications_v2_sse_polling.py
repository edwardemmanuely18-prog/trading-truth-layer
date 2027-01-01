from app.api.routes.notifications_v2 import (
    _SSE_MAX_IDLE_POLL_SECONDS,
    _SSE_POLL_SECONDS,
    _next_sse_poll_interval,
)


def test_idle_notification_streams_back_off_to_bounded_poll_interval():
    assert _next_sse_poll_interval(_SSE_POLL_SECONDS, had_events=False) == 4.0
    assert _next_sse_poll_interval(4.0, had_events=False) == _SSE_MAX_IDLE_POLL_SECONDS
    assert _next_sse_poll_interval(_SSE_MAX_IDLE_POLL_SECONDS, had_events=False) == _SSE_MAX_IDLE_POLL_SECONDS


def test_notification_activity_resets_poll_interval_to_low_latency():
    assert _next_sse_poll_interval(4.0, had_events=True) == _SSE_POLL_SECONDS
    assert _next_sse_poll_interval(_SSE_MAX_IDLE_POLL_SECONDS, had_events=True) == _SSE_POLL_SECONDS
