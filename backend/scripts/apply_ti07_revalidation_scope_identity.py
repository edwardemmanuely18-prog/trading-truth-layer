from __future__ import annotations

from pathlib import Path
import sys


def main() -> int:
    try:
        from app.core.db import engine
    except Exception as exc:  # pragma: no cover - environment-specific import
        print(
            "Could not import the project's configured SQLAlchemy engine from "
            f"app.core.db: {type(exc).__name__}: {exc}",
            file=sys.stderr,
        )
        return 2

    migration_path = (
        Path(__file__).resolve().parents[1]
        / "app"
        / "services"
        / "temporal_trust_v2"
        / "sql"
        / "002_revalidation_scope_identity.sql"
    )
    if not migration_path.is_file():
        print(f"Migration file not found: {migration_path}", file=sys.stderr)
        return 2

    sql = migration_path.read_text(encoding="utf-8")
    statements = [statement.strip() for statement in sql.split(";") if statement.strip()]
    if not statements:
        print("Migration contains no SQL statements.", file=sys.stderr)
        return 2

    connection = None
    cursor = None
    try:
        # Use the application's configured database engine; no credentials are
        # read from or written into this package.
        connection = engine.raw_connection()
        cursor = connection.cursor()
        for statement in statements:
            cursor.execute(statement)
        connection.commit()
        print("PASS: TI-07 scope-identity migration applied successfully.")
        print(f"Statements executed: {len(statements)}")
        return 0
    except Exception as exc:
        if connection is not None:
            try:
                connection.rollback()
            except Exception:
                pass
        print(
            "FAIL: TI-07 scope-identity migration was rolled back: "
            f"{type(exc).__name__}: {exc}",
            file=sys.stderr,
        )
        return 1
    finally:
        if cursor is not None:
            try:
                cursor.close()
            except Exception:
                pass
        if connection is not None:
            try:
                connection.close()
            except Exception:
                pass


if __name__ == "__main__":
    raise SystemExit(main())
