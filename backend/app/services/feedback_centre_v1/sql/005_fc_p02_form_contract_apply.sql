-- FC-P02 / 005 — ADDITIVE VERSIONED FORM CONTRACT APPLY
-- Run only after 004 read-only preflight passes.
-- Existing records receive version 1.0 and an empty answer object.
BEGIN;

ALTER TABLE public.ttl_feedback_items_v1
  ADD COLUMN IF NOT EXISTS form_version varchar(16) NOT NULL DEFAULT '1.0';

ALTER TABLE public.ttl_feedback_items_v1
  ADD COLUMN IF NOT EXISTS form_answers_json jsonb NOT NULL DEFAULT '{}'::jsonb;

DO $fc_p02_form_constraints$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid='public.ttl_feedback_items_v1'::regclass
      AND conname='ck_ttl_feedback_item_form_version_v1'
  ) THEN
    ALTER TABLE public.ttl_feedback_items_v1
      ADD CONSTRAINT ck_ttl_feedback_item_form_version_v1
      CHECK(length(btrim(form_version)) BETWEEN 1 AND 16);
  END IF;

  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid='public.ttl_feedback_items_v1'::regclass
      AND conname='ck_ttl_feedback_item_form_answers_v1'
  ) THEN
    ALTER TABLE public.ttl_feedback_items_v1
      ADD CONSTRAINT ck_ttl_feedback_item_form_answers_v1
      CHECK(
        jsonb_typeof(form_answers_json)='object'
        AND octet_length(form_answers_json::text) <= 65536
      );
  END IF;
END;
$fc_p02_form_constraints$;

CREATE OR REPLACE FUNCTION public.ttl_feedback_protect_item_identity_v1()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF NEW.feedback_id <> OLD.feedback_id
    OR NEW.workspace_id <> OLD.workspace_id
    OR NEW.submitter_user_id <> OLD.submitter_user_id
    OR NEW.public_reference <> OLD.public_reference
    OR NEW.idempotency_key <> OLD.idempotency_key
    OR NEW.feedback_type_code <> OLD.feedback_type_code
    OR NEW.sentiment_code <> OLD.sentiment_code
    OR NEW.product_area_code <> OLD.product_area_code
    OR NEW.title <> OLD.title
    OR NEW.description <> OLD.description
    OR NEW.form_version IS DISTINCT FROM OLD.form_version
    OR NEW.form_answers_json IS DISTINCT FROM OLD.form_answers_json
    OR NEW.expected_outcome IS DISTINCT FROM OLD.expected_outcome
    OR NEW.actual_outcome IS DISTINCT FROM OLD.actual_outcome
    OR NEW.reproduction_steps IS DISTINCT FROM OLD.reproduction_steps
    OR NEW.frequency_code IS DISTINCT FROM OLD.frequency_code
    OR NEW.user_impact IS DISTINCT FROM OLD.user_impact
    OR NEW.user_reported_impact IS DISTINCT FROM OLD.user_reported_impact
    OR NEW.allow_contact IS DISTINCT FROM OLD.allow_contact
    OR NEW.contact_channel IS DISTINCT FROM OLD.contact_channel
    OR NEW.route_key IS DISTINCT FROM OLD.route_key
    OR NEW.release_identifier IS DISTINCT FROM OLD.release_identifier
    OR NEW.created_at <> OLD.created_at THEN
   RAISE EXCEPTION 'FEEDBACK_ORIGINAL_SUBMISSION_FIELDS_IMMUTABLE';
 END IF;
 NEW.row_version := OLD.row_version + 1;
 NEW.updated_at := now();
 RETURN NEW;
END $$;

DROP TRIGGER IF EXISTS trg_ttl_feedback_protect_item_identity_v1 ON public.ttl_feedback_items_v1;
CREATE TRIGGER trg_ttl_feedback_protect_item_identity_v1
BEFORE UPDATE ON public.ttl_feedback_items_v1
FOR EACH ROW EXECUTE FUNCTION public.ttl_feedback_protect_item_identity_v1();

COMMIT;
