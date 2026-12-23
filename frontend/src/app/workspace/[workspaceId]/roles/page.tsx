"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import type { ReactNode } from "react";
import Navbar from "../../../../components/Navbar";
import { useWorkspaceTime } from "../../../../components/WorkspaceTimeProvider";
import { formatWorkspaceDateTime } from "../../../../lib/workspace-time";
import EntitlementPageGate from "../../../../components/entitlement/EntitlementPageGate";
import {
  api,
  type AdministrationV2AccessLevel,
  type AdministrationV2EffectiveAuthorization,
  type AdministrationV2AccessProfile,
  type AdministrationV2DomainKey,
  type AdministrationV2MemberAccessAssignment,
  type AdministrationV2PermissionArchitecture,
  type AdministrationV2ProfileVersion,
  type WorkspaceMemberV2,
} from "../../../../lib/api";
import WorkspaceAccessNotice from "../../../../components/WorkspaceAccessNotice";
import { getUserFacingWorkspaceError, resolveWorkspaceAccessError, type WorkspaceAccessError } from "../../../../lib/workspace-access-messaging";

const DOMAIN_KEYS: AdministrationV2DomainKey[] = [
  "dashboard",
  "evidence_acquisition",
  "evidence_registry",
  "claim_operations",
  "market_environment",
  "trust_intelligence",
  "iis",
  "public_trust_layer",
  "administration",
];

const ACCESS_LEVELS: AdministrationV2AccessLevel[] = ["no_access", "read_only", "operating"];
const ACCESS_LABELS: Record<AdministrationV2AccessLevel, string> = {
  no_access: "No Access",
  read_only: "Read-only",
  operating: "Operating",
};

const EMPTY_ACCESS = Object.fromEntries(
  DOMAIN_KEYS.map((domain) => [domain, "no_access"])
) as Record<AdministrationV2DomainKey, AdministrationV2AccessLevel>;

function humanizeToken(value?: string | null) {
  if (!value) return "—";
  return value
    .replace(/[_-]+/g, " ")
    .replace(/\s+/g, " ")
    .trim()
    .replace(/\b\w/g, (letter) => letter.toUpperCase());
}

function cleanDisplayText(value?: string | null) {
  if (!value) return "";
  return value
    .replace(/\bworkspace[\s_-]*owner[\s_-]*v[12]\b/gi, "Workspace Owner")
    .replace(/\bauthorization[\s_-]*v[12]\b/gi, "Authorization")
    .replace(/\bv[12]\b/gi, "")
    .replace(/_/g, " ")
    .replace(/\s+/g, " ")
    .trim();
}

function displayVersionReason(value?: string | null) {
  if (!value) return "";
  const readable = cleanDisplayText(value)
    .replace(/(?:[;,.]\s*)?batch\s+\d+\s+seed\b.*$/i, "")
    .replace(/[;,.]+$/, "")
    .trim();
  return readable || "Initial access-profile template.";
}

function hasTechnicalSeedMetadata(value?: string | null) {
  return Boolean(value && /\bbatch\s+\d+\s+seed\b/i.test(value));
}

function formatDomain(value: string) {
  const labels: Record<string, string> = {
    iis: "IIS",
    public_trust_layer: "Public Trust Layer",
    evidence_acquisition: "Evidence Acquisition",
    evidence_registry: "Evidence Registry",
    claim_operations: "Claim Operations",
    market_environment: "Market Environment",
    trust_intelligence: "Trust Intelligence",
    dashboard: "Dashboard",
    administration: "Administration",
  };
  return labels[value] ?? humanizeToken(value);
}

function formatScopeLabel(scope?: { scope_kind?: string | null; resource_kind?: string | null; resource_id?: number | string | null } | null) {
  if (!scope) return "Scope unavailable";
  if (scope.scope_kind === "workspace") return "Workspace-wide";
  const kind = humanizeToken(scope.scope_kind);
  const resource = scope.resource_kind ? ` · ${humanizeToken(scope.resource_kind)}` : "";
  const identifier = scope.resource_id !== null && scope.resource_id !== undefined ? ` · ${scope.resource_id}` : "";
  return `${kind}${resource}${identifier}`;
}

function formatDate(value: string | null | undefined, timezone: string, locale: string, dateFormat: string) {
  if (!value) return "—";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "—" : formatWorkspaceDateTime(date, timezone, { dateStyle: "medium", timeStyle: "short" }, locale, dateFormat);
}

function statusClass(value?: string | null) {
  const normalized = String(value ?? "").trim().toLowerCase();
  if (normalized === "published" || normalized === "active") return "bg-emerald-50 text-emerald-700";
  if (normalized === "draft" || normalized === "pending_approval") return "bg-amber-50 text-amber-700";
  if (["retired", "archived", "revoked", "inactive", "disabled", "cancelled"].includes(normalized)) return "bg-slate-100 text-slate-600";
  if (["invited", "pending", "requested"].includes(normalized)) return "bg-blue-50 text-blue-700";
  return "bg-slate-100 text-slate-600";
}

function normalizeAccessLevelForDisplay(value?: string | null): AdministrationV2AccessLevel | null {
  const normalized = String(value ?? "").trim().toLowerCase();
  if (normalized === "no_access" || normalized === "read_only" || normalized === "operating") {
    return normalized;
  }
  return null;
}

function slugify(value: string) {
  return value.toLowerCase().trim().replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "").slice(0, 64);
}

type Section = "architecture" | "profiles" | "assignments";

function WorkspaceRolesV2PageContent() {
  const { timezone: workspaceTimezone, locale: workspaceLocale, dateFormat: workspaceDateFormat } = useWorkspaceTime();
  const params = useParams<{ workspaceId: string }>();
  const workspaceId = Number(params?.workspaceId);
  const [section, setSection] = useState<Section>("profiles");
  const [architecture, setArchitecture] = useState<AdministrationV2PermissionArchitecture | null>(null);
  const [profiles, setProfiles] = useState<AdministrationV2AccessProfile[]>([]);
  const [assignments, setAssignments] = useState<AdministrationV2MemberAccessAssignment[]>([]);
  const [members, setMembers] = useState<WorkspaceMemberV2[]>([]);
  const [workspaceAuthorization, setWorkspaceAuthorization] = useState<AdministrationV2EffectiveAuthorization | null>(null);
  const [authorizationStatusError, setAuthorizationStatusError] = useState<string | null>(null);
  const [authorizationAccessFailure, setAuthorizationAccessFailure] = useState<WorkspaceAccessError | null>(null);
  const [selectedProfileId, setSelectedProfileId] = useState<number | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [accessFailure, setAccessFailure] = useState<WorkspaceAccessError | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const commercialRoleModel = architecture?.commercial_role_model ?? null;
  const hasAdministrationManage = Boolean(
    workspaceAuthorization?.membership_status === "active" &&
    workspaceAuthorization?.capabilities?.includes("membership.manage") &&
    workspaceAuthorization?.elevated_actions?.some(([domain, action]) => domain === "administration" && action === "administer")
  );
  const canManageCustomRoles = !loading && hasAdministrationManage && (
    commercialRoleModel === null || commercialRoleModel === "governed_roles" ||
    commercialRoleModel === "institutional_governance"
  );
  const canApproveElevated = Boolean(
    hasAdministrationManage &&
    workspaceAuthorization?.elevated_actions?.some(([domain, action]) => domain === "administration" && action === "approve")
  );
  const administrationAccess = normalizeAccessLevelForDisplay(workspaceAuthorization?.domain_access?.administration);
  const accessStatusUnavailable = Boolean(authorizationStatusError || authorizationAccessFailure);
  const administrationAccessLabel = administrationAccess
    ? ACCESS_LABELS[administrationAccess]
    : authorizationAccessFailure
      ? "Restricted"
      : authorizationStatusError
        ? "Status unavailable"
        : "Not confirmed";
  const managementAvailability = workspaceAuthorization
    ? canManageCustomRoles ? "Available" : "Not available"
    : accessStatusUnavailable ? "Status unavailable" : "Not confirmed";
  const approvalAvailability = workspaceAuthorization
    ? canApproveElevated ? "Available" : "Not available"
    : accessStatusUnavailable ? "Status unavailable" : "Not confirmed";

  const [showCreate, setShowCreate] = useState(false);
  const [showVersion, setShowVersion] = useState(false);
  const [versionReason, setVersionReason] = useState("");
  const [versionAccess, setVersionAccess] = useState<Record<AdministrationV2DomainKey, AdministrationV2AccessLevel>>(EMPTY_ACCESS);
  const [profileName, setProfileName] = useState("");
  const [profileCode, setProfileCode] = useState("");
  const [profileDescription, setProfileDescription] = useState("");
  const [profileReason, setProfileReason] = useState("");
  const [draftAccess, setDraftAccess] = useState<Record<AdministrationV2DomainKey, AdministrationV2AccessLevel>>(EMPTY_ACCESS);

  const [showAssign, setShowAssign] = useState(false);
  const [assignUserId, setAssignUserId] = useState("");
  const [assignVersionId, setAssignVersionId] = useState("");
  const [assignReason, setAssignReason] = useState("");
  const [assignOverrides, setAssignOverrides] = useState<Record<AdministrationV2DomainKey, AdministrationV2AccessLevel | "inherit">>(
    Object.fromEntries(DOMAIN_KEYS.map((domain) => [domain, "inherit"])) as Record<AdministrationV2DomainKey, AdministrationV2AccessLevel | "inherit">
  );

  const selectedProfile = useMemo(
    () => profiles.find((item) => item.id === selectedProfileId) ?? null,
    [profiles, selectedProfileId]
  );
  const activeMembers = useMemo(
    () => members.filter((member) => member.membership_status === "active"),
    [members]
  );
  const currentActorMembership = useMemo(() => {
    const membershipId = workspaceAuthorization?.membership_id;
    if (!Number.isSafeInteger(membershipId) || Number(membershipId) <= 0) return null;
    return members.find((member) => member.membership_id === membershipId) ?? null;
  }, [members, workspaceAuthorization]);
  const actorLabel = useCallback((userId?: number | null) => {
    if (userId === null || userId === undefined || !Number.isSafeInteger(userId) || userId <= 0) return "Unknown actor";
    const member = members.find((candidate) => candidate.user_id === userId);
    return member ? `${member.name} · ${member.email} (user #${userId})` : `User #${userId}`;
  }, [members]);

  const load = useCallback(async () => {
    if (!Number.isSafeInteger(workspaceId) || workspaceId <= 0) {
      setLoading(false);
      setError("A valid workspace identifier is required.");
      return;
    }
    setLoading(true);
    setError(null);
    setAccessFailure(null);
    setAuthorizationStatusError(null);
    setAuthorizationAccessFailure(null);
    setWorkspaceAuthorization(null);
    try {
      const authorizationRequest = api.getWorkspaceAuthorizationV2(workspaceId).then(
        (value) => ({ ok: true as const, value }),
        (caught: unknown) => ({ ok: false as const, error: caught }),
      );
      const [architectureResult, profileResult, assignmentResult, memberResult, authorizationResult] = await Promise.all([
        api.getWorkspaceRolesPermissionArchitectureV2(workspaceId),
        api.listWorkspaceAccessProfilesV2(workspaceId),
        api.listWorkspaceMemberAccessAssignmentsV2(workspaceId),
        api.listWorkspaceMembersV2(workspaceId),
        authorizationRequest,
      ]);
      setArchitecture(architectureResult);
      setProfiles(profileResult);
      setAssignments(assignmentResult);
      setMembers(memberResult);
      if (authorizationResult.ok) {
        setWorkspaceAuthorization(authorizationResult.value);
      } else {
        const authorizationFailure = resolveWorkspaceAccessError(authorizationResult.error);
        if (authorizationFailure) {
          setAuthorizationAccessFailure(authorizationFailure);
        } else {
          setAuthorizationStatusError(
            "TTL could not retrieve your current access status because of a network or service error. The status is unconfirmed; your existing assignments and permissions have not been changed. Retry the status check."
          );
        }
      }
      setSelectedProfileId((current) => {
        if (current && profileResult.some((item) => item.id === current)) return current;
        return profileResult[0]?.id ?? null;
      });
    } catch (caught) {
      const access = resolveWorkspaceAccessError(caught);
      setAccessFailure(access);
      setError(access ? null : getUserFacingWorkspaceError(caught, "Unable to load Roles & Permissions data."));
    } finally {
      setLoading(false);
    }
  }, [workspaceId]);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    if (profileName.trim() && !profileCode.trim()) setProfileCode(slugify(profileName));
  }, [profileName, profileCode]);

  const runMutation = useCallback(async (operation: () => Promise<unknown>, successMessage: string): Promise<boolean> => {
    setSaving(true);
    setError(null);
    setAccessFailure(null);
    setNotice(null);
    try {
      await operation();
      setNotice(successMessage);
      await load();
      return true;
    } catch (caught) {
      const access = resolveWorkspaceAccessError(caught);
      setAccessFailure(access);
      setError(access ? null : getUserFacingWorkspaceError(caught, "The requested change could not be completed."));
      return false;
    } finally {
      setSaving(false);
    }
  }, [load]);

  const decideElevatedGrant = async (
    grant: { id: number; domain: AdministrationV2DomainKey; action: string },
    decision: "approve" | "reject" | "revoke",
  ) => {
    const decisionLabel = decision === "approve" ? "approve" : decision === "reject" ? "reject" : "revoke";
    const reason = window.prompt(`Enter the reason to ${decisionLabel} ${formatDomain(grant.domain)} · ${formatDomain(grant.action)} (at least 10 characters):`);
    if (!reason || reason.trim().length < 10) return;
    const operation = decision === "approve"
      ? () => api.approveWorkspaceElevatedPermissionV2(workspaceId, grant.id, reason.trim())
      : decision === "reject"
        ? () => api.rejectWorkspaceElevatedPermissionV2(workspaceId, grant.id, reason.trim())
        : () => api.revokeWorkspaceElevatedPermissionV2(workspaceId, grant.id, reason.trim());
    const successMessage = decision === "approve"
      ? "Elevated permission approved. Its scope and workflow controls still apply."
      : decision === "reject"
        ? "Elevated permission request rejected. The decision reason was retained."
        : "Elevated permission revoked. The decision history was retained.";
    await runMutation(operation, successMessage);
  };

  const createProfile = async () => {
    const domainAccess = DOMAIN_KEYS.map((domain) => ({ domain, access_level: draftAccess[domain] }));
    let createdProfileId: number | null = null;
    const saved = await runMutation(
      async () => {
        const created = await api.createWorkspaceAccessProfileV2(workspaceId, {
          profile_code: profileCode,
          name: profileName,
          description: profileDescription || null,
          domain_access: domainAccess,
          change_reason: profileReason,
        });
        createdProfileId = created.id;
        return created;
      },
      "Custom profile created as a draft. Publish its first release before assigning it to members."
    );
    if (!saved) return;
    if (createdProfileId) setSelectedProfileId(createdProfileId);
    setShowCreate(false);
    setProfileName("");
    setProfileCode("");
    setProfileDescription("");
    setProfileReason("");
    setDraftAccess(EMPTY_ACCESS);
  };

  const beginCreateVersion = () => {
    if (!selectedProfile?.latest_version || selectedProfile.profile_type !== "custom" || selectedProfile.status !== "active") return;
    setVersionAccess({ ...selectedProfile.latest_version.domain_access });
    setVersionReason("");
    setShowVersion(true);
  };

  const saveProfileVersion = async () => {
    if (!selectedProfile) return;
    const domainAccess = DOMAIN_KEYS.map((domain) => ({ domain, access_level: versionAccess[domain] }));
    const saved = await runMutation(
      () => api.createWorkspaceAccessProfileVersionV2(workspaceId, selectedProfile.id, {
        domain_access: domainAccess,
        change_reason: versionReason,
      }),
      "A new Draft profile version was created. Existing member assignments were not changed."
    );
    if (saved) setShowVersion(false);
  };

  const publishVersion = async (version: AdministrationV2ProfileVersion) => {
    if (!selectedProfile) return;
    if (!window.confirm(`Publish ${selectedProfile.name} version ${version.version_number}? This makes the immutable snapshot available for new member assignments.`)) return;
    await runMutation(
      () => api.publishWorkspaceAccessProfileVersionV2(workspaceId, selectedProfile.id, version.id),
      `Version ${version.version_number} published. Existing assignments remain unchanged.`
    );
  };

  const retireVersion = async (version: AdministrationV2ProfileVersion) => {
    if (!selectedProfile) return;
    const reason = window.prompt("Enter the reason for retiring this version (at least 10 characters):");
    if (!reason) return;
    await runMutation(
      () => api.retireWorkspaceAccessProfileVersionV2(workspaceId, selectedProfile.id, version.id, reason),
      `Version ${version.version_number} retired. Existing assignments remain historically linked to it.`
    );
  };

  const archiveProfile = async () => {
    if (!selectedProfile || selectedProfile.profile_type !== "custom") return;
    const reason = window.prompt("Enter the reason for archiving this custom profile (at least 10 characters):");
    if (!reason) return;
    if (!window.confirm(`Archive ${selectedProfile.name}? Existing member assignments will not be changed, but new assignments will be blocked.`)) return;
    await runMutation(
      () => api.archiveWorkspaceAccessProfileV2(workspaceId, selectedProfile.id, reason),
      "Custom profile archived. Historical assignments remain retained."
    );
  };

  const beginAssign = (profile?: AdministrationV2AccessProfile, defaultUserId?: number) => {
    if (profile) setSelectedProfileId(profile.id);
    const target = profile ?? selectedProfile;
    const published = target?.versions.find((version) => version.status === "published");
    setAssignUserId(defaultUserId ? String(defaultUserId) : "");
    setAssignVersionId(published ? String(published.id) : "");
    setAssignReason("");
    setAssignOverrides(Object.fromEntries(DOMAIN_KEYS.map((domain) => [domain, "inherit"])) as Record<AdministrationV2DomainKey, AdministrationV2AccessLevel | "inherit">);
    setShowAssign(true);
  };

  const applyProfile = async () => {
    if (!assignUserId || !assignVersionId) {
      setError("Select an active member and a published profile version.");
      return;
    }
    const overrides = DOMAIN_KEYS
      .filter((domain) => assignOverrides[domain] !== "inherit")
      .map((domain) => ({ domain, access_level: assignOverrides[domain] as AdministrationV2AccessLevel }));
    const assigned = await runMutation(
      () => api.assignWorkspaceAccessProfileV2(workspaceId, Number(assignUserId), {
        profile_version_id: Number(assignVersionId),
        reason: assignReason,
        overrides,
        scopes: [{ scope_kind: "workspace" }],
      }),
      "Published profile applied as a new member assignment version. Review the resulting assignment matrix."
    );
    if (!assigned) return;
    setShowAssign(false);
  };

  const setDomainLevel = (domain: AdministrationV2DomainKey, level: AdministrationV2AccessLevel) => {
    setDraftAccess((current) => ({ ...current, [domain]: level }));
  };

  const setVersionDomainLevel = (domain: AdministrationV2DomainKey, level: AdministrationV2AccessLevel) => {
    setVersionAccess((current) => ({ ...current, [domain]: level }));
  };

  return (
    <div className="min-h-screen bg-slate-50">
      <Navbar />
      <main className="mx-auto max-w-7xl space-y-6 px-4 py-8 sm:px-6 lg:px-8">
        <header className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
          <div className="flex flex-wrap items-start justify-between gap-4">
            <div>
              <p className="text-xs font-semibold uppercase tracking-[0.18em] text-slate-500">TTL Administration ·</p>
              <h1 className="mt-2 text-3xl font-semibold tracking-tight text-slate-950">Roles &amp; Permissions</h1>
              <p className="mt-2 max-w-3xl text-sm text-slate-600">
                Govern the permission catalogue, immutable reusable access profiles and member access assignments. Member identity and lifecycle remain in Members.
              </p>
              {architecture?.commercial_role_model ? (
                <p className="mt-2 text-xs font-medium text-slate-500">Commercial role model: {humanizeToken(architecture.commercial_role_model)}</p>
              ) : null}

            </div>
            <div className="flex flex-wrap gap-2">
              <button onClick={() => void load()} disabled={loading || saving} className="rounded-lg border border-slate-300 px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50">Refresh</button>
              {canManageCustomRoles ? <button onClick={() => { setSection("profiles"); setShowCreate(true); }} disabled={saving} className="rounded-lg bg-slate-900 px-4 py-2 text-sm font-semibold text-white hover:bg-slate-700 disabled:opacity-50">Create custom profile</button> : null}
            </div>
          </div>
          <div className="mt-5 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-xs leading-5 text-amber-900">
            Access profiles are reusable base-access snapshots, not workspace ownership or membership transfers. Assignment does not grant Approve, Publish, Lock, Export or Administer; every protected request remains subject to Authorization, resource scope and canonical domain workflow controls.
          </div>
          {!loading ? (
            <section role="status" aria-live="polite" className="mt-3 rounded-xl border border-slate-200 bg-slate-50 px-4 py-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <p className="text-[10px] font-bold uppercase tracking-[0.14em] text-slate-500">Your current workspace access</p>
                  <h2 className="mt-1 text-sm font-semibold text-slate-950">Administration access: {administrationAccessLabel}</h2>
                </div>
                <span className={`rounded-full border px-3 py-1 text-[10px] font-bold uppercase tracking-[0.12em] ${administrationAccess === "operating" ? "border-emerald-200 bg-emerald-50 text-emerald-800" : administrationAccess === "read_only" ? "border-blue-200 bg-blue-50 text-blue-800" : authorizationAccessFailure ? "border-rose-200 bg-rose-50 text-rose-800" : authorizationStatusError ? "border-amber-200 bg-amber-50 text-amber-900" : "border-slate-200 bg-white text-slate-600"}`}>
                  {administrationAccess === "operating" ? "Operating access" : administrationAccess === "read_only" ? "Read-only access" : administrationAccess === "no_access" ? "No access" : authorizationAccessFailure ? "Access restricted" : authorizationStatusError ? "Status unavailable" : "Access not confirmed"}
                </span>
              </div>
              <div className="mt-3 grid gap-2 sm:grid-cols-2">
                <div className="rounded-lg border border-slate-200 bg-white px-3 py-2.5">
                  <div className="text-[10px] font-semibold uppercase tracking-[0.1em] text-slate-500">Profile and assignment management</div>
                  <div className="mt-1 text-sm font-semibold text-slate-900">{managementAvailability}</div>
                </div>
                <div className="rounded-lg border border-slate-200 bg-white px-3 py-2.5">
                  <div className="text-[10px] font-semibold uppercase tracking-[0.1em] text-slate-500">Elevated permission approvals</div>
                  <div className="mt-1 text-sm font-semibold text-slate-900">{approvalAvailability}</div>
                </div>
              </div>
              <p className="mt-3 text-xs leading-5 text-slate-600">
                {administrationAccess === "read_only"
                  ? "You can review this permission catalogue and existing assignments. Changes and elevated approvals are not available with your current access."
                  : administrationAccess === "operating"
                    ? "Your account has operating access to Administration. Profile management and elevated approvals are shown separately because they require the corresponding administrative authority."
                    : administrationAccess === "no_access"
                      ? "Your account does not currently have access to the Administration area. Contact the workspace administrator if you believe this is incorrect."
                      : authorizationAccessFailure
                        ? "The access-status request was explicitly restricted. Review the access details below; this does not change any existing assignment."
                        : authorizationStatusError
                          ? "The access-status service did not return a result. This is a technical status-lookup failure, not a change to your assigned access."
                          : "TTL could not confirm your current Administration access. Refresh this page or ask the workspace administrator to review your access."}
              </p>
            </section>
          ) : null}
          {authorizationAccessFailure ? (
            <div className="mt-3">
              <WorkspaceAccessNotice failure={authorizationAccessFailure} title="Administration access status is restricted" compact />
            </div>
          ) : null}
          {authorizationStatusError ? (
            <section role="alert" aria-live="assertive" className="mt-3 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-950">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div>
                  <p className="font-semibold">Access status temporarily unavailable</p>
                  <p className="mt-1 text-xs leading-5">{authorizationStatusError}</p>
                </div>
                <button onClick={() => void load()} disabled={loading || saving} className="rounded-lg border border-amber-300 bg-white px-3 py-2 text-xs font-semibold text-amber-900 hover:bg-amber-100 disabled:opacity-50">Retry status check</button>
              </div>
            </section>
          ) : null}
          <section aria-label="Current actor and role context" className="mt-3 rounded-xl border border-slate-200 bg-white px-4 py-4">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div>
                <p className="text-[10px] font-bold uppercase tracking-[0.14em] text-slate-500">Current actor and assignment context</p>
                {currentActorMembership ? (
                  <>
                    <h2 className="mt-1 text-sm font-semibold text-slate-950">{currentActorMembership.name}</h2>
                    <p className="mt-1 text-xs text-slate-600">{currentActorMembership.email}</p>
                    <p className="mt-1 text-xs text-slate-500">{[currentActorMembership.organizational_designation, currentActorMembership.department].filter(Boolean).join(" · ") || "No organizational designation supplied"}</p>
                  </>
                ) : authorizationAccessFailure ? (
                  <p className="mt-1 text-sm text-slate-700">Actor and role context are unconfirmed because the authorization-status request was explicitly restricted. No role or authority is inferred.</p>
                ) : authorizationStatusError ? (
                  <p className="mt-1 text-sm text-slate-700">Actor and role context are unconfirmed because the authorization-status lookup failed. This technical failure is not treated as an authorization denial.</p>
                ) : workspaceAuthorization ? (
                  <p className="mt-1 text-sm text-slate-700">The authenticated membership could not be matched to the workspace member directory. Actor and role context are not inferred.</p>
                ) : loading ? (
                  <p className="mt-1 text-sm text-slate-700">Loading the authenticated actor and access-profile context…</p>
                ) : (
                  <p className="mt-1 text-sm text-slate-700">The current actor context has not been confirmed. No role or authority is inferred.</p>
                )}
              </div>
              {currentActorMembership ? (
                <div className="grid min-w-[220px] gap-2 text-xs sm:grid-cols-2">
                  <div className="rounded-lg bg-slate-50 px-3 py-2"><span className="block text-[10px] uppercase tracking-wide text-slate-500">Membership</span><span className="mt-1 block font-semibold text-slate-900">{humanizeToken(currentActorMembership.membership_status)} · #{currentActorMembership.membership_id}</span></div>
                  <div className="rounded-lg bg-slate-50 px-3 py-2"><span className="block text-[10px] uppercase tracking-wide text-slate-500">Access profile</span><span className="mt-1 block font-semibold text-slate-900">{currentActorMembership.access.profile?.profile_name ?? (currentActorMembership.access.assignment_id ? "Profile metadata unavailable" : "No active assignment")}</span></div>
                  <div className="rounded-lg bg-slate-50 px-3 py-2 sm:col-span-2"><span className="block text-[10px] uppercase tracking-wide text-slate-500">Assignment provenance</span><span className="mt-1 block font-semibold text-slate-900">{currentActorMembership.access.assignment_id ? `Assignment #${currentActorMembership.access.assignment_id} · Version ${currentActorMembership.access.assignment_version ?? "unknown"}${currentActorMembership.access.profile?.version_number ? ` · Profile release ${currentActorMembership.access.profile.version_number}` : ""}` : "No active assignment returned"}</span></div>
                </div>
              ) : null}
            </div>
            {authorizationAccessFailure || authorizationStatusError ? <p className="mt-3 text-xs text-slate-500">The caller&apos;s effective authority is not treated as confirmed while its status request is restricted or unavailable.</p> : null}
          </section>
          <div className="mt-5 grid gap-3 sm:grid-cols-3">
            <Metric label="Permission domains" value={architecture?.domains.length ?? 9} />
            <Metric label="Access profiles" value={profiles.length} />
            <Metric label="Member assignments" value={assignments.length} />
          </div>
        </header>

        <nav aria-label="Administration workspace navigation" className="flex min-w-0 flex-wrap gap-1 rounded-xl border border-slate-200 bg-white p-2">
          <Link href={`/workspace/${workspaceId}/administration`} className="rounded-lg px-3 py-2 text-xs font-semibold text-slate-600 hover:bg-slate-100">Control Center</Link>
          <Link href={`/workspace/${workspaceId}/administration/participants`} className="rounded-lg px-3 py-2 text-xs font-semibold text-slate-600 hover:bg-slate-100">Participants</Link>
          <Link href={`/workspace/${workspaceId}/administration/evidence-requests`} className="rounded-lg px-3 py-2 text-xs font-semibold text-slate-600 hover:bg-slate-100">Evidence Requests</Link>
          <span aria-current="page" className="rounded-lg bg-slate-950 px-3 py-2 text-xs font-semibold text-white">Roles &amp; Permissions</span>
        </nav>

        <nav className="flex flex-wrap gap-2" aria-label="Roles and permissions sections">
          <SectionButton active={section === "architecture"} onClick={() => setSection("architecture")}>Permission Architecture</SectionButton>
          <SectionButton active={section === "profiles"} onClick={() => setSection("profiles")}>Role &amp; Access Profiles</SectionButton>
          <SectionButton active={section === "assignments"} onClick={() => setSection("assignments")}>Member Access Assignments</SectionButton>
        </nav>

        {accessFailure && <WorkspaceAccessNotice failure={accessFailure} title="Administration access is restricted" compact />}
        {error && <div role="alert" className="rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800">{error}</div>}
        {notice && <div role="status" className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-800">{notice}</div>}

        {loading ? (
          <div className="rounded-xl border border-slate-200 bg-white p-10 text-center text-sm text-slate-500">Loading Roles &amp; Permissions…</div>
        ) : (
          <>
            {section === "architecture" && <PermissionArchitecture architecture={architecture} />}
            {section === "profiles" && (
              <div className="space-y-6">
                <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
                  <div className="flex flex-wrap items-end justify-between gap-3">
                    <div>
                      <h2 className="text-xl font-semibold text-slate-950">Access profiles</h2>
                      <p className="mt-1 text-sm text-slate-500">TTL-maintained system templates and workspace-specific custom profiles.</p>
                    </div>
                    <div className="text-xs text-slate-500">{profiles.filter((profile) => profile.status === "active").length} active · {profiles.length} total profiles</div>
                  </div>
                  {profiles.length === 0 ? (
                    <div className="mt-4 rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900">
                      No profiles are registered yet. Run the system-profile seed preflight and postcheck to register the standard templates.
                    </div>
                  ) : (
                    <div className="mt-4 grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-3">
                      {profiles.map((profile) => (
                        <button
                          key={profile.id}
                          type="button"
                          onClick={() => setSelectedProfileId(profile.id)}
                          aria-pressed={selectedProfileId === profile.id}
                          className={`flex h-full min-w-0 flex-col rounded-xl border p-4 text-left transition ${selectedProfileId === profile.id ? "border-slate-900 bg-slate-50 shadow-sm ring-1 ring-slate-900/5" : "border-slate-200 bg-white hover:border-slate-400 hover:shadow-sm"}`}
                        >
                          <div className="flex w-full flex-wrap items-center justify-between gap-2">
                            <span className="font-semibold text-slate-900">{profile.name}</span>
                            <span className="flex flex-wrap gap-1.5">
                              <StatusPill value={profile.profile_type === "system" ? "TTL maintained" : "Custom"} />
                              <StatusPill value={profile.status} />
                            </span>
                          </div>
                          <p className="mt-2 flex-1 text-sm leading-5 text-slate-600">{cleanDisplayText(profile.description) || "No description supplied."}</p>
                          <div className="mt-4 flex flex-wrap gap-2 text-xs text-slate-500">
                            <span className="rounded-md bg-slate-100 px-2 py-1">{profile.versions.length} saved {profile.versions.length === 1 ? "version" : "versions"}</span>
                            <span className="rounded-md bg-slate-100 px-2 py-1">Current release · {humanizeToken(profile.latest_version?.status ?? "not seeded")}</span>
                          </div>
                        </button>
                      ))}
                    </div>
                  )}
                </section>

                <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
                  {selectedProfile ? (
                    <>
                      <div className="flex flex-wrap items-start justify-between gap-4 border-b border-slate-100 pb-4">
                        <div className="min-w-0">
                          <p className="text-xs font-semibold uppercase tracking-wider text-slate-500">Selected profile</p>
                          <h2 className="mt-1 text-2xl font-semibold tracking-tight text-slate-950">{selectedProfile.name}</h2>
                          <div className="mt-2 flex flex-wrap gap-2">
                            <StatusPill value={selectedProfile.profile_type === "system" ? "System template" : "Custom profile"} />
                            <StatusPill value={selectedProfile.status} />
                            <span className="rounded-full bg-slate-100 px-2.5 py-1 text-xs text-slate-600">{selectedProfile.versions.length} saved {selectedProfile.versions.length === 1 ? "version" : "versions"}</span>
                          </div>
                        </div>
                        <div className="flex flex-wrap gap-2">
                          {canManageCustomRoles && selectedProfile.profile_type === "custom" && selectedProfile.status === "active" ? (
                            <>
                              <button onClick={() => beginCreateVersion()} disabled={saving} className="rounded-lg border border-slate-300 px-3 py-2 text-sm font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50">Create version</button>
                              <button onClick={() => void archiveProfile()} disabled={saving} className="rounded-lg border border-slate-300 px-3 py-2 text-sm font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50">Archive profile</button>
                            </>
                          ) : null}
                          {canManageCustomRoles ? (
                            <button onClick={() => beginAssign(selectedProfile)} disabled={saving || selectedProfile.status !== "active" || !selectedProfile.versions.some((version) => version.status === "published")} className="rounded-lg bg-slate-900 px-4 py-2 text-sm font-semibold text-white hover:bg-slate-700 disabled:opacity-40">Assign to member</button>
                          ) : null}
                        </div>
                      </div>

                      <p className="mt-4 text-sm leading-6 text-slate-600">{cleanDisplayText(selectedProfile.description) || "No description supplied."}</p>

                      <div className="mt-6">
                        <div className="flex flex-wrap items-end justify-between gap-2">
                          <div>
                            <h3 className="text-lg font-semibold text-slate-900">Version history</h3>
                            <p className="mt-1 text-xs text-slate-500">Each release is an immutable snapshot. Existing member assignments do not change when a new release is created.</p>
                          </div>
                          <span className="text-xs text-slate-500">{selectedProfile.versions.length} retained {selectedProfile.versions.length === 1 ? "version" : "versions"}</span>
                        </div>
                        <div className={`mt-4 grid grid-cols-1 gap-4 ${
                          selectedProfile.versions.length > 2
                            ? "lg:grid-cols-2 2xl:grid-cols-3"
                            : selectedProfile.versions.length === 2
                              ? "lg:grid-cols-2"
                              : ""
                        }`}>
                          {selectedProfile.versions.map((version) => (
                            <article key={version.id} className="min-w-0 rounded-xl border border-slate-200 bg-white p-4">
                              <div className="flex flex-wrap items-center justify-between gap-2">
                                <div className="font-semibold text-slate-900">Version {version.version_number}</div>
                                <StatusPill value={version.status} />
                              </div>
                              <p className="mt-2 text-xs text-slate-500">Created {formatDate(version.created_at, workspaceTimezone, workspaceLocale, workspaceDateFormat)} · {version.domain_grant_count}/9 domain entries</p>
                              {version.change_reason ? (
                                <>
                                  <p className="mt-3 break-words text-sm leading-5 text-slate-600">{displayVersionReason(version.change_reason)}</p>
                                  {hasTechnicalSeedMetadata(version.change_reason) ? (
                                    <details className="mt-3 rounded-lg bg-slate-50 px-3 py-2">
                                      <summary className="cursor-pointer text-xs font-medium text-slate-600">Technical seed provenance</summary>
                                      <pre className="mt-2 whitespace-pre-wrap break-words font-mono text-[10px] leading-4 text-slate-500">{version.change_reason}</pre>
                                    </details>
                                  ) : null}
                                </>
                              ) : <p className="mt-3 text-sm text-slate-500">No change reason supplied.</p>}
                              <div className="mt-4 grid grid-cols-2 gap-2 sm:grid-cols-3 xl:grid-cols-4">
                                {DOMAIN_KEYS.map((domain) => (
                                  <div key={domain} className="min-w-0 rounded-lg bg-slate-50 px-3 py-2">
                                    <div className="text-[10px] font-medium uppercase tracking-wide text-slate-500">{formatDomain(domain)}</div>
                                    <div className="mt-1 text-xs font-semibold text-slate-800">{ACCESS_LABELS[version.domain_access[domain] ?? "no_access"]}</div>
                                  </div>
                                ))}
                              </div>
                              {canManageCustomRoles && selectedProfile.profile_type === "custom" && selectedProfile.status === "active" ? (
                                <div className="mt-4 flex flex-wrap gap-2 border-t border-slate-100 pt-3">
                                  {version.status === "draft" ? <button onClick={() => void publishVersion(version)} disabled={saving || version.domain_grant_count !== 9} className="rounded-md bg-emerald-700 px-3 py-1.5 text-xs font-semibold text-white hover:bg-emerald-800 disabled:opacity-40">Publish version</button> : null}
                                  {version.status === "published" ? <button onClick={() => void retireVersion(version)} disabled={saving} className="rounded-md border border-slate-300 px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50">Retire for new assignments</button> : null}
                                </div>
                              ) : null}
                              {version.content_hash ? (
                                <details className="mt-3 rounded-lg bg-slate-50 px-3 py-2">
                                  <summary className="cursor-pointer text-xs font-medium text-slate-600">Integrity fingerprint</summary>
                                  <p className="mt-2 break-all font-mono text-[10px] leading-4 text-slate-500">SHA-256 · {version.content_hash}</p>
                                </details>
                              ) : null}
                            </article>
                          ))}
                          {selectedProfile.versions.length === 0 ? <p className="rounded-lg bg-slate-50 p-4 text-sm text-slate-500">No profile versions found.</p> : null}
                        </div>
                      </div>
                    </>
                  ) : (
                    <div className="py-10 text-center">
                      <h3 className="text-base font-semibold text-slate-900">Select a profile</h3>
                      <p className="mt-1 text-sm text-slate-500">Choose a profile above to inspect its saved versions and nine-domain access matrix.</p>
                    </div>
                  )}
                </section>
              </div>
            )}

            {section === "assignments" && (
              <section className="space-y-4">
                <div className="flex flex-wrap items-end justify-between gap-3 rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
                  <div>
                    <h2 className="text-xl font-semibold text-slate-950">Member access assignments</h2>
                    <p className="mt-1 max-w-3xl text-sm text-slate-500">Review each member&apos;s assigned profile, nine-domain access, separately governed elevated actions and retained assignment history.</p>
                    <p className="mt-2 text-xs text-slate-500">{assignments.length} workspace members · {assignments.filter((item) => item.assignment_status === "active").length} active assignments</p>
                  </div>
                  {canManageCustomRoles ? (
                    <button onClick={() => { setSection("profiles"); beginAssign(); }} disabled={!profiles.some((profile) => profile.status === "active" && profile.versions.some((version) => version.status === "published"))} className="rounded-lg bg-slate-900 px-4 py-2 text-sm font-semibold text-white hover:bg-slate-700 disabled:opacity-40">Assign profile</button>
                  ) : null}
                </div>

                {assignments.map((item) => {
                  const permissionGroups = DOMAIN_KEYS
                    .map((domain) => ({
                      domain,
                      grants: item.elevated_permissions.filter((grant) => grant.domain === domain),
                    }))
                    .filter((group) => group.grants.length > 0);
                  const activeGrantCount = item.elevated_permissions.filter((grant) => grant.status === "active").length;
                  return (
                    <article key={item.membership_id} className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm">
                      <header className="flex flex-wrap items-start justify-between gap-4 border-b border-slate-100 p-5">
                        <div className="flex min-w-0 items-start gap-3">
                          <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-slate-100 text-sm font-semibold text-slate-700">{(item.name || item.email || "M").trim().slice(0, 1).toUpperCase()}</div>
                          <div className="min-w-0">
                            <div className="flex flex-wrap items-center gap-2">
                              <h3 className="font-semibold text-slate-950">{item.name || "Unnamed member"}</h3>
                              <StatusPill value={item.membership_status} />
                            </div>
                            <p className="mt-0.5 break-all text-xs text-slate-500">{item.email}</p>
                            <p className="mt-1 text-xs text-slate-500">{item.organizational_designation || item.department || "No designation provided"}</p>
                          </div>
                        </div>
                        <div className="flex min-w-0 flex-wrap items-center gap-2">
                          {item.profile ? (
                            <div className="rounded-lg bg-slate-50 px-3 py-2">
                              <div className="text-xs font-medium text-slate-900">{item.profile.profile_name}</div>
                              <div className="mt-0.5 text-[11px] text-slate-500">Profile version {item.profile.version_number}</div>
                            </div>
                          ) : (
                            <div className="rounded-lg bg-slate-50 px-3 py-2 text-xs text-slate-600">Manual / unassigned</div>
                          )}
                          <div className="rounded-lg bg-slate-50 px-3 py-2">
                            <div className="text-xs font-medium text-slate-900">{humanizeToken(item.assignment_status || "No assignment")}</div>
                            <div className="mt-0.5 text-[11px] text-slate-500">{item.assignment_version ? `Assignment version ${item.assignment_version}` : "No active version"} · {humanizeToken(item.assignment_source || "—")}</div>
                          </div>
                          {canManageCustomRoles && item.membership_status === "active" ? (
                            <button onClick={() => { setAssignUserId(String(item.user_id)); setSection("profiles"); beginAssign(undefined, item.user_id); }} className="rounded-lg border border-slate-300 px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50">Change profile</button>
                          ) : null}
                        </div>
                      </header>

                      <div className="grid gap-5 p-5 xl:grid-cols-2">
                        <section className="min-w-0">
                          <div className="mb-3 flex items-center justify-between gap-2">
                            <div>
                              <h4 className="text-sm font-semibold text-slate-900">Domain access</h4>
                              <p className="mt-0.5 text-xs text-slate-500">Base access and scope by domain</p>
                            </div>
                            <span className="text-xs text-slate-500">9 domains</span>
                          </div>
                          <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 2xl:grid-cols-3">
                            {DOMAIN_KEYS.map((domain) => {
                              const grants = item.domain_grants.filter((grant) => grant.domain === domain && grant.status === "active");
                              const scopeLabels = grants.map((grant) => formatScopeLabel(grant.scope));
                              return (
                                <div key={domain} className="min-w-0 rounded-xl border border-slate-200 bg-slate-50/70 px-3 py-2.5">
                                  <div className="flex flex-wrap items-center justify-between gap-2">
                                    <span className="text-xs font-medium text-slate-600">{formatDomain(domain)}</span>
                                    <span className="text-xs font-semibold text-slate-900">{ACCESS_LABELS[item.domain_access[domain] ?? "no_access"]}</span>
                                  </div>
                                  <p className="mt-1 break-words text-[11px] leading-4 text-slate-500">{scopeLabels.length ? [...new Set(scopeLabels)].join(" · ") : "No active grant"}</p>
                                </div>
                              );
                            })}
                          </div>
                        </section>

                        <section className="min-w-0">
                          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                            <div>
                              <h4 className="text-sm font-semibold text-slate-900">Elevated permissions</h4>
                              <p className="mt-0.5 text-xs text-slate-500">Separate domain/action grants; not inherited from the profile</p>
                            </div>
                            <span className="rounded-full bg-slate-100 px-2.5 py-1 text-xs font-medium text-slate-600">{activeGrantCount} active</span>
                          </div>
                          {permissionGroups.length ? (
                            <div className="grid grid-cols-1 gap-2 2xl:grid-cols-2">
                              {permissionGroups.map((group) => (
                                <div key={group.domain} className="min-w-0 rounded-xl border border-slate-200 p-3">
                                  <div className="mb-2 flex items-center justify-between gap-2">
                                    <h5 className="text-xs font-semibold text-slate-800">{formatDomain(group.domain)}</h5>
                                    <span className="text-[11px] text-slate-500">{group.grants.length} {group.grants.length === 1 ? "action" : "actions"}</span>
                                  </div>
                                  <div className="space-y-2">
                                    {group.grants.map((grant) => {
                                      const isFounderBootstrap = Boolean(grant.decision_reason?.startsWith("founder_bootstrap_v1:"));
                                      return (
                                        <details key={grant.id} className="group rounded-lg bg-slate-50 px-3 py-2">
                                          <summary className="flex cursor-pointer list-none flex-wrap items-center justify-between gap-2 text-xs">
                                            <span className="font-semibold text-slate-800">{humanizeToken(grant.action)}</span>
                                            <span className="flex items-center gap-2">
                                              <StatusPill value={grant.status} />
                                              <span className="text-slate-400 transition group-open:rotate-180">⌄</span>
                                            </span>
                                          </summary>
                                          <div className="mt-3 space-y-2 border-t border-slate-200 pt-2 text-xs">
                                            <div className="flex flex-wrap gap-x-4 gap-y-1 text-slate-500">
                                              <span>Scope: {formatScopeLabel(grant.scope)}</span>
                                              <span>Requested by {actorLabel(grant.requested_by_user_id)}</span>
                                              {grant.approved_by_user_id ? <span>Approved by {actorLabel(grant.approved_by_user_id)}</span> : null}
                                              {grant.granted_by_user_id ? <span>Granted by {actorLabel(grant.granted_by_user_id)}</span> : null}
                                              {grant.decided_by_user_id ? <span>Decision recorded by {actorLabel(grant.decided_by_user_id)}</span> : null}
                                            </div>
                                            {grant.reason ? <p className="break-words leading-5 text-slate-700">Reason: {cleanDisplayText(grant.reason)}</p> : null}
                                            {grant.revocation_reason ? <p className="break-words text-slate-600">Revocation reason: {cleanDisplayText(grant.revocation_reason)}</p> : null}
                                            {isFounderBootstrap && !grant.approved_by_user_id ? <p className="text-slate-500">Provisioned through the one-time founder bootstrap; ordinary requests remain subject to independent approval.</p> : null}
                                            {grant.decision_reason ? (
                                              <details className="rounded-md border border-slate-200 bg-white px-2.5 py-2">
                                                <summary className="cursor-pointer font-medium text-slate-600">Decision provenance</summary>
                                                <p className="mt-2 break-all font-mono text-[10px] leading-4 text-slate-500">{grant.decision_reason}</p>
                                              </details>
                                            ) : null}
                                            {canApproveElevated && item.membership_status === "active" && grant.status === "pending_approval" ? (
                                              <div className="flex flex-wrap gap-2 pt-1">
                                                <button type="button" disabled={saving} onClick={() => void decideElevatedGrant(grant, "approve")} className="rounded-md border border-emerald-300 px-2.5 py-1.5 font-semibold text-emerald-800 hover:bg-emerald-50 disabled:opacity-50">Approve</button>
                                                <button type="button" disabled={saving} onClick={() => void decideElevatedGrant(grant, "reject")} className="rounded-md border border-rose-300 px-2.5 py-1.5 font-semibold text-rose-800 hover:bg-rose-50 disabled:opacity-50">Reject</button>
                                              </div>
                                            ) : null}
                                            {canManageCustomRoles && item.membership_status === "active" && grant.status === "active" ? (
                                              <button type="button" disabled={saving} onClick={() => void decideElevatedGrant(grant, "revoke")} className="rounded-md border border-rose-300 px-2.5 py-1.5 font-semibold text-rose-800 hover:bg-rose-50 disabled:opacity-50">Revoke grant</button>
                                            ) : null}
                                          </div>
                                        </details>
                                      );
                                    })}
                                  </div>
                                </div>
                              ))}
                            </div>
                          ) : (
                            <div className="rounded-xl border border-dashed border-slate-300 bg-slate-50 px-4 py-6 text-center text-sm text-slate-500">No elevated permissions assigned.</div>
                          )}
                        </section>
                      </div>

                      <details className="border-t border-slate-100 px-5 py-4">
                        <summary className="flex cursor-pointer list-none flex-wrap items-center justify-between gap-2 text-sm font-semibold text-slate-700">
                          <span>Assignment history</span>
                          <span className="text-xs font-normal text-slate-500">{item.assignment_history.length} retained {item.assignment_history.length === 1 ? "version" : "versions"}</span>
                        </summary>
                        <div className="mt-4 grid grid-cols-1 gap-3 lg:grid-cols-2 2xl:grid-cols-3">
                          {item.assignment_history.map((entry) => (
                            <div key={entry.assignment_id} className="min-w-0 rounded-xl border border-slate-200 p-3">
                              <div className="flex flex-wrap items-center justify-between gap-2">
                                <span className="font-semibold text-slate-900">Assignment version {entry.assignment_version}</span>
                                <StatusPill value={entry.assignment_status} />
                              </div>
                              <p className="mt-1 text-xs text-slate-600">{entry.profile ? `${entry.profile.profile_name} · Profile version ${entry.profile.version_number}` : "Manual / unprofiled assignment"}</p>
                              <p className="mt-2 break-words text-xs leading-5 text-slate-500">Created {formatDate(entry.created_at, workspaceTimezone, workspaceLocale, workspaceDateFormat)} · Created by {actorLabel(entry.created_by_user_id)}{entry.approved_by_user_id ? ` · Approved by ${actorLabel(entry.approved_by_user_id)}` : ""}</p>
                              {entry.reason ? <p className="mt-2 break-words text-xs leading-5 text-slate-600">{cleanDisplayText(entry.reason)}</p> : null}
                              <div className="mt-3 grid grid-cols-1 gap-1.5 sm:grid-cols-2">
                                {DOMAIN_KEYS.map((domain) => (
                                  <div key={domain} className="flex items-center justify-between gap-2 rounded-md bg-slate-50 px-2.5 py-1.5 text-xs">
                                    <span className="text-slate-500">{formatDomain(domain)}</span>
                                    <span className="font-semibold text-slate-800">{ACCESS_LABELS[entry.domain_access[domain] ?? "no_access"]}</span>
                                  </div>
                                ))}
                              </div>
                            </div>
                          ))}
                          {item.assignment_history.length === 0 ? <p className="text-sm text-slate-500">No retained assignment records.</p> : null}
                        </div>
                      </details>
                    </article>
                  );
                })}

                {assignments.length === 0 ? <div className="rounded-xl border border-slate-200 bg-white px-6 py-12 text-center text-sm text-slate-500">No member access assignments found.</div> : null}
                <div className="rounded-xl border border-slate-200 bg-slate-50 px-4 py-3 text-xs leading-5 text-slate-600">Enforcement boundary: this view shows persisted assignment configuration and retained versions, not a standalone authorization verdict. The existing Authorization policy bridge still governs protected operations; profile, domain and elevated-assignment state do not override plan entitlements, resource scope, canonical domain workflows or mandatory review controls. Detailed audit-event history remains part of the security acceptance stage.</div>
              </section>
            )}
          </>
        )}
      </main>

      {showCreate && canManageCustomRoles && (
        <Modal title="Create custom access profile" onClose={() => setShowCreate(false)}>
          <div className="space-y-4">
            <div className="grid gap-3 sm:grid-cols-2">
              <Field label="Profile name"><input value={profileName} onChange={(event) => { setProfileName(event.target.value); setProfileCode(slugify(event.target.value)); }} className="form-input" placeholder="e.g. Fund Operations" /></Field>
              <Field label="Profile reference">
                <input value={profileCode ? humanizeToken(profileCode) : ""} onChange={(event) => setProfileCode(slugify(event.target.value))} className="form-input" placeholder="e.g. Fund Operations" />
                <span className="mt-1 block text-[11px] leading-4 text-slate-500">Enter a readable name. The system normalizes it for storage.</span>
              </Field>
            </div>
            <Field label="Purpose / description"><textarea value={profileDescription} onChange={(event) => setProfileDescription(event.target.value)} rows={2} className="form-input" placeholder="Describe the intended responsibilities and boundaries." /></Field>
            <div>
              <h3 className="text-sm font-semibold text-slate-900">Nine-domain base access</h3>
              <p className="mt-1 text-xs text-slate-500">All domains start at No Access. Elevated permissions are never embedded in a profile.</p>
              <div className="mt-3 grid gap-2 sm:grid-cols-2">
                {DOMAIN_KEYS.map((domain) => (
                  <Field key={domain} label={formatDomain(domain)}>
                    <select value={draftAccess[domain]} onChange={(event) => setDomainLevel(domain, event.target.value as AdministrationV2AccessLevel)} className="form-input">
                      {ACCESS_LEVELS.map((level) => <option key={level} value={level}>{ACCESS_LABELS[level]}</option>)}
                    </select>
                  </Field>
                ))}
              </div>
            </div>
            <Field label="Change reason"><textarea value={profileReason} onChange={(event) => setProfileReason(event.target.value)} rows={2} className="form-input" placeholder="At least 10 characters; explain why the profile is needed." /></Field>
            <div className="flex justify-end gap-2 border-t border-slate-200 pt-4">
              <button onClick={() => setShowCreate(false)} className="rounded-lg border border-slate-300 px-4 py-2 text-sm font-semibold">Cancel</button>
              <button onClick={() => void createProfile()} disabled={saving || profileName.trim().length < 3 || profileCode.length < 3 || profileReason.trim().length < 10} className="rounded-lg bg-slate-900 px-4 py-2 text-sm font-semibold text-white disabled:opacity-40">{saving ? "Saving…" : "Save Draft Profile"}</button>
            </div>
          </div>
        </Modal>
      )}

      {showVersion && canManageCustomRoles && selectedProfile && (
        <Modal title={`Create a new ${selectedProfile.name} version`} onClose={() => setShowVersion(false)}>
          <div className="space-y-4">
            <div className="rounded-lg border border-blue-200 bg-blue-50 p-3 text-xs text-blue-900">
              This creates a new immutable Draft snapshot. Existing members remain linked to their previously assigned profile version until an authorized administrator explicitly assigns a published version.
            </div>
            <div>
              <h3 className="text-sm font-semibold text-slate-900">Nine-domain base access</h3>
              <p className="mt-1 text-xs text-slate-500">The prior version is preloaded. Change only the domains that should differ; omitted permissions remain No Access.</p>
              <div className="mt-3 grid gap-2 sm:grid-cols-2">
                {DOMAIN_KEYS.map((domain) => (
                  <Field key={domain} label={formatDomain(domain)}>
                    <select value={versionAccess[domain]} onChange={(event) => setVersionDomainLevel(domain, event.target.value as AdministrationV2AccessLevel)} className="form-input">
                      {ACCESS_LEVELS.map((level) => <option key={level} value={level}>{ACCESS_LABELS[level]}</option>)}
                    </select>
                  </Field>
                ))}
              </div>
            </div>
            <Field label="Change reason"><textarea value={versionReason} onChange={(event) => setVersionReason(event.target.value)} rows={2} className="form-input" placeholder="At least 10 characters; describe the permission changes and rationale." /></Field>
            <div className="flex justify-end gap-2 border-t border-slate-200 pt-4">
              <button onClick={() => setShowVersion(false)} className="rounded-lg border border-slate-300 px-4 py-2 text-sm font-semibold">Cancel</button>
              <button onClick={() => void saveProfileVersion()} disabled={saving || versionReason.trim().length < 10} className="rounded-lg bg-slate-900 px-4 py-2 text-sm font-semibold text-white disabled:opacity-40">{saving ? "Saving…" : "Save Draft Version"}</button>
            </div>
          </div>
        </Modal>
      )}

      {showAssign && (
        <Modal title="Assign published profile to member" onClose={() => setShowAssign(false)}>
          <div className="space-y-4">
            <div className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs text-amber-900">
              Applying a profile creates a new versioned member assignment and retires the prior assignment. Existing elevated grants attached to the prior assignment are revoked; elevated permissions are not inherited and must be requested and governed separately in Members.
            </div>
            <Field label="Active workspace member">
              <select value={assignUserId} onChange={(event) => setAssignUserId(event.target.value)} className="form-input">
                <option value="">Select member</option>
                {activeMembers.map((member) => <option key={member.user_id} value={member.user_id}>{member.name} · {member.email}</option>)}
              </select>
            </Field>
            <Field label="Published profile version">
              <select value={assignVersionId} onChange={(event) => setAssignVersionId(event.target.value)} className="form-input">
                <option value="">Select published version</option>
                {profiles.filter((profile) => profile.status === "active").flatMap((profile) => profile.versions.filter((version) => version.status === "published").map((version) => <option key={`${profile.id}-${version.id}`} value={version.id}>{profile.name} · Version {version.version_number}</option>))}
              </select>
            </Field>
            <div>
              <h3 className="text-sm font-semibold text-slate-900">Optional member-specific overrides</h3>
              <p className="mt-1 text-xs text-slate-500">Overrides affect only this assignment and are stored as explicit override grants.</p>
              <div className="mt-2 grid gap-2 sm:grid-cols-2">
                {DOMAIN_KEYS.map((domain) => (
                  <Field key={domain} label={formatDomain(domain)}>
                    <select value={assignOverrides[domain]} onChange={(event) => setAssignOverrides((current) => ({ ...current, [domain]: event.target.value as AdministrationV2AccessLevel | "inherit" }))} className="form-input">
                      <option value="inherit">Use profile level</option>
                      {ACCESS_LEVELS.map((level) => <option key={level} value={level}>{ACCESS_LABELS[level]}</option>)}
                    </select>
                  </Field>
                ))}
              </div>
            </div>
            <Field label="Assignment reason"><textarea value={assignReason} onChange={(event) => setAssignReason(event.target.value)} rows={2} className="form-input" placeholder="At least 10 characters." /></Field>
            <div className="flex justify-end gap-2 border-t border-slate-200 pt-4">
              <button onClick={() => setShowAssign(false)} className="rounded-lg border border-slate-300 px-4 py-2 text-sm font-semibold">Cancel</button>
              <button onClick={() => void applyProfile()} disabled={saving || !assignUserId || !assignVersionId || assignReason.trim().length < 10} className="rounded-lg bg-slate-900 px-4 py-2 text-sm font-semibold text-white disabled:opacity-40">{saving ? "Applying…" : "Apply profile"}</button>
            </div>
          </div>
        </Modal>
      )}

      <style jsx>{`
        .form-input { display:block; width:100%; border:1px solid #cbd5e1; border-radius:0.5rem; padding:0.55rem 0.7rem; background:#fff; color:#0f172a; font-size:0.875rem; }
        .form-input:focus { outline:2px solid transparent; border-color:#334155; box-shadow:0 0 0 2px #cbd5e1; }
      `}</style>
    </div>
  );
}

function Metric({ label, value }: { label: string; value: string | number }) {
  return <div className="rounded-xl border border-slate-200 bg-slate-50 px-4 py-3"><div className="text-xs text-slate-500">{label}</div><div className="mt-1 text-2xl font-semibold text-slate-900">{value}</div></div>;
}

function SectionButton({ active, onClick, children }: { active: boolean; onClick: () => void; children: ReactNode }) {
  return <button onClick={onClick} className={`rounded-lg px-4 py-2 text-sm font-semibold ${active ? "bg-slate-900 text-white" : "border border-slate-300 bg-white text-slate-700 hover:bg-slate-50"}`}>{children}</button>;
}

function StatusPill({ value }: { value?: string | null }) {
  return <span className={`inline-flex rounded-full px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide ${statusClass(value)}`}>{humanizeToken(value || "unknown")}</span>;
}

function Field({ label, children }: { label: string; children: ReactNode }) {
  return <label className="block text-sm"><span className="mb-1 block text-xs font-medium text-slate-600">{label}</span>{children}</label>;
}

function Modal({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  return <div role="presentation" className="fixed inset-0 z-50 flex items-center justify-center overflow-y-auto bg-slate-950/50 p-4" onMouseDown={(event) => { if (event.target === event.currentTarget) onClose(); }}>
    <div role="dialog" aria-modal="true" aria-label={title} className="my-8 max-h-[90vh] w-full max-w-3xl overflow-y-auto rounded-2xl bg-white p-5 shadow-2xl">
      <div className="mb-5 flex items-center justify-between gap-3"><h2 className="text-xl font-semibold text-slate-950">{title}</h2><button onClick={onClose} aria-label="Close dialog" className="rounded-md px-2 py-1 text-slate-500 hover:bg-slate-100">✕</button></div>
      {children}
    </div>
  </div>;
}

function PermissionArchitecture({ architecture }: { architecture: AdministrationV2PermissionArchitecture | null }) {
  if (!architecture) return <div className="rounded-xl border bg-white p-6 text-sm text-slate-500">Permission architecture is unavailable.</div>;
  return <div className="space-y-6">
    <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
      <h2 className="text-xl font-semibold text-slate-950">Domain permission architecture</h2>
      <p className="mt-1 text-sm text-slate-500">Base levels are No Access, Read-only and Operating. Operating actions remain bounded by each domain&apos;s canonical workflow.</p>
      <div className="mt-4 space-y-3">
        {architecture.domains.map((domain) => <div key={domain.key} className="rounded-lg border border-slate-200 p-4">
          <div className="flex flex-wrap items-center justify-between gap-2"><h3 className="font-semibold text-slate-900">{domain.label}</h3><span className="text-xs text-slate-500">{formatDomain(domain.key)}</span></div>
          <p className="mt-1 text-sm text-slate-600">{domain.description}</p>
          <div className="mt-3 grid gap-2 md:grid-cols-3">
            {domain.base_levels.map((level) => <div key={level.key} className="rounded-md bg-slate-50 p-3"><div className="text-xs font-semibold text-slate-800">{level.label}</div><div className="mt-1 text-xs text-slate-600">{level.meaning}</div></div>)}
          </div>
          <div className="mt-3 grid gap-2 md:grid-cols-2">
            <div><div className="text-xs font-semibold uppercase tracking-wide text-slate-500">Operating action examples</div><div className="mt-1 text-sm text-slate-700">{domain.operating_actions.length ? domain.operating_actions.map(formatDomain).join(", ") : "No generalized Operating action is defined in this release."}</div></div>
            <div><div className="text-xs font-semibold uppercase tracking-wide text-slate-500">Canonical boundary</div><div className="mt-1 text-sm text-slate-700">{domain.boundary}</div></div>
          </div>
        </div>)}
      </div>
    </section>
    <div className="grid gap-6 lg:grid-cols-2">
      <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
        <h2 className="text-lg font-semibold text-slate-950">Permission action vocabulary</h2>
        <div className="mt-3 space-y-2">{architecture.actions.map((action) => <div key={action.key} className="flex items-start justify-between gap-3 border-b border-slate-100 pb-2 last:border-0"><div><div className="text-sm font-semibold text-slate-800">{action.label}</div><p className="mt-0.5 text-xs text-slate-600">{action.description}</p></div><StatusPill value={action.class} /></div>)}</div>
      </section>
      <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
        <h2 className="text-lg font-semibold text-slate-950">Elevated permission rules</h2>
        <p className="mt-1 text-sm text-slate-500">These actions are separately granted and are never included in a profile version.</p>
        <div className="mt-3 space-y-3">{architecture.elevated_permissions.map((item) => <div key={item.key} className="border-b border-slate-100 pb-3 last:border-0"><div className="flex items-center justify-between gap-2"><span className="text-sm font-semibold text-slate-800">{item.label}</span><StatusPill value="separate grant" /></div><p className="mt-1 text-xs text-slate-600">{item.description}</p></div>)}</div>
      </section>
    </div>
    <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
      <h2 className="text-lg font-semibold text-slate-950">Governance principles</h2>
      <ul className="mt-3 grid gap-2 md:grid-cols-2">{architecture.principles.map((principle) => <li key={principle} className="rounded-lg bg-slate-50 px-3 py-2 text-sm text-slate-700">{principle}</li>)}</ul>
    </section>
  </div>;
}


export default function WorkspaceRolesV2Page() {
  return (
    <EntitlementPageGate
      entitlementKey="feature.administration.page.roles_permissions.access"
      featureLabel="Roles & Permissions"
    >
      <WorkspaceRolesV2PageContent />
    </EntitlementPageGate>
  );
}
