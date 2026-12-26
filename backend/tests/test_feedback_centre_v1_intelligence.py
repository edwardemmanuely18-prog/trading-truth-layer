from datetime import datetime, timezone

import pytest

from app.services.feedback_centre_v1.service import (
    _feedback_intelligence_cutoff,
    _feedback_intelligence_tokens,
    score_feedback_sentiment,
)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("The dashboard is excellent and helpful.", "positive"),
        ("The dashboard is broken and slow.", "negative"),
        ("The dashboard is excellent but confusing.", "mixed"),
        ("The dashboard is not good.", "negative"),
        ("The workflow has been described.", "unspecified"),
    ],
)
def test_feedback_sentiment_scoring_is_deterministic_and_non_destructive(text, expected):
    first = score_feedback_sentiment(text)
    assert first == score_feedback_sentiment(text)
    assert first["suggested_sentiment_code"] == expected
    assert 0.0 <= first["confidence"] <= 1.0
    assert first["assessment_payload"]["reported_sentiment_was_overwritten"] is False


def test_feedback_intelligence_tokens_normalize_case_and_remove_stop_words():
    tokens = _feedback_intelligence_tokens("The Dashboard and workflow are helpful!")
    assert "dashboard" in tokens
    assert "workflow" in tokens
    assert "the" not in tokens
    assert "and" not in tokens


def test_feedback_intelligence_reporting_window_is_bounded():
    assert isinstance(_feedback_intelligence_cutoff(90), datetime)
    with pytest.raises(ValueError):
        _feedback_intelligence_cutoff(6)
    with pytest.raises(ValueError):
        _feedback_intelligence_cutoff(366)
