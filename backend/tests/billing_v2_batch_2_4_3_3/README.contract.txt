Batch 2.4.3.3 Evidence Registry contract tests.

No SQL migration, grant, RLS policy or environment/feature-flag change is included.
The API requires Authorization V2 evidence_registry read-only domain access and the
core commercial grant when Entitlements V2 is enabled. Advanced lineage is redacted
only from API browsing/detail responses when the operation grant is unavailable;
internal claim-materialization and IIS consumers retain the default full payload.
