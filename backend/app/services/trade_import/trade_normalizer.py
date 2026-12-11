from hashlib import sha256
from datetime import datetime, timezone

from app.core.temporal_values import TemporalValueError, parse_temporal_value


def normalize_symbol(value):

    if value is None:
        return ""

    return str(value).strip().upper()


def normalize_side(value):

    if value is None:
        return "unknown"

    side = str(value).strip().lower()

    if side in [
        "buy",
        "long",
        "b",
        "0",
    ]:
        return "buy"

    if side in [
        "sell",
        "short",
        "s",
        "1",
    ]:
        return "sell"

    return "unknown"


def safe_float(
    value,
    default=0.0,
):

    try:

        if value in [
            None,
            "",
        ]:
            return default

        return float(value)

    except Exception:
        return default


def parse_datetime(value, *, source_timezone=None):
    """Parse an event instant without assuming a timezone for naive values.

    Empty values retain the legacy ``None`` result. Non-empty but ambiguous
    values raise ``TemporalValueError`` so the caller can reject/quarantine the
    row rather than silently treating browser or host-local wall time as UTC.
    """
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    return parse_temporal_value(
        value,
        source_timezone=source_timezone,
        field_name="trade timestamp",
    ).fingerprint_value


def build_trade_fingerprint(
    workspace_id,
    member_id,
    symbol,
    side,
    opened_at,
    entry_price,
    quantity,
):

    raw = (
        f"{workspace_id}|"
        f"{member_id}|"
        f"{symbol}|"
        f"{side}|"
        f"{opened_at}|"
        f"{entry_price}|"
        f"{quantity}"
    )

    return sha256(
        raw.encode()
    ).hexdigest()


def generate_trade_hash(
    broker_trade_id,
    symbol,
    opened_at,
):

    raw = (
        f"{broker_trade_id}|"
        f"{symbol}|"
        f"{opened_at}"
    )

    return sha256(
        raw.encode()
    ).hexdigest()


def parse_rows_by_source(
    source_type,
    file_bytes,
):
    import importlib.util
    from pathlib import Path

    legacy_path = (
        Path(__file__)
        .resolve()
        .parent.parent
        / "trade_import.py"
    )

    spec = importlib.util.spec_from_file_location(
        "ttl_trade_import_legacy",
        legacy_path,
    )

    module = importlib.util.module_from_spec(
        spec)

    spec.loader.exec_module(module)

    return module.parse_rows_by_source(
        source_type=source_type,
        file_bytes=file_bytes,
    )


def _load_legacy_trade_import_module():
    import importlib.util
    from pathlib import Path

    legacy_path = Path(__file__).resolve().parent.parent / "trade_import.py"
    spec = importlib.util.spec_from_file_location("ttl_trade_import_legacy", legacy_path)
    if spec is None or spec.loader is None:
        raise RuntimeError("Unable to load canonical trade-import implementation.")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def process_import_rows(
    rows,
    source_type,
    existing_fingerprints=None,
    *,
    source_timezone=None,
):
    """Public package bridge to the canonical importer with timezone context."""
    module = _load_legacy_trade_import_module()
    return module.process_import_rows(
        rows,
        source_type=source_type,
        source_timezone=source_timezone,
        existing_fingerprints=existing_fingerprints or set(),
    )


def build_stream_event_payload(
    workspace_id,
    source_type,
    trade,
    *,
    source_timezone=None,
):
    """Build a normalized stream event through the canonical importer."""
    module = _load_legacy_trade_import_module()
    normalized = module.normalize_trade(
        {**trade, "source_type": source_type},
        source_timezone=source_timezone,
    )
    return {
        "workspace_id": workspace_id,
        "source_type": str(source_type or "").strip().lower(),
        "event_type": "trade",
        "ingested_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "trade": normalized,
    }
