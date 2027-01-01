-- Additive install; all four controls remain false until an authorized admin opts in.
CREATE TABLE IF NOT EXISTS public.workspace_public_trust_preferences_v2 (
    workspace_id integer PRIMARY KEY REFERENCES public.workspaces(id) ON DELETE CASCADE,
    public_profile_publication boolean NOT NULL DEFAULT false,
    public_reports_and_certificates boolean NOT NULL DEFAULT false,
    registered_recipient_file_distribution boolean NOT NULL DEFAULT false,
    public_artifact_verification boolean NOT NULL DEFAULT false,
    version integer NOT NULL DEFAULT 0 CHECK (version >= 0),
    updated_by_user_id integer NULL REFERENCES public.users(id) ON DELETE SET NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE public.workspace_public_trust_preferences_v2 ENABLE ROW LEVEL SECURITY;
DO $$ BEGIN
    CREATE POLICY workspace_ptl_preferences_select ON public.workspace_public_trust_preferences_v2
    FOR SELECT TO ttl_app_runtime
    USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer);
EXCEPTION WHEN duplicate_object THEN NULL; END $$;
DO $$ BEGIN
    CREATE POLICY workspace_ptl_preferences_insert ON public.workspace_public_trust_preferences_v2
    FOR INSERT TO ttl_app_runtime
    WITH CHECK (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer);
EXCEPTION WHEN duplicate_object THEN NULL; END $$;
DO $$ BEGIN
    CREATE POLICY workspace_ptl_preferences_update ON public.workspace_public_trust_preferences_v2
    FOR UPDATE TO ttl_app_runtime
    USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer)
    WITH CHECK (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer);
EXCEPTION WHEN duplicate_object THEN NULL; END $$;
GRANT SELECT, INSERT, UPDATE ON public.workspace_public_trust_preferences_v2 TO ttl_app_runtime;
