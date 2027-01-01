-- Add four workspace-scoped Public Trust ceilings. All are deny-by-default.
-- Existing workspace_preferences RLS and policy definitions remain unchanged.
BEGIN;
ALTER TABLE public.workspace_preferences
    ADD COLUMN IF NOT EXISTS ptl_public_profile_publication_enabled BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE public.workspace_preferences
    ADD COLUMN IF NOT EXISTS ptl_public_report_publication_enabled BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE public.workspace_preferences
    ADD COLUMN IF NOT EXISTS ptl_recipient_file_distribution_enabled BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE public.workspace_preferences
    ADD COLUMN IF NOT EXISTS ptl_public_artifact_verification_enabled BOOLEAN NOT NULL DEFAULT FALSE;
COMMIT;
