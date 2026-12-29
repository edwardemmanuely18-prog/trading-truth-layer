"""ECB publication calendar and freshness policy.

The ECB reference-rate publication calendar follows TARGET operating days.
Publication is normally available around 16:00 Europe/Frankfurt time; a
30-minute buffer avoids racing the daily publication.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

ECB_TIMEZONE = ZoneInfo("Europe/Frankfurt")
ECB_PUBLICATION_CUTOFF = time(16, 30)


def easter_sunday(year: int) -> date:
    """Gregorian Easter date (Meeus/Jones/Butcher algorithm)."""
    a = year % 19
    b = year // 100
    c = year % 100
    d = b // 4
    e = b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i = c // 4
    k = c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month = (h + l - 7 * m + 114) // 31
    day = ((h + l - 7 * m + 114) % 31) + 1
    return date(year, month, day)


def target_closing_days(year: int) -> frozenset[date]:
    """TARGET calendar closing dates relevant to ECB daily reference rates."""
    easter = easter_sunday(year)
    return frozenset(
        {
            date(year, 1, 1),
            easter - timedelta(days=2),
            easter + timedelta(days=1),
            date(year, 5, 1),
            date(year, 12, 25),
            date(year, 12, 26),
        }
    )


def is_target_business_day(day: date) -> bool:
    if day.weekday() >= 5:
        return False
    return day not in target_closing_days(day.year)


def previous_target_business_day(day: date, *, inclusive: bool = True) -> date:
    candidate = day if inclusive else day - timedelta(days=1)
    while not is_target_business_day(candidate):
        candidate -= timedelta(days=1)
    return candidate


def latest_expected_ecb_publication_date(
    now: datetime | None = None,
    *,
    publication_cutoff: time = ECB_PUBLICATION_CUTOFF,
) -> date:
    """Latest ECB publication expected to be available at now.

    Before the daily publication cutoff, the current business day is not yet
    expected. Weekends and TARGET closing days resolve to the previous TARGET
    business day instead of generating false stale-rate alerts.
    """
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    local = current.astimezone(ECB_TIMEZONE)
    candidate = local.date()
    if local.timetz().replace(tzinfo=None) < publication_cutoff:
        candidate -= timedelta(days=1)
    return previous_target_business_day(candidate)


def expected_ecb_rate_date_for_observation(
    *,
    requested_date: date,
    rate_timestamp: datetime | None,
) -> date:
    """Resolve the latest ECB publication that existed at observation time.

    If a source timestamp is absent, the rate date is treated as an end-of-day
    observation. Naive timestamps are interpreted as UTC, matching TTL's
    canonical temporal storage convention.
    """
    if rate_timestamp is None:
        observed_at = datetime.combine(
            requested_date,
            time(18, 0),
            tzinfo=ECB_TIMEZONE,
        )
    else:
        observed_at = rate_timestamp
        if observed_at.tzinfo is None:
            observed_at = observed_at.replace(tzinfo=timezone.utc)
    return latest_expected_ecb_publication_date(observed_at)


def is_ecb_rate_set_fresh(
    latest_publication_date: date | None,
    *,
    now: datetime | None = None,
) -> bool:
    if latest_publication_date is None:
        return False
    return latest_publication_date >= latest_expected_ecb_publication_date(now)
