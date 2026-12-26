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
  type AdministrationV2FounderBootstrapStatus,
  type AdministrationV2MembershipStatus,
  type AdministrationV2ProfileVersion,
  type AdministrationV2ScopeKind,
  type WorkspaceInviteV2,
  type WorkspaceMemberV2,
} from "../../../../lib/api";
import { TTL_DOMAINS } from "../../../../components/administration-access-v2/shared/domainCatalog";
import { DOMAIN_ACCESS_LEVELS, DOMAIN_ACCESS_LEVEL_LABELS } from "../../../../components/administration-access-v2/shared/accessLevels";
import { ELEVATED_PERMISSION_LABELS, ELEVATED_PERMISSION_DOMAIN_ACTIONS } from "../../../../components/administration-access-v2/shared/elevatedPermissions";

const DEFAULT_DOMAIN_ACCESS = Object.fromEntries(
  TTL_DOMAINS.map((item) => [item.key, "no_access"]),
) as Record<AdministrationV2DomainKey, AdministrationV2AccessLevel>;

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

function scopeDescription(scope: any) {
  if (!scope) return "Workspace";
  if (scope.scope_kind === "workspace") return scope.domain ? `Workspace · ${scope.domain.replace(/_/g, " ")}` : "Workspace";
  return `${scope.scope_kind} · ${scope.resource_kind || "resource"} ${scope.resource_id || ""}`.trim();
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
  const [founderBootstrapStatus, setFounderBootstrapStatus] = useState<AdministrationV2FounderBootstrapStatus | null>(null);
  const [founderBootstrapReason, setFounderBootstrapReason] = useState("One-time founder authority bootstrap for the active Workspace Owner V2 baseline.");
  const canManage = Boolean(
    workspaceAuthorization?.membership_status === "active" &&
    workspaceAuthorization?.capabilities?.includes("membership.manage") &&
    workspaceAuthorization?.elevated_actions?.some(([domain, action]) => domain === "administration" && action === "administer")
  );
  const inviteEntitlement = useWorkspacePageAccessV2(
    workspaceId ?? 0,
    "feature.administration.members.invite",
  );
  const canInviteByPlan = inviteEntitlement.state === "disabled" ||
    (inviteEntitlement.state === "ready" && isPageAccessGranted(inviteEntitlement.decision));

  const [members, setMembers] = useState<WorkspaceMemberV2[]>([]);
  const [invites, setInvites] = useState<WorkspaceInviteV2[]>([]);
  const [accessProfiles, setAccessProfiles] = useState<AdministrationV2AccessProfile[]>([]);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [issuedInviteLink, setIssuedInviteLink] = useState<string | null>(null);
  const [selectedUserId, setSelectedUserId] = useState<number | null>(null);
  const [memberHistory, setMemberHistory] = useState<any | null>(null);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [historyError, setHistoryError] = useState<unknown>(null);

  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState("");
  const [designation, setDesignation] = useState("");
  const [department, setDepartment] = useState("");
  const [description, setDescription] = useState("");
  const [expiresInDays, setExpiresInDays] = useState(7);
  const [inviteProfileVersionId, setInviteProfileVersionId] = useState("");
  const [inviteAccess, setInviteAccess] = useState(DEFAULT_DOMAIN_ACCESS);
  const [inviteScopeKind, setInviteScopeKind] = useState<AdministrationV2ScopeKind>("workspace");
  const [inviteResourceKind, setInviteResourceKind] = useState("");
  const [inviteResourceId, setInviteResourceId] = useState("");
  const [elevatedDomain, setElevatedDomain] = useState<AdministrationV2DomainKey>("claim_operations");
  const [elevatedAction, setElevatedAction] = useState<AdministrationV2ElevatedAction>("approve");
  const [elevatedReason, setElevatedReason] = useState("");

  const [editAccess, setEditAccess] = useState(DEFAULT_DOMAIN_ACCESS);
  const [editDesignation, setEditDesignation] = useState("");
  const [editDepartment, setEditDepartment] = useState("");
  const [editDescription, setEditDescription] = useState("");
  const [editReason, setEditReason] = useState("Administrative access review and reassignment.");
  const [editElevatedDomain, setEditElevatedDomain] = useState<MemberElevatedDomain>("claim_operations");
  const [editElevatedAction, setEditElevatedAction] = useState<AdministrationV2ElevatedAction>("approve");
  const [editElevatedScopeId, setEditElevatedScopeId] = useState("");
  const [editElevatedReason, setEditElevatedReason] = useState("");
  const [editElevatedSubmitting, setEditElevatedSubmitting] = useState(false);
  const [editElevatedError, setEditElevatedError] = useState<unknown>(null);




  const selectedMember = useMemo(
    () => members.find((item) => item.user_id === selectedUserId) ?? null,
    [members, selectedUserId],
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
  const editElevatedActions = ELEVATED_PERMISSION_DOMAIN_ACTIONS[editElevatedDomain] as readonly AdministrationV2ElevatedAction[];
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
    if (!editElevatedScopes.some((scope) => String(scope.id) === editElevatedScopeId)) {
      setEditElevatedScopeId(String(editElevatedScopes[0]?.id ?? ""));
    }
  }, [editElevatedScopes, editElevatedScopeId]);

  const selectedInviteProfileVersion = useMemo(() => {
    const versionId = Number(inviteProfileVersionId);
    if (!Number.isSafeInteger(versionId) || versionId <= 0) return null;
    for (const profile of accessProfiles) {
      if (profile.status !== "active") continue;
      const version = profile.versions.find((item) => item.id === versionId && item.status === "published");
      if (version) return { profile, version };
    }
    return null;
  }, [accessProfiles, inviteProfileVersionId]);

  const loadPage = useCallback(async () => {
    if (!workspaceId) return;
    setLoading(true);
    setError(null);
    setWorkspaceAuthorization(null);
    setFounderBootstrapStatus(null);
    try {
      const [memberRows, inviteRows, profileRows, authorization, bootstrapStatus] = await Promise.all([
        api.listWorkspaceMembersV2(workspaceId),
        api.listWorkspaceInvitesV2(workspaceId).catch(() => []),
        api.listWorkspaceAccessProfilesV2(workspaceId).catch(() => []),
        api.getWorkspaceAuthorizationV2(workspaceId).catch(() => null),
        api.getFounderBootstrapStatusV2(workspaceId).catch(() => null),
      ]);
      setMembers(memberRows);
      setInvites(inviteRows);
      setAccessProfiles(profileRows);
      setWorkspaceAuthorization(authorization);
      setFounderBootstrapStatus(bootstrapStatus);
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
    setEditAccess({ ...DEFAULT_DOMAIN_ACCESS, ...(selectedMember.access?.domain_access || {}) });
    setEditDesignation(selectedMember.organizational_designation || "");
    setEditDepartment(selectedMember.department || "");
    setEditDescription(selectedMember.membership_description || "");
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
      setNotice(`${TTL_DOMAINS.find((item) => item.key === result.domain)?.label || result.domain} · ${ELEVATED_PERMISSION_LABELS[result.action]} is pending independent approval for ${selectedMember.name || selectedMember.email}. Existing access remains unchanged.`);
      await loadPage();
    } catch (err) {
      setEditElevatedError(err);
    } finally {
      setEditElevatedSubmitting(false);
    }
  }

  async function handleFounderBootstrap() {
    if (!workspaceId || !founderBootstrapStatus?.eligible) return;
    setSaving(true);
    setError(null);
    setNotice(null);
    try {
      const result = await api.bootstrapFounderAuthorityV2(workspaceId, founderBootstrapReason.trim());
      if (!result.assignment_preserved || !result.independent_approval_policy_unchanged) {
        throw new Error("Founder bootstrap response failed its preservation/SoD contract.");
      }
      setNotice(`Founder authority bootstrapped with ${result.permission_count} workspace-scoped action grants. Assignment ${result.assignment_id} v${result.assignment_version} was preserved.`);
      await loadPage();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Founder authority bootstrap failed.");
    } finally {
      setSaving(false);
    }
  }

  async function handleInvite(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!workspaceId) return;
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
      const profileOverrides = selectedInviteProfileVersion
        ? TTL_DOMAINS
            .filter((domain) => inviteAccess[domain.key] !== selectedInviteProfileVersion.version.domain_access[domain.key])
            .map((domain) => ({ domain: domain.key, access_level: inviteAccess[domain.key] }))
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
        profile_overrides: profileOverrides,
        domain_access: selectedInviteProfileVersion
          ? []
          : TTL_DOMAINS.map((item) => ({ domain: item.key, access_level: inviteAccess[item.key] })),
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
      setInviteAccess(DEFAULT_DOMAIN_ACCESS);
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
    if (!workspaceId || !window.confirm(`Revoke the invitation for ${invite.email}?`)) return;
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
      const accessChanged = TTL_DOMAINS.some(
        (domain) => (selectedMember.access?.domain_access?.[domain.key] || "no_access") !== editAccess[domain.key],
      );
      const liveElevatedGrants = ((selectedMember.access as any)?.elevated_permissions || []).filter(
        (grant: any) => ["pending_approval", "active", "suspended"].includes(grant.status),
      );
      await api.updateWorkspaceMemberIdentityV2(workspaceId, selectedMember.user_id, {
        organizational_designation: editDesignation.trim() || null,
        department: editDepartment.trim() || null,
        membership_description: editDescription.trim() || null,
      });
      if (selectedMember.access?.baseline_code) {
        setNotice(
      
    `Member identity updated. Canonical system baseline '${selectedMember.access.baseline_code}' was preserved and not replaced.`,
        );
        await loadPage();
        return;
      }

      if (!accessChanged) {
      
  setNotice("Member identity updated. The existing access assignment and elevated grant history were left unchanged.");
        await loadPage();
        return;
      }
      if (liveElevatedGrants.length > 0) {
        setNotice("Member identity updated. Base-access changes were not applied because this assignment has pending, active or suspended elevated grants. Resolve those grants through the Roles review workflow first; no assignment or grant history was replaced.");
        await loadPage();
        return;
      }
      const scopes = (selectedMember.access?.scopes || []).map((scope: any) => ({
        scope_kind: scope.scope_kind,
        resource_kind: scope.resource_kind,
        resource_id: scope.resource_id,
        domain: scope.domain,
        effective_at: scope.effective_at,
        expires_at: scope.expires_at,
      }));
      await api.replaceWorkspaceMemberAccessV2(workspaceId, selectedMember.user_id, {
        domain_access: TTL_DOMAINS.map((item) => ({ domain: item.key, access_level: editAccess[item.key] })),
        scopes: scopes.length ? scopes : [{ scope_kind: "workspace" }],
        elevated_permissions: [],
        reason: editReason.trim(),
      });
      setNotice("Member identity and base-access assignment updated. No elevated permissions were requested or copied to the new assignment.");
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
        {notice ? <div role="status" className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-800">{notice}</div> : null}
        {founderBootstrapStatus?.eligible ? (
          <section className="rounded-2xl border border-amber-200 bg-white p-5">
            <div className="text-sm font-semibold text-slate-900">One-time founder authority bootstrap</div>
            <p className="mt-1 max-w-3xl text-sm leading-6 text-slate-600">This controlled operation grants the catalogue-approved elevated actions only to the active designated owner in this workspace. It does not replace the owner’s current assignment and does not change independent approval requirements for future member requests.</p>
            <label className="mt-3 block text-sm"><span className="mb-1 block font-medium">Auditable reason</span><textarea value={founderBootstrapReason} onChange={(event) => setFounderBootstrapReason(event.target.value)} minLength={10} maxLength={2000} rows={2} className="w-full rounded-lg border border-slate-300 px-3 py-2" /></label>
            <button type="button" onClick={() => void handleFounderBootstrap()} disabled={saving || founderBootstrapReason.trim().length < 10} className="mt-3 rounded-xl bg-slate-900 px-5 py-2.5 text-sm font-semibold text-white disabled:opacity-50">{saving ? "Bootstrapping…" : "Bootstrap founder authority once"}</button>
          </section>
        ) : null}
        {founderBootstrapStatus?.completed ? (
          <section className="rounded-2xl border border-emerald-200 bg-white p-4 text-sm text-emerald-900">Founder authority bootstrap completed for this workspace (record #{founderBootstrapStatus.bootstrap_id}). The one-time operation is closed.</section>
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

        {canManage && canInviteByPlan ? (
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
                <label className="block text-sm font-medium" htmlFor="invite-profile-version">Reusable access profile (optional)</label>
                <select
                  id="invite-profile-version"
                  value={inviteProfileVersionId}
                  onChange={(event) => {
                    const nextId = event.target.value;
                    setInviteProfileVersionId(nextId);
                    const numericId = Number(nextId);
                    const found = accessProfiles.flatMap((profile) => profile.versions.map((version) => ({ profile, version })))
                      .find((item) => item.version.id === numericId && item.profile.status === "active" && item.version.status === "published");
                    setInviteAccess(found ? { ...DEFAULT_DOMAIN_ACCESS, ...found.version.domain_access } : DEFAULT_DOMAIN_ACCESS);
                  }}
                  className="mt-2 w-full rounded-lg border border-slate-300 px-3 py-2"
                >
                  <option value="">No reusable profile — configure manually</option>
                  {accessProfiles.filter((profile) => profile.status === "active").flatMap((profile) => profile.versions
                    .filter((version) => version.status === "published")
                    .map((version) => <option key={`${profile.id}-${version.id}`} value={version.id}>{profile.name} · v{version.version_number} ({profile.profile_type})</option>))}
                </select>
                {selectedInviteProfileVersion ? (
                  <p className="mt-2 text-xs text-slate-600">Selected immutable snapshot: <strong>{selectedInviteProfileVersion.profile.name} · v{selectedInviteProfileVersion.version.version_number}</strong>. Changes in the matrix below are stored as member-specific overrides and will not modify the reusable profile.</p>
                ) : (
                  <p className="mt-2 text-xs text-slate-500">Only active profiles with a published version can be selected. If profiles are unavailable to this account, configure the nine-domain matrix manually.</p>
                )}
              </div>

              <div>
                <div className="mb-3 flex flex-wrap items-end justify-between gap-2"><div><h3 className="font-semibold">{selectedInviteProfileVersion ? "Profile baseline and member-specific overrides" : "Nine-domain base access"}</h3><p className="text-xs text-slate-500">All domains default to No Access without a profile. Operating access does not confer Approve, Publish, Lock, Export or Administer.</p></div><label className="text-sm">Invitation expires in <select value={expiresInDays} onChange={(event) => setExpiresInDays(Number(event.target.value))} className="ml-2 rounded-lg border border-slate-300 px-2 py-1"><option value={7}>7 days</option><option value={14}>14 days</option><option value={30}>30 days</option></select></label></div>
                <div className="overflow-x-auto rounded-xl border border-slate-200">
                  <table className="min-w-full text-sm"><thead className="bg-slate-50 text-left text-xs uppercase tracking-wide text-slate-500"><tr><th className="px-4 py-3">Domain</th><th className="px-4 py-3">Base access</th></tr></thead><tbody>{TTL_DOMAINS.map((domain) => <tr key={domain.key} className="border-t border-slate-100"><td className="px-4 py-3 font-medium">{domain.label}</td><td className="px-4 py-2"><select value={inviteAccess[domain.key]} onChange={(event) => setInviteAccess((current) => ({ ...current, [domain.key]: event.target.value as AdministrationV2AccessLevel }))} className="w-full max-w-xs rounded-lg border border-slate-300 px-3 py-2">{DOMAIN_ACCESS_LEVELS.map((level) => <option key={level} value={level}>{DOMAIN_ACCESS_LEVEL_LABELS[level]}</option>)}</select></td></tr>)}</tbody></table>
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
                  <div className="mt-3 grid gap-3 sm:grid-cols-2"><label className="text-sm"><span className="mb-1 block">Domain</span><select value={elevatedDomain} onChange={(event) => { const nextDomain = event.target.value as MemberElevatedDomain; setElevatedDomain(nextDomain); setElevatedAction(ELEVATED_PERMISSION_DOMAIN_ACTIONS[nextDomain][0]); }} className="w-full rounded-lg border border-slate-300 px-3 py-2">{ELEVATED_DOMAINS.map((key) => <option key={key} value={key}>{TTL_DOMAINS.find((item) => item.key === key)?.label || key}</option>)}</select></label><label className="text-sm"><span className="mb-1 block">Action</span><select value={elevatedAction} onChange={(event) => setElevatedAction(event.target.value as AdministrationV2ElevatedAction)} className="w-full rounded-lg border border-slate-300 px-3 py-2">{inviteElevatedActions.map((action) => <option key={action} value={action}>{ELEVATED_PERMISSION_LABELS[action]}</option>)}</select></label></div>
                  <label className="mt-3 block text-sm"><span className="mb-1 block">Justification</span><textarea value={elevatedReason} onChange={(event) => setElevatedReason(event.target.value)} maxLength={2000} rows={2} className="w-full rounded-lg border border-slate-300 px-3 py-2" placeholder="At least 10 characters when requesting an elevated action" /></label>
                </div>
              </div>
              <div className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-100 pt-4"><p className="max-w-2xl text-xs text-slate-500">The system will retain a hashed token only. The plaintext invite link is returned once after creation for controlled sharing.</p><button type="submit" disabled={saving || !email.trim()} className="rounded-xl bg-slate-900 px-5 py-2.5 text-sm font-semibold text-white hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-50">{saving ? "Creating…" : "Create invitation proposal"}</button></div>
            </form>
          </section>
        ) : null}

        <section className="rounded-3xl border border-slate-200 bg-white p-6 shadow-sm">
          <div className="mb-4 flex flex-wrap items-center justify-between gap-3"><div><div className="text-xs font-semibold uppercase tracking-wider text-slate-500">Workspace identity registry</div><h2 className="mt-1 text-xl font-semibold">Members</h2><p className="mt-1 text-sm text-slate-600">Membership status is enforced by the shared workspace authorization boundary.</p></div><span className="text-xs text-slate-500">{members.length} records</span></div>
          {loading ? <div className="py-8 text-center text-sm text-slate-500">Loading membership registry…</div> : members.length === 0 ? <div className="rounded-xl bg-slate-50 p-6 text-sm text-slate-500">No workspace members found.</div> : (
            <div className="overflow-x-auto"><table className="min-w-full text-sm"><thead className="bg-slate-50 text-left text-xs uppercase tracking-wide text-slate-500"><tr><th className="px-3 py-3">Member</th><th className="px-3 py-3">Designation / Department</th><th className="px-3 py-3">Membership</th><th className="px-3 py-3">Access profile</th><th className="px-3 py-3">Activated</th><th className="px-3 py-3">Governance</th></tr></thead><tbody>{members.map((member) => <tr key={member.membership_id} className="border-t border-slate-100 align-top"><td className="px-3 py-4"><div className="font-semibold">{member.name || "Unnamed user"}</div><div className="mt-1 text-xs text-slate-500">{member.email}</div><div className="mt-1 text-[11px] text-slate-400">User #{member.user_id} · Membership #{member.membership_id}</div></td><td className="px-3 py-4"><div>{member.organizational_designation || "—"}</div><div className="mt-1 text-xs text-slate-500">{member.department || "—"}</div></td><td className="px-3 py-4"><StatusPill value={member.membership_status} />{member.status_reason ? <div className="mt-2 max-w-[220px] text-xs text-slate-500">{member.status_reason}</div> : null}</td><td className="px-3 py-4"><div className="space-y-1">{TTL_DOMAINS.map((domain) => <div key={domain.key} className="flex min-w-[180px] items-center justify-between gap-3 text-xs"><span className="text-slate-600">{domain.label}</span><span className="font-medium">{DOMAIN_ACCESS_LEVEL_LABELS[member.access?.domain_access?.[domain.key] || "no_access"]}</span></div>)}</div><div className="mt-2 text-[11px] text-slate-400">Assignment v{member.access?.assignment_version ?? "—"}</div></td><td className="px-3 py-4 text-xs text-slate-600">{formatDate(member.activated_at, workspaceTimezone, workspaceLocale, workspaceDateFormat)}</td><td className="px-3 py-4"><div className="flex min-w-[180px] flex-col items-start gap-2">{canManage && member.membership_status !== "revoked" ? <button type="button" disabled={saving} onClick={() => setSelectedUserId(member.user_id)} className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-medium hover:bg-slate-50">Edit identity / access</button> : null}{canManage && member.membership_status === "active" ? <button type="button" disabled={saving} onClick={() => void handleLifecycle(member, "suspended")} className="rounded-lg border border-amber-300 px-3 py-1.5 text-xs font-medium text-amber-800 hover:bg-amber-50">Suspend</button> : null}{canManage && member.membership_status === "suspended" ? <button type="button" disabled={saving} onClick={() => void handleLifecycle(member, "active")} className="rounded-lg border border-emerald-300 px-3 py-1.5 text-xs font-medium text-emerald-800 hover:bg-emerald-50">Reactivate</button> : null}{canManage && member.membership_status !== "revoked" && member.user_id !== user.id ? <button type="button" disabled={saving} onClick={() => void handleRevokeMember(member)} className="rounded-lg border border-rose-200 px-3 py-1.5 text-xs font-medium text-rose-700 hover:bg-rose-50">Revoke membership</button> : null}</div></td></tr>)}</tbody></table></div>
          )}
        </section>

        {selectedMember && canManage ? (
          <section className="rounded-3xl border border-slate-200 bg-white p-6 shadow-sm">
            <div className="mb-5 flex items-center justify-between gap-3"><div><div className="text-xs font-semibold uppercase tracking-wider text-slate-500">Member access governance</div><h2 className="mt-1 text-xl font-semibold">Edit {selectedMember.name || selectedMember.email}</h2><p className="mt-1 text-sm text-slate-600">{selectedMember.access?.baseline_code ? `The canonical system access baseline (${selectedMember.access.baseline_code}) is immutable here; only identity metadata can be edited.` : "A new immutable assignment version will replace the current active assignment."}</p></div><button type="button" onClick={() => setSelectedUserId(null)} className="rounded-lg border border-slate-300 px-3 py-2 text-sm">Close</button></div>
            <form onSubmit={handleSaveMember} className="space-y-5">
              <div className="grid gap-3 md:grid-cols-3"><label className="text-sm"><span className="mb-1 block font-medium">Designation</span><input value={editDesignation} onChange={(event) => setEditDesignation(event.target.value)} maxLength={160} className="w-full rounded-lg border border-slate-300 px-3 py-2" /></label><label className="text-sm"><span className="mb-1 block font-medium">Department</span><input value={editDepartment} onChange={(event) => setEditDepartment(event.target.value)} maxLength={120} className="w-full rounded-lg border border-slate-300 px-3 py-2" /></label><label className="text-sm"><span className="mb-1 block font-medium">Membership description</span><input value={editDescription} onChange={(event) => setEditDescription(event.target.value)} maxLength={2000} className="w-full rounded-lg border border-slate-300 px-3 py-2" /></label></div>
              <div className="overflow-x-auto rounded-xl border border-slate-200"><table className="min-w-full text-sm"><thead className="bg-slate-50 text-left text-xs uppercase tracking-wide text-slate-500"><tr><th className="px-4 py-3">Domain</th><th className="px-4 py-3">Base access</th></tr></thead><tbody>{TTL_DOMAINS.map((domain) => <tr key={domain.key} className="border-t border-slate-100"><td className="px-4 py-3 font-medium">{domain.label}</td><td className="px-4 py-2"><select disabled={Boolean(selectedMember.access?.baseline_code)} value={editAccess[domain.key]} onChange={(event) => setEditAccess((current) => ({ ...current, [domain.key]: event.target.value as AdministrationV2AccessLevel }))} className="w-full max-w-xs rounded-lg border border-slate-300 px-3 py-2 disabled:bg-slate-100 disabled:text-slate-500">{DOMAIN_ACCESS_LEVELS.map((level) => <option key={level} value={level}>{DOMAIN_ACCESS_LEVEL_LABELS[level]}</option>)}</select></td></tr>)}</tbody></table></div>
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
                            const nextDomain = event.target.value as AdministrationV2DomainKey;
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
                    {TTL_DOMAINS.some((domain) =>
                      (selectedMember.access?.domain_access?.[domain.key] || "no_access") !== editAccess[domain.key]
                    ) ? (
                      <p className="mt-3 rounded-lg bg-amber-50 p-3 text-xs text-amber-800">
                        Save the base-access changes first, then reopen this member to request an elevated action against the resulting active scope.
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
                        editElevatedDuplicate ||
                        TTL_DOMAINS.some((domain) =>
                          (selectedMember.access?.domain_access?.[domain.key] || "no_access") !== editAccess[domain.key]
                        )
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
                        <span>{ELEVATED_PERMISSION_LABELS[grant.action as AdministrationV2ElevatedAction]}</span>
                        <StatusPill value={grant.status} />
                        <span className="text-slate-500">{scopeDescription(grant.scope)}</span>
                      </div>
                    ))}
                  </div>
                ) : null}
              </section>
              <div className="rounded-xl border border-slate-200 p-4"><label className="block text-sm"><span className="mb-1 block font-medium">Assignment change reason *</span><textarea required minLength={10} value={editReason} onChange={(event) => setEditReason(event.target.value)} rows={2} className="w-full rounded-lg border border-slate-300 px-3 py-2" /></label><p className="mt-2 text-xs text-slate-500">Elevated permissions are requested separately by the authenticated member and reviewed through Roles & Permissions. This assignment editor cannot create elevated grants.</p></div>
              <div className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-100 pt-4"><p className="max-w-3xl text-xs text-slate-500">Base-access replacement is blocked while pending, active or suspended elevated grants are attached to this assignment.</p><button type="submit" disabled={saving || selectedMember.membership_status !== "active"} className="rounded-xl bg-slate-900 px-5 py-2.5 text-sm font-semibold text-white disabled:opacity-50">{saving ? "Saving…" : selectedMember.access?.baseline_code ? "Save identity metadata" : "Save member identity & access"}</button></div>
            </form>
          </section>
        ) : null}

        {selectedMember && canManage ? (
          <section className="rounded-3xl border border-slate-200 bg-white p-6 shadow-sm">
            <div className="mb-4">
              <div className="text-xs font-semibold uppercase tracking-wider text-slate-500">Access history & governance</div>
              <h2 className="mt-1 text-xl font-semibold">Assignment history · {selectedMember.name || selectedMember.email}</h2>
              <p className="mt-1 text-sm text-slate-600">Versioned access assignments are retained separately from the current membership state.</p>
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
                <div className="mt-4 space-y-3">
                  {(memberHistory.access_assignment_versions || []).length === 0 ? <div className="rounded-xl bg-slate-50 p-4 text-sm text-slate-500">No versioned access assignments are recorded for this membership.</div> : memberHistory.access_assignment_versions.map((assignment: any) => (
                    <article key={assignment.assignment_id} className="rounded-xl border border-slate-200 p-4">
                      <div className="flex flex-wrap items-center justify-between gap-2"><div className="font-semibold">Assignment v{assignment.assignment_version}</div><StatusPill value={assignment.assignment_status || "unknown"} /></div>
                      <div className="mt-1 text-xs text-slate-500">Created {formatDate(assignment.created_at, workspaceTimezone, workspaceLocale, workspaceDateFormat)} · Actor #{assignment.created_by_user_id ?? "—"} · {assignment.assignment_source || "manual"}</div>
                      {assignment.reason ? <p className="mt-2 text-sm text-slate-600">{assignment.reason}</p> : null}
                      <div className="mt-3 grid gap-2 sm:grid-cols-2 lg:grid-cols-3">{Object.entries(assignment.configured_domain_access || assignment.domain_access || {}).map(([domain, level]) => (
                        <div key={domain} className="flex items-center justify-between rounded-lg bg-slate-50 px-3 py-2 text-xs"><span className="text-slate-600">{String(domain).replace(/_/g, " ")}</span><span className="font-medium">{DOMAIN_ACCESS_LEVEL_LABELS[level as AdministrationV2AccessLevel] || String(level)}</span></div>
                      ))}</div>
                      {(assignment.elevated_permissions || []).length ? <div className="mt-3 space-y-1 text-xs">{assignment.elevated_permissions.map((item: any) => <div key={item.id} className="flex flex-wrap items-center gap-2"><span className="font-medium">{item.domain} · {item.action}</span><StatusPill value={item.status} /><span className="text-slate-500">{item.reason}</span></div>)}</div> : null}
                    </article>
                  ))}
                </div>
                {memberHistory.event_log_available === false ? <p className="mt-4 rounded-lg bg-amber-50 p-3 text-xs text-amber-800">{memberHistory.event_log_note || "Detailed audit-event browsing is not available in this batch. The assignment versions and lifecycle markers shown above are retained."}</p> : null}
              </>
            ) : null}
          </section>
        ) : null}

        {canManage && !canInviteByPlan ? (
          <section className="rounded-2xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900">
            {inviteEntitlement.state === "loading"
              ? "Verifying the workspace member-invitation entitlement…"
              : "Member invitations are not currently included or could not be verified for this workspace. Existing memberships and invitation records remain available."}
            {inviteEntitlement.state === "error" ? (
              <button type="button" onClick={inviteEntitlement.refresh} className="ml-2 underline">Retry verification</button>
            ) : null}
          </section>
        ) : null}

        {canManage ? (
          <section className="rounded-3xl border border-slate-200 bg-white p-6 shadow-sm">
            <div className="mb-4"><div className="text-xs font-semibold uppercase tracking-wider text-slate-500">Membership lifecycle</div><h2 className="mt-1 text-xl font-semibold">Invitation register</h2><p className="mt-1 text-sm text-slate-600">Invitation statuses distinguish proposed, delivered, accepted, expired and revoked states. No raw invitation token is displayed after creation.</p></div>
            {invites.length === 0 ? <div className="rounded-xl bg-slate-50 p-5 text-sm text-slate-500">No invitation records.</div> : <div className="overflow-x-auto"><table className="min-w-full text-sm"><thead className="bg-slate-50 text-left text-xs uppercase tracking-wide text-slate-500"><tr><th className="px-3 py-3">Invitee</th><th className="px-3 py-3">Status</th><th className="px-3 py-3">Configuration</th><th className="px-3 py-3">Created / expires</th><th className="px-3 py-3">Elevated requests</th><th className="px-3 py-3">Action</th></tr></thead><tbody>{invites.map((invite) => <tr key={invite.id} className="border-t border-slate-100 align-top"><td className="px-3 py-4"><div className="font-medium">{invite.full_name || invite.email}</div><div className="text-xs text-slate-500">{invite.email}</div><div className="mt-1 text-[11px] text-slate-400">Invitation #{invite.id}</div></td><td className="px-3 py-4"><StatusPill value={invite.invitation_status || invite.status} /></td><td className="px-3 py-4"><div className="text-xs text-slate-600">Version {invite.configuration_version}</div>{invite.proposed_access?.profile ? <div className="mt-1 text-xs font-medium text-slate-700">{invite.proposed_access.profile.profile_name} · profile v{invite.proposed_access.profile.version_number}</div> : <div className="mt-1 text-xs text-slate-500">Manual access configuration</div>}<div className="mt-1 text-xs text-slate-500">{Object.values(invite.proposed_access?.domain_access || {}).filter((value) => value !== "no_access").length} domain(s) with base access</div></td><td className="px-3 py-4 text-xs text-slate-600"><div>{formatDate(invite.created_at, workspaceTimezone, workspaceLocale, workspaceDateFormat)}</div><div className="mt-1 text-slate-400">Expires {formatDate(invite.expires_at, workspaceTimezone, workspaceLocale, workspaceDateFormat)}</div></td><td className="px-3 py-4 text-xs">{invite.proposed_access?.elevated_permissions?.length ? invite.proposed_access.elevated_permissions.map((item) => <div key={item.id} className="mb-1"><span className="font-medium">{item.action}</span> · <StatusPill value={item.status} /></div>) : <span className="text-slate-400">None</span>}</td><td className="px-3 py-4">{invite.status === "pending" ? <button type="button" disabled={saving} onClick={() => void handleRevokeInvite(invite)} className="rounded-lg border border-rose-200 px-3 py-1.5 text-xs font-medium text-rose-700 hover:bg-rose-50">Revoke invitation</button> : <span className="text-xs text-slate-400">—</span>}</td></tr>)}</tbody></table></div>}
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
