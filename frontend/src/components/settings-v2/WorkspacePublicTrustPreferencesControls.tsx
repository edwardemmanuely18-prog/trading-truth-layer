"use client";

import { useEffect, useMemo, useState } from "react";
import {
  getWorkspacePublicTrustPreferences,
  updateWorkspacePublicTrustPreferences,
  type WorkspacePublicTrustPreferences,
} from "../../lib/workspace-settings-v2-api";

type Props = { workspaceId: number; canManage: boolean };
const FIELDS = [
  { key: "public_profile_publication", label: "Public profile publication", description: "Allow an already-approved PTL subject profile disclosure to be publicly published. Existing disclosure snapshots and approval requirements still apply." },
  { key: "public_reports_and_certificates", label: "Public reports and certificates", description: "Allow independently approved institutional reports and certificates to be published and resolved through public verification." },
  { key: "registered_recipient_file_distribution", label: "Registered-recipient file distribution", description: "Allow requests, approvals, grants and file retrieval for independently verified registered recipients." },
  { key: "public_artifact_verification", label: "Public artifact verification", description: "Allow issue and public resolution of artifact-specific integrity proofs. This does not authorize access to the underlying file." },
] as const;
type Key = (typeof FIELDS)[number]["key"];
type Draft = Pick<WorkspacePublicTrustPreferences, Key>;
const DEFAULTS: Draft = {
  public_profile_publication: false,
  public_reports_and_certificates: false,
  registered_recipient_file_distribution: false,
  public_artifact_verification: false,
};
const toDraft = (value: WorkspacePublicTrustPreferences): Draft => ({
  public_profile_publication: value.public_profile_publication,
  public_reports_and_certificates: value.public_reports_and_certificates,
  registered_recipient_file_distribution: value.registered_recipient_file_distribution,
  public_artifact_verification: value.public_artifact_verification,
});

export default function WorkspacePublicTrustPreferencesControls({ workspaceId, canManage }: Props) {
  const [preferences, setPreferences] = useState<WorkspacePublicTrustPreferences | null>(null);
  const [draft, setDraft] = useState<Draft>(DEFAULTS);
  const [reason, setReason] = useState("");
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [reloadKey, setReloadKey] = useState(0);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    getWorkspacePublicTrustPreferences(workspaceId).then((result) => {
      if (cancelled) return;
      setPreferences(result);
      setDraft(toDraft(result));
    }).catch((err: unknown) => {
      if (!cancelled) {
        setPreferences(null);
        setError(err instanceof Error ? err.message : "Unable to load Public Trust & Verification preferences.");
      }
    }).finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [workspaceId, reloadKey]);

  const changed = useMemo(
    () => !!preferences && FIELDS.some(({key}) => draft[key] !== preferences[key]),
    [draft, preferences],
  );

  async function save() {
    if (!preferences || !canManage || !changed || reason.trim().length < 5) return;
    setSaving(true);
    setError(null);
    setNotice(null);
    const updates = Object.fromEntries(
      FIELDS.filter(({key}) => draft[key] !== preferences[key]).map(({key}) => [key, draft[key]]),
    ) as Partial<Draft>;
    try {
      const result = await updateWorkspacePublicTrustPreferences(workspaceId, {
        expected_version: preferences.version,
        change_reason: reason.trim(),
        ...updates,
      });
      setPreferences(result);
      setDraft(toDraft(result));
      setReason("");
      setNotice("Preferences saved and recorded in the workspace Settings audit trail.");
    } catch (err) {
      const message = err instanceof Error ? err.message : "Unable to save Public Trust & Verification preferences.";
      setError(message);
      if (/409|stale_public_trust_preferences/i.test(message)) setReloadKey((value) => value + 1);
    } finally {
      setSaving(false);
    }
  }

  return (
    <section className="rounded-2xl border border-slate-200 bg-white p-5 sm:p-6" aria-labelledby="workspace-public-trust-controls">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="max-w-3xl">
          <h3 id="workspace-public-trust-controls" className="text-sm font-semibold text-slate-950">Workspace-wide Public Trust &amp; Verification controls</h3>
          <p className="mt-1 text-xs leading-5 text-slate-600">This is a product-wide capability available to every workspace. Configuration is stored independently per workspace; a missing preference record resolves to all four controls disabled.</p>
        </div>
        {preferences ? <span className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1 text-[10px] font-semibold text-slate-600">Version {preferences.version}</span> : null}
      </div>
      {loading ? <p role="status" className="mt-4 text-xs text-slate-500">Loading workspace controls…</p> : null}
      {error ? <div role="alert" className="mt-4 rounded-lg border border-rose-200 bg-rose-50 p-3 text-xs text-rose-800">{error}<button type="button" onClick={() => setReloadKey((v) => v + 1)} className="ml-2 font-semibold underline">Retry</button></div> : null}
      {notice ? <p role="status" className="mt-4 rounded-lg border border-emerald-200 bg-emerald-50 p-3 text-xs text-emerald-800">{notice}</p> : null}
      {!loading && preferences ? <>
        <div className="mt-5 divide-y divide-slate-100 rounded-xl border border-slate-200">
          {FIELDS.map(({key,label,description}) => <div key={key} className="flex items-start justify-between gap-5 p-4">
            <div className="min-w-0">
              <p className="text-xs font-semibold text-slate-900">{label}</p>
              <p className="mt-1 max-w-3xl text-[11px] leading-5 text-slate-500">{description}</p>
              <p className="mt-2 text-[10px] font-semibold uppercase tracking-wide text-slate-500">{draft[key] ? "Enabled" : "Off by default"}</p>
            </div>
            <button type="button" role="switch" aria-checked={draft[key]} aria-label={label} disabled={!canManage || saving}
              onClick={() => setDraft((current) => ({...current,[key]:!current[key]}))}
              className={"relative mt-0.5 inline-flex h-6 w-11 shrink-0 items-center rounded-full transition focus:outline-none focus:ring-2 focus:ring-slate-400 focus:ring-offset-2 disabled:cursor-not-allowed disabled:opacity-50 "+(draft[key] ? "bg-slate-900" : "bg-slate-300")}>
              <span className={"inline-block h-4 w-4 transform rounded-full bg-white shadow transition "+(draft[key] ? "translate-x-6" : "translate-x-1")}/>
            </button>
          </div>)}
        </div>
        {canManage ? <div className="mt-5 grid gap-3 sm:grid-cols-[minmax(0,1fr)_auto] sm:items-end">
          <div>
            <label htmlFor="workspace-ptv-change-reason" className="mb-2 block text-xs font-semibold text-slate-700">Reason for change (required for audit)</label>
            <input id="workspace-ptv-change-reason" value={reason} onChange={(e) => setReason(e.target.value)} minLength={5} maxLength={500}
              disabled={saving || !changed} placeholder="Explain why this workspace policy is changing"
              className="w-full rounded-xl border border-slate-300 bg-white px-4 py-3 text-xs text-slate-900 outline-none focus:border-slate-500 focus:ring-2 focus:ring-slate-200 disabled:bg-slate-100"/>
          </div>
          <button type="button" onClick={() => void save()} disabled={saving || !changed || reason.trim().length < 5}
            className="rounded-xl bg-slate-950 px-5 py-3 text-xs font-semibold text-white transition hover:bg-slate-800 disabled:cursor-not-allowed disabled:bg-slate-300">
            {saving ? "Saving…" : "Save preferences"}
          </button>
        </div> : <p className="mt-4 rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs leading-5 text-amber-900">You can view these settings but cannot change them. An authorized workspace administrator with Settings management permission is required.</p>}
        <p className="mt-4 text-[10px] leading-5 text-slate-500">Backend enforcement blocks the corresponding workspace operation when a control is off. Claim-, artifact-, recipient- and approval-level authorization remains mandatory.</p>
      </> : null}
    </section>
  );
}
