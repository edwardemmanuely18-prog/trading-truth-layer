"use client";

import PTLOperationPendingGate from "@/components/entitlement/PTLOperationPendingGate";
import { type ReactNode, useCallback, useEffect, useMemo, useState } from "react";
import { AlertTriangle, Download, FileArchive, FileCheck2, FileText, LockKeyhole, RefreshCw, ShieldCheck } from "lucide-react";
import WorkspaceRequestFailureNotice from "@/components/WorkspaceRequestFailureNotice";
import {
  createPTLArtifact,
  downloadPTLArtifact,
  listPTLArtifacts,
  listPTLIISHandoffs,
  listAllPTLPublicClaims,
  listPTLSubjects,
  type PTLArtifactCreatePayload,
  type PTLArtifactRecord,
  type PTLArtifactType,
  type PTLIISHandoffListItem,
  type PTLPublicClaimRecord,
  type PTLSubject,
} from "@/lib/public-trust-layer-api";

type Props = { workspaceId: number };

type FormState = {
  artifactType: PTLArtifactType;
  title: string;
  claimKey: string;
  subjectId: string;
  selectedClaims: string[];
  handoffId: string;
  includedArtifacts: string[];
  recipientAccessReady: boolean;
  versionOf: string;
};

const INITIAL_FORM: FormState = {
  artifactType: "VERIFICATION_CERTIFICATE",
  title: "",
  claimKey: "",
  subjectId: "",
  selectedClaims: [],
  handoffId: "",
  includedArtifacts: [],
  recipientAccessReady: false,
  versionOf: "",
};

const TYPE_OPTIONS: Array<{ value: PTLArtifactType; label: string; description: string }> = [
  { value: "VERIFICATION_CERTIFICATE", label: "Verification certificate", description: "Claim-specific certificate using the exact canonical TVS result and UCS snapshot." },
  { value: "INSTITUTIONAL_CLAIM_REPORT", label: "Institutional claim report", description: "Scoped claim report with method, evidence context, verification status and limitations." },
  { value: "ALLOCATOR_DUE_DILIGENCE_REPORT", label: "Allocator due-diligence report", description: "Selected active subject and explicit claim versions with available evidence, TI and historical projections." },
  { value: "INVESTIGATION_REPORT_PROJECTION", label: "Investigation report projection", description: "Allocator-safe IIS disclosure handoff, rechecked at generation and every artifact access." },
  { value: "EVIDENCE_BUNDLE", label: "Evidence package", description: "ZIP of selected existing PTL artifacts. Optional allocator-ready packages are restricted to AIV2-linked due-diligence PDFs and require a separate recipient file grant." },
];

function pretty(value: string): string {
  return value.replaceAll("_", " ").toLowerCase().replace(/\b\w/g, (letter) => letter.toUpperCase());
}

function bytes(value: number): string {
  if (value < 1024) return `${value} B`;
  if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} KB`;
  return `${(value / (1024 * 1024)).toFixed(2)} MB`;
}

function claimKey(claim: PTLPublicClaimRecord): string {
  return `${claim.claim.claim_id}:${claim.claim.version}`;
}

function claimOptionLabel(claim: PTLPublicClaimRecord): string {
  const identifier = claim.claim.claim_number !== null
    ? `Claim ${claim.claim.claim_number}`
    : `Claim ID ${claim.claim.claim_id}`;
  const name = claim.claim.name?.trim() || "Unnamed claim";
  const type = claim.claim.claim_type ? pretty(claim.claim.claim_type) : "Type not supplied";
  return `${identifier} — ${name} · ${type} · Version ${claim.claim.version} · ${pretty(claim.claim_lifecycle.status)}`;
}

function Panel({ title, children, action }: { title: string; children: ReactNode; action?: ReactNode }) {
  return (
    <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-[10px] font-bold uppercase tracking-[0.14em] text-slate-500">{title}</h2>
        {action}
      </div>
      <div className="mt-4">{children}</div>
    </section>
  );
}

function CheckItem({ checked, label, detail, onChange }: { checked: boolean; label: string; detail?: string; onChange: (value: boolean) => void }) {
  return (
    <label className="flex cursor-pointer items-start gap-2 rounded-lg border border-slate-200 p-3 hover:bg-slate-50">
      <input type="checkbox" checked={checked} onChange={(event) => onChange(event.target.checked)} className="mt-0.5 h-4 w-4 rounded border-slate-300" />
      <span className="min-w-0">
        <span className="block text-xs font-semibold text-slate-800">{label}</span>
        {detail ? <span className="mt-0.5 block text-[10px] leading-4 text-slate-500">{detail}</span> : null}
      </span>
    </label>
  );
}

export default function ReportsCertificatesEvidenceWorkspace({ workspaceId }: Props) {
  const [artifacts, setArtifacts] = useState<PTLArtifactRecord[]>([]);
  const [artifactPage, setArtifactPage] = useState(1);
  const [artifactHasMore, setArtifactHasMore] = useState(false);
  const [claims, setClaims] = useState<PTLPublicClaimRecord[]>([]);
  const [subjects, setSubjects] = useState<PTLSubject[]>([]);
  const [handoffs, setHandoffs] = useState<PTLIISHandoffListItem[]>([]);
  const [form, setForm] = useState<FormState>(INITIAL_FORM);
  const [loading, setLoading] = useState(true);
  const [generating, setGenerating] = useState(false);
  const [downloading, setDownloading] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [actionError, setActionError] = useState<unknown>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const load = useCallback(async (targetArtifactPage = 1) => {
    setLoading(true);
    setError(null);
    try {
      const [artifactResult, claimResult, subjectResult, handoffResult] = await Promise.all([
        listPTLArtifacts(workspaceId, { page: targetArtifactPage, pageSize: 25 }),
        listAllPTLPublicClaims(workspaceId, { pageSize: 50 }),
        listPTLSubjects(workspaceId),
        listPTLIISHandoffs(workspaceId, { page: 1, pageSize: 50 }),
      ]);
      setArtifacts(artifactResult.items);
      setArtifactPage(artifactResult.page);
      setArtifactHasMore(artifactResult.has_more);
      setClaims(claimResult.items);
      setSubjects(subjectResult.items.filter((item) => item.profile_status === "ACTIVE"));
      setHandoffs(handoffResult.items.filter((item) => item.review_state === "PENDING_PTL_INDEPENDENT_PUBLICATION_REVIEW"));
    } catch (cause) {
      setError(cause);
    } finally {
      setLoading(false);
    }
  }, [workspaceId]);

  // After artifact creation and during artifact pagination, only the artifact
  // register changes. Keep the claim, subject and IIS handoff selectors stable.
  const loadArtifacts = useCallback(async (targetArtifactPage = 1) => {
    setLoading(true);
    setError(null);
    try {
      const artifactResult = await listPTLArtifacts(workspaceId, {
        page: targetArtifactPage,
        pageSize: 25,
      });
      setArtifacts(artifactResult.items);
      setArtifactPage(artifactResult.page);
      setArtifactHasMore(artifactResult.has_more);
    } catch (cause) {
      setError(cause);
    } finally {
      setLoading(false);
    }
  }, [workspaceId]);

  useEffect(() => { void load(); }, [load]);

  const selectedType = useMemo(() => TYPE_OPTIONS.find((item) => item.value === form.artifactType) ?? TYPE_OPTIONS[0], [form.artifactType]);
  const selectedClaim = claims.find((item) => claimKey(item) === form.claimKey) ?? null;
  const artifactFamilies = useMemo(() => {
    const latest = new Map<string, PTLArtifactRecord>();
    for (const item of artifacts) {
      const existing = latest.get(item.artifact_id);
      if (!existing || item.artifact_version > existing.artifact_version) latest.set(item.artifact_id, item);
    }
    return [...latest.values()].filter((item) => item.artifact_type === form.artifactType);
  }, [artifacts, form.artifactType]);

  const setField = <K extends keyof FormState>(key: K, value: FormState[K]) => setForm((current) => ({ ...current, [key]: value }));
  const toggleClaim = (key: string, checked: boolean) => setForm((current) => ({
    ...current,
    selectedClaims: checked ? [...current.selectedClaims, key] : current.selectedClaims.filter((item) => item !== key),
  }));
  const toggleArtifact = (key: string, checked: boolean) => setForm((current) => ({
    ...current,
    includedArtifacts: checked ? [...current.includedArtifacts, key] : current.includedArtifacts.filter((item) => item !== key),
  }));

  const buildPayload = (): PTLArtifactCreatePayload => {
    const payload: PTLArtifactCreatePayload = { artifact_type: form.artifactType };
    if (form.title.trim()) payload.title = form.title.trim();
    if (form.versionOf) payload.artifact_id = form.versionOf;
    if (form.artifactType === "VERIFICATION_CERTIFICATE" || form.artifactType === "INSTITUTIONAL_CLAIM_REPORT") {
      if (!selectedClaim) throw new Error("Select an eligible public claim version.");
      if (form.artifactType === "VERIFICATION_CERTIFICATE" && (!selectedClaim.verification.available || !selectedClaim.verification.certificate_id)) {
        throw new Error("This claim version has no addressable canonical TVS verification certificate.");
      }
      payload.claim = { claim_id: selectedClaim.claim.claim_id, version_number: selectedClaim.claim.version };
    } else if (form.artifactType === "ALLOCATOR_DUE_DILIGENCE_REPORT") {
      if (!form.subjectId) throw new Error("Select an active PTL subject.");
      const selected = claims.filter((item) => form.selectedClaims.includes(claimKey(item)));
      if (!selected.length) throw new Error("Select at least one exact canonical claim version.");
      payload.subject_id = form.subjectId;
      payload.claims = selected.map((item) => ({ claim_id: item.claim.claim_id, version_number: item.claim.version }));
    } else if (form.artifactType === "INVESTIGATION_REPORT_PROJECTION") {
      if (!form.handoffId) throw new Error("Select an accepted IIS-to-PTL handoff.");
      payload.handoff_id = form.handoffId;
    } else {
      const selected = artifacts.filter((item) => form.includedArtifacts.includes(`${item.artifact_id}:${item.artifact_version}`));
      if (!selected.length) throw new Error("Select at least one existing PTL artifact version.");
      payload.included_artifacts = selected.map((item) => ({ artifact_id: item.artifact_id, artifact_version: item.artifact_version }));
      payload.recipient_access_ready = form.recipientAccessReady;
    }
    return payload;
  };

  const generate = async () => {
    setGenerating(true);
    setActionError(null);
    setNotice(null);
    try {
      const created = await createPTLArtifact(workspaceId, buildPayload());
      setNotice(`${created.title} — version ${created.artifact_version} generated as an internal preview.`);
      setForm(INITIAL_FORM);
      await loadArtifacts(1);
    } catch (cause) {
      setActionError(cause);
    } finally {
      setGenerating(false);
    }
  };

  const download = async (artifact: PTLArtifactRecord) => {
    const key = `${artifact.artifact_id}:${artifact.artifact_version}`;
    setDownloading(key);
    setActionError(null);
    try {
      const result = await downloadPTLArtifact(workspaceId, artifact.artifact_id, artifact.artifact_version);
      const url = URL.createObjectURL(result.blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = result.fileName;
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      URL.revokeObjectURL(url);
    } catch (cause) {
      setActionError(cause);
    } finally {
      setDownloading(null);
    }
  };

  return (
    <div className="mx-auto w-full max-w-[1440px] space-y-6 p-4 md:p-6">
      <header className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
        <div className="flex items-center gap-2 text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500"><FileText className="h-4 w-4" /> Institutional artifact workspace</div>
        <div className="mt-2 flex flex-wrap items-start justify-between gap-3">
          <div>
            <h1 className="text-2xl font-semibold tracking-[-0.035em] text-slate-950">Reports, Certificates & Evidence Packages</h1>
            <p className="mt-2 max-w-4xl text-sm leading-6 text-slate-600">Generate immutable, source-linked internal artifact previews from canonical TTL records. Publication, recipient grants and external distribution are governed separately.</p>
          </div>
          <button type="button" onClick={() => void load()} disabled={loading} className="inline-flex items-center gap-2 rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-700 hover:border-slate-500 disabled:opacity-50"><RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} /> Refresh</button>
        </div>
        <div className="mt-4 flex items-start gap-2 rounded-xl border border-amber-300 bg-amber-50/70 p-3 text-xs leading-5 text-amber-950">
          <LockKeyhole className="mt-0.5 h-4 w-4 shrink-0" />
          <p><strong>Internal preview only — not published.</strong> This workspace has no publish, share-link, recipient-grant or external delivery action. All listing, generation and download operations require the PTL workspace authority and elevated <code>PUBLIC_TRUST_LAYER:PUBLISH</code> review permission. Report generation does not create a publication approval.</p>
        </div>
      </header>

      {error ? <WorkspaceRequestFailureNotice error={error} areaLabel="PTL artifact register and source selectors" onRetry={() => void load()} /> : null}
      {actionError ? <WorkspaceRequestFailureNotice error={actionError} areaLabel="PTL artifact generation or download" onRetry={() => setActionError(null)} /> : null}
      {notice ? <div role="status" className="rounded-xl border border-slate-200 bg-white p-3 text-xs text-slate-800"><ShieldCheck className="mr-2 inline h-4 w-4 text-emerald-700" />{notice}</div> : null}

      <div className="grid gap-5 xl:grid-cols-[minmax(0,1.05fr)_minmax(0,0.95fr)]">
        <Panel title="Generate a governed artifact">
          <div className="space-y-4">
            <div>
              <label htmlFor="ptl-artifact-type" className="mb-1.5 block text-xs font-semibold text-slate-700">Artifact type</label>
              <select id="ptl-artifact-type" value={form.artifactType} onChange={(event) => setForm((current) => ({ ...INITIAL_FORM, artifactType: event.target.value as PTLArtifactType, title: current.title }))} className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5 text-xs text-slate-800">
                {TYPE_OPTIONS.map((item) => <option key={item.value} value={item.value}>{item.label}</option>)}
              </select>
              <p className="mt-1.5 text-[10px] leading-4 text-slate-500">{selectedType.description}</p>
            </div>
            <div>
              <label htmlFor="ptl-artifact-title" className="mb-1.5 block text-xs font-semibold text-slate-700">Artifact title <span className="font-normal text-slate-400">(optional)</span></label>
              <input id="ptl-artifact-title" value={form.title} onChange={(event) => setField("title", event.target.value)} maxLength={240} placeholder="Use the canonical default title" className="w-full rounded-lg border border-slate-300 px-3 py-2.5 text-xs text-slate-800" />
            </div>
            <div>
              <label htmlFor="ptl-artifact-version-family" className="mb-1.5 block text-xs font-semibold text-slate-700">Version family <span className="font-normal text-slate-400">(optional)</span></label>
              <select id="ptl-artifact-version-family" value={form.versionOf} onChange={(event) => setField("versionOf", event.target.value)} className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5 text-xs text-slate-800">
                <option value="">Create a new artifact identity (version 1)</option>
                {artifactFamilies.map((item) => <option key={item.artifact_id} value={item.artifact_id}>{item.title} · continue from v{item.artifact_version}</option>)}
              </select>
              <p className="mt-1.5 text-[10px] leading-4 text-slate-500">A new version appends to the selected artifact identity. Earlier versions remain immutable and retrievable.</p>
            </div>

            {(form.artifactType === "VERIFICATION_CERTIFICATE" || form.artifactType === "INSTITUTIONAL_CLAIM_REPORT") ? (
              <div>
                <label htmlFor="ptl-artifact-claim" className="mb-1.5 block text-xs font-semibold text-slate-700">Canonical public claim version</label>
                <select id="ptl-artifact-claim" value={form.claimKey} onChange={(event) => setField("claimKey", event.target.value)} className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5 text-xs text-slate-800">
                  <option value="">Select claim version</option>
                  {claims.map((item) => <option key={claimKey(item)} value={claimKey(item)}>{claimOptionLabel(item)}</option>)}
                </select>
                {selectedClaim ? (
                  <p className="mt-2 rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-[10px] leading-4 text-slate-700">
                    <span className="font-semibold">Selected canonical source:</span> {claimOptionLabel(selectedClaim)}
                  </p>
                ) : (
                  <p className="mt-1.5 text-[10px] leading-4 text-slate-500">{claims.length} locked/public claim versions loaded across all available result pages.</p>
                )}
                {selectedClaim && form.artifactType === "VERIFICATION_CERTIFICATE" && (!selectedClaim.verification.available || !selectedClaim.verification.certificate_id) ? <p className="mt-2 text-[10px] text-amber-800">A canonical addressable TVS certificate is not available for this version. Certificate generation will be blocked.</p> : null}
              </div>
            ) : null}

            {form.artifactType === "ALLOCATOR_DUE_DILIGENCE_REPORT" ? (
              <div className="space-y-3">
                <div><label htmlFor="ptl-artifact-subject" className="mb-1.5 block text-xs font-semibold text-slate-700">Active PTL subject</label>
                  <select id="ptl-artifact-subject" value={form.subjectId} onChange={(event) => setField("subjectId", event.target.value)} className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5 text-xs text-slate-800">
                    <option value="">Select institution, fund or strategy</option>
                    {subjects.map((item) => <option key={item.subject_id} value={item.subject_id}>{item.display_name} · {pretty(item.subject_type)}</option>)}
                  </select>
                </div>
                <div><div className="mb-2 text-xs font-semibold text-slate-700">Explicit claim selections ({form.selectedClaims.length})</div>
                  <div className="grid gap-2 sm:grid-cols-2">{claims.map((item) => <CheckItem key={claimKey(item)} checked={form.selectedClaims.includes(claimKey(item))} onChange={(checked) => toggleClaim(claimKey(item), checked)} label={item.claim.name ?? `Claim ${item.claim.claim_number ?? item.claim.claim_id}`} detail={`Version ${item.claim.version} · ${pretty(item.claim_lifecycle.status)}`} />)}</div>
                </div>
              </div>
            ) : null}

            {form.artifactType === "INVESTIGATION_REPORT_PROJECTION" ? (
              <div><label htmlFor="ptl-artifact-handoff" className="mb-1.5 block text-xs font-semibold text-slate-700">Accepted IIS disclosure handoff</label>
                <select id="ptl-artifact-handoff" value={form.handoffId} onChange={(event) => setField("handoffId", event.target.value)} className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5 text-xs text-slate-800">
                  <option value="">Select eligible handoff</option>
                  {handoffs.map((item) => <option key={item.handoff_id} value={item.handoff_id}>{item.report?.title ?? "IIS disclosure report"} · v{item.report?.version_number ?? "?"} · {pretty(item.report?.disclosure_layer ?? "ALLOCATOR")}</option>)}
                </select>
                <p className="mt-1.5 text-[10px] leading-4 text-slate-500">Only the allocator-safe disclosure projection is used. The exact IIS grant, approval quorum, event chain and source hashes are revalidated again at download.</p>
              </div>
            ) : null}

            {form.artifactType === "EVIDENCE_BUNDLE" ? (
              <div className="space-y-4">
                <div>
                  <div className="mb-2 text-xs font-semibold text-slate-700">Existing PTL artifact versions ({form.includedArtifacts.length})</div>
                  <div className="grid gap-2 sm:grid-cols-2">{artifacts.map((item) => <CheckItem key={`${item.artifact_id}:${item.artifact_version}`} checked={form.includedArtifacts.includes(`${item.artifact_id}:${item.artifact_version}`)} onChange={(checked) => toggleArtifact(`${item.artifact_id}:${item.artifact_version}`, checked)} label={item.title} detail={`${pretty(item.artifact_type)} · v${item.artifact_version} · ${bytes(item.byte_length)}`} />)}</div>
                  {artifacts.length === 0 ? <p className="rounded-lg bg-slate-50 p-3 text-[10px] text-slate-500">Generate a PTL artifact before assembling an evidence bundle.</p> : null}
                </div>
                <CheckItem
                  checked={form.recipientAccessReady}
                  onChange={(checked) => setField("recipientAccessReady", checked)}
                  label="Prepare as an allocator recipient-ready package"
                  detail="Opt-in only. The package will include only AIV2-linked allocator due-diligence PDF artifacts and a sanitized manifest. It remains unpublished and requires a separately approved, time-limited, one-time recipient file grant."
                />
                {form.recipientAccessReady ? (
                  <p className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-[10px] leading-5 text-amber-900">
                    The server will reject non-allocator reports, internal artifacts, nested bundles, and files without a trusted AIV2 registration. This option does not enable public access or change publication authorization.
                  </p>
                ) : null}
              </div>
            ) : null}

            <div className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-100 pt-4">
              <span className="text-[10px] text-slate-500">Sources are resolved and validated server-side. No report body can be supplied by the browser.</span>
              <PTLOperationPendingGate
                workspaceId={workspaceId}
                entitlementKey="feature.public_trust.institutional_reports.publish"
                operationLabel="Artifact generation"
              >
                <button type="button" onClick={() => void generate()} disabled={generating || loading} className="inline-flex items-center gap-2 rounded-lg bg-slate-900 px-4 py-2.5 text-xs font-semibold text-white hover:bg-slate-700 disabled:cursor-not-allowed disabled:opacity-50">
                  {generating ? <RefreshCw className="h-3.5 w-3.5 animate-spin" /> : <FileCheck2 className="h-3.5 w-3.5" />}
                  {generating ? "Generating preview…" : "Generate internal preview"}
                </button>
              </PTLOperationPendingGate>
            </div>
          </div>
        </Panel>

        <Panel title={`Artifact register · ${artifacts.length}`} action={<span className="text-[10px] text-slate-500">Newest first</span>}>
          {loading ? <div className="flex items-center gap-2 py-8 text-xs text-slate-500"><RefreshCw className="h-4 w-4 animate-spin" />Loading artifact register…</div> : artifacts.length === 0 ? (
            <div className="rounded-xl border border-dashed border-slate-300 p-8 text-center"><FileArchive className="mx-auto h-7 w-7 text-slate-400" /><p className="mt-2 text-xs font-semibold text-slate-800">No PTL artifacts generated</p><p className="mt-1 text-[10px] text-slate-500">Generated previews will appear here with source and integrity references.</p></div>
          ) : (
            <div className="space-y-3">{artifacts.map((item) => {
              const key = `${item.artifact_id}:${item.artifact_version}`;
              return (
                <article key={key} className="rounded-xl border border-slate-200 p-4">
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0"><h3 className="break-words text-xs font-semibold text-slate-950">{item.title}</h3><p className="mt-1 text-[10px] text-slate-500">{pretty(item.artifact_type)} · Version {item.artifact_version}{item.version_relationship?.predecessor_version ? ` · Follows v${item.version_relationship.predecessor_version}` : " · Initial version"}</p></div>
                    <span className="shrink-0 rounded-full border border-amber-300 bg-amber-50 px-2 py-1 text-[9px] font-semibold uppercase text-amber-900">Internal preview</span>
                  </div>
                  <div className="mt-3 grid gap-2 text-[10px] sm:grid-cols-2">
                    <div className="rounded-lg bg-slate-50 p-2"><span className="block text-[9px] font-bold uppercase text-slate-500">File</span><span className="mt-1 block break-all text-slate-700">{item.file_name} · {bytes(item.byte_length)}</span></div>
                    <div className="rounded-lg bg-slate-50 p-2"><span className="block text-[9px] font-bold uppercase text-slate-500">Sources / methods</span><span className="mt-1 block text-slate-700">{item.source_summary.source_count} source(s) · {item.source_summary.method_count} method(s)</span></div>
                  </div>
                  <div className="mt-2 break-all rounded-lg bg-slate-50 p-2 text-[9px] leading-4 text-slate-600"><span className="font-bold uppercase text-slate-500">Content SHA-256 </span>{item.content_sha256}</div>
                  {item.source_summary.limitations.length ? <ul className="mt-2 list-disc space-y-1 pl-4 text-[10px] leading-4 text-slate-600">{item.source_summary.limitations.slice(0, 3).map((limitation, index) => <li key={`${index}-${limitation}`}>{limitation}</li>)}</ul> : null}
                  <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 pt-3">
                    <span className="text-[9px] font-semibold text-slate-500">Publication authorized: NO · External access: DISABLED</span>
                    <button type="button" disabled={downloading === key} onClick={() => void download(item)} className="inline-flex items-center gap-2 rounded-lg border border-slate-300 bg-white px-3 py-2 text-[10px] font-semibold text-slate-800 hover:border-slate-500 disabled:opacity-50">{downloading === key ? <RefreshCw className="h-3.5 w-3.5 animate-spin" /> : <Download className="h-3.5 w-3.5" />}Download version</button>
                  </div>
                </article>
              );
            })}</div>
          )}
          {!loading && artifacts.length > 0 ? (
            <div className="mt-4 flex items-center justify-between border-t border-slate-100 pt-3">
              <span className="text-[10px] text-slate-500">Artifact register page {artifactPage}</span>
              <div className="flex gap-2">
                <button type="button" onClick={() => void loadArtifacts(Math.max(1, artifactPage - 1))} disabled={artifactPage <= 1 || loading} className="rounded-lg border border-slate-300 px-3 py-1.5 text-[10px] font-semibold text-slate-700 disabled:opacity-40">Previous</button>
                <button type="button" onClick={() => void loadArtifacts(artifactPage + 1)} disabled={!artifactHasMore || loading} className="rounded-lg border border-slate-300 px-3 py-1.5 text-[10px] font-semibold text-slate-700 disabled:opacity-40">Next</button>
              </div>
            </div>
          ) : null}
        </Panel>
      </div>

      <div className="rounded-xl border border-slate-200 bg-slate-50 p-4 text-[10px] leading-5 text-slate-600"><AlertTriangle className="mr-2 inline h-3.5 w-3.5 text-slate-500" />Cryptographic checks establish integrity of the rendered artifact and its declared inputs; they do not establish factual truth, completeness, investment suitability or endorsement. Earlier versions remain immutable; a later version never silently overwrites a prior artifact.</div>
    </div>
  );
}


/* TTL_PTL_REFRESH_ARTIFACT_REGISTER_ONLY_AFTER_GENERATION_V1: selector reads are not repeated after artifact create or page navigation. */
