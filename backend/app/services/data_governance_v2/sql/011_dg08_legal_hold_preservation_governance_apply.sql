-- DG-08 Legal Hold and Preservation Governance.
-- Additive workspace authority; never mutates source records or DG-07 evaluation history.
BEGIN;
DO $dg08_guard$
BEGIN
 IF current_database()<>'neondb' OR current_user<>'neondb_owner' THEN RAISE EXCEPTION 'DG-08 requires neondb / neondb_owner'; END IF;
 IF NOT EXISTS(SELECT 1 FROM pg_roles WHERE rolname='ttl_app_runtime') THEN RAISE EXCEPTION 'DG-08 runtime role missing'; END IF;
 IF to_regclass('public.ttl_dg_retention_current_v2') IS NULL OR to_regclass('public.ttl_dg_retention_evaluations_v2') IS NULL THEN RAISE EXCEPTION 'DG-08 requires DG-07'; END IF;
 IF EXISTS(SELECT 1 FROM unnest(ARRAY['ttl_dg_legal_holds_v2','ttl_dg_legal_hold_events_v2','ttl_dg_legal_hold_acknowledgements_v2']) n WHERE to_regclass('public.'||n) IS NOT NULL) THEN RAISE EXCEPTION 'DG-08 target already exists; reconcile'; END IF;
 IF has_schema_privilege('ttl_app_runtime','public','CREATE') OR pg_has_role('ttl_app_runtime','neondb_owner','MEMBER') THEN RAISE EXCEPTION 'DG-08 unsafe runtime role privileges'; END IF;
END; $dg08_guard$;

CREATE TABLE public.ttl_dg_legal_holds_v2(
 hold_id uuid PRIMARY KEY DEFAULT gen_random_uuid(), workspace_id integer NOT NULL REFERENCES public.workspaces(id) ON DELETE RESTRICT,
 hold_reference varchar(100) NOT NULL, title varchar(200) NOT NULL, scope_kind varchar(24) NOT NULL,
 record_type_code varchar(64), source_relation varchar(128), source_record_key varchar(512),
 legal_basis_type varchar(32) NOT NULL, legal_basis_reference varchar(300) NOT NULL, legal_basis_description varchar(2000),
 rationale varchar(2000) NOT NULL, status varchar(32) NOT NULL DEFAULT 'DRAFT',
 created_by_user_id integer NOT NULL REFERENCES public.users(id) ON DELETE RESTRICT,
 submitted_by_user_id integer REFERENCES public.users(id) ON DELETE RESTRICT,
 approved_by_user_id integer REFERENCES public.users(id) ON DELETE RESTRICT,
 activated_by_user_id integer REFERENCES public.users(id) ON DELETE RESTRICT,
 release_requested_by_user_id integer REFERENCES public.users(id) ON DELETE RESTRICT,
 released_by_user_id integer REFERENCES public.users(id) ON DELETE RESTRICT,
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(), submitted_at timestamptz, approved_at timestamptz,
 activated_at timestamptz, release_requested_at timestamptz, released_at timestamptz,
 updated_at timestamptz NOT NULL DEFAULT clock_timestamp(), version integer NOT NULL DEFAULT 1,
 CONSTRAINT uq_ttl_dg_legal_hold_reference_v2 UNIQUE(workspace_id,hold_reference),
 CONSTRAINT ck_ttl_dg_legal_hold_scope_v2 CHECK(
  (scope_kind='WORKSPACE' AND record_type_code IS NULL AND source_relation IS NULL AND source_record_key IS NULL) OR
  (scope_kind='RECORD_FAMILY' AND record_type_code IS NOT NULL AND source_relation IS NULL AND source_record_key IS NULL) OR
  (scope_kind='EXACT_RECORD' AND record_type_code IS NOT NULL AND source_relation IS NOT NULL AND source_record_key IS NOT NULL)),
 CONSTRAINT ck_ttl_dg_legal_hold_basis_v2 CHECK(legal_basis_type IN('LAW','REGULATION','COURT_ORDER','CONTRACT','INSTITUTIONAL_POLICY','OTHER')),
 CONSTRAINT ck_ttl_dg_legal_hold_status_v2 CHECK(status IN('DRAFT','PENDING_APPROVAL','APPROVED','ACTIVE','RELEASE_PENDING','RELEASED','REJECTED')),
 CONSTRAINT ck_ttl_dg_legal_hold_text_v2 CHECK(length(btrim(hold_reference)) BETWEEN 3 AND 100 AND length(btrim(title)) BETWEEN 3 AND 200 AND length(btrim(legal_basis_reference))>=3 AND length(btrim(rationale))>=10 AND version>=1),
 CONSTRAINT ck_ttl_dg_legal_hold_actors_v2 CHECK(
  (submitted_by_user_id IS NULL OR submitted_by_user_id<>created_by_user_id) AND
  (approved_by_user_id IS NULL OR approved_by_user_id<>created_by_user_id) AND
  (activated_by_user_id IS NULL OR (activated_by_user_id<>created_by_user_id AND activated_by_user_id IS DISTINCT FROM approved_by_user_id)) AND
  (released_by_user_id IS NULL OR released_by_user_id IS DISTINCT FROM release_requested_by_user_id))
);
CREATE INDEX ix_ttl_dg_legal_holds_workspace_status_v2 ON public.ttl_dg_legal_holds_v2(workspace_id,status,created_at DESC);
CREATE INDEX ix_ttl_dg_legal_holds_exact_record_v2 ON public.ttl_dg_legal_holds_v2(workspace_id,record_type_code,source_relation,source_record_key) WHERE status IN('ACTIVE','RELEASE_PENDING');
CREATE INDEX ix_ttl_dg_legal_holds_family_v2 ON public.ttl_dg_legal_holds_v2(workspace_id,record_type_code) WHERE status IN('ACTIVE','RELEASE_PENDING');

CREATE TABLE public.ttl_dg_legal_hold_events_v2(
 event_id uuid PRIMARY KEY DEFAULT gen_random_uuid(), workspace_id integer NOT NULL REFERENCES public.workspaces(id) ON DELETE RESTRICT,
 hold_id uuid NOT NULL REFERENCES public.ttl_dg_legal_holds_v2(hold_id) ON DELETE RESTRICT,
 sequence_number integer NOT NULL, event_type varchar(40) NOT NULL, actor_user_id integer NOT NULL REFERENCES public.users(id) ON DELETE RESTRICT,
 event_payload jsonb NOT NULL DEFAULT '{}'::jsonb, previous_event_sha256 char(64), event_sha256 char(64) NOT NULL,
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(), CONSTRAINT uq_ttl_dg_legal_hold_event_sequence_v2 UNIQUE(hold_id,sequence_number),
 CONSTRAINT ck_ttl_dg_legal_hold_event_type_v2 CHECK(event_type IN('CREATED','SUBMITTED','APPROVED','REJECTED','ACTIVATED','ACKNOWLEDGED','RELEASE_REQUESTED','RELEASED','RELEASE_REJECTED')),
 CONSTRAINT ck_ttl_dg_legal_hold_event_hash_v2 CHECK(event_sha256 ~ '^[0-9a-f]{64}$' AND (previous_event_sha256 IS NULL OR previous_event_sha256 ~ '^[0-9a-f]{64}$'))
);
CREATE INDEX ix_ttl_dg_legal_hold_events_workspace_time_v2 ON public.ttl_dg_legal_hold_events_v2(workspace_id,hold_id,sequence_number);
CREATE TABLE public.ttl_dg_legal_hold_acknowledgements_v2(
 acknowledgement_id uuid PRIMARY KEY DEFAULT gen_random_uuid(), workspace_id integer NOT NULL REFERENCES public.workspaces(id) ON DELETE RESTRICT,
 hold_id uuid NOT NULL REFERENCES public.ttl_dg_legal_holds_v2(hold_id) ON DELETE RESTRICT,
 acknowledgement_role varchar(24) NOT NULL, acknowledged_by_user_id integer NOT NULL REFERENCES public.users(id) ON DELETE RESTRICT,
 acknowledgement_text varchar(1000) NOT NULL, acknowledged_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 CONSTRAINT uq_ttl_dg_legal_hold_ack_v2 UNIQUE(hold_id,acknowledgement_role,acknowledged_by_user_id),
 CONSTRAINT ck_ttl_dg_legal_hold_ack_role_v2 CHECK(acknowledgement_role IN('CUSTODIAN','RECORD_OWNER')),
 CONSTRAINT ck_ttl_dg_legal_hold_ack_text_v2 CHECK(length(btrim(acknowledgement_text))>=5)
);

CREATE OR REPLACE FUNCTION public.ttl_dg_reject_legal_hold_event_mutation_v2()
RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'DG-08 immutable ledger rows cannot be changed or truncated'; END; $$;
CREATE TRIGGER trg_ttl_dg_legal_hold_event_immutable_v2 BEFORE UPDATE OR DELETE ON public.ttl_dg_legal_hold_events_v2 FOR EACH ROW EXECUTE FUNCTION public.ttl_dg_reject_legal_hold_event_mutation_v2();
CREATE TRIGGER trg_ttl_dg_legal_hold_event_no_truncate_v2 BEFORE TRUNCATE ON public.ttl_dg_legal_hold_events_v2 FOR EACH STATEMENT EXECUTE FUNCTION public.ttl_dg_reject_legal_hold_event_mutation_v2();
CREATE TRIGGER trg_ttl_dg_legal_hold_ack_immutable_v2 BEFORE UPDATE OR DELETE ON public.ttl_dg_legal_hold_acknowledgements_v2 FOR EACH ROW EXECUTE FUNCTION public.ttl_dg_reject_legal_hold_event_mutation_v2();
CREATE TRIGGER trg_ttl_dg_legal_hold_ack_no_truncate_v2 BEFORE TRUNCATE ON public.ttl_dg_legal_hold_acknowledgements_v2 FOR EACH STATEMENT EXECUTE FUNCTION public.ttl_dg_reject_legal_hold_event_mutation_v2();

ALTER TABLE public.ttl_dg_legal_holds_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_dg_legal_hold_events_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_dg_legal_hold_acknowledgements_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_dg_legal_holds_v2 FORCE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_dg_legal_hold_events_v2 FORCE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_dg_legal_hold_acknowledgements_v2 FORCE ROW LEVEL SECURITY;
CREATE POLICY ttl_dg_legal_holds_workspace_select_v2 ON public.ttl_dg_legal_holds_v2 FOR SELECT TO ttl_app_runtime USING(workspace_id=NULLIF(current_setting('ttl.workspace_id',true),'')::integer);
CREATE POLICY ttl_dg_legal_holds_workspace_insert_v2 ON public.ttl_dg_legal_holds_v2 FOR INSERT TO ttl_app_runtime WITH CHECK(workspace_id=NULLIF(current_setting('ttl.workspace_id',true),'')::integer AND created_by_user_id=NULLIF(current_setting('ttl.user_id',true),'')::integer);
CREATE POLICY ttl_dg_legal_holds_workspace_update_v2 ON public.ttl_dg_legal_holds_v2 FOR UPDATE TO ttl_app_runtime USING(workspace_id=NULLIF(current_setting('ttl.workspace_id',true),'')::integer) WITH CHECK(workspace_id=NULLIF(current_setting('ttl.workspace_id',true),'')::integer);
CREATE POLICY ttl_dg_legal_hold_events_workspace_select_v2 ON public.ttl_dg_legal_hold_events_v2 FOR SELECT TO ttl_app_runtime USING(workspace_id=NULLIF(current_setting('ttl.workspace_id',true),'')::integer);
CREATE POLICY ttl_dg_legal_hold_events_workspace_insert_v2 ON public.ttl_dg_legal_hold_events_v2 FOR INSERT TO ttl_app_runtime WITH CHECK(workspace_id=NULLIF(current_setting('ttl.workspace_id',true),'')::integer AND actor_user_id=NULLIF(current_setting('ttl.user_id',true),'')::integer);
CREATE POLICY ttl_dg_legal_hold_ack_workspace_select_v2 ON public.ttl_dg_legal_hold_acknowledgements_v2 FOR SELECT TO ttl_app_runtime USING(workspace_id=NULLIF(current_setting('ttl.workspace_id',true),'')::integer);
CREATE POLICY ttl_dg_legal_hold_ack_workspace_insert_v2 ON public.ttl_dg_legal_hold_acknowledgements_v2 FOR INSERT TO ttl_app_runtime WITH CHECK(workspace_id=NULLIF(current_setting('ttl.workspace_id',true),'')::integer AND acknowledged_by_user_id=NULLIF(current_setting('ttl.user_id',true),'')::integer);
REVOKE ALL ON TABLE public.ttl_dg_legal_holds_v2,public.ttl_dg_legal_hold_events_v2,public.ttl_dg_legal_hold_acknowledgements_v2 FROM PUBLIC,ttl_app_runtime;
REVOKE ALL ON FUNCTION public.ttl_dg_reject_legal_hold_event_mutation_v2() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.ttl_dg_reject_legal_hold_event_mutation_v2() TO ttl_app_runtime;
GRANT SELECT,INSERT,UPDATE ON TABLE public.ttl_dg_legal_holds_v2 TO ttl_app_runtime;
GRANT SELECT,INSERT ON TABLE public.ttl_dg_legal_hold_events_v2,public.ttl_dg_legal_hold_acknowledgements_v2 TO ttl_app_runtime;
COMMENT ON TABLE public.ttl_dg_legal_holds_v2 IS 'DG-08 authoritative workspace-scoped legal hold register; independent approval/activation/release; no automatic expiry.';
COMMENT ON TABLE public.ttl_dg_legal_hold_events_v2 IS 'DG-08 immutable append-only hash-chained legal hold lifecycle ledger.';
COMMENT ON TABLE public.ttl_dg_legal_hold_acknowledgements_v2 IS 'DG-08 immutable custodian and record-owner acknowledgement receipts.';
COMMIT;
