# Market Environment Entitlement Enforcement Test Contract

This test package covers:
- the 12 authoritative Market Environment page keys;
- exact resource-mapping requirements for page and operation features;
- fail-closed behavior for unverified mappings and malformed access modes;
- Sandbox sample-mode non-fallback;
- core/live and advanced-mode requirements;
- all 32 direct Market Environment API route contracts;
- V2 read_only versus operating domain authorization;
- retained platform-owner controls and audit-reader restriction;
- the Claim Operations read-domain boundary on claim-context APIs;
- domain-aware shared page-decision allowlisting for Claim Operations, Evidence Acquisition, Evidence Registry and Market Environment.

The source-contract tests parse the installed route files. The helper tests exercise the dependency's entitlement/mode decisions; their import relies on the normal backend runtime packages used by the project.

These tests do not approve/publish entitlement catalogue entries, validate live resource mappings, test Neon RLS across two populated workspaces, or authorize sample data. Those items are separately controlled by catalogue governance and Batch 2.4.4 tenant-isolation acceptance.
