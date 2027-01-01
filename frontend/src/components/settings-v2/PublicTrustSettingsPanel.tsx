"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import {
  listPTLPublicationDrafts,
  listPTLSubjects,
  type PTLPublicationDraft,
  type PTLSubject,
} from "../../lib/public-trust-layer-api";

type Props = { workspaceId: number };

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
          <button type="button" onClick={() => setReloadKey((value) => value + 1)} disabled={subjectsLoading || draftsLoading} className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-[11px] font-semibold text-slate-700 disabled:opacity-50">
            Refresh registers
          </button>
        </div>
      </div>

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
        No workspace-wide public-publish, automatic-publish or automatic-verification switch is exposed here. A subject profile or draft is not public. Public access remains tied to the specific claim, artifact, audience, purpose, disclosure snapshot, approval and applicable authorization.
      </p>
    </section>
  );
}
