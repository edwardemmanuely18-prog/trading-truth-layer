"""Run due daily Market Environment state materialization profiles.

Invoke from the backend environment after provider acquisition has completed.
The command is safe to run repeatedly: each scope is materialized at most once
per UTC date unless an operator creates a new snapshot through the API.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from app.core.db import SessionLocal
from app.services.market_environment.state.contemporaneous_materialization import (
    ContemporaneousDimensionStateMaterializer,
)


def main() -> int:
    db = SessionLocal()
    run_at = datetime.now(timezone.utc)
    try:
        outcomes = ContemporaneousDimensionStateMaterializer(db).materialize_due_profiles(now=run_at)
        summary = {
            "checked": len(outcomes),
            "materialized": sum(1 for row in outcomes if row.get("status") == "MATERIALIZED"),
            "already_materialized": sum(1 for row in outcomes if row.get("status") == "ALREADY_MATERIALIZED"),
            "blocked": sum(1 for row in outcomes if str(row.get("status", "")).startswith("BLOCKED")),
            "failed": sum(1 for row in outcomes if row.get("status") == "FAILED"),
        }
        payload = {"run_at_utc": run_at.isoformat(), "summary": summary, "outcomes": outcomes}
        rendered = json.dumps(payload, default=str, separators=(",", ":"))
        print(json.dumps(payload, default=str, indent=2))
        backend_root = Path(__file__).resolve().parents[2]
        log_dir = backend_root / "logs" / "market_environment_state_materialization"
        log_dir.mkdir(parents=True, exist_ok=True)
        log_path = log_dir / f"{run_at.strftime('%Y%m%d')}.jsonl"
        with log_path.open("a", encoding="utf-8") as handle:
            handle.write(rendered + "\n")
        return 1 if summary["failed"] else 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
