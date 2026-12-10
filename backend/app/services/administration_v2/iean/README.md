# IEAN V2 — Phase 1

Institutional Evidence Attestation Network core and external submission boundary.

## Ownership

Administration V2 owns external participant identity, request, invitation and scoped participation.

IEAN does not own canonical evidence, claim verification, TVS, DAS or claim lifecycle.

## Current implementation boundary

This phase implements:

- external participant registry
- claim-scoped evidence requests
- short-lived scoped invitations
- external submission sessions
- deterministic submission assurance
- immutable-at-application-level raw submission preservation
- semantic attestation shaping
- audit-compatible lifecycle events
- a fail-closed UEA handoff boundary

The current UEA contract is trading/broker oriented and exposes `CUSTOM` as its extension point. IEAN therefore does not fabricate canonical `REVIEW`, `REFERENCE`, `COUNTERPARTY_RECORD` or `EXTERNAL_VALIDATION` records in the Registry. The bridge prepares a deterministic handoff envelope and remains fail-closed until the UEA canonical evidence contract is explicitly extended.
