"use client";

import { type FormEvent, useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import Navbar from "../../../../../../components/Navbar";
import { useWorkspaceTime } from "../../../../../../components/WorkspaceTimeProvider";
import { formatWorkspaceDateTime } from "../../../../../../lib/workspace-time";
import { apiFetch } from "../../../../../../lib/api";
import {
  institutionalSystemConnectivityApi,
  type InstitutionalSystemConnection,
} from "../../../../../../lib/institutional-system-connectivity-api";

const panel = "rounded-2xl border border-slate-200 bg-white shadow-sm";
const field = "mt-1.5 w-full rounded-xl border border-slate-300 bg-white px-3.5 py-2.5 text-sm text-slate-900 outline-none transition placeholder:text-slate-400 focus:border-sky-500 focus:ring-2 focus:ring-sky-100";
const primary = "inline-flex items-center justify-center rounded-xl bg-slate-950 px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-50";
const secondary = "inline-flex items-center justify-center rounded-xl border border-slate-300 bg-white px-4 py-2.5 text-sm font-semibold text-slate-700 transition hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50";

type AcquisitionRoute = {
  route_id: string;
  requirement_id: string;
  source_node_id: string;
  psc_id: string;
  system_connection_id: string;
  adapter_ref: string;
  dispatch_family: string;
  transport_outcome: string;
  registration_outcome: string;
  registered_evidence_refs: string[];
  registered_source_metric_refs: string[];
};

type AcquisitionRequirement = {
  requirement_id: string;
  availability_state: string;
  requested: boolean;
  supported: boolean | null;
  authorized: boolean | null;
  returned: boolean;
  registered: boolean;
  records_returned: number;
  observed_fields: string[];
  observed_record_types: string[];
  source_metric_keys_returned: string[];
  coverage_ratio: number | null;
  limitations: string[];
  reason_codes: string[];
  evidence_refs: string[];
  registered_source_metric_refs: string[];
};

type AcquisitionError = { stage: string; reason: string };
type AcquisitionResponse = {
  contract: "TTL_IEC_GENERAL_SOURCE_ACQUISITION_RESPONSE";
  contract_version: "1.0";
  status: "COMPLETED" | "PARTIAL" | "FAILED";
  workspace_id: number;
  institutional_profile_id: string;
  system_connection_id: string;
  source_node_id: string;
  psc_id: string;
  source_environment: string;
  source_contract_id: string;
  source_contract_version: string;
  request_id: string;
  correlation_id: string;
  idempotency_key: string;
  transport_outcome: string;
  registration_outcome: string;
  canonical_availability_state: string;
  source_contract_requirement_count: number;
  routes: AcquisitionRoute[];
  requirements: AcquisitionRequirement[];
  registered_evidence_refs: string[];
  registered_source_metric_refs: string[];
  limitations: string[];
  errors: AcquisitionError[];
  claim_operations_follow_up: "CLAIM_OPERATIONS_CONSUMES_REGISTRY_EVIDENCE_LATER";
};

type AcquisitionRequestBody = { idempotency_key: string; correlation_id?: string };

function createIdempotencyKey(): string {
  const nonce = typeof globalThis.crypto !== "undefined" && typeof globalThis.crypto.randomUUID === "function"
    ? globalThis.crypto.randomUUID().replace(/-/g, "")
    : `${Date.now().toString(36)}${Math.random().toString(36).slice(2, 18)}`;
  return `iec-general-${nonce}`;
}

function detailMessage(error: unknown): string {
  return error instanceof Error ? error.message : "Source acquisition failed. Review the API response and server-side policy.";
}

function statusTone(status: string): string {
  if (status === "COMPLETED") return "border-emerald-200 bg-emerald-50 text-emerald-800";
  if (status === "PARTIAL") return "border-amber-200 bg-amber-50 text-amber-900";
  return "border-rose-200 bg-rose-50 text-rose-800";
}

function RefList({ title, values }: { title: string; values: string[] }) {
  return (
    <section className="max-h-72 min-w-0 overflow-y-auto rounded-xl border border-slate-200 bg-slate-50 shadow-sm" aria-label={title}>
      <div className="sticky top-0 z-10 flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 bg-slate-100/95 px-3 py-3 backdrop-blur">
        <div className="text-[10px] font-bold uppercase tracking-[0.13em] text-slate-700">{title}</div>
        <span className="rounded-full border border-slate-300 bg-white px-2 py-0.5 text-[10px] font-semibold text-slate-700">{values.length} reference{values.length === 1 ? "" : "s"}</span>
      </div>
      {values.length === 0 ? (
        <p className="p-3 text-xs font-medium text-slate-600">No durable Registry references returned.</p>
      ) : (
        <ul className="grid grid-cols-1 gap-2 p-3 sm:grid-cols-2">
          {values.map((value) => (
            <li key={value} className="min-w-0 rounded-lg border border-slate-200 bg-white px-3 py-2.5 shadow-sm transition hover:border-sky-300 hover:bg-sky-50/40">
              <code title={value} className="block break-all font-mono text-[11px] font-medium leading-5 text-slate-800">{value}</code>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function humanizeIdentifier(value: string): string {
  if (!value) return value;
  if (!value.includes("_") && !(value === value.toUpperCase() && /[A-Z]/.test(value))) return value;
  const acronyms: Record<string, string> = {
    ttl: "TTL", iec: "IEC", uea: "UEA", api: "API", http: "HTTP", https: "HTTPS",
    json: "JSON", id: "ID", ids: "IDs", utc: "UTC", ssrf: "SSRF", pii: "PII",
    pnl: "PnL", var: "VaR", nav: "NAV", fx: "FX", oms: "OMS", ems: "EMS",
  };
  const minorWords = new Set(["a", "an", "and", "as", "at", "by", "for", "from", "in", "of", "on", "or", "the", "to", "with"]);
  const words = value.replace(/_+/g, " ").trim().split(/\s+/).filter(Boolean);
  return words.map((word, index) => {
    const lower = word.toLowerCase();
    if (acronyms[lower]) return acronyms[lower];
    if (index > 0 && minorWords.has(lower)) return lower;
    if (/^v\d+$/i.test(word)) return word.toUpperCase();
    return lower.charAt(0).toUpperCase() + lower.slice(1);
  }).join(" ");
}

function OutcomeStatusCard({ label, value }: { label: string; value: string }) {
  return (
    <div className="min-w-0 rounded-xl border border-slate-200 bg-slate-50 p-3">
      <div className="text-[10px] font-bold uppercase tracking-wider text-slate-600">{label}</div>
      <div className="mt-1 break-words text-sm font-semibold text-slate-950">{humanizeIdentifier(value)}</div>
    </div>
  );
}

function ObservedValuesCard({ label, values }: { label: string; values: string[] }) {
  return (
    <div className="min-w-0 rounded-xl border border-slate-200 bg-white p-3 shadow-sm">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="text-xs font-semibold text-slate-800">{label}</div>
        <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[10px] font-semibold tabular-nums text-slate-700">{values.length}</span>
      </div>
      {values.length === 0 ? (
        <p className="mt-2 text-xs font-medium text-slate-600">None reported</p>
      ) : (
        <div className="mt-2 flex flex-wrap gap-1.5">
          {values.map((value) => (
            <span key={value} title={value} className="max-w-full break-words rounded-md border border-slate-200 bg-slate-50 px-2 py-1 text-[11px] font-medium leading-4 text-slate-800">{humanizeIdentifier(value)}</span>
          ))}
        </div>
      )}
    </div>
  );
}

function ReasonGroup({ label, values }: { label: string; values: string[] }) {
  if (values.length === 0) return null;
  return (
    <div className="mt-3 first:mt-0">
      <div className="mb-1.5 text-[11px] font-bold uppercase tracking-wide text-amber-950">{label}</div>
      <div className="flex flex-wrap gap-2">
        {values.map((value) => (
          <span key={value} title={value} className="rounded-lg border border-amber-300 bg-white px-2.5 py-1.5 text-xs font-semibold leading-5 text-amber-950 shadow-sm">{humanizeIdentifier(value)}</span>
        ))}
      </div>
    </div>
  );
}

function isExplicitMatureFundTestSource(system: InstitutionalSystemConnection): boolean {
  const key = system.system_key.trim().toLowerCase();
  const baseUrl = system.base_url.trim().replace(/\/+$/, "").toLowerCase();
  const capabilities = (system.discovered_capabilities ?? {}) as unknown as Record<string, unknown>;
  const remoteSystemId = typeof capabilities.system_id === "string" ? capabilities.system_id.trim().toLowerCase() : "";
  const profiles: Record<string, { schemaVersion: string; role: string }> = {
    "meridian-crown-identity-api": { schemaVersion: "mcc-identity-v1", role: "DILIGENCE" },
    "meridian-crown-infrastructure-api": { schemaVersion: "mcc-infrastructure-v1", role: "TECHNOLOGY" },
    "meridian-crown-financial-api": { schemaVersion: "mcc-financial-v1", role: "FINANCIAL" },
    "meridian-crown-trading-api": { schemaVersion: "mcc-trading-v1", role: "TRADING" },
    "meridian-crown-risk-api": { schemaVersion: "mcc-risk-v1", role: "RISK" },
    "meridian-crown-governance-api": { schemaVersion: "mcc-governance-v1", role: "CONTROL" },
    "meridian-crown-due-diligence-api": { schemaVersion: "mcc-due-diligence-v1", role: "DILIGENCE" },
    "meridian-crown-transparency-api": { schemaVersion: "mcc-transparency-v1", role: "REPORTING" },
    "meridian-crown-integrity-api": { schemaVersion: "mcc-integrity-v1", role: "CONTROL" },
    "meridian-crown-compliance-api": { schemaVersion: "mcc-compliance-v1", role: "CONTROL" },
    "meridian-crown-reputation-api": { schemaVersion: "mcc-reputation-v1", role: "REPORTING" },
    "meridian-crown-portfolio-api": { schemaVersion: "mcc-portfolio-v1", role: "PORTFOLIO" },
  };
  const profile = profiles[remoteSystemId];
  if (!profile) return false;
  const legacyTradingKey = remoteSystemId === "meridian-crown-trading-api" && key === "meridian-crown-trading-systems-api-synthetic";
  const stableKeyMatches = key === remoteSystemId || legacyTradingKey;
  return stableKeyMatches &&
    system.environment.trim().toUpperCase() === "TEST" &&
    baseUrl === "http://127.0.0.1:8878" &&
    system.expected_schema_version === profile.schemaVersion &&
    system.source_role === profile.role;
}

export default function GeneralInstitutionalAcquisitionPage() {
  const { timezone: workspaceTimezone, locale: workspaceLocale, dateFormat: workspaceDateFormat } = useWorkspaceTime();
  const params = useParams<{ workspaceId: string; profileId: string }>();
  const workspaceId = Number(params.workspaceId);
  const profileId = decodeURIComponent(params.profileId);
  const [systems, setSystems] = useState<InstitutionalSystemConnection[]>([]);
  const [selectedSystemId, setSelectedSystemId] = useState("");
  const [idempotencyKey, setIdempotencyKey] = useState("");
  const [correlationId, setCorrelationId] = useState("");
  const [loading, setLoading] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [result, setResult] = useState<AcquisitionResponse | null>(null);

  const load = useCallback(async () => {
    if (!Number.isSafeInteger(workspaceId) || workspaceId <= 0 || !profileId) {
      setError("A valid workspace and institutional profile are required.");
      setLoading(false);
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const response = await institutionalSystemConnectivityApi.list(workspaceId, profileId);
      setSystems(response.systems ?? []);
    } catch (cause) {
      setError(detailMessage(cause));
    } finally {
      setLoading(false);
    }
  }, [workspaceId, profileId]);

  useEffect(() => {
    void load();
    setIdempotencyKey((current) => current || createIdempotencyKey());
  }, [load]);

  const sourceOptions = useMemo(() => systems.filter((system) => {
    const key = system.system_key.trim().toLowerCase();
    const discovered = system.state.toUpperCase() === "CAPABILITIES_DISCOVERED" && Boolean(system.last_discovery_at);
    const approvedMatureFundTestSource = isExplicitMatureFundTestSource(system);
    return discovered && (approvedMatureFundTestSource || (
      !["risk-core", "ttl-synthetic-institutional-source"].includes(key) &&
      !key.includes("synthetic") && !key.includes("fixture")
    ));
  }), [systems]);

  const selectedSystem = sourceOptions.find((system) => system.system_connection_id === selectedSystemId) ?? null;

  async function handleAcquire(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selectedSystem) {
      setError("Select a discovered institutional source connection.");
      return;
    }
    if (!/^[A-Za-z0-9][A-Za-z0-9._:-]{7,127}$/.test(idempotencyKey)) {
      setError("The idempotency key must be 8–128 characters and use letters, digits, dot, underscore, colon or hyphen.");
      return;
    }
    if (correlationId && !/^[A-Za-z0-9][A-Za-z0-9._:-]{7,127}$/.test(correlationId)) {
      setError("The correlation ID must be 8–128 characters and use letters, digits, dot, underscore, colon or hyphen.");
      return;
    }

    setSubmitting(true);
    setError(null);
    setNotice(null);
    setResult(null);
    try {
      const path =
        `/workspaces/${workspaceId}` +
        `/institutional-evidence-connectivity/profiles/${encodeURIComponent(profileId)}` +
        `/institutional-sources/${encodeURIComponent(selectedSystem.system_connection_id)}` +
        `/general-acquisitions`;
      const payload: AcquisitionRequestBody = {
        idempotency_key: idempotencyKey.trim(),
        ...(correlationId.trim() ? { correlation_id: correlationId.trim() } : {}),
      };
      const response = await apiFetch<AcquisitionResponse>(path, {
        method: "POST",
        body: JSON.stringify(payload),
        cache: "no-store",
      });
      setResult(response);
      if (response.status === "COMPLETED") {
        setNotice("Source evidence and metrics were acquired and registered in the canonical Evidence Registry. Claim Operations consumes Registry evidence separately using the saved claim period and scope.");
      } else {
        setNotice("The request returned a non-complete acquisition result. Review the registration references and reason codes before retrying.");
      }
    } catch (cause) {
      setError(detailMessage(cause));
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="min-h-screen bg-slate-50 text-slate-900">
      <Navbar />
      <main className="mx-auto max-w-[1280px] px-4 py-7 sm:px-6 lg:px-8 lg:py-9">
        <div className="mb-5 flex flex-wrap items-center justify-between gap-3">
          <div>
            <div className="text-[10px] font-bold uppercase tracking-[0.17em] text-cyan-800">Institutional Evidence Connectivity</div>
            <h1 className="mt-2 text-2xl font-semibold tracking-tight text-slate-950 sm:text-3xl">General acquisition console</h1>
            <p className="mt-2 max-w-3xl text-sm leading-6 text-slate-600">Acquire authorized raw source records and source-reported metrics, then register them in the canonical Evidence Registry. Claim Operations consumes that evidence in a separate step according to the claim&apos;s saved period and scope.</p>
          </div>
          <Link href={`/workspace/${workspaceId}/institutional-evidence-connectivity/${encodeURIComponent(profileId)}`} className={secondary}>Back to institution</Link>
        </div>

        <section className="mb-6 rounded-2xl border border-amber-200 bg-amber-50 p-4 sm:p-5" aria-label="Acquisition safety boundary">
          <div className="flex items-start gap-3">
            <span className="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-amber-300 bg-white text-sm font-bold text-amber-800">!</span>
            <div>
              <h2 className="text-sm font-semibold text-amber-950">Server-side source controls</h2>
              <p className="mt-1 text-xs leading-5 text-amber-900/80">Before source data is read, the server validates connection health, discovered capabilities, source identity, authorization scope and the approved source contract. Acquired records and metrics are registered in the canonical Registry. This action does not load or change a claim, evaluate sufficiency, or issue a verification verdict.</p>
            </div>
          </div>
        </section>

        {error && <div className="mb-5 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800" role="alert"><div className="font-semibold">Request or loading error</div><p className="mt-1 break-words">{error}</p></div>}
        {notice && <div className="mb-5 rounded-xl border border-sky-200 bg-sky-50 px-4 py-3 text-sm text-sky-900" role="status">{notice}</div>}

        <section className={`${panel} overflow-hidden`} aria-labelledby="general-acquisition-form-title">
          <div className="border-b border-slate-200 px-5 py-4 sm:px-6">
            <div className="text-[10px] font-bold uppercase tracking-[0.15em] text-slate-500">01 · Request controls</div>
            <h2 id="general-acquisition-form-title" className="mt-1 text-lg font-semibold text-slate-950">Choose an institutional source</h2>
            <p className="mt-1 text-xs leading-5 text-slate-500">Evidence requirements for this source contract, authorization, source scope and route selection are derived by the backend. No claim inventory is loaded or needed for this operation.</p>
          </div>

          <form onSubmit={handleAcquire} className="space-y-5 p-5 sm:p-6">
            <label className="block text-xs font-semibold text-slate-700">Institutional source connection
              <select
                className={field}
                value={selectedSystemId}
                onChange={(event) => setSelectedSystemId(event.target.value)}
                disabled={loading || submitting}
                required
              >
                <option value="">Select a discovered source connection</option>
                {sourceOptions.map((system) => (
                  <option key={system.system_connection_id} value={system.system_connection_id}>
                    {system.system_name} · {system.source_role} · schema {system.expected_schema_version || "not declared"}{isExplicitMatureFundTestSource(system) ? " · approved local TEST fixture" : ""}
                  </option>
                ))}
              </select>
              {selectedSystem && <span className="mt-2 block font-normal leading-5 text-slate-500">Environment: {selectedSystem.environment} · Connection state: {selectedSystem.state} · Last connection test: {selectedSystem.last_test_at ? formatWorkspaceDateTime(selectedSystem.last_test_at, workspaceTimezone, { dateStyle: "medium", timeStyle: "short" }, workspaceLocale, workspaceDateFormat) : "Not recorded"} · Capabilities discovered: {selectedSystem.last_discovery_at ? formatWorkspaceDateTime(selectedSystem.last_discovery_at, workspaceTimezone, { dateStyle: "medium", timeStyle: "short" }, workspaceLocale, workspaceDateFormat) : "Not recorded"}</span>}
              {sourceOptions.length === 0 && !loading && <span className="mt-2 block font-normal leading-5 text-amber-800">No eligible discovered institutional source is available. Register the source, test the connection, and discover its family-scoped capabilities first.</span>}
            </label>

            <div className="grid gap-4 md:grid-cols-2">
              <label className="block text-xs font-semibold text-slate-700">Idempotency key
                <input className={field} value={idempotencyKey} onChange={(event) => setIdempotencyKey(event.target.value)} minLength={8} maxLength={128} pattern="[A-Za-z0-9][A-Za-z0-9._:\\-]{7,127}" required disabled={submitting} />
                <span className="mt-1 block font-normal leading-5 text-slate-500">Keep the same key when retrying the same logical acquisition. Generate a new key only for a new acquisition.</span>
              </label>
              <label className="block text-xs font-semibold text-slate-700">Correlation ID (optional)
                <input className={field} value={correlationId} onChange={(event) => setCorrelationId(event.target.value)} minLength={8} maxLength={128} pattern="[A-Za-z0-9][A-Za-z0-9._:\\-]{7,127}" placeholder="iec-correlation-20261019-01" disabled={submitting} />
                <span className="mt-1 block font-normal leading-5 text-slate-500">Use a stable reference when associating this request with an operator task.</span>
              </label>
            </div>

            <div className="flex flex-wrap items-center gap-2 border-t border-slate-100 pt-4">
              <button type="submit" className={primary} disabled={loading || submitting || !selectedSystem || !idempotencyKey.trim()}>{submitting ? "Acquiring and registering evidence…" : "Submit general acquisition"}</button>
              <button type="button" className={secondary} disabled={submitting} onClick={() => setIdempotencyKey(createIdempotencyKey())}>Generate new request key</button>
              <button type="button" className={secondary} disabled={loading || submitting} onClick={() => void load()}>Refresh source state</button>
              {loading && <span className="text-xs text-slate-500">Loading institutional source connections…</span>}
            </div>
          </form>
        </section>

        {result && <section className="mt-6 space-y-4" aria-labelledby="general-acquisition-result-title">
          <div className={`${panel} p-5 sm:p-6`}>
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div><div className="text-[10px] font-bold uppercase tracking-[0.15em] text-slate-500">02 · Result</div><h2 id="general-acquisition-result-title" className="mt-1 text-lg font-semibold text-slate-950">Acquisition and registration outcome</h2><p className="mt-1 break-all font-mono text-[11px] text-slate-500">Request {result.request_id} · Correlation {result.correlation_id}</p></div>
              <span className={`rounded-full border px-3 py-1.5 text-xs font-bold ${statusTone(result.status)}`}>{result.status}</span>
            </div>
            <div className="mt-5 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
              <div className="rounded-xl bg-slate-50 p-3"><div className="text-[10px] font-bold uppercase tracking-wider text-slate-500">Transport</div><div className="mt-1 text-sm font-semibold text-slate-900">{result.transport_outcome}</div></div>
              <div className="rounded-xl bg-slate-50 p-3"><div className="text-[10px] font-bold uppercase tracking-wider text-slate-500">Registry registration</div><div className="mt-1 text-sm font-semibold text-slate-900">{result.registration_outcome}</div></div>
              <div className="rounded-xl bg-slate-50 p-3"><div className="text-[10px] font-bold uppercase tracking-wider text-slate-500">Source contracts requested</div><div className="mt-1 text-sm font-semibold text-slate-900">{result.source_contract_requirement_count}</div></div>
              <div className="rounded-xl bg-slate-50 p-3"><div className="text-[10px] font-bold uppercase tracking-wider text-slate-500">Canonical availability</div><div className="mt-1 text-sm font-semibold text-slate-900">{result.canonical_availability_state}</div></div>
            </div>
            <div className="mt-4 grid gap-3 lg:grid-cols-2">
              <RefList title="Canonical raw-evidence references" values={result.registered_evidence_refs} />
              <RefList title="Canonical source-metric references" values={result.registered_source_metric_refs} />
            </div>
            <div className="mt-4 rounded-xl border border-sky-200 bg-sky-50 px-3 py-3 text-xs leading-5 text-sky-950">Source contract: {result.source_contract_id} · version {result.source_contract_version}. Claim Operations consumes evidence from the Registry separately; this response does not make a claim decision.</div>
          </div>

          <section className={`${panel} overflow-hidden`} aria-labelledby="route-outcomes-title">
            <div className="border-b border-slate-200 px-5 py-4">
              <h3 id="route-outcomes-title" className="text-sm font-semibold text-slate-950">Route outcomes</h3>
              <p className="mt-1 text-xs text-slate-600">A successful transport is complete only when the canonical Registry returns durable registration references.</p>
            </div>
            {result.routes.length === 0 ? (
              <p className="px-5 py-4 text-sm text-slate-600">No route outcomes were returned.</p>
            ) : (
              <div className="divide-y divide-slate-200">
                {result.routes.map((route, index) => (
                  <article key={`${route.route_id}:${index}`} className="p-4 sm:p-5">
                    <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
                      <OutcomeStatusCard label="Evidence contract" value={route.requirement_id} />
                      <OutcomeStatusCard label="Transport" value={route.transport_outcome} />
                      <OutcomeStatusCard label="Registration" value={route.registration_outcome} />
                      <OutcomeStatusCard label="Durable references" value={`${route.registered_evidence_refs.length} raw · ${route.registered_source_metric_refs.length} metrics`} />
                    </div>
                  </article>
                ))}
              </div>
            )}
          </section>

          <section className={`${panel} overflow-hidden`} aria-labelledby="source-contract-outcomes-title">
            <div className="border-b border-slate-200 px-5 py-4">
              <h3 id="source-contract-outcomes-title" className="text-sm font-semibold text-slate-950">Source contract outcomes</h3>
              <p className="mt-1 text-xs text-slate-600">Observed types, fields and metrics are shown as separate inventories for easier review.</p>
            </div>
            {result.requirements.length === 0 ? (
              <p className="px-5 py-4 text-sm text-slate-600">No contract outcome rows were returned.</p>
            ) : (
              <div className="divide-y divide-slate-200">
                {result.requirements.map((requirement) => (
                  <article key={requirement.requirement_id} className="space-y-3 p-4 sm:p-5">
                    <div className="flex flex-wrap items-start justify-between gap-2">
                      <div className="min-w-0 break-all font-mono text-xs font-semibold text-slate-950">{requirement.requirement_id}</div>
                      <span className="rounded-full border border-slate-300 bg-slate-100 px-2.5 py-1 text-[10px] font-bold text-slate-800">{humanizeIdentifier(requirement.availability_state)}</span>
                    </div>
                    <div className="grid gap-2 sm:grid-cols-2 xl:grid-cols-4">
                      <OutcomeStatusCard label="Authorized" value={requirement.authorized == null ? "Unknown" : requirement.authorized ? "Yes" : "No"} />
                      <OutcomeStatusCard label="Returned" value={requirement.returned ? "Yes" : "No"} />
                      <OutcomeStatusCard label="Registered" value={requirement.registered ? "Yes" : "No"} />
                      <OutcomeStatusCard label="Records returned" value={String(requirement.records_returned)} />
                      {requirement.coverage_ratio != null && <OutcomeStatusCard label="Coverage ratio" value={`${(requirement.coverage_ratio * 100).toFixed(1)}%`} />}
                    </div>
                    <div className="grid gap-3 xl:grid-cols-3">
                      <ObservedValuesCard label="Observed record types" values={requirement.observed_record_types} />
                      <ObservedValuesCard label="Observed fields" values={requirement.observed_fields} />
                      <ObservedValuesCard label="Source metric keys" values={requirement.source_metric_keys_returned} />
                    </div>
                    {(requirement.reason_codes.length > 0 || requirement.limitations.length > 0) && (
                      <div className="rounded-xl border border-amber-300 bg-amber-50 p-4">
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <h4 className="text-sm font-bold text-amber-950">Reason codes and limitations</h4>
                          <span className="rounded-full border border-amber-300 bg-white px-2 py-0.5 text-[10px] font-semibold text-amber-950">{requirement.reason_codes.length + requirement.limitations.length} item(s)</span>
                        </div>
                        <p className="mt-1 text-xs leading-5 text-amber-950">These messages describe acquisition or coverage conditions; they do not change the source-reported values.</p>
                        <div className="mt-3 grid gap-3 md:grid-cols-2">
                          <ReasonGroup label="Reason codes" values={Array.from(new Set(requirement.reason_codes))} />
                          <ReasonGroup label="Limitations" values={Array.from(new Set(requirement.limitations))} />
                        </div>
                      </div>
                    )}
                  </article>
                ))}
              </div>
            )}
          </section>

          {result.errors.length > 0 && (
            <section className="rounded-xl border border-rose-300 bg-rose-50 p-4" aria-labelledby="acquisition-errors-title">
              <h3 id="acquisition-errors-title" className="text-sm font-bold text-rose-950">Acquisition errors</h3>
              <ul className="mt-3 grid gap-2 md:grid-cols-2">
                {result.errors.map((item, index) => (
                  <li key={`${item.stage}:${item.reason}:${index}`} className="min-w-0 rounded-lg border border-rose-200 bg-white p-3 text-sm text-rose-950 shadow-sm">
                    <div className="text-xs font-bold text-rose-950">{humanizeIdentifier(item.stage)}</div>
                    <div title={item.reason} className="mt-1 break-words text-sm font-semibold text-rose-900">{humanizeIdentifier(item.reason)}</div>
                  </li>
                ))}
              </ul>
            </section>
          )}
        </section>}
      </main>
    </div>
  );
}
