# TTL V2 Provider Source Context (PSC)

Provider Source Context is the durable contextual anchor for a provider-backed source.

It intentionally does **not** certify artifact authenticity, canonical evidence, claim sufficiency, or verification truth.

## Responsibilities

- durable source identity and environment
- scope and representation context
- authority/provenance posture
- acquisition capability records
- provider evidence profiles
- connection bindings without storing secrets
- lifecycle / health / change history
- versioned context snapshots with hashes

## Persistence

This package uses SQLAlchemy models compatible with `app.core.db.Base` and a repository that follows the existing `SessionLocal` pattern. The project does not require Alembic.

Execute `sql/001_provider_source_context.sql` directly against the Neon PostgreSQL database before enabling the API route.

## Security boundary

Credentials remain in the Provider Connections/security boundary. PSC stores at most a safe `credential_reference`. Provider connection IDs are bindings, not evidence.

## Lifecycle

`DRAFT -> DISCOVERING -> ESTABLISHING -> ESTABLISHED -> ACTIVE`

with controlled degradation, suspension, revocation and archival paths. Invalid transitions fail closed.
