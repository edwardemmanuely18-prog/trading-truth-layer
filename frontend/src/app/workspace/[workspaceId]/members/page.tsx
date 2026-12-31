"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import type { FormEvent } from "react";
import { useParams } from "next/navigation";
import Navbar from "../../../../components/Navbar";
import WorkspaceRequestFailureNotice from "../../../../components/WorkspaceRequestFailureNotice";
import EntitlementPageGate from "../../../../components/entitlement/EntitlementPageGate";
import { useWorkspacePageAccessV2 } from "../../../../hooks/useWorkspaceEntitlementsV2";
import { isPageAccessGranted } from "../../../../lib/billing-v2-contracts";
import { useAuth } from "../../../../components/AuthProvider";
import { useWorkspaceTime } from "../../../../components/WorkspaceTimeProvider";
import { formatWorkspaceDateTime } from "../../../../lib/workspace-time";
import {
  api,
  type AdministrationV2AccessLevel,
  type AdministrationV2AccessProfile,
  type AdministrationV2DomainKey,
  type AdministrationV2ElevatedAction,
  type AdministrationV2EffectiveAuthorization,
  type AdministrationV2MembershipStatus,
  type AdministrationV2ScopeKind,
  type WorkspaceInviteV2,
  type WorkspaceMemberV2,
} from "../../../../lib/api";
import { TTL_DOMAINS } from "../../../../components/administration-access-v2/shared/domainCatalog";
import { DOMAIN_ACCESS_LEVEL_LABELS } from "../../../../components/administration-access-v2/shared/accessLevels";
import { ELEVATED_PERMISSION_LABELS, ELEVATED_PERMISSION_DOMAIN_ACTIONS, getElevatedPermissionLabel } from "../../../../components/administration-access-v2/shared/elevatedPermissions";

const SCOPE_KINDS: AdministrationV2ScopeKind[] = [
  "workspace", "institution", "fund", "strategy", "account", "claim", "investigation", "record",
];

const ELEVATED_DOMAINS = Object.keys(ELEVATED_PERMISSION_DOMAIN_ACTIONS) as AdministrationV2DomainKey[];
type MemberElevatedDomain = Exclude<AdministrationV2DomainKey, "iis">;
const MEMBER_ELEVATED_DOMAINS = ELEVATED_DOMAINS.filter(
  (domain): domain is MemberElevatedDomain => domain !== "iis",
);

function statusClass(status: string) {
  switch (status) {
    case "active":
    case "accepted":
    case "invitation_sent":
      return "border-emerald-200 bg-emerald-50 text-emerald-800";
    case "suspended":
    case "pending_invitation":
    case "pending_approval":
      return "border-amber-200 bg-amber-50 text-amber-800";
    case "revoked":
    case "expired":
    case "rejected":
      return "border-rose-200 bg-rose-50 text-rose-800";
    default:
      return "border-slate-200 bg-slate-50 text-slate-700";
  }
}

function StatusPill({ value }: { value: string }) {
  return (
    <span className={`inline-flex rounded-full border px-2.5 py-1 text-xs font-medium ${statusClass(value)}`}>
      {value.replace(/_/g, " ")}
    </span>
  );
}

function formatDate(value: string | null | undefined, timezone: string, locale: string, dateFormat: string) {
  if (!value) return "—";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "—" : formatWorkspaceDateTime(date, timezone, { dateStyle: "medium", timeStyle: "short" }, locale, dateFormat);
}

function humanizeGovernanceValue(value: unknown) {
  return String(value ?? "")
    .replace(/[_-]+/g, " ")
    .replace(/\s+/g, " ")
    .trim()
    .replace(/\b\w/g, (letter) => letter.toUpperCase());
}

function governanceDomainLabel(domain: unknown) {
  const match = TTL_DOMAINS.find((item) => item.key === String(domain ?? ""));
  return match?.label || humanizeGovernanceValue(domain) || "Workspace";
}

function assignmentTitle(assignment: any) {
  const baseline = String(assignment?.baseline_code || "").toLowerCase();
  if (baseline === "workspace_owner_v1" || baseline === "workspace_owner_v2") return "Workspace Owner access";
  if (baseline === "customer_pre_subscription_v2") return "Customer access baseline";
  const profileName = String(assignment?.profile?.profile_name || "").trim();
  if (profileName) return profileName.replace(/\s+V\d+$/i, "");
  if (assignment?.assignment_source === "profile") return "Access profile assignment";
  if (assignment?.assignment_source === "manual") return "Manual access assignment";
  return "Access assignment";
}

function assignmentDescription(assignment: any) {
  const baseline = String(assignment?.baseline_code || "").toLowerCase();
  if (baseline === "workspace_owner_v1" || baseline === "workspace_owner_v2") {
    return "Canonical workspace owner access with workspace-wide operational permissions. Elevated actions remain separately governed.";
  }
  if (baseline === "customer_pre_subscription_v2") {
    return "Customer access baseline. Subscription entitlements and workflow permissions remain independently enforced.";
  }
  if (assignment?.profile?.profile_name) {
    const version = assignment.profile.version_number;
    return version ? `Access is based on the published ${assignment.profile.profile_name} profile, version ${version}.` : `Access is based on the published ${assignment.profile.profile_name} profile.`;
  }
  return String(assignment?.reason || "").trim();
}

function scopeDescription(scope: any) {
  if (!scope) return "Workspace-wide scope";
  if (scope.scope_kind === "workspace") {
    return scope.domain ? `Workspace · ${governanceDomainLabel(scope.domain)}` : "Workspace-wide scope";
  }
  const kind = humanizeGovernanceValue(scope.scope_kind);
  const resourceKind = humanizeGovernanceValue(scope.resource_kind || "resource");
  return scope.resource_id
    ? `${kind} · ${resourceKind} ${scope.resource_id}`
    : `${kind} · ${resourceKind}`;
}

function WorkspaceMembersPageContent() {
  const { timezone: workspaceTimezone, locale: workspaceLocale, dateFormat: workspaceDateFormat } = useWorkspaceTime();
  const params = useParams();
  const { user, workspaces, loading: authLoading } = useAuth();
  const workspaceId = useMemo(() => {
    const raw = Array.isArray(params?.workspaceId) ? params.workspaceId[0] : params?.workspaceId;
    const parsed = Number(raw);
    return Number.isInteger(parsed) && parsed > 0 ? parsed : null;
  }, [params]);
  const workspaceMembership = useMemo(
    () => workspaceId ? workspaces.find((item) => item.workspace_id === workspaceId) ?? null : null,
    [workspaceId, workspaces],
  );
  const [workspaceAuthorization, setWorkspaceAuthorization] = useState<AdministrationV2EffectiveAuthorization | null>(null);
  // Invitation proposals are deliberately a lower-risk Membership Manage operation.
  // Owners with Administration Operating can invite a designated Workspace Administrator
  // without receiving the separate Administration:Administer action or approval authority.
  const canProposeInvitations = Boolean(
    workspaceAuthorization?.membership_status === "active" &&
    workspaceAuthorization?.capabilities?.includes("membership.manage")
  );
  const canManage = Boolean(
    workspaceAuthorization?.membership_status === "active" &&
    workspaceAuthorization?.capabilities?.includes("membership.manage") &&
    (
      workspaceAuthorization?.capabilities?.includes("membership.administer") ||
      workspaceAuthorization?.elevated_actions?.some(([domain, action]) => domain === "administration" && action === "administer")
    )
  );
  const inviteEntitlement = useWorkspacePageAccessV2(
    workspaceId ?? 0,
    "feature.administration.members.invite",
  );
  const canInviteByPlan = inviteEntitlement.state === "disabled" ||
    (inviteEntitlement.state === "ready" && isPageAccessGranted(inviteEntitlement.decision));

  const [members, setMembers] = useState<WorkspaceMemberV2[]>([]);
  const [invites, setInvites] = useState<WorkspaceInviteV2[]>([]);
  const [invitesError, setInvitesError] = useState<unknown>(null);
  const [accessProfiles, setAccessProfiles] = useState<AdministrationV2AccessProfile[]>([]);
  const [accessProfilesError, setAccessProfilesError] = useState<unknown>(null);
  const [workspaceAuthorizationError, setWorkspaceAuthorizationError] = useState<unknown>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [issuedInviteLink, setIssuedInviteLink] = useState<string | null>(null);
  const [selectedUserId, setSelectedUserId] = useState<number | null>(null);
  const [memberHistory, setMemberHistory] = useState<any | null>(null);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [historyError, setHistoryError] = useState<unknown>(null);

  const governanceActionDisabledReason = workspaceAuthorizationError
    ? "Authorization could not be confirmed. Refresh the page to retry."
    : loading
      ? "Checking governance authority…"
      : !workspaceAuthorization?.capabilities?.includes("membership.manage")
        ? "Membership Manage is required."
        : "Membership administration authority is required.";

  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState("");
  const [designation, setDesignation] = useState("");
  const [department, setDepartment] = useState("");
  const [description, setDescription] = useState("");
  const [expiresInDays, setExpiresInDays] = useState(7);
  const [inviteProfileVersionId, setInviteProfileVersionId] = useState("");
  const [inviteScopeKind, setInviteScopeKind] = useState<AdministrationV2ScopeKind>("workspace");
  const [inviteResourceKind, setInviteResourceKind] = useState("");
  const [inviteResourceId, setInviteResourceId] = useState("");
  const [elevatedDomain, setElevatedDomain] = useState<AdministrationV2DomainKey>("claim_operations");
  const [elevatedAction, setElevatedAction] = useState<AdministrationV2ElevatedAction>("verify");
  const [elevatedReason, setElevatedReason] = useState("");

  const [editDesignation, setEditDesignation] = useState("");
  const [editDepartment, setEditDepartment] = useState("");
  const [editDescription, setEditDescription] = useState("");
  const [editDomainAccess, setEditDomainAccess] = useState<Record<AdministrationV2DomainKey, AdministrationV2AccessLevel>>({
    dashboard: "no_access", evidence_acquisition: "no_access", evidence_registry: "no_access",
    claim_operations: "no_access", market_environment: "no_access", trust_intelligence: "no_access",
    iis: "no_access", public_trust_layer: "no_access", administration: "no_access",
  });
  const [editAccessReason, setEditAccessReason] = useState("");
  const [editAccessSubmitting, setEditAccessSubmitting] = useState(false);
  const [editAccessError, setEditAccessError] = useState<unknown>(null);
  const [editElevatedDomain, setEditElevatedDomain] = useState<MemberElevatedDomain>("claim_operations");
  const [editElevatedAction, setEditElevatedAction] = useState<AdministrationV2ElevatedAction>("verify");
  const [editElevatedScopeId, setEditElevatedScopeId] = useState("");
  const [editElevatedReason, setEditElevatedReason] = useState("");
  const [editElevatedSubmitting, setEditElevatedSubmitting] = useState(false);
  const [editElevatedError, setEditElevatedError] = useState<unknown>(null);




  const selectedMember = useMemo(
    () => members.find((item) => item.user_id === selectedUserId) ?? null,
    [members, selectedUserId],
  );

  const selectedMemberHasCanonicalOwnerBaseline = Boolean(
    selectedMember?.access?.baseline_code &&
    ["workspace_owner_v1", "workspace_owner_v2"].includes(selectedMember.access.baseline_code)
  );
  const selectedMemberHasImmutableOwnerBaseline = Boolean(
    selectedMember?.access?.baseline_code &&
    ["workspace_owner_v1", "workspace_owner_v2", "customer_pre_subscription_v2"].includes(
      selectedMember.access.baseline_code,
    )
  );

  const inviteElevatedActions = ELEVATED_PERMISSION_DOMAIN_ACTIONS[elevatedDomain] as readonly AdministrationV2ElevatedAction[];
  const editElevatedDomainOptions = useMemo(
    () => MEMBER_ELEVATED_DOMAINS.filter((domain) =>
      (selectedMember?.access?.domain_grants || []).some((grant) =>
        grant.domain === domain &&
        grant.status === "active" &&
        grant.access_level === "operating" &&
        Number(grant.scope?.id) > 0
      )
    ),
    [selectedMember],
  );
  const editElevatedActions = useMemo(
    () => (ELEVATED_PERMISSION_DOMAIN_ACTIONS[editElevatedDomain] as readonly AdministrationV2ElevatedAction[])
      .filter((action) => !(
        selectedMemberHasCanonicalOwnerBaseline &&
        editElevatedDomain === "administration" &&
        action === "administer"
      )),
    [editElevatedDomain, selectedMemberHasCanonicalOwnerBaseline],
  );
  const editElevatedScopes = useMemo(() => {
    const byId = new Map<number, any>();
    for (const grant of selectedMember?.access?.domain_grants || []) {
      if (
        grant.domain !== editElevatedDomain ||
        grant.status !== "active" ||
        grant.access_level !== "operating" ||
        !Number.isSafeInteger(Number(grant.scope?.id)) ||
        Number(grant.scope?.id) <= 0
      ) continue;
      byId.set(Number(grant.scope.id), grant.scope);
    }
    return [...byId.values()];
  }, [selectedMember, editElevatedDomain]);

  const editElevatedDuplicate = useMemo(
    () => (selectedMember?.access?.elevated_permissions || []).some((grant: any) =>
      grant.domain === editElevatedDomain &&
      grant.action === editElevatedAction &&
      Number(grant.scope?.id) === Number(editElevatedScopeId) &&
      ["pending_approval", "active", "suspended"].includes(grant.status)
    ),
    [selectedMember, editElevatedDomain, editElevatedAction, editElevatedScopeId],
  );

  useEffect(() => {
    if (!editElevatedDomainOptions.includes(editElevatedDomain)) {
      const nextDomain = editElevatedDomainOptions[0] || "claim_operations";
      setEditElevatedDomain(nextDomain);
      setEditElevatedAction(ELEVATED_PERMISSION_DOMAIN_ACTIONS[nextDomain][0]);
    }
  }, [editElevatedDomainOptions, editElevatedDomain]);

  useEffect(() => {
    if (!editElevatedActions.includes(editElevatedAction)) {
      setEditElevatedAction(editElevatedActions[0] || "export");
    }
  }, [editElevatedActions, editElevatedAction]);

  useEffect(() => {
    if (!editElevatedScopes.some((scope) => String(scope.id) === editElevatedScopeId)) {
      setEditElevatedScopeId(String(editElevatedScopes[0]?.id ?? ""));
    }
  }, [editElevatedScopes, editElevatedScopeId]);

  const availableInviteProfileVersions = useMemo(
    () => accessProfiles.flatMap((profile) => {
      if (profile.status !== "active") return [];
      const version = [...profile.versions]
        .filter((version) => version.status === "published")
        .sort((left, right) => right.version_number - left.version_number)[0];
      return version ? [{ profile, version }] : [];
    }),
    [accessProfiles],
  );

  const selectedInviteProfileVersion = useMemo(() => {
    const versionId = Number(inviteProfileVersionId);
    if (!Number.isSafeInteger(versionId) || versionId <= 0) return null;
    return availableInviteProfileVersions.find((item) => item.version.id === versionId) ?? null;
  }, [availableInviteProfileVersions, inviteProfileVersionId]);

  const loadPage = useCallback(async () => {
    if (!workspaceId) return;
    setLoading(true);
    setError(null);
    setWorkspaceAuthorization(null);
    setWorkspaceAuthorizationError(null);
    setInvitesError(null);
    setAccessProfilesError(null);
    try {
      const [memberRows, inviteResult, profileResult, authorizationResult] = await Promise.all([
        api.listWorkspaceMembersV2(workspaceId),
        api.listWorkspaceInvitesV2(workspaceId)
          .then((rows) => ({ rows, error: null as unknown }))
          .catch((inviteError: unknown) => ({
            rows: [] as WorkspaceInviteV2[],
            error: inviteError,
          })),
        api.listWorkspaceAccessProfilesV2(workspaceId)
          .then((profiles) => ({ profiles, error: null as unknown }))
          .catch((profileError: unknown) => ({
            profiles: [] as AdministrationV2AccessProfile[],
            error: profileError,
          })),
        api.getWorkspaceAuthorizationV2(workspaceId)
          .then((authorization) => ({ authorization, error: null as unknown }))
          .catch((authorizationError: unknown) => ({
            authorization: null as AdministrationV2EffectiveAuthorization | null,
            error: authorizationError,
          })),
      ]);
      setMembers(memberRows);
      setInvites(inviteResult.rows);
      setInvitesError(inviteResult.error);
      setAccessProfiles(profileResult.profiles);
      setAccessProfilesError(profileResult.error);
      setWorkspaceAuthorization(authorizationResult.authorization);
      setWorkspaceAuthorizationError(authorizationResult.error);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to load Members.");
    } finally {
      setLoading(false);
    }
  }, [workspaceId]);

  useEffect(() => {
    if (workspaceId && workspaceMembership) void loadPage();
  }, [workspaceId, workspaceMembership, loadPage]);

  useEffect(() => {
    if (!selectedMember || !workspaceId) {
      setMemberHistory(null);
      setHistoryError(null);
      return;
    }
    setEditDesignation(selectedMember.organizational_designation || "");
    setEditDepartment(selectedMember.department || "");
    setEditDescription(selectedMember.membership_description || "");
    setEditDomainAccess({ ...(selectedMember.access?.configured_domain_access || selectedMember.access?.domain_access) });
    setEditAccessReason("");
    setEditAccessError(null);
    setEditElevatedReason("");
    setEditElevatedError(null);
    setEditElevatedScopeId("");
    let cancelled = false;
    setHistoryLoading(true);
    setHistoryError(null);
    api.getWorkspaceMemberHistoryV2(workspaceId, selectedMember.user_id)
      .then((result) => { if (!cancelled) setMemberHistory(result); })
      .catch((err) => { if (!cancelled) setHistoryError(err instanceof Error ? err.message : "Unable to load access history."); })
      .finally(() => { if (!cancelled) setHistoryLoading(false); });
    return () => { cancelled = true; };
  }, [selectedMember, workspaceId]);

  async function handleSaveMemberDomainAccess() {
    if (!workspaceId || !selectedMember || !canManage) return;
    if (selectedMemberHasImmutableOwnerBaseline) {
      setEditAccessError(new Error("The current system access baseline is immutable. Request eligible elevated permissions separately; the existing base-access assignment remains unchanged."));
      return;
    }
    const reason = editAccessReason.trim();
    if (reason.length < 10) { setEditAccessError(new Error("Provide an auditable reason of at least 10 characters.")); return; }
    const currentMatrix = selectedMember.access?.configured_domain_access || selectedMember.access?.domain_access || {};
    const changed = TTL_DOMAINS.some((domain) => editDomainAccess[domain.key] !== (currentMatrix[domain.key] || "no_access"));
    if (!changed) { setNotice("No domain access changes were detected. The existing assignment remains unchanged."); return; }
    if (!selectedMember.access?.assignment_id || !selectedMember.access?.assignment_version) {
      setEditAccessError(new Error("The current access assignment could not be verified. Refresh the member before editing access.")); return;
    }
    if (!window.confirm("Save this member-specific domain access revision? The shared TTL profile remains unchanged. Existing elevated requests and grants will be revoked and must be requested and independently approved again on the new assignment.")) return;
    setEditAccessSubmitting(true); setEditAccessError(null); setError(null); setNotice(null);
    try {
      const result = await api.replaceWorkspaceMemberAccessV2(workspaceId, selectedMember.user_id, {
        expected_assignment_id: selectedMember.access.assignment_id,
        expected_assignment_version: selectedMember.access.assignment_version,
        domain_access: TTL_DOMAINS.map((domain) => ({ domain: domain.key, access_level: editDomainAccess[domain.key] })),
        reason,
      });
      if (!result.access_change?.changed || result.access_change.new_assignment_id !== result.access.assignment_id || result.access.assignment_id === selectedMember.access.assignment_id) {
        throw new Error("The server did not confirm a new, versioned member access assignment. Refresh and verify before retrying.");
      }
      const revoked = result.access_change.revoked_elevated_permissions || 0;
      setEditAccessReason(""); setEditDomainAccess({ ...(result.access.configured_domain_access || result.access.domain_access) });
      setNotice(`Member-specific access revision ${result.access_change.assignment_version} saved. The TTL profile template was not modified. ${revoked} existing elevated request(s)/grant(s) were revoked and require fresh independent approval.`);
      await loadPage();
    } catch (err) { setEditAccessError(err); } finally { setEditAccessSubmitting(false); }
  }
  async function handleRequestMemberElevatedPermission() {
    if (!workspaceId || !selectedMember || !canManage) return;
    const reason = editElevatedReason.trim();
    const scopeAssignmentId = Number(editElevatedScopeId);
    if (reason.length < 10) {
      setEditElevatedError(new Error("Provide a justification of at least 10 characters."));
      return;
    }
    if (!editElevatedDomainOptions.includes(editElevatedDomain) ||
        !editElevatedActions.includes(editElevatedAction) ||
        !Number.isSafeInteger(scopeAssignmentId) ||
        !editElevatedScopes.some((scope) => Number(scope.id) === scopeAssignmentId)) {
      setEditElevatedError(new Error("Select an active base-access domain and its exact resource scope."));
      return;
    }

    setEditElevatedSubmitting(true);
    setEditElevatedError(null);
    setError(null);
    setNotice(null);
    try {
      const result = await api.requestWorkspaceMemberElevatedPermissionV2(
        workspaceId,
        selectedMember.user_id,
        {
          domain: editElevatedDomain,
          action: editElevatedAction,
          scope_assignment_id: scopeAssignmentId,
          reason,
        },
      );
      if (
        result.status !== "pending_approval" ||
        result.assignment_preserved !== true ||
        result.existing_grants_mutated !== false
      ) {
        throw new Error("The elevated-permission response did not confirm a pending-only request with the existing assignment preserved.");
      }
      setEditElevatedReason("");
      setNotice(`${TTL_DOMAINS.find((item) => item.key === result.domain)?.label || result.domain} · ${getElevatedPermissionLabel(result.domain, result.action)} is pending independent approval for ${selectedMember.name || selectedMember.email}. Existing access remains unchanged.`);
      await loadPage();
    } catch (err) {
      setEditElevatedError(err);
    } finally {
      setEditElevatedSubmitting(false);
    }
  }

  async function handleInvite(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!workspaceId || !canProposeInvitations) return;
    if (!selectedInviteProfileVersion) {
      setError(new Error(
        "Select an active, published access profile before creating the invitation. If none are available, open Roles & Permissions and publish an access profile first.",
      ));
      return;
    }
    setSaving(true);
    setError(null);
    setNotice(null);
    setIssuedInviteLink(null);
    try {
      const scopes = inviteScopeKind === "workspace"
        ? [{ scope_kind: "workspace" as const }]
        : [{
            scope_kind: inviteScopeKind,
            resource_kind: inviteResourceKind.trim(),
            resource_id: inviteResourceId.trim(),
          }];
      const elevated_permissions = elevatedReason.trim()
        ? [{
            domain: elevatedDomain,
            action: elevatedAction,
            scope: scopes[0],
            reason: elevatedReason.trim(),
          }]
        : [];
      const result = await api.createWorkspaceInviteV2(workspaceId, {
        email: email.trim(),
        role: "member",
        full_name: fullName.trim() || null,
        organizational_designation: designation.trim() || null,
        department: department.trim() || null,
        membership_description: description.trim() || null,
        expires_in_days: expiresInDays,
        profile_version_id: selectedInviteProfileVersion?.version.id ?? null,
        profile_overrides: [],
        domain_access: [],
        scopes,
        elevated_permissions,
      });
      const path = result.invite_link_path || (result.token ? `/invites/accept#token=${encodeURIComponent(result.token)}` : null);
      if (path) setIssuedInviteLink(`${window.location.origin}${path}`);
      setNotice("Invitation proposal created. Its configured access remains inactive until the invitee authenticates and accepts.");
      setFullName("");
      setEmail("");
      setDesignation("");
      setDepartment("");
      setDescription("");
      setElevatedReason("");
      setInviteProfileVersionId("");
      await loadPage();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to create the invitation.");
    } finally {
      setSaving(false);
    }
  }

  async function handleLifecycle(member: WorkspaceMemberV2, target: AdministrationV2MembershipStatus) {
    if (!workspaceId) return;
    const explanation = target === "active"
      ? "Reactivate this suspended member?"
      : window.prompt(`Enter the reason to ${target} ${member.name || member.email}:`, "");
    if (target !== "active" && !String(explanation || "").trim()) return;
    if (target === "active" && !window.confirm(explanation ?? "Reactivate this suspended member?")) return;
    setSaving(true);
    setError(null);
    try {
      await api.updateWorkspaceMemberLifecycleV2(workspaceId, member.user_id, {
        membership_status: target,
        reason: target === "active" ? "Membership reactivated by an administrator." : String(explanation).trim(),
      });
      setNotice(`Membership status updated to ${target}.`);
      await loadPage();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Membership lifecycle update failed.");
    } finally {
      setSaving(false);
    }
  }

  async function handleRevokeMember(member: WorkspaceMemberV2) {
    if (!workspaceId) return;
    const reason = window.prompt(`Reason for revoking ${member.name || member.email}:`, "Membership revoked by workspace administrator.");
    if (!String(reason || "").trim()) return;
    if (!window.confirm(`Permanently revoke ${member.email}'s membership? A new invitation will be required to restore access.`)) return;
    setSaving(true);
    setError(null);
    try {
      await api.updateWorkspaceMemberLifecycleV2(workspaceId, member.user_id, {
        membership_status: "revoked",
        reason: String(reason).trim(),
      });
      setNotice("Membership revoked. Existing access assignments and grants have been made non-effective.");
      if (selectedUserId === member.user_id) setSelectedUserId(null);
      await loadPage();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Membership revocation failed.");
    } finally {
      setSaving(false);
    }
  }

  async function handleRevokeInvite(invite: WorkspaceInviteV2) {
    if (!workspaceId || !canProposeInvitations || !window.confirm(`Revoke the invitation for ${invite.email}?`)) return;
    setSaving(true);
    setError(null);
    try {
      await api.revokeWorkspaceInvite(workspaceId, invite.id);
      setNotice(`Invitation for ${invite.email} revoked.`);
      await loadPage();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Invitation revocation failed.");
    } finally {
      setSaving(false);
    }
  }

  async function handleSaveMember(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!workspaceId || !selectedMember) return;
    setSaving(true);
    setError(null);
    setNotice(null);
    try {
      await api.updateWorkspaceMemberIdentityV2(workspaceId, selectedMember.user_id, {
        organizational_designation: editDesignation.trim() || null,
        department: editDepartment.trim() || null,
        membership_description: editDescription.trim() || null,
      });
      setNotice(
        "Member identity updated. The existing access profile, assignment and all permission grants were left unchanged. To change base access, use Roles & Permissions.",
      );
      await loadPage();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Member update failed.");
    } finally {
      setSaving(false);
    }
  }

  if (!workspaceId) return <div className="p-6 text-rose-700">Invalid workspace ID.</div>;
  if (authLoading) {
    return <div className="min-h-screen bg-slate-50 text-slate-900"><Navbar workspaceId={workspaceId} /><main className="mx-auto max-w-7xl p-8">Loading workspace identity…</main></div>;
  }
  if (!user || !workspaceMembership) {
    return <div className="min-h-screen bg-slate-50 text-slate-900"><Navbar workspaceId={workspaceId} /><main className="mx-auto max-w-7xl p-8"><div className="rounded-2xl border border-rose-200 bg-white p-6 text-rose-700">You do not have access to this workspace.</div></main></div>;
  }

  const activeCount = members.filter((item) => item.membership_status === "active").length;
  const suspendedCount = members.filter((item) => item.membership_status === "suspended").length;
  const revokedCount = members.filter((item) => item.membership_status === "revoked").length;
  const pendingInvites = invites.filter((item) => item.status === "pending");

  return (
    <div className="min-h-screen bg-slate-50 text-slate-900">
      <Navbar workspaceId={workspaceId} />
      <main className="mx-auto max-w-[1440px] space-y-7 px-5 py-8 lg:px-8">
        <header className="rounded-3xl border border-slate-200 bg-white p-7 shadow-sm">
          <div className="flex flex-col gap-4 lg:flex-row lg:items-end lg:justify-between">
            <div>
              <div className="text-xs font-semibold uppercase tracking-[0.22em] text-slate-500">TTL Administration · Members </div>
              <h1 className="mt-2 text-3xl font-semibold tracking-tight">Workspace identity & membership</h1>
              <p className="mt-2 max-w-3xl text-sm leading-6 text-slate-600">Govern internal workspace identities, invitation proposals, nine-domain access assignments and membership lifecycle. External IEAN participants remain separate.</p>
            </div>
            <div className="flex gap-2">
              <button type="button" onClick={() => void loadPage()} disabled={loading || saving} className="rounded-xl border border-slate-300 bg-white px-4 py-2 text-sm font-medium hover:bg-slate-50 disabled:opacity-50">Refresh</button>
              <a href={`/workspace/${workspaceId}/roles`} className="rounded-xl bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-800">Roles & permissions</a>
            </div>
          </div>
        </header>

        {error ? <WorkspaceRequestFailureNotice error={error} areaLabel="Members" fallbackMessage="TTL could not complete the workspace member request. Refresh this page or contact your workspace administrator." /> : null}
        {workspaceAuthorizationError ? <WorkspaceRequestFailureNotice error={workspaceAuthorizationError} areaLabel="workspace member authorization" fallbackMessage="TTL could not verify your effective workspace permissions. Governance actions remain visible but disabled until this authorization check succeeds; refresh the page to retry." /> : null}
        {notice ? <div role="status" className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-800">{notice}</div> : null}
        {canProposeInvitations && !canManage ? (
          <section className="rounded-2xl border border-slate-200 bg-white px-5 py-4 text-sm leading-6 text-slate-600">
            <strong>Workspace owner invitation authority.</strong> Your Administration Operating access permits you to create and revoke pending invitation proposals. Select the published Workspace Administrator profile to designate an independent decision-maker for elevated permission requests. That authority becomes effective only after the invitee accepts and their active profile assignment is established; inviting them does not give you the authority to approve their requests. Editing existing member assignments and changing membership lifecycle still require the separate Administration: Administer authorization.
          </section>
        ) : null}
        {issuedInviteLink ? (
          <section className="rounded-2xl border border-emerald-200 bg-white p-5">
            <div className="text-sm font-semibold text-emerald-900">One-time invitation link created</div>
            <p className="mt-1 text-xs text-slate-600">The link is shown only in this creation response. No email delivery is claimed; securely share it with the intended invitee.</p>
            <div className="mt-3 flex flex-col gap-2 sm:flex-row">
              <input readOnly value={issuedInviteLink} className="min-w-0 flex-1 rounded-lg border border-slate-300 bg-slate-50 px-3 py-2 text-sm" />
              <button type="button" onClick={() => void navigator.clipboard.writeText(issuedInviteLink).then(() => setNotice("Invitation link copied."))} className="rounded-lg bg-slate-900 px-4 py-2 text-sm font-medium text-white">Copy link</button>
            </div>
          </section>
        ) : null}

        <section className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
          {[
            ["Total memberships", members.length],
            ["Active", activeCount],
            ["Suspended", suspendedCount],
            ["Pending invitations", pendingInvites.length],
          ].map(([label, value]) => (
            <div key={String(label)} className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
              <div className="text-xs font-medium uppercase tracking-wider text-slate-500">{label}</div>
              <div className="mt-2 text-3xl font-semibold tabular-nums">{value}</div>
              {label === "Total memberships" ? <div className="mt-1 text-xs text-slate-500">{revokedCount} revoked · historical records retained</div> : null}
            </div>
          ))}
        </section>

        {canProposeInvitations && canInviteByPlan ? (
          <section className="rounded-3xl border border-slate-200 bg-white p-6 shadow-sm">
            <div className="mb-5">
              <div className="text-xs font-semibold uppercase tracking-wider text-slate-500">Member onboarding</div>
              <h2 className="mt-1 text-xl font-semibold">Create an invitation and proposed access configuration</h2>
              <p className="mt-1 text-sm text-slate-600">All domains default to No Access. Proposed access is not active until the recipient authenticates and accepts the invitation.</p>
            </div>
            <form onSubmit={handleInvite} className="space-y-6">
              <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-4">
                <label className="block text-sm"><span className="mb-1 block font-medium">Full name</span><input value={fullName} onChange={(event) => setFullName(event.target.value)} maxLength={160} className="w-full rounded-lg border border-slate-300 px-3 py-2" placeholder="Recipient name" /></label>
                <label className="block text-sm"><span className="mb-1 block font-medium">Email address *</span><input required type="email" value={email} onChange={(event) => setEmail(event.target.value)} maxLength={255} className="w-full rounded-lg border border-slate-300 px-3 py-2" placeholder="name@institution.com" /></label>
                <label className="block text-sm"><span className="mb-1 block font-medium">Organizational designation</span><input value={designation} onChange={(event) => setDesignation(event.target.value)} maxLength={160} className="w-full rounded-lg border border-slate-300 px-3 py-2" placeholder="e.g. Risk Officer" /></label>
                <label className="block text-sm"><span className="mb-1 block font-medium">Department</span><input value={department} onChange={(event) => setDepartment(event.target.value)} maxLength={120} className="w-full rounded-lg border border-slate-300 px-3 py-2" placeholder="e.g. Risk & Compliance" /></label>
              </div>
              <label className="block text-sm"><span className="mb-1 block font-medium">Membership description</span><textarea value={description} onChange={(event) => setDescription(event.target.value)} maxLength={2000} rows={2} className="w-full rounded-lg border border-slate-300 px-3 py-2" placeholder="Purpose and responsibilities within this workspace" /></label>

              <div className="rounded-2xl border border-slate-200 p-4">
                <label className="block text-sm font-medium" htmlFor="invite-profile-version">Access profile *</label>
                <select
                  id="invite-profile-version"
                  required
                  disabled={loading || Boolean(accessProfilesError) || availableInviteProfileVersions.length === 0}
                  value={inviteProfileVersionId}
                  onChange={(event) => setInviteProfileVersionId(event.target.value)}
                  className="mt-2 w-full rounded-lg border border-slate-300 px-3 py-2 disabled:cursor-not-allowed disabled:bg-slate-50"
                >
                  <option value="">Select an access profile</option>
                  {availableInviteProfileVersions.map(({ profile, version }) => (
                    <option key={profile.id} value={version.id}>
                      {profile.name} · {profile.profile_type === "system" ? "TTL maintained" : "Custom"}
                    </option>
                  ))}
                </select>
                {accessProfilesError ? (
                  <div className="mt-3">
                    <WorkspaceRequestFailureNotice
                      error={accessProfilesError}
                      areaLabel="workspace access profiles"
                      fallbackMessage="TTL could not load the workspace access profiles. Invitation creation is unavailable until profile access is restored."
                      onRetry={() => void loadPage()}
                    />
                  </div>
                ) : loading ? (
                  <p className="mt-2 text-xs text-slate-500">Checking active access profiles and their published versions…</p>
                ) : availableInviteProfileVersions.length === 0 ? (
                  <div role="status" className="mt-3 rounded-xl border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">
                    <p className="font-semibold">No active access profile with a published version is available.</p>
                    <p className="mt-1 text-xs leading-5">
                      Invitations require a published nine-domain access profile. Open{" "}
                      <a href={`/workspace/${workspaceId}/roles`} className="font-semibold underline">Roles &amp; permissions</a>
                      {" "}to create or publish one, then return here.
                    </p>
                  </div>
                ) : selectedInviteProfileVersion ? (
                  <div className="mt-3">
                    <p className="text-sm font-medium text-slate-800">{selectedInviteProfileVersion.profile.name}</p>
                    <p className="mt-1 text-xs text-slate-500">The invitation will use this profile&apos;s complete nine-domain permission matrix. Individual domain overrides are not available.</p>
                  </div>
                ) : (
                  <p className="mt-2 text-xs text-slate-500">Choose one active profile. Its published permission matrix will be applied when the invitation is accepted.</p>
                )}
              </div>

              <div>
                <div className="mb-3 flex flex-wrap items-end justify-between gap-2">
                  <div>
                    <h3 className="font-semibold">Access included with the selected profile</h3>
                    <p className="text-xs text-slate-500">All nine domains are inherited from the profile. Elevated actions remain separately governed.</p>
                  </div>
                  <label className="text-sm">Invitation expires in <select value={expiresInDays} onChange={(event) => setExpiresInDays(Number(event.target.value))} className="ml-2 rounded-lg border border-slate-300 px-2 py-1"><option value={7}>7 days</option><option value={14}>14 days</option><option value={30}>30 days</option></select></label>
                </div>
                <div className="overflow-x-auto rounded-xl border border-slate-200">
                  <table className="min-w-full text-sm">
                    <thead className="bg-slate-50 text-left text-xs uppercase tracking-wide text-slate-500"><tr><th className="px-4 py-3">Domain</th><th className="px-4 py-3">Base access</th></tr></thead>
                    <tbody>{TTL_DOMAINS.map((domain) => (
                      <tr key={domain.key} className="border-t border-slate-100">
                        <td className="px-4 py-3 font-medium">{domain.label}</td>
                        <td className="px-4 py-3">{DOMAIN_ACCESS_LEVEL_LABELS[selectedInviteProfileVersion?.version.domain_access[domain.key] || "no_access"]}</td>
                      </tr>
                    ))}</tbody>
                  </table>
                </div>
              </div>

              <div className="grid gap-4 lg:grid-cols-2">
                <div className="rounded-2xl border border-slate-200 p-4">
                  <h3 className="font-semibold">Resource scope</h3>
                  <p className="mt-1 text-xs text-slate-500">The selected scope is applied independently to each domain grant.</p>
                  <label className="mt-3 block text-sm"><span className="mb-1 block">Scope level</span><select value={inviteScopeKind} onChange={(event) => setInviteScopeKind(event.target.value as AdministrationV2ScopeKind)} className="w-full rounded-lg border border-slate-300 px-3 py-2">{SCOPE_KINDS.map((kind) => <option key={kind} value={kind}>{kind.replace(/_/g, " ")}</option>)}</select></label>
                  {inviteScopeKind !== "workspace" ? <div className="mt-3 grid gap-3 sm:grid-cols-2"><label className="text-sm"><span className="mb-1 block">Resource type</span><input required value={inviteResourceKind} onChange={(event) => setInviteResourceKind(event.target.value)} maxLength={48} className="w-full rounded-lg border border-slate-300 px-3 py-2" placeholder="e.g. institution" /></label><label className="text-sm"><span className="mb-1 block">Resource identifier</span><input required value={inviteResourceId} onChange={(event) => setInviteResourceId(event.target.value)} maxLength={128} className="w-full rounded-lg border border-slate-300 px-3 py-2" placeholder="Canonical resource ID" /></label></div> : <div className="mt-3 rounded-lg bg-slate-50 px-3 py-2 text-xs text-slate-600">Workspace-wide scope. Use narrower resource scopes when the resource identifiers are known.</div>}
                </div>
                <div className="rounded-2xl border border-slate-200 p-4">
                  <h3 className="font-semibold">Elevated permission request <span className="text-xs font-normal text-slate-500">(optional)</span></h3>
                  <p className="mt-1 text-xs text-slate-500">Every request is created as Pending Approval. This invitation cannot approve its own request.</p>
                  <div className="mt-3 grid gap-3 sm:grid-cols-2"><label className="text-sm"><span className="mb-1 block">Domain</span><select value={elevatedDomain} onChange={(event) => { const nextDomain = event.target.value as AdministrationV2DomainKey; setElevatedDomain(nextDomain); setElevatedAction(ELEVATED_PERMISSION_DOMAIN_ACTIONS[nextDomain][0]); }} className="w-full rounded-lg border border-slate-300 px-3 py-2">{ELEVATED_DOMAINS.map((key) => <option key={key} value={key}>{TTL_DOMAINS.find((item) => item.key === key)?.label || key}</option>)}</select></label><label className="text-sm"><span className="mb-1 block">Action</span><select value={elevatedAction} onChange={(event) => setElevatedAction(event.target.value as AdministrationV2ElevatedAction)} className="w-full rounded-lg border border-slate-300 px-3 py-2">{inviteElevatedActions.map((action) => <option key={action} value={action}>{ELEVATED_PERMISSION_LABELS[action]}</option>)}</select></label></div>
                  <label className="mt-3 block text-sm"><span className="mb-1 block">Justification</span><textarea value={elevatedReason} onChange={(event) => setElevatedReason(event.target.value)} maxLength={2000} rows={2} className="w-full rounded-lg border border-slate-300 px-3 py-2" placeholder="At least 10 characters when requesting an elevated action" /></label>
                </div>
              </div>
              <div className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-100 pt-4"><p className="max-w-2xl text-xs text-slate-500">The system will retain a hashed token only. The plaintext invite link is returned once after creation for controlled sharing.</p><button type="submit" disabled={saving || !email.trim() || !selectedInviteProfileVersion} className="rounded-xl bg-slate-900 px-5 py-2.5 text-sm font-semibold text-white hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-50">{saving ? "Creating…" : "Create invitation proposal"}</button></div>
            </form>
          </section>
        ) : null}

        <section className="rounded-3xl border border-slate-200 bg-white p-6 shadow-sm">
          <div className="mb-4 flex flex-wrap items-center justify-between gap-3"><div><div className="text-xs font-semibold uppercase tracking-wider text-slate-500">Workspace identity registry</div><h2 className="mt-1 text-xl font-semibold">Members</h2><p className="mt-1 text-sm text-slate-600">Membership status is enforced by the shared workspace authorization boundary.</p></div><span className="text-xs text-slate-500">{members.length} records</span></div>
          {loading ? <div className="py-8 text-center text-sm text-slate-500">Loading membership registry…</div> : members.length === 0 ? <div className="rounded-xl bg-slate-50 p-6 text-sm text-slate-500">No workspace members found.</div> : (
            <div className="overflow-x-auto"><table className="min-w-full text-sm"><thead className="bg-slate-50 text-left text-xs uppercase tracking-wide text-slate-500"><tr><th className="px-3 py-3">Member</th><th className="px-3 py-3">Designation / Department</th><th className="px-3 py-3">Membership</th><th className="px-3 py-3">Access profile</th><th className="px-3 py-3">Activated</th><th className="px-3 py-3">Governance</th></tr></thead><tbody>{members.map((member) => <tr key={member.membership_id} className="border-t border-slate-100 align-top"><td className="px-3 py-4"><div className="font-semibold">{member.name || "Unnamed user"}</div><div className="mt-1 text-xs text-slate-500">{member.email}</div><div className="mt-1 text-[11px] text-slate-400">User #{member.user_id} · Membership #{member.membership_id}</div></td><td className="px-3 py-4"><div>{member.organizational_designation || "—"}</div><div className="mt-1 text-xs text-slate-500">{member.department || "—"}</div></td><td className="px-3 py-4"><StatusPill value={member.membership_status} />{member.status_reason ? <div className="mt-2 max-w-[220px] text-xs text-slate-500">{member.status_reason}</div> : null}</td><td className="px-3 py-4"><div className="space-y-1">{TTL_DOMAINS.map((domain) => <div key={domain.key} className="flex min-w-[180px] items-center justify-between gap-3 text-xs"><span className="text-slate-600">{domain.label}</span><span className="font-medium">{DOMAIN_ACCESS_LEVEL_LABELS[member.access?.domain_access?.[domain.key] || "no_access"]}</span></div>)}</div></td><td className="px-3 py-4 text-xs text-slate-600">{formatDate(member.activated_at, workspaceTimezone, workspaceLocale, workspaceDateFormat)}</td><td className="px-3 py-4">
                  {member.membership_status === "revoked" ? (
                    <span className="text-xs text-slate-400">—</span>
                  ) : (
                    <div className="flex min-w-[180px] flex-col items-start gap-2">
                      <button
                        type="button"
                        disabled={saving || !canManage}
                        title={!canManage ? governanceActionDisabledReason : undefined}
                        onClick={() => setSelectedUserId(member.user_id)}
                        className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-medium hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50"
                      >
                        Edit identity / access
                      </button>
                      {member.membership_status === "active" ? (
                        <button
                          type="button"
                          disabled={saving || !canManage || member.user_id === user.id}
                          title={member.user_id === user.id ? "You cannot suspend your own workspace membership." : !canManage ? governanceActionDisabledReason : undefined}
                          onClick={() => void handleLifecycle(member, "suspended")}
                          className="rounded-lg border border-amber-300 px-3 py-1.5 text-xs font-medium text-amber-800 hover:bg-amber-50 disabled:cursor-not-allowed disabled:opacity-50"
                        >
                          Suspend
                        </button>
                      ) : null}
                      {member.membership_status === "suspended" ? (
                        <button
                          type="button"
                          disabled={saving || !canManage}
                          title={!canManage ? governanceActionDisabledReason : undefined}
                          onClick={() => void handleLifecycle(member, "active")}
                          className="rounded-lg border border-emerald-300 px-3 py-1.5 text-xs font-medium text-emerald-800 hover:bg-emerald-50 disabled:cursor-not-allowed disabled:opacity-50"
                        >
                          Reactivate
                        </button>
                      ) : null}
                      {member.user_id !== user.id ? (
                        <button
                          type="button"
                          disabled={saving || !canManage}
                          title={!canManage ? governanceActionDisabledReason : undefined}
                          onClick={() => void handleRevokeMember(member)}
                          className="rounded-lg border border-rose-200 px-3 py-1.5 text-xs font-medium text-rose-700 hover:bg-rose-50 disabled:cursor-not-allowed disabled:opacity-50"
                        >
                          Revoke membership
                        </button>
                      ) : null}
                      {!canManage ? (
                        <p className="max-w-[190px] text-[11px] leading-4 text-slate-500">
                          {governanceActionDisabledReason}
                        </p>
                      ) : null}
                    </div>
                  )}
                </td></tr>)}</tbody></table></div>
          )}
        </section>

        {selectedMember && canManage ? (
          <section className="rounded-3xl border border-slate-200 bg-white p-6 shadow-sm">
            <div className="mb-5 flex items-center justify-between gap-3"><div><div className="text-xs font-semibold uppercase tracking-wider text-slate-500">Member access governance</div><h2 className="mt-1 text-xl font-semibold">Edit {selectedMember.name || selectedMember.email}</h2><p className="mt-1 text-sm text-slate-600">Identity metadata and member-specific domain access can be revised independently. The linked TTL system profile remains unchanged.</p></div><button type="button" onClick={() => setSelectedUserId(null)} className="rounded-lg border border-slate-300 px-3 py-2 text-sm">Close</button></div>
            <form onSubmit={handleSaveMember} className="space-y-5">
              <div className="grid gap-3 md:grid-cols-3"><label className="text-sm"><span className="mb-1 block font-medium">Designation</span><input value={editDesignation} onChange={(event) => setEditDesignation(event.target.value)} maxLength={160} className="w-full rounded-lg border border-slate-300 px-3 py-2" /></label><label className="text-sm"><span className="mb-1 block font-medium">Department</span><input value={editDepartment} onChange={(event) => setEditDepartment(event.target.value)} maxLength={120} className="w-full rounded-lg border border-slate-300 px-3 py-2" /></label><label className="text-sm"><span className="mb-1 block font-medium">Membership description</span><input value={editDescription} onChange={(event) => setEditDescription(event.target.value)} maxLength={2000} className="w-full rounded-lg border border-slate-300 px-3 py-2" /></label></div>
              <section className="rounded-xl border border-indigo-200 bg-indigo-50/20 p-4">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div>
                    <div className="font-semibold">Domain access configuration</div>
                    {selectedMemberHasImmutableOwnerBaseline ? (
                      <p className="mt-2 rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs leading-5 text-slate-600">
                        This canonical system access baseline is immutable and cannot be replaced through ordinary member editing. Eligible elevated-permission requests remain available below and require an independent Workspace Administrator decision.
                      </p>
                    ) : null}
                    <p className="mt-1 text-xs text-slate-600">
                      Linked profile: {selectedMember.access?.profile?.profile_name || "Manual / no reusable profile"} · Assignment #{selectedMember.access?.assignment_id ?? "—"} · Version {selectedMember.access?.assignment_version ?? "—"}.
                      These settings apply to this member only; the original TTL-maintained profile is not modified.
                    </p>
                  </div>
                  <span className="rounded-full border border-indigo-200 bg-white px-2.5 py-1 text-[11px] font-semibold text-indigo-800">Member-specific revision</span>
                </div>
                <div className="mt-4 grid gap-3 sm:grid-cols-2">
                  {TTL_DOMAINS.map((domain) => (
                    <label key={domain.key} className="block rounded-lg border border-slate-200 bg-white p-3 text-sm">
                      <span className="mb-2 block font-medium text-slate-800">{domain.label}</span>
                      <select value={editDomainAccess[domain.key]}
                        onChange={(event) => setEditDomainAccess((current) => ({ ...current, [domain.key]: event.target.value as AdministrationV2AccessLevel }))}
                        disabled={selectedMemberHasImmutableOwnerBaseline || editAccessSubmitting || selectedMember.membership_status !== "active"}
                        className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 disabled:bg-slate-50">
                        <option value="no_access">No Access</option>
                        <option value="read_only">Read-only</option>
                        <option value="operating">Operating</option>
                      </select>
                    </label>
                  ))}
                </div>
                <div className="mt-4 rounded-lg border border-slate-200 bg-white p-3">
                  <div className="font-medium text-sm">Resource scopes preserved</div>
                  <div className="mt-2 flex flex-wrap gap-2">
                    {selectedMember.access?.scopes?.length ? selectedMember.access.scopes.map((scope: any, index: number) => (
                      <span key={String(scope.id ?? index)} className="rounded-full bg-slate-100 px-3 py-1 text-xs text-slate-700">{scopeDescription(scope)}</span>
                    )) : <span className="text-xs text-slate-500">No resource-scope rows were returned.</span>}
                  </div>
                  <p className="mt-2 text-xs text-slate-500">This update preserves each existing domain scope and does not broaden resource-level assignments.</p>
                </div>
                <label className="mt-4 block text-sm">
                  <span className="mb-1 block font-medium">Reason for access change *</span>
                  <textarea value={editAccessReason} disabled={selectedMemberHasImmutableOwnerBaseline} onChange={(event) => setEditAccessReason(event.target.value)} minLength={10} maxLength={2000} rows={2}
                    className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2"
                    placeholder="Explain the member responsibilities and why these domain access levels are required." />
                </label>
                {editAccessError ? <div className="mt-3"><WorkspaceRequestFailureNotice error={editAccessError} areaLabel="member domain access revision" fallbackMessage="The member-specific access revision could not be saved. Refresh the member and retry." /></div> : null}
                <div className="mt-4 flex flex-wrap items-center justify-between gap-3">
                  <p className="max-w-3xl text-xs leading-5 text-slate-500">Changing the matrix creates a new assignment version and retains the old one in history. Existing elevated permission requests and grants are revoked on the old assignment; protected actions must be requested and independently approved again.</p>
                  <button type="button" onClick={() => void handleSaveMemberDomainAccess()}
                    disabled={selectedMemberHasImmutableOwnerBaseline || editAccessSubmitting || saving || editAccessReason.trim().length < 10 || selectedMember.membership_status !== "active"}
                    className="rounded-xl bg-indigo-700 px-5 py-2.5 text-sm font-semibold text-white hover:bg-indigo-800 disabled:cursor-not-allowed disabled:opacity-40">
                    {editAccessSubmitting ? "Saving access revision…" : "Save domain access"}
                  </button>
                </div>
              </section>
              <div className="rounded-xl border border-slate-200 p-4"><div className="font-medium">Current resource scopes retained</div><div className="mt-2 flex flex-wrap gap-2">{selectedMember.access?.scopes?.length ? selectedMember.access.scopes.map((scope: any, index: number) => <span key={`${scope.id || index}`} className="rounded-full bg-slate-100 px-3 py-1 text-xs text-slate-700">{scopeDescription(scope)}</span>) : <span className="text-xs text-slate-500">Workspace scope will be used.</span>}</div><p className="mt-2 text-xs text-slate-500">This editor preserves existing scopes. It does not broaden narrower resource assignments.</p></div>

              <section className="rounded-xl border border-indigo-200 bg-indigo-50/30 p-4">
                <div className="font-medium">Elevated permission request <span className="text-xs font-normal text-slate-500">(optional)</span></div>
                <p className="mt-1 text-xs leading-5 text-slate-600">
                  Select one domain, one elevated action and an existing resource scope for this member. A request remains pending until independently approved; it does not change Operating access or replace the current assignment. IIS reviewer, approver and case permissions remain governed by the IIS workflow and are managed there.
                </p>
                {editElevatedDomainOptions.length === 0 ? (
                  <p className="mt-3 rounded-lg bg-white/80 p-3 text-xs text-slate-600">
                    No active Operating base-access scope is available for a generic elevated request. Assign the appropriate domain access first. IIS is intentionally excluded from this generic selector.
                  </p>
                ) : (
                  <>
                    <div className="mt-3 grid gap-3 md:grid-cols-3">
                      <label className="block text-sm">
                        <span className="mb-1 block font-medium">Domain</span>
                        <select
                          value={editElevatedDomain}
                          onChange={(event) => {
                            const nextDomain = event.target.value as MemberElevatedDomain;
                            setEditElevatedDomain(nextDomain);
                            setEditElevatedAction(ELEVATED_PERMISSION_DOMAIN_ACTIONS[nextDomain][0]);
                            setEditElevatedScopeId("");
                            setEditElevatedError(null);
                          }}
                          className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2"
                        >
                          {editElevatedDomainOptions.map((domain) => (
                            <option key={domain} value={domain}>
                              {TTL_DOMAINS.find((item) => item.key === domain)?.label || domain}
                            </option>
                          ))}
                        </select>
                      </label>
                      <label className="block text-sm">
                        <span className="mb-1 block font-medium">Elevated action</span>
                        <select
                          value={editElevatedAction}
                          onChange={(event) => setEditElevatedAction(event.target.value as AdministrationV2ElevatedAction)}
                          className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2"
                        >
                          {editElevatedActions.map((action) => (
                            <option key={action} value={action}>{ELEVATED_PERMISSION_LABELS[action]}</option>
                          ))}
                        </select>
                      </label>
                      <label className="block text-sm">
                        <span className="mb-1 block font-medium">Existing resource scope</span>
                        <select
                          value={editElevatedScopeId}
                          onChange={(event) => setEditElevatedScopeId(event.target.value)}
                          className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2"
                        >
                          {editElevatedScopes.map((scope) => (
                            <option key={scope.id} value={String(scope.id)}>{scopeDescription(scope)}</option>
                          ))}
                        </select>
                      </label>
                    </div>
                    <label className="mt-3 block text-sm">
                      <span className="mb-1 block font-medium">Justification *</span>
                      <textarea
                        value={editElevatedReason}
                        onChange={(event) => setEditElevatedReason(event.target.value)}
                        minLength={10}
                        maxLength={2000}
                        rows={2}
                        className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2"
                        placeholder="Explain why this member needs the selected elevated action in this domain and scope."
                      />
                    </label>
                    {editElevatedDuplicate ? (
                      <p className="mt-3 rounded-lg bg-amber-50 p-3 text-xs text-amber-800">
                        A pending or live elevated grant already exists for this exact domain, action and resource scope. Resolve it in Roles & Permissions before requesting another.
                      </p>
                    ) : null}
                    {editElevatedError ? (
                      <div className="mt-3">
                        <WorkspaceRequestFailureNotice
                          error={editElevatedError}
                          areaLabel="elevated permission request"
                          fallbackMessage="The elevated permission request could not be created. Confirm that the selected member has active base access in this domain and scope, then refresh."
                        />
                      </div>
                    ) : null}
                    <button
                      type="button"
                      onClick={() => void handleRequestMemberElevatedPermission()}
                      disabled={
                        editElevatedSubmitting ||
                        editElevatedReason.trim().length < 10 ||
                        !editElevatedScopeId ||
                        editElevatedDuplicate
                      }
                      className="mt-3 rounded-lg bg-slate-900 px-4 py-2 text-sm font-semibold text-white disabled:cursor-not-allowed disabled:opacity-40"
                    >
                      {editElevatedSubmitting ? "Submitting request…" : "Request elevated permission"}
                    </button>
                  </>
                )}
                {(selectedMember.access?.elevated_permissions || []).filter((grant: any) =>
                  grant.domain === editElevatedDomain && ["pending_approval", "active", "suspended"].includes(grant.status)
                ).length ? (
                  <div className="mt-3 space-y-1 rounded-lg bg-white/80 p-3 text-xs">
                    <div className="font-medium">Existing requests and grants in this domain</div>
                    {(selectedMember.access?.elevated_permissions || []).filter((grant: any) =>
                      grant.domain === editElevatedDomain && ["pending_approval", "active", "suspended"].includes(grant.status)
                    ).map((grant: any) => (
                      <div key={grant.id} className="flex flex-wrap items-center gap-2">
                        <span>{getElevatedPermissionLabel(grant.domain, grant.action as AdministrationV2ElevatedAction)}</span>
                        <StatusPill value={grant.status} />
                        <span className="text-slate-500">{scopeDescription(grant.scope)}</span>
                      </div>
                    ))}
                  </div>
                ) : null}
              </section>
              <div className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-100 pt-4"><p className="max-w-3xl text-xs text-slate-500">Identity metadata is saved separately from the member-specific domain access revision above.</p><button type="submit" disabled={saving || selectedMember.membership_status === "revoked"} className="rounded-xl bg-slate-900 px-5 py-2.5 text-sm font-semibold text-white disabled:opacity-50">{saving ? "Saving…" : "Save identity changes"}</button></div>
            </form>
          </section>
        ) : null}

        {selectedMember && canManage ? (
          <section className="rounded-3xl border border-slate-200 bg-white p-6 shadow-sm">
            <div className="mb-4">
              <div className="text-xs font-semibold uppercase tracking-wider text-slate-500">Access history & governance</div>
              <h2 className="mt-1 text-xl font-semibold">Assignment history · {selectedMember.name || selectedMember.email}</h2>
              <p className="mt-1 text-sm text-slate-600">Historical access assignments are retained separately from the current membership state.</p>
            </div>
            {historyLoading ? <div className="text-sm text-slate-500">Loading access history…</div> : null}
            {historyError ? <WorkspaceRequestFailureNotice error={historyError} areaLabel="member access history" fallbackMessage="TTL could not retrieve member access history. Refresh this section or contact your workspace administrator." /> : null}
            {memberHistory ? (
              <>
                <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
                  {[["Created", memberHistory.lifecycle_markers?.created_at], ["Activated", memberHistory.lifecycle_markers?.activated_at], ["Suspended", memberHistory.lifecycle_markers?.suspended_at], ["Revoked", memberHistory.lifecycle_markers?.revoked_at]].map(([label, value]) => (
                    <div key={String(label)} className="rounded-xl bg-slate-50 p-3"><div className="text-xs text-slate-500">{label}</div><div className="mt-1 text-sm font-medium">{formatDate(value as string | null, workspaceTimezone, workspaceLocale, workspaceDateFormat)}</div></div>
                  ))}
                </div>
                {memberHistory.lifecycle_markers?.latest_reason ? <p className="mt-3 text-sm text-slate-600"><span className="font-medium">Latest lifecycle reason:</span> {memberHistory.lifecycle_markers.latest_reason}</p> : null}
                <div className="mt-5 space-y-4">
                  {(memberHistory.access_assignment_versions || []).length === 0 ? (
                    <div className="rounded-xl bg-slate-50 p-4 text-sm text-slate-500">No access assignment history is recorded for this membership.</div>
                  ) : memberHistory.access_assignment_versions.map((assignment: any) => {
                    const elevatedRequests = assignment.elevated_permissions || [];
                    const pendingRequests = elevatedRequests.filter((item: any) => item.status === "pending_approval");
                    const description = assignmentDescription(assignment);
                    return (
                      <article key={assignment.assignment_id} className="overflow-hidden rounded-2xl border border-slate-200 bg-white">
                        <div className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-100 bg-slate-50/70 px-4 py-4">
                          <div className="min-w-0">
                            <h3 className="font-semibold text-slate-900">{assignmentTitle(assignment)}</h3>
                            <p className="mt-1 text-xs text-slate-500">
                              {assignment.profile?.profile_name ? "Published access profile" : assignment.baseline_code ? "Canonical access baseline" : humanizeGovernanceValue(assignment.assignment_source || "Manual assignment")}
                              {assignment.profile?.version_number ? ` · Version ${assignment.profile.version_number}` : ""}
                            </p>
                          </div>
                          <StatusPill value={assignment.assignment_status || "unknown"} />
                        </div>
                        <div className="space-y-4 p-4">
                          <div className="grid gap-3 sm:grid-cols-2">
                            <div className="rounded-xl border border-slate-100 px-3 py-2.5">
                              <div className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">Created</div>
                              <div className="mt-1 text-sm font-medium text-slate-800">{formatDate(assignment.created_at, workspaceTimezone, workspaceLocale, workspaceDateFormat)}</div>
                            </div>
                            <div className="rounded-xl border border-slate-100 px-3 py-2.5">
                              <div className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">Access source</div>
                              <div className="mt-1 text-sm font-medium text-slate-800">{assignment.profile?.profile_name || (assignment.baseline_code ? "TTL-managed baseline" : humanizeGovernanceValue(assignment.assignment_source || "Manual"))}</div>
                            </div>
                          </div>
                          {description ? <p className="text-sm leading-6 text-slate-600">{description}</p> : null}
                          <div>
                            <div className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-500">Workspace domain access</div>
                            <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
                              {Object.entries(assignment.configured_domain_access || assignment.domain_access || {}).map(([domain, level]) => (
                                <div key={domain} className="flex items-center justify-between gap-2 rounded-lg bg-slate-50 px-3 py-2.5 text-xs">
                                  <span className="text-slate-600">{governanceDomainLabel(domain)}</span>
                                  <span className="font-semibold text-slate-800">{DOMAIN_ACCESS_LEVEL_LABELS[level as AdministrationV2AccessLevel] || humanizeGovernanceValue(level)}</span>
                                </div>
                              ))}
                            </div>
                          </div>
                          {elevatedRequests.length ? (
                            <section className="space-y-3 border-t border-slate-100 pt-4">
                              <div className="flex flex-wrap items-center justify-between gap-2">
                                <div>
                                  <h4 className="font-semibold text-slate-900">Elevated permission requests</h4>
                                  <p className="mt-0.5 text-xs text-slate-500">These permissions are separate from base domain access.</p>
                                </div>
                                {pendingRequests.length ? (
                                  <span className="inline-flex rounded-full border border-amber-200 bg-amber-50 px-2.5 py-1 text-xs font-semibold text-amber-800">
                                    {pendingRequests.length} awaiting approval
                                  </span>
                                ) : null}
                              </div>
                              <div className="grid gap-3 lg:grid-cols-2">
                                {elevatedRequests.map((item: any) => {
                                  const actionLabel = getElevatedPermissionLabel(item.domain, item.action);
                                  const domainLabel = governanceDomainLabel(item.domain);
                                  return (
                                    <article key={item.id} className="rounded-xl border border-slate-200 bg-white p-3.5">
                                      <div className="flex flex-wrap items-start justify-between gap-2">
                                        <div>
                                          <div className="font-semibold text-slate-900">{domainLabel} · {actionLabel}</div>
                                          <div className="mt-1 text-xs text-slate-500">{scopeDescription(item.scope)}</div>
                                        </div>
                                        <StatusPill value={item.status || "unknown"} />
                                      </div>
                                      <div className="mt-3 grid gap-2 sm:grid-cols-2">
                                        <div className="rounded-lg bg-slate-50 px-3 py-2">
                                          <div className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">Requested</div>
                                          <div className="mt-1 text-xs font-medium text-slate-800">{formatDate(item.requested_at, workspaceTimezone, workspaceLocale, workspaceDateFormat)}</div>
                                        </div>
                                        {item.effective_at ? (
                                          <div className="rounded-lg bg-slate-50 px-3 py-2">
                                            <div className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">Effective</div>
                                            <div className="mt-1 text-xs font-medium text-slate-800">{formatDate(item.effective_at, workspaceTimezone, workspaceLocale, workspaceDateFormat)}</div>
                                          </div>
                                        ) : null}
                                      </div>
                                      {item.reason ? <div className="mt-3"><div className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">Justification</div><p className="mt-1 text-sm leading-5 text-slate-600">{item.reason}</p></div> : null}
                                      {item.decision_reason ? <div className="mt-3 rounded-lg border border-emerald-100 bg-emerald-50/50 p-3"><div className="text-[10px] font-semibold uppercase tracking-wide text-slate-600">Decision notes</div><p className="mt-1 text-sm leading-5 text-slate-700">{item.decision_reason}</p></div> : null}
                                      {item.revocation_reason ? <div className="mt-3 rounded-lg border border-rose-100 bg-rose-50/50 p-3"><div className="text-[10px] font-semibold uppercase tracking-wide text-rose-700">Revocation notes</div><p className="mt-1 text-sm leading-5 text-rose-800">{item.revocation_reason}</p></div> : null}
                                    </article>
                                  );
                                })}
                              </div>
                            </section>
                          ) : null}
                        </div>
                      </article>
                    );
                  })}
                </div>
                {memberHistory.event_log_available === false ? <p className="mt-4 rounded-lg bg-amber-50 p-3 text-xs text-amber-800">{memberHistory.event_log_note || "Detailed audit-event browsing is not available in this batch. The assignment versions and lifecycle markers shown above are retained."}</p> : null}
              </>
            ) : null}
          </section>
        ) : null}

        {canProposeInvitations && !canInviteByPlan ? (
          <section className="rounded-2xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900">
            {inviteEntitlement.state === "loading"
              ? "Verifying the workspace member-invitation entitlement…"
              : "Member invitations are not currently included or could not be verified for this workspace. Existing memberships and invitation records remain available."}
            {inviteEntitlement.state === "error" ? (
              <button type="button" onClick={inviteEntitlement.refresh} className="ml-2 underline">Retry verification</button>
            ) : null}
          </section>
        ) : null}

        {canProposeInvitations ? (
          <section className="rounded-3xl border border-slate-200 bg-white p-6 shadow-sm">
            <div className="mb-4"><div className="text-xs font-semibold uppercase tracking-wider text-slate-500">Membership lifecycle</div><h2 className="mt-1 text-xl font-semibold">Invitation register</h2><p className="mt-1 text-sm text-slate-600">Invitation statuses distinguish proposed, delivered, accepted, expired and revoked states. No raw invitation token is displayed after creation.</p></div>
            {invitesError ? <WorkspaceRequestFailureNotice error={invitesError} areaLabel="invitation register" fallbackMessage="TTL could not retrieve invitation records for this workspace. The member register remains available; refresh to retry." /> : null}
            {!invitesError && invites.length === 0 ? <div className="rounded-xl bg-slate-50 p-5 text-sm text-slate-500">No invitation records.</div> : null}
            {!invitesError && invites.length > 0 ? <div className="overflow-x-auto"><table className="min-w-full text-sm"><thead className="bg-slate-50 text-left text-xs uppercase tracking-wide text-slate-500"><tr><th className="px-3 py-3">Invitee</th><th className="px-3 py-3">Status</th><th className="px-3 py-3">Configuration</th><th className="px-3 py-3">Created / expires</th><th className="px-3 py-3">Elevated requests</th><th className="px-3 py-3">Action</th></tr></thead><tbody>{invites.map((invite) => <tr key={invite.id} className="border-t border-slate-100 align-top"><td className="px-3 py-4"><div className="font-medium">{invite.full_name || invite.email}</div><div className="text-xs text-slate-500">{invite.email}</div><div className="mt-1 text-[11px] text-slate-400">Invitation #{invite.id}</div></td><td className="px-3 py-4"><StatusPill value={invite.invitation_status || invite.status} /></td><td className="px-3 py-4"><div className="text-xs text-slate-600">{invite.proposed_access?.profile ? invite.proposed_access.profile.profile_name : "Profile metadata unavailable"}</div><div className="mt-1 text-xs text-slate-500">{Object.values(invite.proposed_access?.domain_access || {}).filter((value) => value !== "no_access").length} domain(s) with base access</div></td><td className="px-3 py-4 text-xs text-slate-600"><div>{formatDate(invite.created_at, workspaceTimezone, workspaceLocale, workspaceDateFormat)}</div><div className="mt-1 text-slate-400">Expires {formatDate(invite.expires_at, workspaceTimezone, workspaceLocale, workspaceDateFormat)}</div></td><td className="px-3 py-4 text-xs">{invite.proposed_access?.elevated_permissions?.length ? invite.proposed_access.elevated_permissions.map((item) => <div key={item.id} className="mb-1"><span className="font-medium">{item.action}</span> · <StatusPill value={item.status} /></div>) : <span className="text-slate-400">None</span>}</td><td className="px-3 py-4">{invite.status === "pending" ? <button type="button" disabled={saving} onClick={() => void handleRevokeInvite(invite)} className="rounded-lg border border-rose-200 px-3 py-1.5 text-xs font-medium text-rose-700 hover:bg-rose-50">Revoke invitation</button> : <span className="text-xs text-slate-400">—</span>}</td></tr>)}</tbody></table></div> : null}
          </section>
        ) : null}

        <footer className="rounded-2xl border border-slate-200 bg-white px-5 py-4 text-xs leading-5 text-slate-500">Membership identity and lifecycle are separate from reusable role profiles. IEAN external participants are not workspace members. Detailed audit-event browsing and database RLS/privilege hardening remain in the separately agreed security stage.</footer>
      </main>
    </div>
  );
}


export default function WorkspaceMembersPage() {
  return (
    <EntitlementPageGate
      entitlementKey="feature.administration.page.members.access"
      featureLabel="Members"
    >
      <WorkspaceMembersPageContent />
    </EntitlementPageGate>
  );
}
