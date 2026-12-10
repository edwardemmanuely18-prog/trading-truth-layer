-- TTL Batch 2.4.4-D4A rollback. Destructive; isolated acceptance database only.
-- Refuses to proceed if any invitation dispatch or attempt has been recorded.
BEGIN;
DO $guard$
BEGIN
    IF current_database() <> 'ttl244_acceptance' THEN
        RAISE EXCEPTION 'D4A_ROLLBACK_WRONG_DATABASE';
    END IF;
    IF current_user <> 'neondb_owner' THEN
        RAISE EXCEPTION 'D4A_ROLLBACK_OWNER_ROLE_REQUIRED';
    END IF;
    IF to_regclass('public.ttl_iean_invitation_delivery_outbox_v2') IS NULL
       OR to_regclass('public.ttl_iean_invitation_delivery_attempts_v2') IS NULL THEN
        RAISE EXCEPTION 'D4A_ROLLBACK_OBJECTS_MISSING';
    END IF;
    IF EXISTS (SELECT 1 FROM public.ttl_iean_invitation_delivery_outbox_v2)
       OR EXISTS (SELECT 1 FROM public.ttl_iean_invitation_delivery_attempts_v2) THEN
        RAISE EXCEPTION 'D4A_ROLLBACK_REFUSED: dispatch history exists; retain audit records';
    END IF;
END;
$guard$;

DROP FUNCTION public.ttl_iean_complete_invitation_delivery_v2(uuid,uuid,uuid,text,text,integer,text);
DROP TRIGGER trg_ttl_iean_cancel_pending_invitation_delivery_v2 ON public.iean_invitations;
DROP TRIGGER trg_ttl_iean_cancel_request_invitation_delivery_v2 ON public.iean_evidence_requests;
DROP TRIGGER trg_ttl_iean_cancel_participant_invitation_delivery_v2 ON public.external_participants;
DROP FUNCTION public.ttl_iean_cancel_pending_invitation_delivery_v2();
DROP FUNCTION public.ttl_iean_cancel_request_invitation_delivery_v2();
DROP FUNCTION public.ttl_iean_cancel_participant_invitation_delivery_v2();
DROP FUNCTION public.ttl_iean_claim_next_invitation_delivery_v2(text,integer);
DROP FUNCTION public.ttl_iean_issue_invitation_v2(integer,character varying,integer,character varying,character varying,timestamp with time zone,character varying,text,text);
DROP FUNCTION public.ttl_iean_invitation_issue_context_v2(integer,character varying,integer);
DROP TABLE public.ttl_iean_invitation_delivery_attempts_v2;
DROP TABLE public.ttl_iean_invitation_delivery_outbox_v2;
COMMIT;
