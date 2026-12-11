$ErrorActionPreference = 'Stop'
Write-Host 'IEC_CHECKPOINT_SCHEMA_MANAGEMENT_MODE: DIRECT_SQL_IN_NEON'
Write-Host 'ALEMBIC_CHECKPOINT_RUNNER: DISABLED'
Write-Host 'This project provisions the IEC checkpoint schema with reviewed direct SQL in Neon.'
Write-Host 'Run database/neon/iec/01_iec_checkpoint_schema_audit.sql first.'
Write-Host 'Only after reviewing its output, use database/neon/iec/02_create_iec_institutional_acquisition_checkpoints.sql.'
Write-Host 'Then run database/neon/iec/03_verify_iec_checkpoint_schema.sql.'
Write-Host 'No database connection, migration, or staging operation was attempted.'
exit 2
