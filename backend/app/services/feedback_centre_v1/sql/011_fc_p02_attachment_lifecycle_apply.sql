-- FC-P02 / 011 — ADDITIVE ATTACHMENT LIFECYCLE UPGRADE
-- Run only after 010 preflight passes on the named FC-P02 acceptance branch.
BEGIN;

LOCK TABLE public.ttl_feedback_attachments_v1 IN ACCESS EXCLUSIVE MODE;

DO $fc_p02_attachment_apply_guard$
DECLARE
  v_rows bigint;
BEGIN
  SELECT count(*) INTO v_rows FROM public.ttl_feedback_attachments_v1;
  IF v_rows <> 0 THEN
    RAISE EXCEPTION 'FC_P02_ATTACHMENT_APPLY_ABORTED: legacy rows appeared after preflight; no conversion attempted';
  END IF;
  IF current_setting('server_version_num')::integer < 150000 THEN
    RAISE EXCEPTION 'FC_P02_ATTACHMENT_APPLY_ABORTED: PostgreSQL 15+ required';
  END IF;
END;
$fc_p02_attachment_apply_guard$;

ALTER TABLE public.ttl_feedback_attachments_v1
  ADD COLUMN upload_expires_at timestamptz NULL,
  ADD COLUMN uploaded_at timestamptz NULL,
  ADD COLUMN storage_version_id varchar(512) NULL,
  ADD COLUMN retention_policy_code varchar(64) NULL,
  ADD COLUMN retention_duration_days integer NULL,
  ADD COLUMN retention_expires_at timestamptz NULL,
  ADD COLUMN retention_state varchar(24) NOT NULL DEFAULT 'UNSET';

ALTER TABLE public.ttl_feedback_attachments_v1
  ALTER COLUMN upload_expires_at SET NOT NULL;

ALTER TABLE public.ttl_feedback_attachments_v1
  DROP CONSTRAINT ck_ttl_feedback_attachment_scan_v1,
  ADD CONSTRAINT ck_ttl_feedback_attachment_scan_v1 CHECK (
    scan_status IN ('PENDING','QUARANTINED','CLEAN','REJECTED','ERROR','EXPIRED','PURGED')
  ),
  ADD CONSTRAINT ck_ttl_feedback_attachment_media_type_v1 CHECK (
    media_type IN ('image/png','image/jpeg','image/webp','application/pdf','text/plain','text/csv')
  ),
  ADD CONSTRAINT ck_ttl_feedback_attachment_retention_v1 CHECK (
    retention_state IN ('UNSET','ACTIVE','PURGE_PENDING','PURGED','LEGAL_HOLD')
  ),
  ADD CONSTRAINT ck_ttl_feedback_attachment_clean_retention_v1 CHECK (
    scan_status <> 'CLEAN'
    OR (
      retention_policy_code IS NOT NULL
      AND retention_duration_days BETWEEN 1 AND 36500
      AND retention_state IN ('ACTIVE','PURGE_PENDING','PURGED','LEGAL_HOLD')
    )
  ),
  ADD CONSTRAINT ck_ttl_feedback_attachment_uploaded_version_v1 CHECK (
    (scan_status IN ('QUARANTINED','CLEAN') AND uploaded_at IS NOT NULL AND storage_version_id IS NOT NULL)
    OR scan_status NOT IN ('QUARANTINED','CLEAN')
  ),
  ADD CONSTRAINT ck_ttl_feedback_attachment_storage_class_v1 CHECK (
    (scan_status='QUARANTINED' AND opaque_storage_key LIKE 'feedback/quarantine/%')
    OR (scan_status IN ('CLEAN','PURGED') AND opaque_storage_key LIKE 'feedback/clean/%')
    OR scan_status NOT IN ('QUARANTINED','CLEAN','PURGED')
  ),
  ADD CONSTRAINT ck_ttl_feedback_attachment_opaque_key_v1 CHECK (
    opaque_storage_key =
      'feedback/quarantine/' || workspace_id::text || '/' || feedback_id::text || '/' || attachment_id::text
    OR opaque_storage_key =
      'feedback/clean/' || workspace_id::text || '/' || feedback_id::text || '/' || attachment_id::text
  ),
  ADD CONSTRAINT ck_ttl_feedback_attachment_upload_expiry_v1 CHECK (
    upload_expires_at > created_at
  );

CREATE INDEX IF NOT EXISTS ix_ttl_feedback_attachment_item_created_v1
  ON public.ttl_feedback_attachments_v1(workspace_id,feedback_id,created_at);
CREATE INDEX IF NOT EXISTS ix_ttl_feedback_attachment_retention_v1
  ON public.ttl_feedback_attachments_v1(retention_state,retention_expires_at);

DROP POLICY IF EXISTS ttl_feedback_attachments_customer_read_v1
  ON public.ttl_feedback_attachments_v1;
CREATE POLICY ttl_feedback_attachments_customer_read_v1
  ON public.ttl_feedback_attachments_v1
  FOR SELECT TO ttl_app_runtime USING (
    (
      (
        scan_status='CLEAN'
        AND visibility_class='CUSTOMER_VISIBLE'
        AND retention_state='ACTIVE'
        AND (retention_expires_at IS NULL OR retention_expires_at > now())
      )
      OR (
        scan_status IN ('PENDING','QUARANTINED','REJECTED','ERROR','EXPIRED')
        AND uploaded_by_user_id=NULLIF(current_setting('ttl.user_id',true),'')::integer
      )
    )
    AND EXISTS (
      SELECT 1 FROM public.ttl_feedback_items_v1 i
      WHERE i.feedback_id=ttl_feedback_attachments_v1.feedback_id
        AND i.workspace_id=ttl_feedback_attachments_v1.workspace_id
        AND i.feedback_type_code <> 'security_privacy'
        AND (
          i.submitter_user_id=NULLIF(current_setting('ttl.user_id',true),'')::integer
          OR (
            scan_status='CLEAN'
            AND i.visibility='WORKSPACE_SHARED'
            AND COALESCE(NULLIF(current_setting('ttl.feedback_shared_read',true),''),'false')='true'
          )
        )
    )
  );

DROP POLICY IF EXISTS ttl_feedback_attachments_customer_insert_v1
  ON public.ttl_feedback_attachments_v1;
CREATE POLICY ttl_feedback_attachments_customer_insert_v1
  ON public.ttl_feedback_attachments_v1
  FOR INSERT TO ttl_app_runtime WITH CHECK (
    scan_status='PENDING'
    AND visibility_class='CUSTOMER_VISIBLE'
    AND uploaded_by_user_id=NULLIF(current_setting('ttl.user_id',true),'')::integer
    AND workspace_id=NULLIF(current_setting('ttl.workspace_id',true),'')::integer
    AND retention_state='UNSET'
    AND uploaded_at IS NULL
    AND storage_version_id IS NULL
    AND retention_policy_code IS NULL
    AND retention_duration_days IS NULL
    AND retention_expires_at IS NULL
    AND opaque_storage_key='feedback/quarantine/' || workspace_id::text || '/' || feedback_id::text || '/' || attachment_id::text
    AND upload_expires_at > now()
    AND EXISTS (
      SELECT 1 FROM public.ttl_feedback_items_v1 i
      WHERE i.feedback_id=ttl_feedback_attachments_v1.feedback_id
        AND i.workspace_id=ttl_feedback_attachments_v1.workspace_id
        AND i.submitter_user_id=uploaded_by_user_id
        AND i.feedback_type_code <> 'security_privacy'
        AND i.workflow_status NOT IN ('CLOSED','DUPLICATE')
    )
  );

DROP POLICY IF EXISTS ttl_feedback_attachments_controlled_update_v1
  ON public.ttl_feedback_attachments_v1;
CREATE POLICY ttl_feedback_attachments_controlled_update_v1
  ON public.ttl_feedback_attachments_v1
  FOR UPDATE TO ttl_app_runtime
  USING (
    (
      COALESCE(NULLIF(current_setting('ttl.feedback_attachment_scan_access',true),''),'false')='true'
      AND uploaded_by_user_id=NULLIF(current_setting('ttl.user_id',true),'')::integer
      AND workspace_id=NULLIF(current_setting('ttl.workspace_id',true),'')::integer
    )
    OR (
      COALESCE(NULLIF(current_setting('ttl.feedback_platform_access',true),''),'false')='true'
      AND COALESCE(NULLIF(current_setting('ttl.feedback_record_manage',true),''),'false')='true'
    )
    OR (
      COALESCE(NULLIF(current_setting('ttl.feedback_attachment_purge_access',true),''),'false')='true'
      AND COALESCE(NULLIF(current_setting('ttl.feedback_platform_access',true),''),'false')='true'
      AND COALESCE(NULLIF(current_setting('ttl.feedback_record_manage',true),''),'false')='true'
    )
  )
  WITH CHECK (
    (
      COALESCE(NULLIF(current_setting('ttl.feedback_attachment_scan_access',true),''),'false')='true'
      AND uploaded_by_user_id=NULLIF(current_setting('ttl.user_id',true),'')::integer
      AND workspace_id=NULLIF(current_setting('ttl.workspace_id',true),'')::integer
    )
    OR (
      COALESCE(NULLIF(current_setting('ttl.feedback_platform_access',true),''),'false')='true'
      AND COALESCE(NULLIF(current_setting('ttl.feedback_record_manage',true),''),'false')='true'
    )
    OR (
      COALESCE(NULLIF(current_setting('ttl.feedback_attachment_purge_access',true),''),'false')='true'
      AND COALESCE(NULLIF(current_setting('ttl.feedback_platform_access',true),''),'false')='true'
      AND COALESCE(NULLIF(current_setting('ttl.feedback_record_manage',true),''),'false')='true'
    )
  );

CREATE OR REPLACE FUNCTION public.ttl_feedback_attachment_guard_v1()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
  v_scan boolean := COALESCE(NULLIF(current_setting('ttl.feedback_attachment_scan_access',true),''),'false')='true';
  v_manage boolean := COALESCE(NULLIF(current_setting('ttl.feedback_platform_access',true),''),'false')='true'
    AND COALESCE(NULLIF(current_setting('ttl.feedback_record_manage',true),''),'false')='true';
  v_purge boolean := COALESCE(NULLIF(current_setting('ttl.feedback_attachment_purge_access',true),''),'false')='true'
    AND COALESCE(NULLIF(current_setting('ttl.feedback_platform_access',true),''),'false')='true'
    AND COALESCE(NULLIF(current_setting('ttl.feedback_record_manage',true),''),'false')='true';
  v_closed_at timestamptz;
BEGIN
  IF NEW.attachment_id <> OLD.attachment_id
     OR NEW.feedback_id <> OLD.feedback_id
     OR NEW.workspace_id <> OLD.workspace_id
     OR NEW.uploaded_by_user_id <> OLD.uploaded_by_user_id
     OR NEW.original_filename <> OLD.original_filename
     OR NEW.media_type <> OLD.media_type
     OR NEW.byte_length <> OLD.byte_length
     OR NEW.sha256_hex <> OLD.sha256_hex
     OR NEW.visibility_class <> OLD.visibility_class
     OR NEW.created_at <> OLD.created_at
     OR NEW.upload_expires_at <> OLD.upload_expires_at THEN
    RAISE EXCEPTION 'FEEDBACK_ATTACHMENT_DECLARED_METADATA_IMMUTABLE';
  END IF;

  IF v_scan THEN
    IF OLD.scan_status='PENDING' AND NEW.scan_status='QUARANTINED' AND NOT EXISTS (SELECT 1 FROM public.ttl_feedback_items_v1 i WHERE i.feedback_id=OLD.feedback_id AND i.workspace_id=OLD.workspace_id AND i.submitter_user_id=OLD.uploaded_by_user_id AND i.workflow_status NOT IN ('CLOSED','DUPLICATE')) THEN RAISE EXCEPTION 'FEEDBACK_ATTACHMENT_PARENT_CLOSED'; END IF;
    IF (OLD.scan_status='PENDING' AND NEW.scan_status NOT IN ('QUARANTINED','REJECTED','ERROR','EXPIRED'))
       OR (OLD.scan_status='QUARANTINED' AND NEW.scan_status NOT IN ('CLEAN','REJECTED','ERROR'))
       OR OLD.scan_status NOT IN ('PENDING','QUARANTINED') THEN
      RAISE EXCEPTION 'FEEDBACK_ATTACHMENT_SCAN_TRANSITION_INVALID';
    END IF;
    IF NEW.scan_status='QUARANTINED'
       AND (NEW.opaque_storage_key NOT LIKE 'feedback/quarantine/%'
         OR NEW.storage_version_id IS NULL OR NEW.uploaded_at IS NULL) THEN
      RAISE EXCEPTION 'FEEDBACK_ATTACHMENT_QUARANTINE_METADATA_REQUIRED';
    END IF;
    IF NEW.scan_status='EXPIRED'
       AND (OLD.upload_expires_at > now()
         OR NEW.storage_version_id IS NOT NULL
         OR NEW.retention_state <> 'UNSET') THEN
      RAISE EXCEPTION 'FEEDBACK_ATTACHMENT_INTENT_EXPIRY_TRANSITION_INVALID';
    END IF;
    IF NEW.scan_status='CLEAN'
       AND (NEW.retention_policy_code IS NULL
         OR NEW.retention_duration_days NOT BETWEEN 1 AND 36500
         OR NEW.retention_state <> 'ACTIVE'
         OR NEW.scanned_at IS NULL OR NEW.uploaded_at IS NULL
         OR NEW.storage_version_id IS NULL OR NEW.retention_expires_at IS NOT NULL
         OR NEW.opaque_storage_key NOT LIKE 'feedback/clean/%') THEN
      RAISE EXCEPTION 'FEEDBACK_ATTACHMENT_CLEAN_REQUIRES_SCAN_AND_RETENTION_POLICY';
    END IF;
    IF OLD.scan_status='QUARANTINED' AND NEW.scan_status='CLEAN'
       AND NEW.retention_duration_days IS DISTINCT FROM OLD.retention_duration_days
       AND NEW.retention_duration_days NOT BETWEEN 1 AND 36500 THEN
      RAISE EXCEPTION 'FEEDBACK_ATTACHMENT_RETENTION_DURATION_INVALID';
    END IF;
    RETURN NEW;
  END IF;

  IF v_manage AND NOT v_purge THEN
    IF NEW.scan_status <> OLD.scan_status
       OR NEW.opaque_storage_key <> OLD.opaque_storage_key
       OR NEW.storage_version_id IS DISTINCT FROM OLD.storage_version_id
       OR NEW.uploaded_at IS DISTINCT FROM OLD.uploaded_at
       OR NEW.scanned_at IS DISTINCT FROM OLD.scanned_at
       OR NEW.retention_policy_code IS DISTINCT FROM OLD.retention_policy_code
       OR NEW.retention_duration_days IS DISTINCT FROM OLD.retention_duration_days THEN
      RAISE EXCEPTION 'FEEDBACK_ATTACHMENT_GOVERNED_UPDATE_CANNOT_CHANGE_SCAN_METADATA';
    END IF;
    IF OLD.scan_status <> 'CLEAN'
       OR OLD.retention_state <> 'ACTIVE'
       OR OLD.retention_expires_at IS NOT NULL
       OR NEW.retention_state <> 'ACTIVE'
       OR NEW.retention_expires_at IS NULL THEN
      RAISE EXCEPTION 'FEEDBACK_ATTACHMENT_RETENTION_START_TRANSITION_INVALID';
    END IF;
    SELECT i.closed_at INTO v_closed_at
    FROM public.ttl_feedback_items_v1 i
    WHERE i.feedback_id=OLD.feedback_id
      AND i.workspace_id=OLD.workspace_id
      AND i.workflow_status IN ('CLOSED','DUPLICATE');
    IF v_closed_at IS NULL
       OR NEW.retention_expires_at IS DISTINCT FROM
          (v_closed_at + make_interval(days => OLD.retention_duration_days)) THEN
      RAISE EXCEPTION 'FEEDBACK_ATTACHMENT_RETENTION_MUST_START_AT_PARENT_CLOSURE';
    END IF;
    RETURN NEW;
  END IF;

  IF v_purge THEN
    IF OLD.scan_status='CLEAN' AND NEW.scan_status='CLEAN'
       AND OLD.retention_state IN ('ACTIVE','PURGE_PENDING')
       AND NEW.retention_state='PURGE_PENDING'
       AND OLD.retention_expires_at IS NOT NULL
       AND OLD.retention_expires_at <= now()
       AND NEW.retention_expires_at IS NOT DISTINCT FROM OLD.retention_expires_at
       AND NEW.retention_policy_code IS NOT DISTINCT FROM OLD.retention_policy_code
       AND NEW.retention_duration_days IS NOT DISTINCT FROM OLD.retention_duration_days
       AND NEW.opaque_storage_key IS NOT DISTINCT FROM OLD.opaque_storage_key
       AND NEW.storage_version_id IS NOT DISTINCT FROM OLD.storage_version_id
       AND NEW.uploaded_at IS NOT DISTINCT FROM OLD.uploaded_at
       AND NEW.scanned_at IS NOT DISTINCT FROM OLD.scanned_at THEN
      RETURN NEW;
    END IF;
    IF OLD.scan_status='CLEAN' AND NEW.scan_status='PURGED' THEN
      IF OLD.retention_state NOT IN ('ACTIVE','PURGE_PENDING')
         OR OLD.retention_expires_at IS NULL OR OLD.retention_expires_at > now()
         OR NEW.retention_state <> 'PURGED'
         OR NEW.retention_expires_at IS DISTINCT FROM OLD.retention_expires_at
         OR NEW.retention_policy_code IS DISTINCT FROM OLD.retention_policy_code
         OR NEW.retention_duration_days IS DISTINCT FROM OLD.retention_duration_days
         OR NEW.opaque_storage_key IS DISTINCT FROM OLD.opaque_storage_key
         OR NEW.uploaded_at IS DISTINCT FROM OLD.uploaded_at
         OR NEW.scanned_at IS DISTINCT FROM OLD.scanned_at
         OR NEW.storage_version_id IS NOT NULL THEN
        RAISE EXCEPTION 'FEEDBACK_ATTACHMENT_RETENTION_PURGE_TRANSITION_INVALID';
      END IF;
      RETURN NEW;
    END IF;
    IF OLD.scan_status IN ('PENDING','QUARANTINED','ERROR','REJECTED','EXPIRED')
       AND NEW.scan_status='EXPIRED' THEN
      IF OLD.upload_expires_at > now()
         OR NEW.opaque_storage_key IS DISTINCT FROM OLD.opaque_storage_key
         OR NEW.storage_version_id IS NOT NULL
         OR NEW.retention_state <> 'UNSET' THEN
        RAISE EXCEPTION 'FEEDBACK_ATTACHMENT_INTENT_EXPIRY_TRANSITION_INVALID';
      END IF;
      RETURN NEW;
    END IF;
    RAISE EXCEPTION 'FEEDBACK_ATTACHMENT_PURGE_TRANSITION_INVALID';
  END IF;

  RAISE EXCEPTION 'FEEDBACK_ATTACHMENT_UPDATE_SCOPE_REQUIRED';
END;
$$;

    IF OLD.scan_status='PENDING' AND NEW.scan_status='QUARANTINED'
       AND NOT EXISTS (
         SELECT 1 FROM public.ttl_feedback_items_v1 i
         WHERE i.feedback_id=OLD.feedback_id
           AND i.workspace_id=OLD.workspace_id
           AND i.submitter_user_id=OLD.uploaded_by_user_id
           AND i.workflow_status NOT IN ('CLOSED','DUPLICATE')
       ) THEN
      RAISE EXCEPTION 'FEEDBACK_ATTACHMENT_PARENT_CLOSED';
    END IF;
DROP TRIGGER IF EXISTS trg_ttl_feedback_attachment_guard_v1
  ON public.ttl_feedback_attachments_v1;
CREATE TRIGGER trg_ttl_feedback_attachment_guard_v1
BEFORE UPDATE ON public.ttl_feedback_attachments_v1
FOR EACH ROW EXECUTE FUNCTION public.ttl_feedback_attachment_guard_v1();

CREATE OR REPLACE FUNCTION public.ttl_feedback_start_attachment_retention_on_close_v1()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.workflow_status IN ('CLOSED','DUPLICATE')
     AND (
       OLD.workflow_status IS DISTINCT FROM NEW.workflow_status
       OR OLD.closed_at IS DISTINCT FROM NEW.closed_at
     ) THEN
    IF NEW.closed_at IS NULL THEN
      RAISE EXCEPTION 'FEEDBACK_ATTACHMENT_CLOSURE_TIMESTAMP_REQUIRED';
    END IF;

    UPDATE public.ttl_feedback_attachments_v1
    SET retention_expires_at =
      NEW.closed_at + make_interval(days => retention_duration_days)
    WHERE feedback_id=NEW.feedback_id
      AND workspace_id=NEW.workspace_id
      AND scan_status='CLEAN'
      AND retention_state='ACTIVE'
      AND retention_expires_at IS NULL
      AND retention_duration_days BETWEEN 1 AND 36500;
  END IF;
  RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_ttl_feedback_start_attachment_retention_on_close_v1
  ON public.ttl_feedback_items_v1;
CREATE TRIGGER trg_ttl_feedback_start_attachment_retention_on_close_v1
AFTER UPDATE OF workflow_status,closed_at ON public.ttl_feedback_items_v1
FOR EACH ROW EXECUTE FUNCTION public.ttl_feedback_start_attachment_retention_on_close_v1();

REVOKE ALL PRIVILEGES ON TABLE public.ttl_feedback_attachments_v1 FROM PUBLIC, ttl_app_runtime;
GRANT SELECT,INSERT,UPDATE ON TABLE public.ttl_feedback_attachments_v1 TO ttl_app_runtime;

DO $fc_p02_attachment_apply_postguard$
DECLARE
  v_columns integer;
BEGIN
  SELECT count(*) INTO v_columns
  FROM information_schema.columns
  WHERE table_schema='public' AND table_name='ttl_feedback_attachments_v1'
    AND column_name IN (
      'upload_expires_at','uploaded_at','storage_version_id',
      'retention_policy_code','retention_duration_days',
      'retention_expires_at','retention_state'
    );
  IF v_columns <> 7 THEN
    RAISE EXCEPTION 'FC_P02_ATTACHMENT_APPLY_ABORTED: expected seven lifecycle columns; found %',v_columns;
  END IF;
END;
$fc_p02_attachment_apply_postguard$;

COMMIT;
