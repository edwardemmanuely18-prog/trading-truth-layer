-- TTL Public Report Verification V2 — Slice 2 additive authorization-hash migration
-- Append-only. No existing report or AIV2 records are rewritten.
DO $install_guard$
DECLARE
    v_branch text;
    v_published_events bigint;
BEGIN
    IF current_database() <> 'neondb' OR current_user <> 'neondb_owner' THEN
        RAISE EXCEPTION 'TTL_PRV2_S2_INSTALL_WRONG_DATABASE_OR_ROLE';
    END IF;
    v_branch := current_setting('neon.branch_id', true);
    IF coalesce(v_branch, '') <> 'br-round-dust-al1pfdjf' THEN
        RAISE EXCEPTION 'TTL_PRV2_S2_INSTALL_WRONG_NEON_BRANCH';
    END IF;
    IF to_regclass('public.ttl_public_report_registry_events_v2') IS NULL THEN
        RAISE EXCEPTION 'TTL_PRV2_S2_INSTALL_SLICE1_EVENT_TABLE_MISSING';
    END IF;
    IF EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema='public'
          AND table_name='ttl_public_report_registry_events_v2'
          AND column_name='publication_authorization_sha256'
    ) THEN
        RAISE EXCEPTION 'TTL_PRV2_S2_INSTALL_COLUMN_ALREADY_EXISTS';
    END IF;
    SELECT count(*) INTO v_published_events
    FROM public.ttl_public_report_registry_events_v2
    WHERE event_type='PUBLISHED';
    IF v_published_events <> 0 THEN
        RAISE EXCEPTION 'TTL_PRV2_S2_INSTALL_EXISTING_PUBLISHED_EVENTS_REQUIRE_RECONCILIATION';
    END IF;
END
$install_guard$;

ALTER TABLE public.ttl_public_report_registry_events_v2
    ADD COLUMN publication_authorization_sha256 CHAR(64);

ALTER TABLE public.ttl_public_report_registry_events_v2
    ADD CONSTRAINT ck_ttl_public_report_event_authorization_sha256_v2
    CHECK (
        (event_type='PUBLISHED' AND publication_authorization_sha256 IS NOT NULL AND publication_authorization_sha256 ~ '^[0-9a-f]{64}$')
        OR (event_type<>'PUBLISHED' AND publication_authorization_sha256 IS NULL)
    );

CREATE OR REPLACE FUNCTION public.ttl_prv2_validate_report_event()
RETURNS trigger
LANGUAGE plpgsql
AS $function$
DECLARE
    v_registered boolean;
    v_published boolean;
    v_revoked boolean;
    v_integrity_revoked boolean;
    v_artifact_id uuid;
    v_artifact_version integer;
BEGIN
    IF NEW.event_type = 'PUBLISHED' THEN
        IF NEW.publication_authorization_ref IS NULL
           OR length(btrim(NEW.publication_authorization_ref)) NOT BETWEEN 1 AND 160
           OR NEW.publication_authorization_sha256 IS NULL
           OR NEW.publication_authorization_sha256 !~ '^[0-9a-f]{64}$' THEN
            RAISE EXCEPTION 'TTL_PRV2_PUBLISHED_EVENT_REQUIRES_SOURCE_AUTHORIZATION_REFERENCE_AND_HASH';
        END IF;
    ELSIF NEW.publication_authorization_ref IS NOT NULL
       OR NEW.publication_authorization_sha256 IS NOT NULL THEN
        RAISE EXCEPTION 'TTL_PRV2_NON_PUBLICATION_EVENT_CANNOT_CARRY_SOURCE_AUTHORIZATION';
    END IF;

    PERFORM pg_advisory_xact_lock(
        hashtextextended(
            'ttl.public_report_registry_v2:' || NEW.workspace_id::text || ':' || NEW.report_id,
            0
        )
    );

    SELECT
        EXISTS (SELECT 1 FROM public.ttl_public_report_registry_events_v2 e
                WHERE e.workspace_id = NEW.workspace_id AND e.report_id = NEW.report_id
                  AND e.event_type = 'REGISTERED'),
        EXISTS (SELECT 1 FROM public.ttl_public_report_registry_events_v2 e
                WHERE e.workspace_id = NEW.workspace_id AND e.report_id = NEW.report_id
                  AND e.event_type = 'PUBLISHED'),
        EXISTS (SELECT 1 FROM public.ttl_public_report_registry_events_v2 e
                WHERE e.workspace_id = NEW.workspace_id AND e.report_id = NEW.report_id
                  AND e.event_type = 'REVOKED')
      INTO v_registered, v_published, v_revoked;

    IF NEW.event_type = 'REGISTERED' THEN
        IF v_registered OR v_published OR v_revoked THEN
            RAISE EXCEPTION 'TTL_PRV2_REPORT_REGISTERED_EVENT_ORDER_INVALID';
        END IF;
    ELSIF NEW.event_type = 'PUBLISHED' THEN
        IF NOT v_registered OR v_published OR v_revoked THEN
            RAISE EXCEPTION 'TTL_PRV2_REPORT_PUBLICATION_EVENT_ORDER_INVALID';
        END IF;
        SELECT integrity_artifact_id, integrity_artifact_version
          INTO v_artifact_id, v_artifact_version
          FROM public.ttl_public_report_registry_v2
         WHERE workspace_id = NEW.workspace_id AND report_id = NEW.report_id;
        SELECT EXISTS (SELECT 1 FROM public.ttl_artifact_integrity_events_v2 e
                       WHERE e.workspace_id = NEW.workspace_id
                         AND e.artifact_id = v_artifact_id
                         AND e.artifact_version = v_artifact_version
                         AND e.event_type = 'REVOKED')
          INTO v_integrity_revoked;
        IF v_integrity_revoked THEN
            RAISE EXCEPTION 'TTL_PRV2_CANNOT_PUBLISH_REVOKED_AIV2_ARTIFACT';
        END IF;
    ELSIF NEW.event_type = 'REVOKED' THEN
        IF NOT v_published OR v_revoked THEN
            RAISE EXCEPTION 'TTL_PRV2_REPORT_REVOCATION_EVENT_ORDER_INVALID';
        END IF;
    END IF;
    RETURN NEW;
END;
$function$;

REVOKE SELECT (publication_authorization_sha256)
ON public.ttl_public_report_registry_events_v2 FROM PUBLIC, ttl_app_runtime;

COMMENT ON COLUMN public.ttl_public_report_registry_events_v2.publication_authorization_sha256 IS
    'SHA-256 of the exact source-domain immutable publication decision envelope; private to workspace-authorized audit paths and cryptographically bound into event_sha256.';
