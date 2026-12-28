-- PTL D09 recipient documentary evidence support — additive schema extension.
-- Adds evidence-version bindings and documentary lifecycle event types.
-- No recipient, registration, evidence, event, or immutable document row is rewritten.
-- Apply only as the schema owner after the read-only preflight on the approved branch.

BEGIN;

DO $guard$
BEGIN
    IF current_database() <> 'neondb'
       OR current_user <> 'neondb_owner'
       OR session_user <> 'neondb_owner'
       OR current_setting('neon.branch_id', true) IS DISTINCT FROM 'br-wandering-sky-alilqrvr'
       OR current_setting('neon.project_id', true) IS DISTINCT FROM 'delicate-cake-62865462' THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_DOCUMENTARY_APPLY_TARGET_OR_ROLE_MISMATCH';
    END IF;
    IF current_setting('transaction_read_only') = 'on' THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_DOCUMENTARY_APPLY_READ_ONLY_SESSION';
    END IF;
END;
$guard$;

ALTER TABLE public.ttl_ptl_workspace_recipient_registrations_v2
    ADD COLUMN IF NOT EXISTS evidence_version integer;

ALTER TABLE public.ttl_ptl_workspace_recipient_events_v2
    ADD COLUMN IF NOT EXISTS evidence_version integer;

DO $constraints$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid='public.ttl_ptl_workspace_recipient_registrations_v2'::regclass
          AND conname='ck_ttl_ptl_recipient_registration_evidence_version_v2'
    ) THEN
        ALTER TABLE public.ttl_ptl_workspace_recipient_registrations_v2
            ADD CONSTRAINT ck_ttl_ptl_recipient_registration_evidence_version_v2
            CHECK (evidence_version IS NULL OR evidence_version >= 1) NOT VALID;
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid='public.ttl_ptl_workspace_recipient_events_v2'::regclass
          AND conname='ck_ttl_ptl_recipient_event_evidence_version_v2'
    ) THEN
        ALTER TABLE public.ttl_ptl_workspace_recipient_events_v2
            ADD CONSTRAINT ck_ttl_ptl_recipient_event_evidence_version_v2
            CHECK (evidence_version IS NULL OR evidence_version >= 1) NOT VALID;
    END IF;
END;
$constraints$;

-- Historical VERIFIED registrations may predate the evidence_version column.
-- Preserve those rows with NULL; new verification service calls require version >= 1
-- and persist it in both the registration and chained event.
ALTER TABLE public.ttl_ptl_workspace_recipient_events_v2
    DROP CONSTRAINT IF EXISTS ck_ttl_ptl_recipient_event_type_v2;

ALTER TABLE public.ttl_ptl_workspace_recipient_events_v2
    ADD CONSTRAINT ck_ttl_ptl_recipient_event_type_v2
    CHECK (
        event_type IN (
            'REGISTERED',
            'VERIFICATION_SUBMITTED',
            'VERIFIED',
            'SUSPENDED',
            'REACTIVATED',
            'REVOKED',
            'EVIDENCE_ATTACHED',
            'EVIDENCE_ACCESSED',
            'EVIDENCE_REJECTED'
        )
    ) NOT VALID;

ALTER TABLE public.ttl_ptl_workspace_recipient_registrations_v2
    VALIDATE CONSTRAINT ck_ttl_ptl_recipient_registration_evidence_version_v2;
ALTER TABLE public.ttl_ptl_workspace_recipient_events_v2
    VALIDATE CONSTRAINT ck_ttl_ptl_recipient_event_evidence_version_v2;
ALTER TABLE public.ttl_ptl_workspace_recipient_events_v2
    VALIDATE CONSTRAINT ck_ttl_ptl_recipient_event_type_v2;

COMMIT;
