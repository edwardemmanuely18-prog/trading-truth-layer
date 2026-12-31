-- DG-08 database-enforced lifecycle, event-chain sequencing and acknowledgement guards.
BEGIN;
CREATE OR REPLACE FUNCTION public.ttl_dg_guard_legal_hold_update_v2()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE v_actor integer;
BEGIN
 IF ROW(NEW.workspace_id,NEW.hold_reference,NEW.title,NEW.scope_kind,NEW.record_type_code,NEW.source_relation,NEW.source_record_key,NEW.legal_basis_type,NEW.legal_basis_reference,NEW.legal_basis_description,NEW.rationale,NEW.created_by_user_id,NEW.created_at)
 IS DISTINCT FROM ROW(OLD.workspace_id,OLD.hold_reference,OLD.title,OLD.scope_kind,OLD.record_type_code,OLD.source_relation,OLD.source_record_key,OLD.legal_basis_type,OLD.legal_basis_reference,OLD.legal_basis_description,OLD.rationale,OLD.created_by_user_id,OLD.created_at)
 THEN RAISE EXCEPTION 'DG-08 legal hold authority facts are immutable'; END IF;
 IF NEW.status IS NOT DISTINCT FROM OLD.status THEN RAISE EXCEPTION 'DG-08 update must be a lifecycle transition'; END IF;
 v_actor:=NULLIF(current_setting('ttl.user_id',true),'')::integer;
 IF v_actor IS NULL THEN RAISE EXCEPTION 'DG-08 actor context missing'; END IF;
 IF NOT (
 (OLD.status='DRAFT' AND NEW.status='PENDING_APPROVAL' AND NEW.submitted_by_user_id=v_actor AND v_actor<>OLD.created_by_user_id)
 OR (OLD.status='PENDING_APPROVAL' AND NEW.status IN('APPROVED','REJECTED') AND NEW.approved_by_user_id=v_actor AND v_actor NOT IN(OLD.created_by_user_id,OLD.submitted_by_user_id))
 OR (OLD.status='APPROVED' AND NEW.status='ACTIVE' AND NEW.activated_by_user_id=v_actor AND v_actor NOT IN(OLD.created_by_user_id,OLD.submitted_by_user_id,OLD.approved_by_user_id))
 OR (OLD.status='ACTIVE' AND NEW.status='RELEASE_PENDING' AND NEW.release_requested_by_user_id=v_actor)
 OR (OLD.status='RELEASE_PENDING' AND NEW.status='RELEASED' AND NEW.released_by_user_id=v_actor AND v_actor<>OLD.release_requested_by_user_id)
 ) THEN RAISE EXCEPTION 'DG-08 invalid transition or actor separation'; END IF;
 IF NEW.version<>OLD.version+1 THEN RAISE EXCEPTION 'DG-08 version must increment exactly once'; END IF;
 RETURN NEW;
END; $$;
CREATE TRIGGER trg_ttl_dg_legal_hold_lifecycle_guard_v2 BEFORE UPDATE ON public.ttl_dg_legal_holds_v2 FOR EACH ROW EXECUTE FUNCTION public.ttl_dg_guard_legal_hold_update_v2();

CREATE OR REPLACE FUNCTION public.ttl_dg_guard_legal_hold_event_insert_v2()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE v_actor integer; v_last integer; v_hash char(64); v_expected text;
BEGIN
 v_actor:=NULLIF(current_setting('ttl.user_id',true),'')::integer;
 IF v_actor IS NULL OR NEW.actor_user_id<>v_actor THEN RAISE EXCEPTION 'DG-08 event actor mismatch'; END IF;
 PERFORM 1 FROM public.ttl_dg_legal_holds_v2 WHERE workspace_id=NEW.workspace_id AND hold_id=NEW.hold_id FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'DG-08 parent hold missing'; END IF;
 SELECT sequence_number,event_sha256 INTO v_last,v_hash FROM public.ttl_dg_legal_hold_events_v2 WHERE workspace_id=NEW.workspace_id AND hold_id=NEW.hold_id ORDER BY sequence_number DESC LIMIT 1;
 IF NEW.sequence_number<>COALESCE(v_last,0)+1 THEN RAISE EXCEPTION 'DG-08 non-contiguous ledger sequence'; END IF;
 IF NEW.previous_event_sha256 IS DISTINCT FROM v_hash THEN RAISE EXCEPTION 'DG-08 previous event hash mismatch'; END IF;
 v_expected:=encode(sha256(convert_to(jsonb_build_object(
   'workspace_id',NEW.workspace_id,'hold_id',NEW.hold_id::text,
   'sequence_number',NEW.sequence_number,'event_type',NEW.event_type,
   'actor_user_id',NEW.actor_user_id,'event_payload',NEW.event_payload,
   'previous_event_sha256',NEW.previous_event_sha256
 )::text,'UTF8')),'hex');
 IF NEW.event_sha256<>v_expected THEN RAISE EXCEPTION 'DG-08 event digest verification failed'; END IF;
 RETURN NEW;
END; $$;

CREATE OR REPLACE FUNCTION public.ttl_dg_guard_legal_hold_ack_insert_v2()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE v_actor integer; v_status text;
BEGIN
 v_actor:=NULLIF(current_setting('ttl.user_id',true),'')::integer;
 IF v_actor IS NULL OR NEW.acknowledged_by_user_id<>v_actor THEN RAISE EXCEPTION 'DG-08 acknowledgement actor mismatch'; END IF;
 SELECT status INTO v_status FROM public.ttl_dg_legal_holds_v2 WHERE workspace_id=NEW.workspace_id AND hold_id=NEW.hold_id FOR UPDATE;
 IF v_status IS NULL OR v_status NOT IN('ACTIVE','RELEASE_PENDING') THEN RAISE EXCEPTION 'DG-08 acknowledgement requires an active hold in the same workspace'; END IF;
 RETURN NEW;
END; $$;
CREATE TRIGGER trg_ttl_dg_legal_hold_ack_insert_guard_v2 BEFORE INSERT ON public.ttl_dg_legal_hold_acknowledgements_v2 FOR EACH ROW EXECUTE FUNCTION public.ttl_dg_guard_legal_hold_ack_insert_v2();

REVOKE UPDATE ON TABLE public.ttl_dg_legal_holds_v2 FROM ttl_app_runtime;
GRANT UPDATE(status,submitted_by_user_id,approved_by_user_id,activated_by_user_id,release_requested_by_user_id,released_by_user_id,submitted_at,approved_at,activated_at,release_requested_at,released_at,updated_at,version) ON TABLE public.ttl_dg_legal_holds_v2 TO ttl_app_runtime;
REVOKE ALL ON FUNCTION public.ttl_dg_guard_legal_hold_update_v2() FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_dg_guard_legal_hold_event_insert_v2() FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_dg_guard_legal_hold_ack_insert_v2() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.ttl_dg_guard_legal_hold_update_v2() TO ttl_app_runtime;
GRANT EXECUTE ON FUNCTION public.ttl_dg_guard_legal_hold_event_insert_v2() TO ttl_app_runtime;
GRANT EXECUTE ON FUNCTION public.ttl_dg_guard_legal_hold_ack_insert_v2() TO ttl_app_runtime;
COMMIT;
