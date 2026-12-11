-- ============================================================================
-- TTL ADMINISTRATION V2 — BATCH 1: CANONICAL FOUNDATIONS
-- Additive schema only. Run manually in Neon SQL Editor after preflight.
--
-- IMPORTANT:
--   * This migration does NOT enable RLS or FORCE RLS.
--   * It does NOT grant privileges to ttl_app_runtime.
--   * It does NOT modify IEAN tables, functions, routes, or workflows.
--   * It preserves existing user/workspace/member/invite primary keys.
--   * WorkspaceMembership.role and WorkspaceInvite.role remain compatibility
--     fields; new authorization uses explicit V2 assignments and grants.
-- ============================================================================

BEGIN;

-- 1. Additive membership lifecycle and identity-designation fields.
ALTER TABLE public.workspace_memberships
    ADD COLUMN IF NOT EXISTS membership_status varchar(24) NOT NULL DEFAULT 'active',
    ADD COLUMN IF NOT EXISTS organizational_designation varchar(160),
    ADD COLUMN IF NOT EXISTS department varchar(120),
    ADD COLUMN IF NOT EXISTS membership_description text,
    ADD COLUMN IF NOT EXISTS activated_at timestamptz,
    ADD COLUMN IF NOT EXISTS suspended_at timestamptz,
    ADD COLUMN IF NOT EXISTS revoked_at timestamptz,
    ADD COLUMN IF NOT EXISTS status_reason text,
    ADD COLUMN IF NOT EXISTS membership_version integer NOT NULL DEFAULT 1,
    ADD COLUMN IF NOT EXISTS created_by_user_id integer REFERENCES public.users(id),
    ADD COLUMN IF NOT EXISTS updated_by_user_id integer REFERENCES public.users(id),
    ADD COLUMN IF NOT EXISTS created_at timestamptz,
    ADD COLUMN IF NOT EXISTS updated_at timestamptz;

-- Preserve only creation/activation times supported by historical records.
-- Older manually-added memberships may have no reliable creation timestamp;
-- those remain NULL instead of receiving a misleading migration timestamp.
WITH parsed_membership_events AS (
    SELECT
        CASE
            WHEN ae.entity_id ~ '^[1-9][0-9]{0,9}$' THEN ae.entity_id::numeric
            ELSE NULL
        END AS membership_id_numeric,
        ae.created_at
    FROM public.audit_events ae
    WHERE ae.entity_type = 'workspace_membership'
      AND ae.event_type = 'workspace_membership_created_from_invite'
), src AS (
    SELECT membership_id_numeric, MIN(created_at) AS created_at
    FROM parsed_membership_events
    WHERE membership_id_numeric BETWEEN 1 AND 2147483647
    GROUP BY membership_id_numeric
)
UPDATE public.workspace_memberships wm
SET created_at = src.created_at,
    activated_at = COALESCE(wm.activated_at, src.created_at)
FROM src
WHERE wm.id::numeric = src.membership_id_numeric
  AND wm.created_at IS NULL;

-- Deliberately do not infer membership creation from an accepted invite:
-- an invitation may be accepted after membership already existed. Only the
-- explicit workspace_membership_created_from_invite event above is treated
-- as authoritative creation provenance. Unknown legacy timestamps remain NULL.

UPDATE public.workspace_memberships
SET updated_at = created_at
WHERE updated_at IS NULL AND created_at IS NOT NULL;

ALTER TABLE public.workspace_memberships
    ALTER COLUMN created_at SET DEFAULT now(),
    ALTER COLUMN updated_at SET DEFAULT now();

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid = 'public.workspace_memberships'::regclass
          AND conname = 'ck_workspace_membership_v2_status'
    ) THEN
        ALTER TABLE public.workspace_memberships
            ADD CONSTRAINT ck_workspace_membership_v2_status
            CHECK (membership_status IN ('active','suspended','revoked'));
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid = 'public.workspace_memberships'::regclass
          AND conname = 'ck_workspace_membership_v2_version'
    ) THEN
        ALTER TABLE public.workspace_memberships
            ADD CONSTRAINT ck_workspace_membership_v2_version
            CHECK (membership_version >= 1);
    END IF;
END $$;

CREATE INDEX IF NOT EXISTS ix_workspace_memberships_workspace_status
    ON public.workspace_memberships(workspace_id, membership_status);
CREATE INDEX IF NOT EXISTS ix_workspace_memberships_user_status
    ON public.workspace_memberships(user_id, membership_status);

-- 2. Additive pending-invitation identity/configuration metadata.
ALTER TABLE public.workspace_invites
    ADD COLUMN IF NOT EXISTS full_name varchar(160),
    ADD COLUMN IF NOT EXISTS organizational_designation varchar(160),
    ADD COLUMN IF NOT EXISTS department varchar(120),
    ADD COLUMN IF NOT EXISTS membership_description text,
    ADD COLUMN IF NOT EXISTS configuration_version integer NOT NULL DEFAULT 1,
    ADD COLUMN IF NOT EXISTS sent_at timestamp without time zone,
    ADD COLUMN IF NOT EXISTS revoked_at timestamp without time zone,
    ADD COLUMN IF NOT EXISTS revoked_by_user_id integer REFERENCES public.users(id),
    ADD COLUMN IF NOT EXISTS revocation_reason text,
    ADD COLUMN IF NOT EXISTS updated_at timestamptz;

-- Existing invitation creation/acceptance timestamps are already canonical.
-- Seed updated_at from the latest known invitation lifecycle event.
UPDATE public.workspace_invites wi
SET updated_at = GREATEST(
    wi.created_at AT TIME ZONE 'UTC',
    COALESCE(wi.sent_at AT TIME ZONE 'UTC', wi.created_at AT TIME ZONE 'UTC'),
    COALESCE(wi.accepted_at AT TIME ZONE 'UTC', wi.created_at AT TIME ZONE 'UTC'),
    COALESCE(wi.revoked_at AT TIME ZONE 'UTC', wi.created_at AT TIME ZONE 'UTC')
)
WHERE wi.updated_at IS NULL;

ALTER TABLE public.workspace_invites
    ALTER COLUMN updated_at SET DEFAULT now(),
    ALTER COLUMN updated_at SET NOT NULL;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid = 'public.workspace_invites'::regclass
          AND conname = 'ck_workspace_invites_v2_configuration_version'
    ) THEN
        ALTER TABLE public.workspace_invites
            ADD CONSTRAINT ck_workspace_invites_v2_configuration_version
            CHECK (configuration_version >= 1);
    END IF;
END $$;

CREATE INDEX IF NOT EXISTS ix_workspace_invites_workspace_status_expiry
    ON public.workspace_invites(workspace_id, status, expires_at);

-- 3. Canonical reusable access-profile identity.
CREATE TABLE IF NOT EXISTS public.workspace_access_profiles (
    id bigserial PRIMARY KEY,
    profile_key varchar(64) NOT NULL UNIQUE,
    workspace_id integer REFERENCES public.workspaces(id) ON DELETE RESTRICT,
    profile_type varchar(16) NOT NULL,
    profile_code varchar(64) NOT NULL,
    name varchar(120) NOT NULL,
    description text,
    status varchar(16) NOT NULL DEFAULT 'active',
    created_by_user_id integer REFERENCES public.users(id),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT ck_access_profile_type
        CHECK (profile_type IN ('system','custom')),
    CONSTRAINT ck_access_profile_scope
        CHECK ((profile_type = 'system' AND workspace_id IS NULL)
            OR (profile_type = 'custom' AND workspace_id IS NOT NULL)),
    CONSTRAINT ck_access_profile_status
        CHECK (status IN ('active','archived'))
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_access_profile_system_code
    ON public.workspace_access_profiles(profile_code)
    WHERE profile_type = 'system';
CREATE UNIQUE INDEX IF NOT EXISTS uq_access_profile_workspace_code
    ON public.workspace_access_profiles(workspace_id, profile_code)
    WHERE profile_type = 'custom';
CREATE INDEX IF NOT EXISTS ix_access_profiles_workspace_status
    ON public.workspace_access_profiles(workspace_id, status);
CREATE INDEX IF NOT EXISTS ix_access_profiles_type_status
    ON public.workspace_access_profiles(profile_type, status);

-- 4. Immutable, independently addressable access-profile versions.
CREATE TABLE IF NOT EXISTS public.workspace_access_profile_versions (
    id bigserial PRIMARY KEY,
    version_key varchar(64) NOT NULL UNIQUE,
    profile_id bigint NOT NULL REFERENCES public.workspace_access_profiles(id) ON DELETE RESTRICT,
    version_number integer NOT NULL,
    status varchar(16) NOT NULL DEFAULT 'draft',
    change_reason text,
    content_hash varchar(64),
    created_by_user_id integer REFERENCES public.users(id),
    approved_by_user_id integer REFERENCES public.users(id),
    created_at timestamptz NOT NULL DEFAULT now(),
    published_at timestamptz,
    CONSTRAINT uq_access_profile_version_number UNIQUE(profile_id, version_number),
    CONSTRAINT ck_access_profile_version_number CHECK (version_number >= 1),
    CONSTRAINT ck_access_profile_version_status
        CHECK (status IN ('draft','published','retired'))
);
CREATE INDEX IF NOT EXISTS ix_access_profile_versions_profile_status
    ON public.workspace_access_profile_versions(profile_id, status);

-- 5. Normalized per-domain access levels for each immutable profile version.
CREATE TABLE IF NOT EXISTS public.workspace_access_profile_domain_grants (
    id bigserial PRIMARY KEY,
    profile_version_id bigint NOT NULL
        REFERENCES public.workspace_access_profile_versions(id) ON DELETE RESTRICT,
    domain_key varchar(48) NOT NULL,
    access_level varchar(16) NOT NULL DEFAULT 'no_access',
    created_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT uq_profile_version_domain UNIQUE(profile_version_id, domain_key),
    CONSTRAINT ck_profile_domain_key
        CHECK (domain_key IN ('dashboard','evidence_acquisition','evidence_registry','claim_operations','market_environment','trust_intelligence','iis','public_trust_layer','administration')),
    CONSTRAINT ck_profile_domain_access_level
        CHECK (access_level IN ('no_access','read_only','operating'))
);
CREATE INDEX IF NOT EXISTS ix_profile_domain_grants_domain
    ON public.workspace_access_profile_domain_grants(domain_key);

-- 6. Assignment links either a saved/pending invitation OR an active member.
-- Acceptance rebinds invitation_id to membership_id in one transaction.
CREATE TABLE IF NOT EXISTS public.workspace_member_access_assignments (
    id bigserial PRIMARY KEY,
    assignment_key varchar(64) NOT NULL,
    workspace_id integer NOT NULL REFERENCES public.workspaces(id) ON DELETE RESTRICT,
    membership_id integer REFERENCES public.workspace_memberships(id) ON DELETE RESTRICT,
    invitation_id integer REFERENCES public.workspace_invites(id) ON DELETE RESTRICT,
    profile_version_id bigint REFERENCES public.workspace_access_profile_versions(id) ON DELETE RESTRICT,
    assignment_version integer NOT NULL DEFAULT 1,
    assignment_source varchar(16) NOT NULL DEFAULT 'profile',
    status varchar(16) NOT NULL DEFAULT 'proposed',
    starts_at timestamptz,
    expires_at timestamptz,
    created_by_user_id integer NOT NULL REFERENCES public.users(id),
    approved_by_user_id integer REFERENCES public.users(id),
    reason text,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT uq_member_access_assignment_key UNIQUE (assignment_key),
    CONSTRAINT ck_access_assignment_one_subject
        CHECK ((membership_id IS NOT NULL) <> (invitation_id IS NOT NULL)),
    CONSTRAINT ck_access_assignment_version CHECK (assignment_version >= 1),
    CONSTRAINT ck_access_assignment_source
        CHECK (assignment_source IN ('profile','manual')),
    CONSTRAINT ck_access_assignment_status
        CHECK (status IN ('proposed','pending','active','suspended','revoked','expired')),
    CONSTRAINT ck_access_assignment_dates
        CHECK (expires_at IS NULL OR starts_at IS NULL OR expires_at > starts_at)
);
CREATE INDEX IF NOT EXISTS ix_access_assignments_workspace_status
    ON public.workspace_member_access_assignments(workspace_id, status);
CREATE INDEX IF NOT EXISTS ix_access_assignments_membership
    ON public.workspace_member_access_assignments(membership_id);
CREATE INDEX IF NOT EXISTS ix_access_assignments_invitation
    ON public.workspace_member_access_assignments(invitation_id);
CREATE UNIQUE INDEX IF NOT EXISTS uq_access_assignment_active_membership
    ON public.workspace_member_access_assignments(membership_id)
    WHERE membership_id IS NOT NULL AND status = 'active';

-- 7. Assignment scope catalogue. A scope belongs to an assignment; individual
-- domain/elevated grants reference the applicable scope row.
CREATE TABLE IF NOT EXISTS public.workspace_access_scope_assignments (
    id bigserial PRIMARY KEY,
    scope_key varchar(64) NOT NULL UNIQUE,
    assignment_id bigint NOT NULL
        REFERENCES public.workspace_member_access_assignments(id) ON DELETE RESTRICT,
    workspace_id integer NOT NULL REFERENCES public.workspaces(id) ON DELETE RESTRICT,
    scope_kind varchar(24) NOT NULL DEFAULT 'workspace',
    resource_kind varchar(48),
    resource_id varchar(128),
    domain_key varchar(48),
    effective_at timestamptz,
    expires_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT ck_access_scope_kind
        CHECK (scope_kind IN ('workspace','institution','fund','strategy','account','claim','investigation','record')),
    CONSTRAINT ck_access_scope_resource_required
        CHECK (scope_kind = 'workspace' OR (resource_kind IS NOT NULL AND resource_id IS NOT NULL)),
    CONSTRAINT ck_access_scope_domain_key
        CHECK (domain_key IS NULL OR domain_key IN ('dashboard','evidence_acquisition','evidence_registry','claim_operations','market_environment','trust_intelligence','iis','public_trust_layer','administration')),
    CONSTRAINT ck_access_scope_dates
        CHECK (expires_at IS NULL OR effective_at IS NULL OR expires_at > effective_at)
);
CREATE INDEX IF NOT EXISTS ix_access_scope_assignment_domain
    ON public.workspace_access_scope_assignments(assignment_id, domain_key);
CREATE INDEX IF NOT EXISTS ix_access_scope_resource
    ON public.workspace_access_scope_assignments(workspace_id, scope_kind, resource_kind, resource_id);

-- 8. Normalized base domain grants. Profile defaults and member overrides are
-- represented explicitly; effective access is resolved by Authorization V2.
CREATE TABLE IF NOT EXISTS public.workspace_domain_access_grants (
    id bigserial PRIMARY KEY,
    grant_key varchar(64) NOT NULL UNIQUE,
    assignment_id bigint NOT NULL
        REFERENCES public.workspace_member_access_assignments(id) ON DELETE RESTRICT,
    workspace_id integer NOT NULL REFERENCES public.workspaces(id) ON DELETE RESTRICT,
    domain_key varchar(48) NOT NULL,
    access_level varchar(16) NOT NULL,
    grant_source varchar(16) NOT NULL DEFAULT 'profile',
    profile_domain_grant_id bigint
        REFERENCES public.workspace_access_profile_domain_grants(id) ON DELETE RESTRICT,
    scope_assignment_id bigint NOT NULL
        REFERENCES public.workspace_access_scope_assignments(id) ON DELETE RESTRICT,
    status varchar(16) NOT NULL DEFAULT 'active',
    reason text,
    issued_by_user_id integer NOT NULL REFERENCES public.users(id),
    issued_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz,
    revoked_at timestamptz,
    CONSTRAINT uq_assignment_domain_scope
        UNIQUE(assignment_id, domain_key, scope_assignment_id),
    CONSTRAINT ck_domain_access_grant_domain
        CHECK (domain_key IN ('dashboard','evidence_acquisition','evidence_registry','claim_operations','market_environment','trust_intelligence','iis','public_trust_layer','administration')),
    CONSTRAINT ck_domain_access_grant_level
        CHECK (access_level IN ('no_access','read_only','operating')),
    CONSTRAINT ck_domain_access_grant_source
        CHECK (grant_source IN ('profile','override','manual')),
    CONSTRAINT ck_domain_access_grant_status
        CHECK (status IN ('active','revoked','expired','suspended'))
);
CREATE INDEX IF NOT EXISTS ix_domain_access_grants_effective
    ON public.workspace_domain_access_grants(workspace_id, assignment_id, domain_key, status);

-- 9. Elevated privileges are independent from base Operating access.
CREATE TABLE IF NOT EXISTS public.workspace_elevated_permission_grants (
    id bigserial PRIMARY KEY,
    grant_key varchar(64) NOT NULL UNIQUE,
    assignment_id bigint NOT NULL
        REFERENCES public.workspace_member_access_assignments(id) ON DELETE RESTRICT,
    workspace_id integer NOT NULL REFERENCES public.workspaces(id) ON DELETE RESTRICT,
    domain_key varchar(48) NOT NULL,
    action_key varchar(24) NOT NULL,
    scope_assignment_id bigint NOT NULL
        REFERENCES public.workspace_access_scope_assignments(id) ON DELETE RESTRICT,
    status varchar(20) NOT NULL DEFAULT 'pending_approval',
    requested_by_user_id integer NOT NULL REFERENCES public.users(id),
    granted_by_user_id integer REFERENCES public.users(id),
    approved_by_user_id integer REFERENCES public.users(id),
    reason text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    effective_at timestamptz,
    expires_at timestamptz,
    revoked_at timestamptz,
    revocation_reason text,
    CONSTRAINT ck_elevated_permission_domain
        CHECK (domain_key IN ('dashboard','evidence_acquisition','evidence_registry','claim_operations','market_environment','trust_intelligence','iis','public_trust_layer','administration')),
    CONSTRAINT ck_elevated_permission_action
        CHECK (action_key IN ('approve','publish','lock','export','administer')),
    CONSTRAINT ck_elevated_permission_status
        CHECK (status IN ('pending_approval','active','rejected','revoked','expired','suspended')),
    CONSTRAINT ck_elevated_permission_dates
        CHECK (expires_at IS NULL OR effective_at IS NULL OR expires_at > effective_at)
);
CREATE INDEX IF NOT EXISTS ix_elevated_grants_effective
    ON public.workspace_elevated_permission_grants(workspace_id, assignment_id, domain_key, action_key, status);

-- 10. Periodic/event-triggered access review register.
CREATE TABLE IF NOT EXISTS public.workspace_access_reviews (
    id bigserial PRIMARY KEY,
    review_key varchar(64) NOT NULL UNIQUE,
    workspace_id integer NOT NULL REFERENCES public.workspaces(id) ON DELETE RESTRICT,
    membership_id integer REFERENCES public.workspace_memberships(id) ON DELETE RESTRICT,
    assignment_id bigint REFERENCES public.workspace_member_access_assignments(id) ON DELETE RESTRICT,
    review_status varchar(24) NOT NULL,
    outcome varchar(24),
    reviewer_user_id integer REFERENCES public.users(id),
    due_at timestamptz,
    reviewed_at timestamptz,
    review_reason text,
    remediation_notes text,
    created_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT ck_access_review_status
        CHECK (review_status IN ('pending','in_review','completed','overdue','cancelled'))
);
CREATE INDEX IF NOT EXISTS ix_access_reviews_workspace_status
    ON public.workspace_access_reviews(workspace_id, review_status, due_at);
CREATE INDEX IF NOT EXISTS ix_access_reviews_membership
    ON public.workspace_access_reviews(membership_id);
CREATE INDEX IF NOT EXISTS ix_access_reviews_assignment
    ON public.workspace_access_reviews(assignment_id);

-- 11. Extend existing Authorization V2 grant scope serialization. Existing
-- scope kinds and IEAN request/submission semantics remain unchanged.
ALTER TABLE public.authorization_v2_grants
    ADD COLUMN IF NOT EXISTS scope_resource_kind varchar(48),
    ADD COLUMN IF NOT EXISTS scope_resource_id varchar(128);

ALTER TABLE public.authorization_v2_grants
    DROP CONSTRAINT IF EXISTS ck_authorization_v2_scope_kind;
ALTER TABLE public.authorization_v2_grants
    ADD CONSTRAINT ck_authorization_v2_scope_kind
    CHECK (scope_kind IN (
        'workspace','claim','claim_version','evidence_class','request','submission',
        'institution','fund','strategy','account','investigation','record'
    ));

ALTER TABLE public.authorization_v2_grants
    DROP CONSTRAINT IF EXISTS ck_authorization_v2_scope_resource;
ALTER TABLE public.authorization_v2_grants
    ADD CONSTRAINT ck_authorization_v2_scope_resource
    CHECK (
        scope_kind NOT IN ('institution','fund','strategy','account','investigation','record')
        OR (scope_resource_kind IS NOT NULL AND scope_resource_id IS NOT NULL)
    );

-- SECURITY GATE DEFERRED BY AGREEMENT:
-- No ENABLE/FORCE ROW LEVEL SECURITY statements are included.
-- No runtime GRANT/REVOKE statements are included.
-- No audit_events policy or privilege change is included.

COMMIT;
