-- TTL Task 2 / Batch 2 / D09
-- ADDITIVE ONLY. Does not drop, replace, rewrite or delete any existing object or record.
-- Apply only after the read-only preflight passes and separate apply authorization is given.
-- Target: trading-truth-layer / ttl-02b04a-notifications-acceptance / neondb.

BEGIN;

DO $iis_d09_quorum_apply_guard$
DECLARE
    v_event_rows bigint;
    v_grant_rows bigint;
    v_owner text;
    v_old_event_constraint text;
    v_old_grant_constraint text;
BEGIN
    IF current_database() <> 'neondb'
       OR current_user <> 'neondb_owner'
       OR session_user <> 'neondb_owner'
       OR current_setting('neon.branch_id', true) IS DISTINCT FROM 'br-round-dust-al1pfdjf'
       OR current_setting('neon.project_id', true) IS DISTINCT FROM 'delicate-cake-62865462' THEN
        RAISE EXCEPTION 'IIS_D09_QUORUM_APPLY_TARGET_OR_ROLE_MISMATCH';
    END IF;

    SELECT pg_get_userbyid(relowner) INTO v_owner
      FROM pg_class WHERE oid='public.ttl_iis_report_distribution_events_v2'::regclass;
    IF v_owner IS DISTINCT FROM 'neondb_owner' THEN
        RAISE EXCEPTION 'IIS_D09_QUORUM_APPLY_EVENT_TABLE_OWNER_MISMATCH';
    END IF;
    SELECT pg_get_userbyid(relowner) INTO v_owner
      FROM pg_class WHERE oid='public.ttl_iis_report_recipient_grants_v2'::regclass;
    IF v_owner IS DISTINCT FROM 'neondb_owner' THEN
        RAISE EXCEPTION 'IIS_D09_QUORUM_APPLY_GRANT_TABLE_OWNER_MISMATCH';
    END IF;

    SELECT pg_get_constraintdef(oid, true) INTO v_old_event_constraint
      FROM pg_constraint WHERE conrelid='public.ttl_iis_report_distribution_events_v2'::regclass
        AND conname='ck_iis0806_event_quorum' AND contype='c' AND convalidated;
    SELECT pg_get_constraintdef(oid, true) INTO v_old_grant_constraint
      FROM pg_constraint WHERE conrelid='public.ttl_iis_report_recipient_grants_v2'::regclass
        AND conname='ck_iis0806_grant_quorum' AND contype='c' AND convalidated;
    IF v_old_event_constraint IS NULL OR position('required_approvals = 1' in v_old_event_constraint)=0
       OR v_old_grant_constraint IS NULL OR position('required_approvals = 1' in v_old_grant_constraint)=0 THEN
        RAISE EXCEPTION 'IIS_D09_QUORUM_APPLY_LEGACY_CONSTRAINT_GUARD_MISMATCH';
    END IF;

    SELECT count(*) INTO v_event_rows FROM public.ttl_iis_report_distribution_events_v2;
    SELECT count(*) INTO v_grant_rows FROM public.ttl_iis_report_recipient_grants_v2;
    IF v_event_rows <> 0 OR v_grant_rows <> 0 THEN
        RAISE EXCEPTION 'IIS_D09_QUORUM_APPLY_REFUSED_EXISTING_HISTORY: events=%, grants=%; inspect and reconcile without rewriting history',
          v_event_rows, v_grant_rows;
    END IF;

    IF EXISTS (SELECT 1 FROM pg_constraint WHERE conname IN (
         'ck_ttl_task2_iis0806_event_quorum_v2','ck_ttl_task2_iis0806_grant_quorum_v2'))
       OR to_regprocedure('public.ttl_task2_iis0806_validate_two_approver_event()') IS NOT NULL
       OR to_regprocedure('public.ttl_task2_iis0806_validate_two_approver_grant()') IS NOT NULL
       OR EXISTS (SELECT 1 FROM pg_trigger WHERE tgname IN (
         'trg_ttl_task2_iis0806_two_approver_event_v2','trg_ttl_task2_iis0806_two_approver_grant_v2')) THEN
        RAISE EXCEPTION 'IIS_D09_QUORUM_APPLY_REFUSED_EXISTING_ADDITIVE_OBJECT_NAME';
    END IF;
END
$iis_d09_quorum_apply_guard$;

-- Preserve the legacy required_approvals column and its existing CHECK constraints.
-- Store the authoritative two-person quorum in the immutable distribution snapshot.
ALTER TABLE public.ttl_iis_report_distribution_events_v2
  ADD CONSTRAINT ck_ttl_task2_iis0806_event_quorum_v2
  CHECK (
    distribution_snapshot_json->>'quorum_policy' = 'IIS_DISTRIBUTION_TWO_DISTINCT_APPROVERS_V2'
    AND CASE
      WHEN distribution_snapshot_json ? 'required_distinct_approvers'
      THEN (distribution_snapshot_json->>'required_distinct_approvers')::integer = 2
      ELSE false
    END
    AND CASE
      WHEN distribution_snapshot_json ? 'required_approvals'
      THEN (distribution_snapshot_json->>'required_approvals')::integer = required_approvals
      ELSE false
    END
    AND required_approvals = CASE WHEN delivery_channel='INTERNAL_PORTAL' THEN 1 ELSE 2 END
  ) NOT VALID;
ALTER TABLE public.ttl_iis_report_distribution_events_v2
  VALIDATE CONSTRAINT ck_ttl_task2_iis0806_event_quorum_v2;

ALTER TABLE public.ttl_iis_report_recipient_grants_v2
  ADD CONSTRAINT ck_ttl_task2_iis0806_grant_quorum_v2
  CHECK (
    required_approvals = CASE WHEN delivery_channel='INTERNAL_PORTAL' THEN 1 ELSE 2 END
    AND approved_count = 2
    AND jsonb_typeof(approval_manifest_json)='array'
    AND jsonb_array_length(approval_manifest_json)=2
  ) NOT VALID;
ALTER TABLE public.ttl_iis_report_recipient_grants_v2
  VALIDATE CONSTRAINT ck_ttl_task2_iis0806_grant_quorum_v2;

CREATE FUNCTION public.ttl_task2_iis0806_validate_two_approver_event()
RETURNS trigger
LANGUAGE plpgsql
AS $function$
DECLARE
    v_distinct_approvers integer;
    v_manifest_distinct integer;
    v_manifest_requester_count integer;
    v_unmatched_manifest_count integer;
BEGIN
    IF NEW.distribution_snapshot_json->>'quorum_policy' IS DISTINCT FROM 'IIS_DISTRIBUTION_TWO_DISTINCT_APPROVERS_V2'
       OR COALESCE((NEW.distribution_snapshot_json->>'required_distinct_approvers')::integer,0) <> 2
       OR NEW.required_approvals <> (CASE WHEN NEW.delivery_channel='INTERNAL_PORTAL' THEN 1 ELSE 2 END)
       OR COALESCE((NEW.distribution_snapshot_json->>'required_approvals')::integer,0) <> NEW.required_approvals THEN
        RAISE EXCEPTION 'IIS_D09_TWO_APPROVER_POLICY_OR_LEGACY_SCHEMA_BINDING_INVALID';
    END IF;

    IF NEW.event_type='DISTRIBUTION_APPROVED' THEN
        SELECT count(DISTINCT e.actor_user_id)
          INTO v_distinct_approvers
          FROM public.ttl_iis_report_distribution_events_v2 e
         WHERE e.workspace_id=NEW.workspace_id
           AND e.investigation_id=NEW.investigation_id
           AND e.distribution_id=NEW.distribution_id
           AND e.event_type='DISTRIBUTION_APPROVAL_RECORDED'
           AND e.event_payload_json->>'decision'='APPROVE';

        SELECT count(DISTINCT item.value->>'approver_user_id'),
               count(*) FILTER (WHERE item.value->>'approver_user_id'=NEW.requester_user_id),
               count(*) FILTER (WHERE NOT EXISTS (
                 SELECT 1 FROM public.ttl_iis_report_distribution_events_v2 e
                  WHERE e.workspace_id=NEW.workspace_id
                    AND e.investigation_id=NEW.investigation_id
                    AND e.distribution_id=NEW.distribution_id
                    AND e.event_type='DISTRIBUTION_APPROVAL_RECORDED'
                    AND e.event_payload_json->>'decision'='APPROVE'
                    AND e.actor_user_id::text=item.value->>'approver_user_id'
                    AND e.distribution_event_id::text=item.value->>'approval_event_id'
                    AND e.event_sha256::text=item.value->>'approval_event_sha256'
               ))
          INTO v_manifest_distinct,v_manifest_requester_count,v_unmatched_manifest_count
          FROM jsonb_array_elements(NEW.event_payload_json->'approval_manifest') AS item(value);

        IF v_distinct_approvers <> 2
           OR COALESCE((NEW.event_payload_json->>'approved_count')::integer,0) <> 2
           OR COALESCE((NEW.event_payload_json->>'required_distinct_approvers')::integer,0) <> 2
           OR NEW.event_payload_json->>'quorum_policy' IS DISTINCT FROM 'IIS_DISTRIBUTION_TWO_DISTINCT_APPROVERS_V2'
           OR jsonb_typeof(NEW.event_payload_json->'approval_manifest') IS DISTINCT FROM 'array'
           OR jsonb_array_length(NEW.event_payload_json->'approval_manifest') <> 2
           OR COALESCE(v_manifest_distinct,0) <> 2
           OR COALESCE(v_manifest_requester_count,0) <> 0
           OR COALESCE(v_unmatched_manifest_count,0) <> 0 THEN
            RAISE EXCEPTION 'IIS_D09_DISTRIBUTION_APPROVAL_REQUIRES_TWO_DISTINCT_VERIFIABLE_APPROVERS';
        END IF;
    END IF;
    RETURN NEW;
END;
$function$;

CREATE FUNCTION public.ttl_task2_iis0806_validate_two_approver_grant()
RETURNS trigger
LANGUAGE plpgsql
AS $function$
DECLARE
    v_request_snapshot jsonb;
    v_approved_payload jsonb;
    v_manifest_distinct integer;
    v_manifest_requester_count integer;
    v_unmatched_manifest_count integer;
BEGIN
    IF NEW.required_approvals <> (CASE WHEN NEW.delivery_channel='INTERNAL_PORTAL' THEN 1 ELSE 2 END)
       OR NEW.approved_count <> 2
       OR jsonb_typeof(NEW.approval_manifest_json) IS DISTINCT FROM 'array'
       OR jsonb_array_length(NEW.approval_manifest_json) <> 2 THEN
        RAISE EXCEPTION 'IIS_D09_RECIPIENT_GRANT_REQUIRES_TWO_DISTINCT_APPROVERS';
    END IF;

    SELECT e.distribution_snapshot_json
      INTO v_request_snapshot
      FROM public.ttl_iis_report_distribution_events_v2 e
     WHERE e.workspace_id=NEW.workspace_id
       AND e.investigation_id=NEW.investigation_id
       AND e.distribution_id=NEW.distribution_id
       AND e.event_type='DISTRIBUTION_REQUESTED'
       AND e.event_sequence=1;

    IF v_request_snapshot IS NULL
       OR v_request_snapshot->>'quorum_policy' IS DISTINCT FROM 'IIS_DISTRIBUTION_TWO_DISTINCT_APPROVERS_V2'
       OR COALESCE((v_request_snapshot->>'required_distinct_approvers')::integer,0) <> 2
       OR COALESCE((v_request_snapshot->>'required_approvals')::integer,0) <> NEW.required_approvals THEN
        RAISE EXCEPTION 'IIS_D09_GRANT_DOES_NOT_BIND_TO_TWO_APPROVER_REQUEST_SNAPSHOT';
    END IF;

    SELECT e.event_payload_json INTO v_approved_payload
      FROM public.ttl_iis_report_distribution_events_v2 e
     WHERE e.workspace_id=NEW.workspace_id
       AND e.investigation_id=NEW.investigation_id
       AND e.distribution_id=NEW.distribution_id
       AND e.distribution_event_id=NEW.approval_event_id
       AND e.event_type='DISTRIBUTION_APPROVED';

    IF v_approved_payload IS NULL
       OR COALESCE((v_approved_payload->>'required_distinct_approvers')::integer,0) <> 2
       OR COALESCE((v_approved_payload->>'approved_count')::integer,0) <> 2
       OR v_approved_payload->>'quorum_policy' IS DISTINCT FROM 'IIS_DISTRIBUTION_TWO_DISTINCT_APPROVERS_V2'
       OR v_approved_payload->>'approval_manifest_sha256' IS DISTINCT FROM NEW.approval_manifest_sha256
       OR v_approved_payload->'approval_manifest' IS DISTINCT FROM NEW.approval_manifest_json THEN
        RAISE EXCEPTION 'IIS_D09_GRANT_APPROVAL_EVENT_OR_MANIFEST_MISMATCH';
    END IF;

    SELECT count(DISTINCT item.value->>'approver_user_id'),
           count(*) FILTER (WHERE item.value->>'approver_user_id'=NEW.requester_user_id),
           count(*) FILTER (WHERE NOT EXISTS (
             SELECT 1 FROM public.ttl_iis_report_distribution_events_v2 e
              WHERE e.workspace_id=NEW.workspace_id
                AND e.investigation_id=NEW.investigation_id
                AND e.distribution_id=NEW.distribution_id
                AND e.event_type='DISTRIBUTION_APPROVAL_RECORDED'
                AND e.event_payload_json->>'decision'='APPROVE'
                AND e.actor_user_id::text=item.value->>'approver_user_id'
                AND e.distribution_event_id::text=item.value->>'approval_event_id'
                AND e.event_sha256::text=item.value->>'approval_event_sha256'
           ))
      INTO v_manifest_distinct,v_manifest_requester_count,v_unmatched_manifest_count
      FROM jsonb_array_elements(NEW.approval_manifest_json) AS item(value);

    IF COALESCE(v_manifest_distinct,0) <> 2
       OR COALESCE(v_manifest_requester_count,0) <> 0
       OR COALESCE(v_unmatched_manifest_count,0) <> 0
       OR NEW.approved_by_user_id::text=NEW.requester_user_id::text
       OR NOT EXISTS (
          SELECT 1 FROM jsonb_array_elements(NEW.approval_manifest_json) AS item(value)
          WHERE item.value->>'approver_user_id'=NEW.approved_by_user_id::text
       ) THEN
        RAISE EXCEPTION 'IIS_D09_GRANT_MANIFEST_MUST_BIND_TWO_DISTINCT_NONREQUESTER_APPROVERS';
    END IF;

    RETURN NEW;
END;
$function$;

CREATE TRIGGER trg_ttl_task2_iis0806_two_approver_event_v2
BEFORE INSERT ON public.ttl_iis_report_distribution_events_v2
FOR EACH ROW EXECUTE FUNCTION public.ttl_task2_iis0806_validate_two_approver_event();

CREATE TRIGGER trg_ttl_task2_iis0806_two_approver_grant_v2
BEFORE INSERT ON public.ttl_iis_report_recipient_grants_v2
FOR EACH ROW EXECUTE FUNCTION public.ttl_task2_iis0806_validate_two_approver_grant();

COMMIT;

SELECT
    'IIS_D09_TWO_APPROVER_QUORUM_ADDITIVE_APPLY_COMMITTED' AS result,
    current_database() AS database_name,
    current_setting('neon.branch_id', true) AS neon_branch_id,
    current_user AS current_role;
