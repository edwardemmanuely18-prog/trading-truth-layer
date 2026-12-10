"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import Navbar from "../../../../../components/Navbar";
import { useWorkspaceTime } from "../../../../../components/WorkspaceTimeProvider";
import { formatWorkspaceDateTime } from "../../../../../lib/workspace-time";
import {
  api,
  API_BASE_URL,
  isApiError,
  institutionalEvidenceConnectivityApi,
  type IECGrant,
  type InstitutionalProfile,
} from "../../../../../lib/api";
import {
  institutionalSystemConnectivityApi,
  type IECClaimAcquisitionResponse,
  type InstitutionalSystemConnection,
} from "../../../../../lib/institutional-system-connectivity-api";

const enabled = process.env.NEXT_PUBLIC_TTL_IEC_STAGING_TEST_CONSOLE === "true";
const confirmationPhrase = "DEDICATED SYNTHETIC WORKSPACE";

function originOf(value: string | undefined): string | null {
  if (!value?.trim()) return null;
  try { return new URL(value).origin; } catch { return null; }
}

const configuredApiOrigin = originOf(API_BASE_URL);
const explicitlyAllowedStagingOrigin = originOf(process.env.NEXT_PUBLIC_TTL_IEC_STAGING_API_ORIGIN);
const usesKnownProductionFallback = (() => {
  try { return new URL(API_BASE_URL).hostname.toLowerCase() === "trading-truth-layer.onrender.com"; }
  catch { return true; }
})();
// The UI may create profile/grant/UCS setup records before acquisition reaches its backend guard.
// Therefore these controls stay locked unless the API origin is explicitly allow-listed for staging.
const stagingApiTargetReady = Boolean(
  configuredApiOrigin &&
  explicitlyAllowedStagingOrigin &&
  configuredApiOrigin === explicitlyAllowedStagingOrigin &&
  !usesKnownProductionFallback
);
const fixtureBaseUrl = "http://127.0.0.1:8877";
const fixtureMarker = "SYNTHETIC_FIXTURE_ONLY";
const field = "mt-1.5 w-full rounded-xl border border-slate-300 bg-white px-3 py-2.5 text-sm text-slate-900 outline-none focus:border-sky-500 focus:ring-2 focus:ring-sky-100";
const primary = "inline-flex items-center justify-center rounded-xl bg-slate-950 px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-40";
const secondary = "inline-flex items-center justify-center rounded-xl border border-slate-300 bg-white px-4 py-2.5 text-sm font-semibold text-slate-700 transition hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-40";
const panel = "rounded-2xl border border-slate-200 bg-white shadow-sm";

type StepStatus = "WAITING" | "RUNNING" | "PASS" | "FAIL";
type StepId = "preflight" | "profile" | "connection" | "health" | "discovery" | "grant" | "claim" | "final-health" | "acquisition" | "retry" | "registry";
type Step = { id: StepId; title: string; description: string; status: StepStatus; detail: string; at?: string };
type DraftRef = { id: number; version: number; name: string; lifecycle: string };
type Preflight = { profileCount: number; claimCount: number; registryCount: number; passed: boolean };

const initialSteps: Step[] = [
  { id: "preflight", title: "0. Workspace safety preflight", description: "Confirm the workspace is disposable and has no existing institution profiles, UCS claims or Registry rows.", status: "WAITING", detail: "Run the read-only preflight first." },
  { id: "profile", title: "1. Create a synthetic institutional profile", description: "Create a uniquely marked test profile in this isolated workspace.", status: "WAITING", detail: "Requires a passing preflight and explicit workspace confirmation." },
  { id: "connection", title: "2. Register the loopback fixture connection and PSC", description: "Register only the local synthetic JSON fixture with TEST environment classification.", status: "WAITING", detail: "No evidence is acquired by registration." },
  { id: "health", title: "3. Initial connection health test", description: "Exercise the health endpoint before discovery.", status: "WAITING", detail: "A successful test must explicitly report HTTP 200 and no evidence acquisition." },
  { id: "discovery", title: "4. Family-scoped capability discovery", description: "Discover the declared schema and verify PSC family-scoped capability records were registered.", status: "WAITING", detail: "Discovery is metadata, not evidence." },
  { id: "grant", title: "5. Create a bounded acquisition grant", description: "Authorize only TRADING_ACTIVITY / DEAL / the required fields / one synthetic account / a short time window.", status: "WAITING", detail: "The grant is not itself evidence registration." },
  { id: "claim", title: "6. Create a canonical UCS draft", description: "Create a synthetic TRADING claim with EXECUTION evidence class and an explicit TEST-only source boundary.", status: "WAITING", detail: "The console does not materialize, verify, publish or lock the claim." },
  { id: "final-health", title: "7. Refresh health proof and re-read readiness", description: "Repeat the final health test, then re-read the same connection through the list API immediately before acquisition.", status: "WAITING", detail: "Must still be CAPABILITIES_DISCOVERED with discovery/test timestamps and HTTP 200." },
  { id: "acquisition", title: "8. First claim-scoped acquisition", description: "Invoke the existing staging-only claim/version acquisition endpoint using a generated idempotency key.", status: "WAITING", detail: "Only the backend staging safety gates can authorize acquisition." },
  { id: "retry", title: "9. Same-key idempotent retry", description: "Repeat the exact claim/version/connection request with the same key and compare stable IDs/references.", status: "WAITING", detail: "A retry must not create a duplicate Registry record." },
  { id: "registry", title: "10. Verify durable Registry readback", description: "Fetch the returned canonical evidence ID and verify workspace, hash, native fixture identifiers, DEAL type and TEST lineage.", status: "WAITING", detail: "IEC reports transport/registration only; it does not issue TVS verdicts or claim sufficiency." },
];

function messageOf(error: unknown): string {
  if (isApiError(error)) return `HTTP ${error.status}: ${error.message}`;
  return error instanceof Error ? error.message : "The request failed without a readable error message.";
}
function nowIso() { return new Date().toISOString(); }
function uniqueSuffix() { return globalThis.crypto?.randomUUID?.().replaceAll("-", "").slice(0, 12) ?? `${Date.now()}${Math.random().toString(36).slice(2, 8)}`; }
function isoMinusHours(hours: number) { return new Date(Date.now() - hours * 60 * 60 * 1000).toISOString(); }
function isoPlusMinutes(minutes: number) { return new Date(Date.now() + minutes * 60 * 1000).toISOString(); }
function statusClass(status: StepStatus) {
  if (status === "PASS") return "border-emerald-200 bg-emerald-50 text-emerald-800";
  if (status === "FAIL") return "border-rose-200 bg-rose-50 text-rose-800";
  if (status === "RUNNING") return "border-sky-200 bg-sky-50 text-sky-800";
  return "border-slate-200 bg-slate-100 text-slate-600";
}

export default function IECStagingTestConsolePage() {
  const { timezone: workspaceTimezone, locale: workspaceLocale, dateFormat: workspaceDateFormat } = useWorkspaceTime();
  const params = useParams<{ workspaceId: string }>();
  const workspaceId = Number(params.workspaceId);
  const [confirmation, setConfirmation] = useState("");
  const [steps, setSteps] = useState<Step[]>(initialSteps);
  const [preflight, setPreflight] = useState<Preflight | null>(null);
  const [profile, setProfile] = useState<InstitutionalProfile | null>(null);
  const [system, setSystem] = useState<InstitutionalSystemConnection | null>(null);
  const [grant, setGrant] = useState<IECGrant | null>(null);
  const [draft, setDraft] = useState<DraftRef | null>(null);
  const [idempotencyKey, setIdempotencyKey] = useState("");
  const [firstResult, setFirstResult] = useState<IECClaimAcquisitionResponse | null>(null);
  const [retryResult, setRetryResult] = useState<IECClaimAcquisitionResponse | null>(null);
  const [registrySummaryBefore, setRegistrySummaryBefore] = useState<number | null>(null);
  const [registrySummaryAfter, setRegistrySummaryAfter] = useState<number | null>(null);
  const [registryRecord, setRegistryRecord] = useState<Awaited<ReturnType<typeof api.getV2EvidenceRecord>> | null>(null);
  const [busyStep, setBusyStep] = useState<StepId | null>(null);
  const [halted, setHalted] = useState(false);
  const [globalError, setGlobalError] = useState<string | null>(null);
  const [overallNotice, setOverallNotice] = useState<string | null>(null);

  const updateStep = useCallback((id: StepId, status: StepStatus, detail: string) => {
    setSteps((current) => current.map((step) => step.id === id ? { ...step, status, detail, at: status === "RUNNING" ? undefined : nowIso() } : step));
  }, []);
  const beginStep = useCallback((id: StepId, detail: string) => {
    setBusyStep(id); setGlobalError(null); setOverallNotice(null); updateStep(id, "RUNNING", detail);
  }, [updateStep]);
  const failStep = useCallback((id: StepId, error: unknown) => {
    const detail = messageOf(error);
    updateStep(id, "FAIL", detail);
    setGlobalError(detail);
    setHalted(true);
    setOverallNotice("Fail-closed stop: do not start another run or repeat a failed mutation. Preserve these identifiers and review/clean the exact dedicated synthetic workspace before trying again.");
  }, [updateStep]);
  const finishStep = useCallback((id: StepId, detail: string) => updateStep(id, "PASS", detail), [updateStep]);

  const confirmationPassed = confirmation.trim() === confirmationPhrase;
  const canStart = enabled && stagingApiTargetReady && confirmationPassed && preflight?.passed === true && !halted && busyStep === null;
  const stepStatus = useMemo(() => Object.fromEntries(steps.map((step) => [step.id, step.status])) as Record<StepId, StepStatus>, [steps]);
  const evidenceId = firstResult?.registered_evidence_refs?.[0] ?? null;

  const runStep = useCallback(async <T,>(id: StepId, action: () => Promise<T>, apply: (result: T) => void) => {
    beginStep(id, "Request in progress…");
    try {
      const result = await action();
      apply(result);
    } catch (error) {
      failStep(id, error);
    } finally {
      setBusyStep(null);
    }
  }, [beginStep, failStep]);

  async function runPreflight() {
    if (!Number.isSafeInteger(workspaceId) || workspaceId <= 0) {
      failStep("preflight", new Error("The workspace URL does not contain a valid workspace ID.")); return;
    }
    setBusyStep("preflight"); setGlobalError(null); setOverallNotice(null); setHalted(false);
    updateStep("preflight", "RUNNING", "Checking profiles, canonical UCS inventory and Evidence Registry summary…");
    setPreflight(null);
    try {
      const [profileResponse, claimResponse, registryResponse] = await Promise.all([
        institutionalEvidenceConnectivityApi.listProfiles(workspaceId),
        api.getUcsV2Claims(workspaceId),
        api.getV2EvidenceRegistrySummary(workspaceId),
      ]);
      const counts = {
        profileCount: profileResponse.profiles?.length ?? 0,
        claimCount: claimResponse.total ?? claimResponse.claims?.length ?? 0,
        registryCount: registryResponse.total_records ?? -1,
      };
      const existingSynthetic = (profileResponse.profiles ?? []).some((item) => item.metadata?.fixture_marker === fixtureMarker || item.legal_name.startsWith("Synthetic IEC staging profile "));
      const passed = counts.profileCount === 0 && counts.claimCount === 0 && counts.registryCount === 0 && !existingSynthetic;
      const result: Preflight = { ...counts, passed };
      setPreflight(result);
      if (!passed) {
        const detail = `STOP — workspace is not empty enough for a disposable run. Profiles: ${counts.profileCount}; UCS claims: ${counts.claimCount}; Registry rows: ${counts.registryCount}; existing synthetic profile marker: ${existingSynthetic ? "yes" : "no"}. Use a fresh dedicated staging workspace or review/clean it before proceeding.`;
        updateStep("preflight", "FAIL", detail); setGlobalError(detail); setHalted(true); return;
      }
      finishStep("preflight", `PASS — empty baseline confirmed. Institutional profiles: 0; UCS claims: 0; workspace Registry rows: 0. Checked at ${nowIso()}.`);
      setOverallNotice("Preflight passed. Mutating steps remain locked until you confirm the workspace is dedicated and disposable.");
    } catch (error) {
      failStep("preflight", error);
    } finally {
      setBusyStep(null);
    }
  }

  async function createSyntheticProfile() {
    if (!canStart) return;
    const suffix = uniqueSuffix();
    await runStep("profile", () => institutionalEvidenceConnectivityApi.createProfile(workspaceId, {
      legal_name: `Synthetic IEC staging profile ${suffix}`,
      institution_type: "TEST",
      jurisdiction: "TEST",
      operating_model: "CLAIM_ACQUISITION_E2E",
      metadata: { synthetic: true, fixture_marker: fixtureMarker, purpose: "staging_claim_acquisition_e2e", run_suffix: suffix },
    }), (created) => {
      if (!created.institutional_profile_id?.startsWith("institution:")) throw new Error("Profile creation did not return a canonical institutional profile ID.");
      setProfile(created);
      setIdempotencyKey(`iec-ui-e2e-${suffix}`);
      finishStep("profile", `Created synthetic profile ${created.institutional_profile_id}; marker ${fixtureMarker}.`);
    });
  }

  async function createFixtureConnection() {
    if (!canStart || !profile) return;
    const suffix = uniqueSuffix();
    const payload = {
      system_key: `iec-fixture-${suffix}`,
      system_name: `TTL Synthetic Fixture ${suffix}`,
      vendor_name: "TTL Synthetic Fixture",
      source_role: "TRADING" as const,
      environment: "TEST",
      base_url: fixtureBaseUrl,
      health_path: "/health",
      capabilities_path: "/.well-known/ttl-capabilities",
      acquisition_path: "/api/v1/ttl/acquire",
      auth_mode: "NONE" as const,
      expected_schema_version: "synthetic-schema-1.1",
      evidence_families: ["TRADING_ACTIVITY", "RISK_POSITION"],
      record_types: ["DEAL", "RISK_SNAPSHOT"],
      fields: ["deal_id", "account_id", "deal_time", "symbol", "realized_pnl", "commission", "risk_snapshot_id", "portfolio_id", "observed_at", "gross_exposure", "net_exposure", "margin_used", "currency"],
      source_metric_keys: ["fixture_var_99_1d", "fixture_gross_exposure_usd"],
    };
    await runStep("connection", () => institutionalSystemConnectivityApi.create(workspaceId, profile.institutional_profile_id, payload), (created) => {
      if (!created.system_connection_id || !created.source_node_id || !created.psc_id || created.acquisition_enabled !== false) throw new Error("Connection/PSC creation returned an incomplete identity or incorrectly advertised general acquisition as enabled.");
      setSystem(created);
      finishStep("connection", `Created connection ${created.system_connection_id}; source node ${created.source_node_id}; PSC ${created.psc_id}. URL is fixed to ${fixtureBaseUrl}.`);
    });
  }

  async function runInitialHealthTest() {
    if (!canStart || !profile || !system) return;
    await runStep("health", () => institutionalSystemConnectivityApi.test(workspaceId, profile.institutional_profile_id, system.system_connection_id, `${fixtureMarker}: UI initial health test`), (result) => {
      if (result.evidence_acquired !== false || result.acquisition_enabled !== false || result.test.http_status !== 200) throw new Error(`Health response failed contract checks (HTTP ${result.test?.http_status ?? "unknown"}); no evidence should have been acquired.`);
      setSystem(result.system);
      finishStep("health", `HTTP ${result.test.http_status}; state ${result.system.state}; last test ${result.system.last_test_at ?? "not reported"}. Evidence acquired: no.`);
    });
  }

  async function discoverCapabilities() {
    if (!canStart || !profile || !system) return;
    await runStep("discovery", () => institutionalSystemConnectivityApi.discover(workspaceId, profile.institutional_profile_id, system.system_connection_id, `${fixtureMarker}: UI family-scoped discovery`), (result) => {
      if (result.evidence_acquired !== false || result.acquisition_enabled !== false || result.system.state !== "CAPABILITIES_DISCOVERED" || result.psc_capability_profiles_registered < 1 || !result.system.last_discovery_at) throw new Error("Discovery response failed state, timestamp, PSC capability registration or no-evidence contract checks.");
      setSystem(result.system);
      finishStep("discovery", `State ${result.system.state}; discovery timestamp present; PSC capability profiles registered: ${result.psc_capability_profiles_registered}; record types: ${result.capabilities.record_types.length}; fields: ${result.capabilities.fields.length}.`);
    });
  }

  async function createScopedGrant() {
    if (!canStart || !profile || !system) return;
    const node = system.source_node_id; const psc = system.psc_id;
    const grantRef = `synthetic-e2e-grant:${uniqueSuffix()}`;
    const start = isoMinusHours(2); const end = isoPlusMinutes(5); const expires = isoPlusMinutes(30);
    await runStep("grant", () => institutionalEvidenceConnectivityApi.createGrant(workspaceId, profile.institutional_profile_id, {
      source_node_ids: [node],
      psc_ids: [psc],
      operations: ["ACQUIRE_EVIDENCE"],
      evidence_families: ["TRADING_ACTIVITY"],
      record_types: ["DEAL"],
      fields: ["deal_id", "account_id", "deal_time", "symbol", "realized_pnl", "commission"],
      source_metric_keys: [],
      authorized_scope: { account_ids: ["fixture-account-001"] },
      authorized_time_scope: { start, end, as_of: null },
      authorization_scope_ref: grantRef,
      expires_at: expires,
      license_state: "UNKNOWN",
      consent_reference: `${fixtureMarker}: read-only UI test grant`,
      metadata: { synthetic: true, fixture_marker: fixtureMarker, purpose: "single DEAL fixture acquisition" },
    }), (created) => {
      if (!created.grant_id || String(created.state).toUpperCase() !== "ACTIVE" || created.read_only !== true) throw new Error("Grant creation did not return a valid ACTIVE, read-only grant.");
      setGrant(created);
      finishStep("grant", `ACTIVE read-only grant ${created.grant_id}; one source/PSC; family TRADING_ACTIVITY; record DEAL; six-field allowlist; account fixture-account-001; expiry ${expires}.`);
    });
  }

  async function createSyntheticDraft() {
    if (!canStart || !profile || !system || !grant) return;
    const start = isoMinusHours(2); const end = isoPlusMinutes(5);
    await runStep("claim", () => api.createUcsV2DraftClaim(workspaceId, {
      claim_type: "TRADING",
      name: `Synthetic staging Trading DEAL acquisition ${uniqueSuffix()}`,
      institutional_question: "Can the synthetic source return the bounded Trading DEAL supporting record?",
      purpose: "Exercise the authenticated claim-scoped IEC acquisition path in isolated staging.",
      business_context: "Synthetic staging acceptance only; not a real institutional claim.",
      decision_supported: "None; this draft is only for route and evidence registration validation.",
      evidence_classes: "EXECUTION",
      source_classes: "Synthetic institutional JSON API fixture",
      temporal_scope: { mode: "PERIOD", period_start: start, period_end: end, as_of_date: null, lookback_value: null, lookback_unit: null, freshness_requirement: "30 days", temporal_notes: fixtureMarker },
      account_ids: ["fixture-account-001"],
      boundaries: [{ boundary_type: "SOURCE_ENVIRONMENT", values: ["TEST"], mode: "INCLUDE", source: fixtureMarker, required: true, notes: "Explicit synthetic TEST-only source environment boundary." }],
      verification_method: "Not run by this acquisition-only UI acceptance test.",
      sufficiency_rules: "No claim-sufficiency decision is performed in this staging test.",
      methodology_notes: `${fixtureMarker}; claim-scoped route acceptance only.`,
    }), (created) => {
      const claimId = Number(created.navigation?.claim_id ?? created.claim?.id ?? 0);
      const version = Number(created.navigation?.version_number ?? created.claim?.version_number ?? 0);
      if (!Number.isSafeInteger(claimId) || claimId < 1 || !Number.isSafeInteger(version) || version < 1) throw new Error("Canonical UCS draft creation returned no valid claim ID/version.");
      const lifecycle = String(created.claim?.lifecycle ?? "DRAFT").toUpperCase();
      if (lifecycle !== "DRAFT") throw new Error(`The created UCS record is not a draft (lifecycle ${lifecycle}).`);
      setDraft({ id: claimId, version, name: created.claim.name, lifecycle });
      finishStep("claim", `Created UCS claim ${claimId}, version ${version}, lifecycle ${lifecycle}; type TRADING; evidence class EXECUTION; account/time bounded; TEST-only boundary.`);
    });
  }

  async function refreshFinalReadiness() {
    if (!canStart || !profile || !system || !grant || !draft) return;
    await runStep("final-health", async () => {
      const tested = await institutionalSystemConnectivityApi.test(workspaceId, profile.institutional_profile_id, system.system_connection_id, `${fixtureMarker}: final freshness proof immediately before UI acquisition`);
      const listed = await institutionalSystemConnectivityApi.list(workspaceId, profile.institutional_profile_id);
      const reread = listed.systems.find((item) => item.system_connection_id === system.system_connection_id);
      if (!reread) throw new Error("The system list did not re-read the exact connection after the final health test.");
      const checks = {
        responseNoEvidence: tested.evidence_acquired === false,
        responseHttp200: tested.test.http_status === 200,
        responseDiscovered: tested.system.state === "CAPABILITIES_DISCOVERED" && Boolean(tested.system.last_discovery_at),
        persistedDiscovered: reread.state === "CAPABILITIES_DISCOVERED" && Boolean(reread.last_discovery_at),
        persistedFreshTest: Boolean(reread.last_test_at) && Number(reread.last_http_status) === 200 && !reread.last_error_code,
      };
      if (Object.values(checks).some((value) => !value)) throw new Error(`Readiness readback failed: ${JSON.stringify(checks)}. Acquisition was not attempted.`);
      setSystem(reread);
      return { checks, reread };
    }, (result) => finishStep("final-health", `Final health HTTP 200. List-API persisted readback: ${result.reread.state}; discovery timestamp present; test timestamp present; last HTTP ${result.reread.last_http_status}; error code absent. Acquisition has not been attempted yet.`));
  }

  async function acquireFirst() {
    if (!canStart || !profile || !system || !draft || !grant || !idempotencyKey) return;
    await runStep("acquisition", async () => {
      const summary = await api.getV2EvidenceRegistrySummary(workspaceId);
      if (summary.total_records !== 0) throw new Error(`Workspace Registry baseline changed before acquisition (${summary.total_records} rows). Stop; do not continue with this workspace.`);
      setRegistrySummaryBefore(summary.total_records);
      const result = await institutionalSystemConnectivityApi.acquireClaimEvidence(workspaceId, profile.institutional_profile_id, system.system_connection_id, draft.id, draft.version, { idempotency_key: idempotencyKey });
      if (result.status !== "COMPLETED" || result.transport_outcome !== "SUCCEEDED" || result.registration_outcome !== "REGISTERED") throw new Error(`Acquisition response was not a full success (status=${result.status}, transport=${result.transport_outcome}, registration=${result.registration_outcome}).`);
      if (result.registered_evidence_refs.length !== 1 || !result.registered_evidence_refs[0]) throw new Error("Expected exactly one canonical evidence reference from the first acquisition.");
      if (result.fixture_marker !== fixtureMarker || result.source_environment !== "TEST" || result.selected_requirement_count !== 1 || result.selected_mapping_ids.length !== 1 || result.selected_mapping_ids[0] !== "staging-trading-deal-fixture-v1") throw new Error("Acquisition result did not match the single synthetic fixture mapping contract.");
      if (result.claim_sufficiency_evaluated !== false || result.tvs_verdict !== null || result.claim_lifecycle_mutated !== false) throw new Error("IEC response incorrectly reported sufficiency, TVS verdict or claim lifecycle mutation.");
      const after = await api.getV2EvidenceRegistrySummary(workspaceId);
      if (after.total_records !== summary.total_records + 1) throw new Error(`Registry count after first acquisition was ${after.total_records}; expected ${summary.total_records + 1}.`);
      return { result, beforeCount: summary.total_records, afterCount: after.total_records };
    }, ({ result, beforeCount, afterCount }) => {
      setFirstResult(result);
      setRegistrySummaryBefore(beforeCount);
      setRegistrySummaryAfter(afterCount);
      finishStep("acquisition", `COMPLETED; transport SUCCEEDED; registration REGISTERED; canonical ref ${result.registered_evidence_refs[0]}; one mapping ${result.selected_mapping_ids[0]}; no TVS verdict or lifecycle mutation. Workspace Registry: ${beforeCount} → ${afterCount}.`);
    });
  }

  async function repeatAcquisition() {
    if (!canStart || !profile || !system || !draft || !firstResult || !idempotencyKey) return;
    await runStep("retry", async () => {
      const second = await institutionalSystemConnectivityApi.acquireClaimEvidence(workspaceId, profile.institutional_profile_id, system.system_connection_id, draft.id, draft.version, { idempotency_key: idempotencyKey });
      if (second.status !== "COMPLETED" || JSON.stringify(second.registered_evidence_refs) !== JSON.stringify(firstResult.registered_evidence_refs) || second.request_id !== firstResult.request_id || second.correlation_id !== firstResult.correlation_id || JSON.stringify(second.routes.map((route) => route.route_id)) !== JSON.stringify(firstResult.routes.map((route) => route.route_id))) throw new Error("Same-key retry failed to return the same evidence references, request/correlation IDs or route IDs.");
      const summary = await api.getV2EvidenceRegistrySummary(workspaceId);
      if (summary.total_records !== 1) throw new Error(`Same-key retry produced an unexpected workspace Registry count (${summary.total_records}; expected 1).`);
      return { second, registryCount: summary.total_records };
    }, ({ second, registryCount }) => {
      setRetryResult(second);
      setRegistrySummaryAfter(registryCount);
      finishStep("retry", `Same-key retry returned the same canonical reference and stable request/correlation/route identifiers. Workspace Registry count remains ${registryCount}.`);
    });
  }

  async function verifyRegistryReadback() {
    if (!canStart || !firstResult || !evidenceId) return;
    await runStep("registry", async () => {
      const [record, summary] = await Promise.all([api.getV2EvidenceRecord(workspaceId, evidenceId), api.getV2EvidenceRegistrySummary(workspaceId)]);
      const serialized = JSON.stringify({ metadata: record.metadata, canonical_payload: record.canonical_payload, provenance_payload: record.provenance_payload });
      const conditions = {
        exactWorkspace: record.workspace_id === workspaceId,
        nonEmptyEvidenceHash: Boolean(record.evidence_hash?.trim()),
        fixtureDealPresent: serialized.includes("fixture-deal-0001"),
        fixtureAccountPresent: serialized.includes("fixture-account-001"),
        nativeDealTypePresent: serialized.includes("institutional_source_record_type") && serialized.includes("DEAL"),
        rawSourcePayloadPresent: serialized.includes("institutional_source_raw_payload") || serialized.includes("raw_payload"),
        testEnvironmentPresent: serialized.includes("institutional_source_environment") && serialized.includes("TEST"),
        exactlyOneWorkspaceRow: summary.total_records === 1,
      };
      if (Object.values(conditions).some((value) => !value)) throw new Error(`Registry readback assertions failed: ${JSON.stringify(conditions)}.`);
      return { record, summary, conditions };
    }, (result) => {
      setRegistryRecord(result.record);
      setRegistrySummaryAfter(result.summary.total_records);
      finishStep("registry", `Durable Registry readback passed for ${evidenceId}. Workspace ${workspaceId}; evidence hash present; native DEAL/account/TEST lineage and raw source payload found; one Registry row remains after idempotent retry.`);
    });
  }

  // This console is deliberately inert unless the frontend build explicitly opts in.
  useEffect(() => {
    if (!enabled) return;
    if (!Number.isSafeInteger(workspaceId) || workspaceId <= 0) {
      setGlobalError("A valid workspace identifier is required.");
    }
  }, [workspaceId]);

  return (
    <div className="min-h-screen bg-slate-50 text-slate-900">
      <Navbar />
      <main className="mx-auto max-w-[1320px] px-4 py-7 sm:px-6 lg:px-8 lg:py-9">
        <div className="mb-6 flex flex-wrap items-start justify-between gap-4">
          <div>
            <div className="text-[10px] font-bold uppercase tracking-[0.2em] text-slate-500">Institutional Evidence Connectivity / Acceptance</div>
            <h1 className="mt-3 text-3xl font-semibold tracking-tight text-slate-950 sm:text-4xl">Synthetic staging test console</h1>
            <p className="mt-3 max-w-4xl text-sm leading-6 text-slate-600">Execute each IEC acceptance step separately from the UI, preserve the actual API result at each checkpoint, and stop at the first failed invariant. This console does not run claim sufficiency, TVS, lifecycle transitions or cleanup.</p>
          </div>
          <Link href={`/workspace/${workspaceId}/institutional-evidence-connectivity`} className={secondary}>Back to IEC</Link>
        </div>

        {!enabled || !stagingApiTargetReady ? <section className={`${panel} p-5`} role="status">
          <h2 className="text-base font-semibold text-slate-950">Staging console unavailable</h2>
          {!enabled && <p className="mt-2 text-sm leading-6 text-slate-600">To expose this page in the dedicated staging frontend, set <code>NEXT_PUBLIC_TTL_IEC_STAGING_TEST_CONSOLE=true</code> and rebuild/restart the frontend.</p>}
          {enabled && !stagingApiTargetReady && <p className="mt-2 text-sm leading-6 text-slate-600">Mutating controls remain locked until <code>NEXT_PUBLIC_API_BASE_URL</code> points to a dedicated test backend and <code>NEXT_PUBLIC_TTL_IEC_STAGING_API_ORIGIN</code> is set to the exact same origin. The configured origin must not be the default production API. Current configured origin: <code>{configuredApiOrigin ?? "invalid or missing"}</code>; explicit staging allow-list: <code>{explicitlyAllowedStagingOrigin ?? "missing"}</code>.</p>}
          <p className="mt-2 text-sm leading-6 text-slate-600">These frontend settings only prevent accidental setup writes to the wrong API. They do not prove database identity. The backend must independently pass the dedicated staging database, test environment and loopback-fixture safety gates before acquisition.</p>
        </section> : <>
          <section className="mb-5 rounded-2xl border border-rose-300 bg-rose-50 p-4 sm:p-5">
            <div className="flex items-start gap-3"><div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-white text-xl text-rose-700">!</div><div className="min-w-0 flex-1"><h2 className="text-sm font-bold text-rose-950">Destructive-scope warning — dedicated disposable workspace only</h2><p className="mt-1 text-sm leading-6 text-rose-900">This workflow creates a profile, institutional connection, PSC capability metadata, authorization grant, UCS draft and possibly Registry evidence in Workspace #{workspaceId}. Do not run it in your normal workspace. Run only in the dedicated staging database with the local fixture listening on <code>127.0.0.1:8877</code>. If any step fails after creating records, stop; do not rerun until the exact synthetic tenant has been reviewed and cleaned with the approved procedure.</p></div></div>
            <label className="mt-4 block text-sm font-semibold text-rose-950">Type <code>{confirmationPhrase}</code> to unlock mutating steps<input className={field} value={confirmation} onChange={(event) => setConfirmation(event.target.value)} autoComplete="off" placeholder={confirmationPhrase} /></label>
          </section>

          {globalError && <div className="mb-5 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-900" role="alert"><div className="font-bold">Workflow stopped</div><p className="mt-1 break-words">{globalError}</p></div>}
          {overallNotice && <div className="mb-5 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-950" role="status">{overallNotice}</div>}

          <section className={`${panel} mb-5 p-5`}>
            <div className="flex flex-wrap items-start justify-between gap-3"><div><h2 className="text-base font-semibold text-slate-950">Step-by-step execution</h2><p className="mt-1 text-sm text-slate-500">The preflight is read-only. Every write step is individually triggered and checks its response before the next step becomes available.</p></div><button type="button" className={primary} onClick={() => void runPreflight()} disabled={busyStep !== null || stepStatus.preflight === "RUNNING" || profile !== null}>{busyStep === "preflight" ? "Checking…" : "Run read-only workspace preflight"}</button></div>
            {preflight && <div className="mt-4 grid gap-3 sm:grid-cols-3"><div className="rounded-xl border border-slate-200 bg-slate-50 p-3"><div className="text-[10px] font-bold uppercase tracking-wider text-slate-500">IEC profiles</div><div className="mt-1 text-xl font-semibold">{preflight.profileCount}</div></div><div className="rounded-xl border border-slate-200 bg-slate-50 p-3"><div className="text-[10px] font-bold uppercase tracking-wider text-slate-500">UCS claims</div><div className="mt-1 text-xl font-semibold">{preflight.claimCount}</div></div><div className="rounded-xl border border-slate-200 bg-slate-50 p-3"><div className="text-[10px] font-bold uppercase tracking-wider text-slate-500">Registry rows</div><div className="mt-1 text-xl font-semibold">{preflight.registryCount}</div></div></div>}
          </section>

          <section aria-label="IEC test steps" className="space-y-3">
            {steps.slice(1).map((step) => {
              const blocked = !canStart || step.status === "PASS" || busyStep !== null;
              let action: (() => void) | null = null;
              let buttonLabel = "Run step";
              switch (step.id) {
                case "profile": action = createSyntheticProfile; buttonLabel = "Create synthetic profile"; break;
                case "connection": action = createFixtureConnection; buttonLabel = "Register fixture connection"; break;
                case "health": action = runInitialHealthTest; buttonLabel = "Test connection"; break;
                case "discovery": action = discoverCapabilities; buttonLabel = "Discover capabilities"; break;
                case "grant": action = createScopedGrant; buttonLabel = "Create bounded grant"; break;
                case "claim": action = createSyntheticDraft; buttonLabel = "Create UCS draft"; break;
                case "final-health": action = refreshFinalReadiness; buttonLabel = "Refresh health + re-read readiness"; break;
                case "acquisition": action = acquireFirst; buttonLabel = "Submit first acquisition"; break;
                case "retry": action = repeatAcquisition; buttonLabel = "Repeat same key"; break;
                case "registry": action = verifyRegistryReadback; buttonLabel = "Verify Registry readback"; break;
                default: action = null;
              }
              const prerequisites: Record<StepId, boolean> = {
                preflight: true,
                profile: Boolean(preflight?.passed && confirmationPassed && !profile),
                connection: Boolean(profile && stepStatus.profile === "PASS"),
                health: Boolean(system && stepStatus.connection === "PASS"),
                discovery: Boolean(system && stepStatus.health === "PASS"),
                grant: Boolean(system && stepStatus.discovery === "PASS"),
                claim: Boolean(grant && stepStatus.grant === "PASS"),
                "final-health": Boolean(draft && stepStatus.claim === "PASS"),
                acquisition: Boolean(draft && grant && stepStatus["final-health"] === "PASS" && idempotencyKey),
                retry: Boolean(firstResult && stepStatus.acquisition === "PASS"),
                registry: Boolean(retryResult && stepStatus.retry === "PASS"),
              };
              return <article key={step.id} className={`${panel} p-4 sm:p-5`}><div className="flex flex-col gap-4 md:flex-row md:items-start md:justify-between"><div className="flex min-w-0 flex-1 gap-3"><div className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-xl border border-slate-200 bg-slate-50 text-xs font-bold text-slate-600">{step.id === "profile" ? "1" : step.id === "connection" ? "2" : step.id === "health" ? "3" : step.id === "discovery" ? "4" : step.id === "grant" ? "5" : step.id === "claim" ? "6" : step.id === "final-health" ? "7" : step.id === "acquisition" ? "8" : step.id === "retry" ? "9" : "10"}</div><div className="min-w-0 flex-1"><div className="flex flex-wrap items-center gap-2"><h3 className="text-sm font-semibold text-slate-950">{step.title}</h3><span className={`inline-flex rounded-full border px-2 py-0.5 text-[10px] font-bold tracking-wide ${statusClass(step.status)}`}>{step.status}</span></div><p className="mt-1 text-sm leading-5 text-slate-500">{step.description}</p><p className={`mt-2 break-words text-xs leading-5 ${step.status === "FAIL" ? "text-rose-800" : "text-slate-600"}`}>{step.detail}</p>{step.at && <p className="mt-1 text-[10px] text-slate-400">Checked: {formatWorkspaceDateTime(step.at, workspaceTimezone, { dateStyle: "medium", timeStyle: "short" }, workspaceLocale, workspaceDateFormat)}</p>}</div></div><div className="shrink-0"><button type="button" className={primary} disabled={blocked || !prerequisites[step.id] || !action || halted} onClick={() => action?.()}>{busyStep === step.id ? "Working…" : buttonLabel}</button></div></div></article>;
            })}
          </section>

          <section className={`${panel} mt-5 p-5`}>
            <h2 className="text-base font-semibold text-slate-950">Current run identifiers</h2>
            <p className="mt-1 text-sm leading-5 text-slate-500">Preserve these values in the incident report if a step fails. Do not rerun on this workspace while generated records remain.</p>
            <dl className="mt-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-3 text-xs"><div><dt className="text-slate-400">Workspace</dt><dd className="mt-1 font-mono text-slate-800">{workspaceId}</dd></div><div><dt className="text-slate-400">Institutional profile</dt><dd className="mt-1 break-all font-mono text-slate-800">{profile?.institutional_profile_id ?? "Not created"}</dd></div><div><dt className="text-slate-400">System connection</dt><dd className="mt-1 break-all font-mono text-slate-800">{system?.system_connection_id ?? "Not created"}</dd></div><div><dt className="text-slate-400">Source node / PSC</dt><dd className="mt-1 break-all font-mono text-slate-800">{system ? `${system.source_node_id} / ${system.psc_id}` : "Not created"}</dd></div><div><dt className="text-slate-400">Authorization grant</dt><dd className="mt-1 break-all font-mono text-slate-800">{grant?.grant_id ?? "Not created"}</dd></div><div><dt className="text-slate-400">UCS claim / version</dt><dd className="mt-1 font-mono text-slate-800">{draft ? `${draft.id} / ${draft.version}` : "Not created"}</dd></div><div><dt className="text-slate-400">Idempotency key</dt><dd className="mt-1 break-all font-mono text-slate-800">{idempotencyKey || "Not generated"}</dd></div><div><dt className="text-slate-400">Canonical evidence ID</dt><dd className="mt-1 break-all font-mono text-slate-800">{evidenceId ?? "Not registered"}</dd></div><div><dt className="text-slate-400">Workspace Registry rows</dt><dd className="mt-1 font-mono text-slate-800">{registrySummaryBefore === null ? "Baseline pending" : `${registrySummaryBefore} before → ${registrySummaryAfter ?? "pending"} after`}</dd></div></dl>
            {firstResult && <div className="mt-4 rounded-xl border border-slate-200 bg-slate-50 p-3 text-xs leading-5 text-slate-700"><div className="font-semibold">First acquisition contract</div><p className="mt-1">Status: {firstResult.status} · Transport: {firstResult.transport_outcome} · Registration: {firstResult.registration_outcome}</p><p>Request: {firstResult.request_id} · Correlation: {firstResult.correlation_id}</p><p>Selected mappings: {firstResult.selected_mapping_ids.join(", ") || "None reported"}</p><p>Sufficiency evaluated: no · TVS verdict: none · Lifecycle mutation: no</p></div>}
            {registryRecord && <div className="mt-4 rounded-xl border border-emerald-200 bg-emerald-50 p-3 text-xs leading-5 text-emerald-900"><div className="font-semibold">Canonical Registry record verified</div><p className="mt-1">Evidence ID: {registryRecord.canonical_evidence_id}</p><p>Evidence hash: {registryRecord.evidence_hash}</p><p>Workspace binding: {registryRecord.workspace_id}</p></div>}
          </section>
          <p className="mt-5 rounded-xl border border-amber-200 bg-amber-50 p-4 text-xs leading-5 text-amber-950">Cleanup is intentionally not exposed as a generic UI delete action. After success or any failure following a write, use the reviewed tenant-specific cleanup/recovery procedure and verify the workspace and Registry baseline before another run. If the backend returns the readiness HTTP 409, this console records the exact failing step and halts without weakening the guard.</p>
        </>}
      </main>
    </div>
  );
}
