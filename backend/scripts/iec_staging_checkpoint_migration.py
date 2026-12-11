"""Disabled legacy helper: this project manages Neon schema by reviewed direct SQL."""


def main() -> int:
    print("CHECKPOINT_SCHEMA_MANAGEMENT_MODE: DIRECT_SQL_IN_NEON")
    print("ALEMBIC_CHECKPOINT_HELPER: DISABLED")
    print("Use database/neon/iec/01_iec_checkpoint_schema_audit.sql, then the separately reviewed direct SQL DDL.")
    print("No connection, migration, or database operation was attempted.")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
