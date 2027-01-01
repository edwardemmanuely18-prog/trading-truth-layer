"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { getWorkspacePublicTrustPreferences, updateWorkspacePublicTrustPreferences, type WorkspacePublicTrustPreferenceFlags, type WorkspacePublicTrustPreferencesResponse } from "../../lib/workspace-settings-v2-api";
import {
  listPTLPublicationDrafts,
  listPTLSubjects,
  type PTLPublicationDraft,
  type PTLSubject,
} from "../../lib/public-trust-layer-api";

type Props = { workspaceId: number };

const PREFERENCE_ITEMS: Array<{
  key: keyof WorkspacePublicTrustPreferenceFlags;
  title: string;
  description: string;
}> = [
  {
    key: "public_profile_publication_enabled",
    title: "Public profile publication",
    description: "Permit eligible institutional and strategy profile publications to enter the existing disclosure-snapshot and independent-approval workflow.",
  },
  {
    key: "public_report_publication_enabled",
    title: "Public reports and certificates",
    description: "Permit approved report-publication reviews to proceed to publication. Existing report-specific authorization and review gates remain mandatory.",
  },
  {
    key: "recipient_file_distribution_enabled",
    title: "Registered-recipient file distribution",
    description: "Permit individually authorized, time-limited file grants to verified recipient registrations after their existing approval checks.",
  },
  {
    key: "public_artifact_verification_enabled",
    title: "Public artifact verification",
    description: "Permit an authorized operator to issue an individual public verification reference for an eligible artifact.",
  },
];

function subjectTypeLabel(value: PTLSubject["subject_type"]): string {
  return value.toLowerCase().replace(/_/g, " ").replace(/\b\w/g, (letter) => letter.toUpperCase());
}

function subjectStatusLabel(value: PTLSubject["profile_status"]): string {
  switch (value) {
    case "ACTIVE": return "Active";
    case "DRAFT": return "Draft";
    case "ARCHIVED": return "Archived";
    default: return "Unknown";
  }
}

function formatDate(value: string | null): string {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return new Intl.DateTimeFormat(undefined, { dateStyle: "medium" }).format(date);
}

function errorMessage(error: unknown, fallback: string): string {
  return error instanceof Error ? error.message : fallback;
}

function ControlLink({
  href,
  label,
  description,
}: {
  href: string;
  label: string;
  description: string;
}) {
  return (
    <Link href={href} className="group flex h-full flex-col rounded-xl border border-slate-200 bg-white p-4 transition hover:border-slate-400 hover:bg-slate-50 focus:outline-none focus:ring-2 focus:ring-slate-300">
      <span className="text-xs font-semibold text-slate-900 group-hover:underline">{label}</span>
      <span className="mt-1 text-[11px] leading-5 text-slate-500">{description}</span>
      <span className="mt-auto pt-3 text-[10px] font-semibold text-slate-600">Open control surface →</span>
    </Link>
  );
}

export default function PublicTrustSettingsPanel({ workspaceId }: Props) {
  const [subjects, setSubjects] = useState<PTLSubject[]>([]);
  const [drafts, setDrafts] = useState<PTLPublicationDraft[]>([]);
  const [subjectsHasMore, setSubjectsHasMore] = useState(false);
  const [subjectsLoading, setSubjectsLoading] = useState(true);
  const [draftsLoading, setDraftsLoading] = useState(true);
  const [subjectsError, setSubjectsError] = useState<string | null>(null);
  const [draftsError, setDraftsError] = useState<string | null>(null);
  const [reloadKey, setReloadKey] = useState(0);
  const [preferences, setPreferences] = useState<WorkspacePublicTrustPreferencesResponse | null>(null);
  const [preferenceDraft, setPreferenceDraft] = useState<WorkspacePublicTrustPreferenceFlags | null>(null);
  const [preferencesLoading, setPreferencesLoading] = useState(true);
  const [preferencesSaving, setPreferencesSaving] = useState(false);
  const [preferencesError, setPreferencesError] = useState<string | null>(null);
  const [preferencesNotice, setPreferencesNotice] = useState<string | null>(null);
  const [preferencesChangeReason, setPreferencesChangeReason] = useState("");

  useEffect(() => {
    let cancelled = false;
    setSubjects([]);
    setDrafts([]);
    setSubjectsHasMore(false);
    setSubjectsLoading(true);
    setDraftsLoading(true);
    setSubjectsError(null);
    setDraftsError(null);

    const loadRegisters = async () => {
      const [subjectResult, draftResult] = await Promise.allSettled([
        listPTLSubjects(workspaceId),
        listPTLPublicationDrafts(workspaceId),
      ]);

      if (cancelled) return;

      if (subjectResult.status === "fulfilled") {
        const foreignRows = subjectResult.value.items.filter((item) => item.workspace_id !== workspaceId);
        if (foreignRows.length > 0) {
          setSubjectsError("PTL returned subjects outside the active workspace. The register has been withheld.");
        } else {
          setSubjects(subjectResult.value.items);
          setSubjectsHasMore(subjectResult.value.has_more);
        }
      } else {
        setSubjectsError(errorMessage(
          subjectResult.reason,
          "The PTL subject register is unavailable or this workspace lacks Public Trust profile access.",
        ));
      }
      setSubjectsLoading(false);

      if (draftResult.status === "fulfilled") {
        const foreignRows = draftResult.value.items.filter((item) => item.workspace_id !== workspaceId);
        if (foreignRows.length > 0) {
          setDraftsError("PTL returned publication drafts outside the active workspace. The register has been withheld.");
        } else {
          setDrafts(draftResult.value.items);
        }
      } else {
        setDraftsError(errorMessage(
          draftResult.reason,
          "The publication-draft register is unavailable or this workspace lacks publication-governance access.",
        ));
      }
      setDraftsLoading(false);
    };

    void loadRegisters();
    return () => { cancelled = true; };
  }, [workspaceId, reloadKey]);

  useEffect(() => {
    let cancelled = false;
    setPreferences(null);
    setPreferenceDraft(null);
    setPreferencesLoading(true);
    setPreferencesError(null);
    setPreferencesNotice(null);
    getWorkspacePublicTrustPreferences(workspaceId)
      .then((result) => {
        if (cancelled) return;
        if (result.workspace_id !== workspaceId) {
          setPreferencesError("Public Trust preferences were returned for a different workspace and have been withheld.");
          return;
        }
        setPreferences(result);
        setPreferenceDraft(result.preferences);
      })
      .catch((error) => {
        if (!cancelled) setPreferencesError(errorMessage(error, "Workspace Public Trust preferences are unavailable."));
      })
      .finally(() => {
        if (!cancelled) setPreferencesLoading(false);
      });
    return () => { cancelled = true; };
  }, [workspaceId, reloadKey]);

  const changedPreferences = preferences && preferenceDraft
    ? PREFERENCE_ITEMS.filter((item) => preferences.preferences[item.key] !== preferenceDraft[item.key]).map((item) => item.key)
    : [];
  const canManagePreferences = Boolean(preferences?.permissions.manage);

  async function savePublicTrustPreferences() {
    if (!preferences || !preferenceDraft || !canManagePreferences || !changedPreferences.length) return;
    if (preferencesChangeReason.trim().length < 5) {
      setPreferencesError("Enter a substantive reason of at least five characters before saving.");
      return;
    }
    setPreferencesSaving(true);
    setPreferencesError(null);
    setPreferencesNotice(null);
    try {
      const payload: Parameters<typeof updateWorkspacePublicTrustPreferences>[1] = {
        expected_preferences_updated_at: preferences.updated_at,
        change_reason: preferencesChangeReason.trim(),
      };
      for (const key of changedPreferences) {
        Object.assign(payload, { [key]: preferenceDraft[key] });
      }
      const updated = await updateWorkspacePublicTrustPreferences(workspaceId, payload);
      if (updated.workspace_id !== workspaceId) {
        throw new Error("The updated Public Trust preferences belong to a different workspace.");
      }
      setPreferences(updated);
      setPreferenceDraft(updated.preferences);
      setPreferencesChangeReason("");
      setPreferencesNotice("Workspace Public Trust preferences saved. Existing PTL approval, disclosure and authorization gates remain in force.");
    } catch (error) {
      setPreferencesError(errorMessage(error, "Unable to save workspace Public Trust preferences."));
    } finally {
      setPreferencesSaving(false);
    }
  }

  const activeSubjects = subjects.filter((subject) => subject.profile_status === "ACTIVE").length;
  const draftSubjects = subjects.filter((subject) => subject.profile_status === "DRAFT").length;
  const archivedSubjects = subjects.filter((subject) => subject.profile_status === "ARCHIVED").length;
  const subjectNames = new Map(subjects.map((subject) => [subject.subject_id, subject.display_name]));

  return (
    <section className="mt-7 space-y-6" aria-labelledby="public-trust-settings-heading">
      <div className="rounded-xl border border-slate-200 bg-slate-50 p-4">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="max-w-3xl">
            <h3 id="public-trust-settings-heading" className="text-sm font-semibold text-slate-950">Public Trust &amp; Verification operations</h3>
            <p className="mt-1 text-xs leading-5 text-slate-600">
              This workspace overview reads the existing Public Trust Layer registers. Subject profiles, claim verification, publication approval and recipient disclosure remain governed by their owning PTL workflows.
            </p>
          </div>
          <button type="button" onClick={() => setReloadKey((value) => value + 1)} disabled={subjectsLoading || draftsLoading || preferencesLoading} className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-[11px] font-semibold text-slate-700 disabled:opacity-50">
            Refresh registers
          </button>
        </div>
      </div>

      <section className="rounded-xl border border-slate-200 bg-white p-5" aria-labelledby="public-trust-preferences-heading">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h4 id="public-trust-preferences-heading" className="text-xs font-semibold text-slate-900">Workspace publication and verification preferences</h4>
            <p className="mt-1 max-w-4xl text-[11px] leading-5 text-slate-500">
              These are workspace-level ceilings for existing Public Trust workflows. Enabling a preference does not publish a profile, expose a report, issue a recipient grant or create a verification reference by itself.
            </p>
          </div>
          <span className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1 text-[10px] font-semibold text-slate-700">
            {preferencesLoading ? "Loading" : preferences?.source === "safe_system_defaults" ? "Safe defaults" : "Workspace configured"}
          </span>
        </div>
        {preferencesLoading ? <p role="status" className="mt-4 text-[11px] text-slate-500">Loading workspace Public Trust preferences…</p> : null}
        {preferencesError ? <p role="alert" className="mt-3 rounded-lg border border-amber-200 bg-amber-50 p-3 text-[11px] leading-5 text-amber-900">{preferencesError}</p> : null}
        {preferencesNotice ? <p role="status" className="mt-3 rounded-lg border border-emerald-200 bg-emerald-50 p-3 text-[11px] leading-5 text-emerald-900">{preferencesNotice}</p> : null}
        {preferenceDraft ? (
          <div className="mt-4 space-y-3">
            <div className="grid gap-3 sm:grid-cols-2">
              {PREFERENCE_ITEMS.map((item) => (
                <label key={item.key} htmlFor={"ptl-preference-" + item.key} className="flex gap-3 rounded-lg border border-slate-200 p-3">
                  <input
                    id={"ptl-preference-" + item.key}
                    type="checkbox"
                    checked={preferenceDraft[item.key]}
                    disabled={!canManagePreferences || preferencesSaving || preferencesLoading}
                    onChange={(event) => setPreferenceDraft((current) => current ? ({ ...current, [item.key]: event.target.checked }) : current)}
                    className="mt-0.5 h-4 w-4 shrink-0 rounded border-slate-300"
                  />
                  <span className="min-w-0">
                    <span className="block text-xs font-semibold text-slate-900">{item.title}</span>
                    <span className="mt-1 block text-[10px] leading-5 text-slate-500">{item.description}</span>
                    <span className={"mt-2 inline-block rounded-full border px-2 py-0.5 text-[9px] font-semibold " + (preferenceDraft[item.key] ? "border-emerald-200 bg-emerald-50 text-emerald-800" : "border-slate-200 bg-slate-50 text-slate-600")}>{preferenceDraft[item.key] ? "Allowed by workspace" : "Disabled by workspace"}</span>
                  </span>
                </label>
              ))}
            </div>
            <div className="rounded-lg border border-amber-200 bg-amber-50 p-3">
              <p className="text-[11px] font-semibold text-amber-950">Mandatory safeguards — cannot be relaxed here</p>
              <ul className="mt-1 list-disc space-y-1 pl-5 text-[10px] leading-5 text-amber-900">
                <li>Independent publication approval remains mandatory.</li>
                <li>An immutable disclosure snapshot remains mandatory for each publication.</li>
                <li>Automatic publication is never enabled by these preferences.</li>
                <li>Existing workspace authorization, subject eligibility and commercial entitlements remain mandatory.</li>
              </ul>
            </div>
            {!canManagePreferences ? <p className="text-[10px] text-slate-500">Read-only view. Changing these preferences requires workspace.settings.manage.</p> : (
              <div className="grid gap-2 border-t border-slate-200 pt-3">
                <label htmlFor="ptl-preference-change-reason" className="text-[11px] font-semibold text-slate-700">Reason for change</label>
                <textarea
                  id="ptl-preference-change-reason"
                  rows={2}
                  maxLength={500}
                  minLength={5}
                  value={preferencesChangeReason}
                  onChange={(event) => setPreferencesChangeReason(event.target.value)}
                  disabled={preferencesSaving || !changedPreferences.length}
                  placeholder="Explain the institutional decision behind these publication and verification ceilings."
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs disabled:bg-slate-50"
                />
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <p className="text-[10px] text-slate-500">{changedPreferences.length ? changedPreferences.length + " unsaved preference change(s)." : "No unsaved changes."} Updates are workspace-scoped and audited.</p>
                  <button
                    type="button"
                    onClick={() => void savePublicTrustPreferences()}
                    disabled={preferencesSaving || !changedPreferences.length || preferencesChangeReason.trim().length < 5}
                    className="rounded-lg bg-slate-950 px-4 py-2.5 text-xs font-semibold text-white disabled:bg-slate-300"
                  >
                    {preferencesSaving ? "Saving…" : "Save Public Trust preferences"}
                  </button>
                </div>
              </div>
            )}
          </div>
        ) : null}
      </section>

      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <div className="rounded-xl border border-slate-200 bg-white p-4">
          <p className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">Profile subjects</p>
          <p className="mt-2 text-2xl font-semibold text-slate-950">{subjectsLoading ? "…" : subjectsError ? "—" : subjects.length}</p>
          <p className="mt-1 text-[10px] text-slate-500">{subjectsLoading ? "Loading subject register" : subjectsHasMore ? "First page returned by PTL" : "Workspace-scoped PTL subjects"}</p>
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-4">
          <p className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">Active profiles</p>
          <p className="mt-2 text-2xl font-semibold text-slate-950">{subjectsLoading || subjectsError ? "—" : activeSubjects}</p>
          <p className="mt-1 text-[10px] text-slate-500">Subject status, not publication status</p>
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-4">
          <p className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">Draft subjects</p>
          <p className="mt-2 text-2xl font-semibold text-slate-950">{subjectsLoading || subjectsError ? "—" : draftSubjects}</p>
          <p className="mt-1 text-[10px] text-slate-500">{archivedSubjects} archived subject profiles</p>
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-4">
          <p className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">Publication drafts</p>
          <p className="mt-2 text-2xl font-semibold text-slate-950">{draftsLoading ? "…" : draftsError ? "—" : drafts.length}</p>
          <p className="mt-1 text-[10px] text-slate-500">Internal drafts; none are public by virtue of being listed here</p>
        </div>
      </div>

      {subjectsError ? <p role="alert" className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs leading-5 text-amber-900">{subjectsError}</p> : null}
      {draftsError ? <p role="alert" className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs leading-5 text-amber-900">{draftsError}</p> : null}

      <div className="grid gap-5 xl:grid-cols-2">
        <section className="rounded-xl border border-slate-200 bg-white p-5">
          <div className="flex items-start justify-between gap-3">
            <div>
              <h4 className="text-xs font-semibold text-slate-900">PTL profile subject register</h4>
              <p className="mt-1 text-[11px] leading-5 text-slate-500">The first page of institution, fund, strategy and account subjects returned for this workspace.</p>
            </div>
            <Link href={"/workspace/" + workspaceId + "/public-trust-layer/fund-institution-strategy-profile"} className="shrink-0 text-[10px] font-semibold text-slate-700 underline">Manage profiles</Link>
          </div>
          {subjectsLoading ? <p role="status" className="mt-4 text-[11px] text-slate-500">Loading PTL subjects…</p> : subjectsError ? (
            <p className="mt-4 text-[11px] text-slate-500">Subject details are withheld until the PTL profile read capability is available.</p>
          ) : subjects.length ? (
            <ul className="mt-4 divide-y divide-slate-100">
              {subjects.slice(0, 8).map((subject) => (
                <li key={subject.subject_id} className="flex flex-wrap items-center justify-between gap-2 py-2.5">
                  <span className="min-w-0">
                    <span className="block truncate text-xs font-semibold text-slate-800">{subject.display_name}</span>
                    <span className="mt-0.5 block text-[10px] text-slate-500">{subjectTypeLabel(subject.subject_type)} · {subject.subject_code}</span>
                  </span>
                  <span className={"rounded-full border px-2 py-1 text-[10px] font-semibold " + (subject.profile_status === "ACTIVE" ? "border-emerald-200 bg-emerald-50 text-emerald-800" : "border-slate-200 bg-slate-50 text-slate-600")}>
                    {subjectStatusLabel(subject.profile_status)}
                  </span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="mt-4 rounded-lg bg-slate-50 p-3 text-[11px] text-slate-500">No PTL profile subjects are registered in this workspace.</p>
          )}
          {subjects.length > 8 ? <p className="mt-2 text-[10px] text-slate-500">Showing 8 of {subjects.length} loaded subjects.</p> : null}
          {subjectsHasMore ? <p className="mt-1 text-[10px] text-slate-500">Additional subjects are available in the full PTL register.</p> : null}
        </section>

        <section className="rounded-xl border border-slate-200 bg-white p-5">
          <div className="flex items-start justify-between gap-3">
            <div>
              <h4 className="text-xs font-semibold text-slate-900">Internal publication-draft register</h4>
              <p className="mt-1 text-[11px] leading-5 text-slate-500">Draft candidates are private workflow state. Publication still requires the applicable disclosure snapshot and approval process.</p>
            </div>
            <Link href={"/workspace/" + workspaceId + "/public-trust-layer/publication-sharing-disclosure-governance"} className="shrink-0 text-[10px] font-semibold text-slate-700 underline">Review governance</Link>
          </div>
          {draftsLoading ? <p role="status" className="mt-4 text-[11px] text-slate-500">Loading publication drafts…</p> : draftsError ? (
            <p className="mt-4 text-[11px] text-slate-500">Publication drafts are withheld until PTL publication-governance access is available.</p>
          ) : drafts.length ? (
            <ul className="mt-4 divide-y divide-slate-100">
              {drafts.slice(0, 8).map((draft) => (
                <li key={draft.publication_id} className="flex flex-wrap items-center justify-between gap-2 py-2.5">
                  <span className="min-w-0">
                    <span className="block truncate text-xs font-semibold text-slate-800">{subjectNames.get(draft.subject_id) ?? "PTL subject"}</span>
                    <span className="mt-0.5 block text-[10px] text-slate-500">Draft v{draft.publication_version} · Updated {formatDate(draft.updated_at)}</span>
                  </span>
                  <span className="rounded-full border border-slate-200 bg-slate-50 px-2 py-1 text-[10px] font-semibold text-slate-600">Internal draft</span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="mt-4 rounded-lg bg-slate-50 p-3 text-[11px] text-slate-500">No internal publication drafts are currently listed for this workspace.</p>
          )}
          {drafts.length > 8 ? <p className="mt-2 text-[10px] text-slate-500">Showing 8 of {drafts.length} drafts.</p> : null}
        </section>
      </div>

      <section className="rounded-xl border border-slate-200 bg-white p-5">
        <h4 className="text-xs font-semibold text-slate-900">Governed control surfaces</h4>
        <p className="mt-1 text-[11px] leading-5 text-slate-500">Settings provides a workspace-level summary. The owning PTL workflows remain authoritative for subject configuration, claim verification, report artifacts and disclosure decisions.</p>
        <div className="mt-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
          <ControlLink href={"/workspace/" + workspaceId + "/public-trust-layer/fund-institution-strategy-profile"} label="Institutional profiles" description="Create and maintain subject identities and included profile sections." />
          <ControlLink href={"/workspace/" + workspaceId + "/public-trust-layer/public-claims-verification-records"} label="Claims & verification" description="Review claim-scoped verification records and their evidence context." />
          <ControlLink href={"/workspace/" + workspaceId + "/public-trust-layer/institutional-reports-certificates-evidence-packages"} label="Reports & certificates" description="Inspect governed institutional report and verification artifacts." />
          <ControlLink href={"/workspace/" + workspaceId + "/public-trust-layer/publication-sharing-disclosure-governance"} label="Publication & disclosure" description="Prepare disclosures, review approval state and manage authorized sharing." />
        </div>
      </section>

      <p className="rounded-xl border border-slate-200 bg-slate-50 p-4 text-[11px] leading-5 text-slate-600">
        Workspace preferences can only permit existing public-facing workflows to proceed; they never publish or disclose an item automatically. Every release remains tied to a specific subject or artifact, audience, purpose, disclosure snapshot, independent approval and applicable authorization.
      </p>
    </section>
  );
}
