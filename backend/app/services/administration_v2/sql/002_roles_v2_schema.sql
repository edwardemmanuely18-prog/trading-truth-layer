-- Batch 3 additive profile lifecycle metadata.
-- Does not modify RLS, grants, role privileges, audit_events or IEAN objects.
ALTER TABLE public.workspace_access_profiles
    ADD COLUMN IF NOT EXISTS archived_at timestamptz,
    ADD COLUMN IF NOT EXISTS archived_by_user_id integer,
    ADD COLUMN IF NOT EXISTS archive_reason text;

ALTER TABLE public.workspace_access_profile_versions
    ADD COLUMN IF NOT EXISTS published_by_user_id integer,
    ADD COLUMN IF NOT EXISTS retired_at timestamptz,
    ADD COLUMN IF NOT EXISTS retired_by_user_id integer,
    ADD COLUMN IF NOT EXISTS retired_reason text;

DO $batch3_constraints$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_constraint WHERE conname='fk_access_profile_archived_by_user' AND conrelid='public.workspace_access_profiles'::regclass AND (contype <> 'f' OR confrelid <> 'public.users'::regclass)) THEN
        RAISE EXCEPTION 'Batch 3 schema failed: existing fk_access_profile_archived_by_user has an incompatible definition.';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname='fk_access_profile_archived_by_user' AND conrelid='public.workspace_access_profiles'::regclass) THEN
        ALTER TABLE public.workspace_access_profiles ADD CONSTRAINT fk_access_profile_archived_by_user FOREIGN KEY (archived_by_user_id) REFERENCES public.users(id) ON DELETE SET NULL;
    END IF;

    IF EXISTS (SELECT 1 FROM pg_constraint WHERE conname='fk_access_profile_version_published_by_user' AND conrelid='public.workspace_access_profile_versions'::regclass AND (contype <> 'f' OR confrelid <> 'public.users'::regclass)) THEN
        RAISE EXCEPTION 'Batch 3 schema failed: existing fk_access_profile_version_published_by_user has an incompatible definition.';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname='fk_access_profile_version_published_by_user' AND conrelid='public.workspace_access_profile_versions'::regclass) THEN
        ALTER TABLE public.workspace_access_profile_versions ADD CONSTRAINT fk_access_profile_version_published_by_user FOREIGN KEY (published_by_user_id) REFERENCES public.users(id) ON DELETE SET NULL;
    END IF;

    IF EXISTS (SELECT 1 FROM pg_constraint WHERE conname='fk_access_profile_version_retired_by_user' AND conrelid='public.workspace_access_profile_versions'::regclass AND (contype <> 'f' OR confrelid <> 'public.users'::regclass)) THEN
        RAISE EXCEPTION 'Batch 3 schema failed: existing fk_access_profile_version_retired_by_user has an incompatible definition.';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname='fk_access_profile_version_retired_by_user' AND conrelid='public.workspace_access_profile_versions'::regclass) THEN
        ALTER TABLE public.workspace_access_profile_versions ADD CONSTRAINT fk_access_profile_version_retired_by_user FOREIGN KEY (retired_by_user_id) REFERENCES public.users(id) ON DELETE SET NULL;
    END IF;
END;
$batch3_constraints$;

SELECT 'BATCH3_PROFILE_SCHEMA=APPLIED' AS result;
