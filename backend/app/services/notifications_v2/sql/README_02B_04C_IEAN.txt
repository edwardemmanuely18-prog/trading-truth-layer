TTL NOTIFICATIONS 02B-04C — IEAN SOURCE PUBLISHERS

SCOPE
-----
This package adds two IEAN source-event publishers and one bounded recovery
function. It does not change existing notification tables, constraints,
triggers, RLS policies, roles, role memberships, projector SQL, email delivery,
or production feature flags.

APPROVED REVIEW DISPOSITIONS
----------------------------
ACCEPTED
REJECTED
MORE_INFORMATION_REQUIRED

ACCEPTED is only the IEAN human-review disposition. It does not verify canonical
evidence, publish a claim, or change claim lifecycle state. Review notes stay in
the existing audit record and are not copied into notification content/context.
Review notices use neutral INFO severity; no severity ranking is inferred from
the disposition.

EVENT GATES
-----------
1. EVIDENCE_REQUEST_SUBMISSION_RECEIVED is eligible only after the UEA handoff
   succeeds and the IEAN submission is CANONICALIZED / REGISTERED, the request
   is REGISTERED, and its associated session is COMPLETED.
2. EVIDENCE_SUBMISSION_REVIEWED is eligible only from a committed audit_events
   row for the same workspace/submission with one of the three approved
   dispositions and a valid internal actor binding.
3. Both events resolve only the original IEAN request owner. No reviewer or
   alternate recipient is inferred because the inspected request model has no
   authoritative assignment field. The workspace membership ID/version is
   captured and validated when the sealed recipient snapshot is appended.
4. If the immediate best-effort append fails, the already-committed source row
   remains authoritative. The new bounded reconciliation function can recover
   eligible source rows later, provided the caller has the source-projector role
   identity and the owner is still an active workspace member at recovery time.

DATABASE SCRIPT ORDER
---------------------
A. 009_notifications_v2_iean_source_publishers_preflight_read_only.sql
   Run on the dedicated acceptance Neon branch, database neondb, as
   neondb_owner. It is read-only. Stop if any preflight check fails.

B. 010_notifications_v2_iean_source_publishers_apply.sql
   Run once only after A passes. It creates four new SECURITY DEFINER functions
   and grants EXECUTE only to ttl_app_runtime for the two publisher entry points
   and to ttl_notifications_source_projector for the bounded reconciler. The
   private append helper remains owner-only. The script uses BEGIN/COMMIT and
   contains guards that stop if any of the four function names already exists.

C. 011_notifications_v2_iean_source_publishers_postcheck_read_only.sql
   Run after B. All assertions must pass. Confirm direct app table privileges
   remain absent, RLS and FORCE RLS remain enabled, and the source-projector
   worker role remains NOLOGIN / NOBYPASSRLS.

D. 012_notifications_v2_iean_source_publishers_rollback.sql
   Emergency rollback only. It removes only the four newly introduced functions,
   never uses CASCADE, and refuses to run if any IEAN source event has already
   been appended. It does not reverse source/audit records or recipient history.

APPLICATION INSTALLATION
------------------------
Install source files only after the SQL postcheck passes. The PowerShell
installer is guarded by source SHA-256 checks and creates timestamped backups in
the Windows Downloads folder. It performs no database operation and does not
start any worker. Do not force the installer past a hash mismatch.

ACCEPTANCE BOUNDARY
-------------------
The included Python tests are local contract/structural tests. They do not prove
live Neon function execution, RLS behaviour, recipient snapshot triggers, or
source-projector inbox materialization. A separate rollback-only Neon runtime
acceptance must validate those items on the acceptance branch before this batch
can be called fully runtime-accepted.

SOURCE PROJECTOR / PRODUCTION BOUNDARY
--------------------------------------
The database reconciler is dormant. The application-side source projector worker
was not present in the inspected source capture and remains a separate
implementation requirement before inbox end-to-end acceptance. The existing
source-projector worker database role remains NOLOGIN; do not enable it, set a
password, add a worker process, or run reconciliation as part of this package.
No email dispatcher, SSE process, live inbox projector, or production feature
flag is started or activated.
