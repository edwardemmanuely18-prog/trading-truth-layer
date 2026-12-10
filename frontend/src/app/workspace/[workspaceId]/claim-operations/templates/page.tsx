"use client";

import Link from "next/link";
import { Fragment, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useParams } from "next/navigation";

import { api } from "@/lib/api";
import {
  isNetworkOrServiceFailure,
  resolveClaimOperationsReadFailure,
  type ClaimOperationsReadFailure,
} from "@/components/claim-operations/claimOperationsPageState";
import ClaimOperationsPageShell, {
  Badge,
  Metric,
  Panel,
} from "@/components/claim-operations/ClaimOperationsShell";
import { CLAIM_PROFILES, type UcsClaimType } from "../../../../../components/claim-operations/ucsV2Model";

type TemporalScopeMode = "PERIOD" | "AS_OF" | "LOOKBACK" | "ONGOING";
type TemplateRecord = Record<string, unknown>;

const TEMPLATE_BLUEPRINT_PREFIX = "UCS_V2_BLUEPRINT:";

const TEMPLATE_TYPES = [
  "monthly",
  "quarterly",
  "annual",
  "portfolio",
  "fund",
  "strategy",
  "copy_trading",
  "broker",
  "allocator",
  "institutional",
  "custom",
] as const;

type TemplateBlueprint = {
  version: 1;
  claim_type: UcsClaimType;
  name: string;
  institutional_question: string;
  decision_supported: string;
  business_context: string;
  intended_consumers: string[];
  reliance_limitations: string[];
  temporal_scope: {
    mode: TemporalScopeMode;
    period_start: string | null;
    period_end: string | null;
    as_of_date: string | null;
    lookback_value: number | null;
    lookback_unit: string | null;
  };
  scope_notes: string;
  account_scope_mode: "ALL" | "SELECTED";
  account_ids: string[];
};

function normalizeType(value: string | null): UcsClaimType {
  if (value && CLAIM_PROFILES.some((item) => item.type === value)) {
    return value as UcsClaimType;
  }
  return (CLAIM_PROFILES[0]?.type ?? "IDENTITY") as UcsClaimType;
}

function splitList(value: string): string[] {
  return value
    .split(/[,;\n]+/)
    .map((item) => item.trim())
    .filter(Boolean);
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return Boolean(value) && typeof value === "object" && !Array.isArray(value);
}

function parseTemplateBlueprint(
  template: TemplateRecord,
): Partial<TemplateBlueprint> | null {
  // Canonical path: backend returns the structured blueprint directly.
  const direct =
    template.blueprint ??
    template.template_blueprint ??
    template.claim_blueprint;

  if (isRecord(direct)) {
    return direct as Partial<TemplateBlueprint>;
  }

  // Compatibility path for templates persisted using the
  // methodology-notes envelope.
  const notes =
    typeof template.methodology_notes === "string"
      ? template.methodology_notes
      : "";

  const prefixes = [
    TEMPLATE_BLUEPRINT_PREFIX,
    "TTL_UCS_V2_BLUEPRINT:",
  ];

  for (const prefix of prefixes) {
    const prefixIndex = notes.indexOf(prefix);

    if (prefixIndex < 0) {
      continue;
    }

    const raw = notes
      .slice(prefixIndex + prefix.length)
      .trim();

    if (!raw) {
      continue;
    }

    // The canonical backend serializer places the JSON blueprint
    // after the prefix at the end of methodology_notes.
    //
    // Older browser-side templates may have placed methodology text
    // after the JSON on a later line, so parse only the first line.
    const candidate = raw.split("\n", 1)[0]?.trim();

    if (!candidate) {
      continue;
    }

    try {
      const parsed = JSON.parse(candidate) as unknown;

      if (isRecord(parsed)) {
        return parsed as Partial<TemplateBlueprint>;
      }
    } catch {
      // Continue checking the next supported envelope format.
    }

    // Defensive fallback for a legacy payload where the JSON spans
    // more than one line.
    try {
      const parsed = JSON.parse(raw) as unknown;

      if (isRecord(parsed)) {
        return parsed as Partial<TemplateBlueprint>;
      }
    } catch {
      // Not a valid structured blueprint.
    }
  }

  return null;
}

function describeTemporalScope(blueprint: Partial<TemplateBlueprint> | null): string {
  const temporal = blueprint?.temporal_scope;
  if (!temporal?.mode) return "Not defined";

  switch (temporal.mode) {
    case "PERIOD":
      return temporal.period_start && temporal.period_end
        ? `${temporal.period_start} → ${temporal.period_end}`
        : "Historical period";
    case "AS_OF":
      return temporal.as_of_date ? `As of ${temporal.as_of_date}` : "Point in time";
    case "LOOKBACK":
      return temporal.lookback_value && temporal.as_of_date
        ? `${temporal.lookback_value} ${temporal.lookback_unit ?? "units"} ending ${temporal.as_of_date}`
        : "Lookback window";
    case "ONGOING":
      return "Ongoing / event-driven";
  }
}

function blueprintCompleteness(template: TemplateRecord): "COMPLETE" | "LEGACY" {
  const blueprint = parseTemplateBlueprint(template);
  if (!blueprint) return "LEGACY";
  const required = [
    blueprint.claim_type,
    blueprint.name,
    blueprint.institutional_question,
    blueprint.decision_supported,
    blueprint.temporal_scope?.mode,
  ];
  return required.every((value) => String(value ?? "").trim()) ? "COMPLETE" : "LEGACY";
}

export default function ClaimTemplatesPage() {
  const params = useParams<{ workspaceId: string }>();
  const workspaceId = Number(params.workspaceId);

  const [templates, setTemplates] = useState<TemplateRecord[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [registryError, setRegistryError] = useState("");
  const [templatesLoaded, setTemplatesLoaded] = useState(false);
  const [templatesWorkspaceId, setTemplatesWorkspaceId] = useState<number | null>(null);
  const [pageState, setPageState] = useState<ClaimOperationsReadFailure | null>(null);
  const [saveOutcomeUncertain, setSaveOutcomeUncertain] = useState(false);
  const pageStateSourceRef = useRef<"registry_read" | "create_mutation" | null>(null);
  const loadRequestSequence = useRef(0);

  // Template registry fields mirror the Claim Builder authoring contract.
  const [name, setName] = useState("");
  const [claimType, setClaimType] = useState<UcsClaimType>(normalizeType(null));
  const [templateType, setTemplateType] = useState<(typeof TEMPLATE_TYPES)[number]>("custom");
  const [institutionalQuestion, setInstitutionalQuestion] = useState(
    CLAIM_PROFILES[0]?.institutionalQuestion ?? ""
  );
  const [decisionSupported, setDecisionSupported] = useState("");
  const [businessContext, setBusinessContext] = useState("");
  const [intendedConsumers, setIntendedConsumers] = useState("");
  const [relianceLimitations, setRelianceLimitations] = useState("");
  const [temporalScopeMode, setTemporalScopeMode] = useState<TemporalScopeMode>("PERIOD");
  const [periodStart, setPeriodStart] = useState("");
  const [periodEnd, setPeriodEnd] = useState("");
  const [asOfDate, setAsOfDate] = useState("");
  const [lookbackValue, setLookbackValue] = useState("");
  const [lookbackUnit, setLookbackUnit] = useState("months");
  const [accountScopeMode, setAccountScopeMode] = useState<"ALL" | "SELECTED">("ALL");
  const [selectedAccountIds, setSelectedAccountIds] = useState("");
  const [scopeNotes, setScopeNotes] = useState("");
  const [methodology, setMethodology] = useState("");
  const [visibility, setVisibility] = useState("private");
  const [creating, setCreating] = useState(false);
  const [expandedTemplateId, setExpandedTemplateId] = useState<string | null>(null);

  const profile = useMemo(
    () => CLAIM_PROFILES.find((item) => item.type === claimType) ?? CLAIM_PROFILES[0],
    [claimType]
  );

  const applyPageState = useCallback((
    next: ClaimOperationsReadFailure | null,
    source: "registry_read" | "create_mutation" | null,
  ) => {
    pageStateSourceRef.current = next ? source : null;
    setPageState(next);
  }, []);

  const loadTemplates = useCallback(async () => {
    const requestId = ++loadRequestSequence.current;
    try {
      setLoading(true);
      setRegistryError("");
      const result = await api.getClaimPresets(workspaceId);
      if (requestId !== loadRequestSequence.current) return;
      setTemplates(Array.isArray(result) ? (result as TemplateRecord[]) : []);
      setTemplatesLoaded(true);
      setTemplatesWorkspaceId(workspaceId);
      setRegistryError("");
      if (pageStateSourceRef.current === "registry_read") {
        applyPageState(null, null);
      }
    } catch (cause) {
      if (requestId !== loadRequestSequence.current) return;
      const failure = resolveClaimOperationsReadFailure(
        cause,
        "Institutional template registry",
      );
      if (failure) {
        applyPageState(failure, "registry_read");
        setRegistryError("");
      } else {
        if (pageStateSourceRef.current === "registry_read") {
          applyPageState(null, null);
        }
        setRegistryError(
          cause instanceof Error
            ? cause.message
            : "Unable to load the institutional template registry.",
        );
      }
      // Preserve the last successful registry; never convert a failed read into an empty result.
    } finally {
      if (requestId === loadRequestSequence.current) setLoading(false);
    }
  }, [applyPageState, workspaceId]);

  useEffect(() => {
    setRegistryError("");
    setError("");
    applyPageState(null, null);
    void loadTemplates();
    return () => {
      // Invalidate in-flight reads when the workspace changes or the page unmounts.
      loadRequestSequence.current += 1;
    };
  }, [loadTemplates]);

  function changeClaimType(value: UcsClaimType) {
    setClaimType(value);
    const next = CLAIM_PROFILES.find((item) => item.type === value);
    if (next) setInstitutionalQuestion(next.institutionalQuestion);
  }

  const temporalReady =
    temporalScopeMode === "ONGOING" ||
    (temporalScopeMode === "PERIOD" && Boolean(periodStart && periodEnd)) ||
    (temporalScopeMode === "AS_OF" && Boolean(asOfDate)) ||
    (temporalScopeMode === "LOOKBACK" && Boolean(lookbackValue && lookbackUnit && asOfDate));

  const templateReadyCount = [
    Boolean(name.trim()),
    Boolean(institutionalQuestion.trim()),
    Boolean(decisionSupported.trim()),
    temporalReady,
    accountScopeMode === "ALL" || Boolean(selectedAccountIds.trim()),
  ].filter(Boolean).length;

  const temporalSummary = useMemo(() => {
    switch (temporalScopeMode) {
      case "PERIOD":
        return periodStart && periodEnd ? `${periodStart} → ${periodEnd}` : "Select start and end dates";
      case "AS_OF":
        return asOfDate || "Select an as-of date";
      case "LOOKBACK":
        return lookbackValue && asOfDate
          ? `${lookbackValue} ${lookbackUnit} ending ${asOfDate}`
          : "Select lookback and as-of date";
      case "ONGOING":
        return "Ongoing / event-driven";
    }
  }, [temporalScopeMode, periodStart, periodEnd, asOfDate, lookbackValue, lookbackUnit]);

  async function createTemplate() {
    setError("");
    setSaveOutcomeUncertain(false);

    const missing: string[] = [];
    if (!name.trim()) missing.push("Claim / Template Name");
    if (!institutionalQuestion.trim()) missing.push("Institutional Question");
    if (!decisionSupported.trim()) missing.push("Decision Supported");
    if (!temporalReady) missing.push("Evidence Observation Window");
    if (accountScopeMode === "SELECTED" && !selectedAccountIds.trim()) missing.push("Selected Account IDs");
    if (!methodology.trim()) missing.push("Methodology Notes");

    if (missing.length) {
      setError(`Complete the required fields: ${missing.join(", ")}.`);
      return;
    }

    const blueprint: TemplateBlueprint = {
      version: 1,
      claim_type: claimType,
      name: name.trim(),
      institutional_question: institutionalQuestion.trim(),
      decision_supported: decisionSupported.trim(),
      business_context: businessContext.trim(),
      intended_consumers: splitList(intendedConsumers),
      reliance_limitations: splitList(relianceLimitations),
      temporal_scope: {
        mode: temporalScopeMode,
        period_start: periodStart || null,
        period_end: periodEnd || null,
        as_of_date: asOfDate || null,
        lookback_value: lookbackValue ? Number(lookbackValue) : null,
        lookback_unit: lookbackValue ? lookbackUnit : null,
      },
      scope_notes: scopeNotes.trim(),
      account_scope_mode: accountScopeMode,
      account_ids: accountScopeMode === "SELECTED" ? splitList(selectedAccountIds) : [],
    };

    try {
      setCreating(true);
      await api.createClaimTemplate({
        workspace_id: workspaceId,
        name: name.trim(),
        description: businessContext.trim(),
        template_type: templateType,
        included_member_ids_json: [],
        included_symbols_json: [],
        excluded_trade_ids_json: [],
        methodology_notes: methodology.trim(),
        visibility,
        active: true,
        blueprint,
      });

      applyPageState(null, null);
      setSaveOutcomeUncertain(false);
      setName("");
      setDecisionSupported("");
      setBusinessContext("");
      setIntendedConsumers("");
      setRelianceLimitations("");
      setPeriodStart("");
      setPeriodEnd("");
      setAsOfDate("");
      setLookbackValue("");
      setSelectedAccountIds("");
      setScopeNotes("");
      setMethodology("");
      await loadTemplates();
    } catch (cause) {
      const failure = resolveClaimOperationsReadFailure(cause, "Institutional template creation");
      if (failure?.state === "authorization_restricted") {
        applyPageState(failure, "create_mutation");
        setSaveOutcomeUncertain(false);
        setError("");
      } else if (failure?.state === "service_unavailable" || isNetworkOrServiceFailure(cause)) {
        setSaveOutcomeUncertain(true);
        // A failed write response does not prove the server did not commit the template.
        // Keep the authored values and never add an automatic replay action.
        setError(
          "The save outcome could not be confirmed. Check the Template Registry before attempting another save.",
        );
      } else {
        setSaveOutcomeUncertain(false);
        setError(cause instanceof Error ? cause.message : "Unable to create the institutional template.");
      }
    } finally {
      setCreating(false);
    }
  }

  const builderReadyTemplates = templates.filter(
    (template) =>
      template.active !== false &&
      blueprintCompleteness(template) === "COMPLETE",
  );

  const systemCount = builderReadyTemplates.filter((template) =>
    String(template.scope ?? template.source ?? "system").toLowerCase() === "system",
  ).length;
  const activeCount = builderReadyTemplates.length;
  const completeCount = builderReadyTemplates.length;
  const registryReadyForWorkspace = templatesLoaded && templatesWorkspaceId === workspaceId;
  const metricValue = (value: number) => registryReadyForWorkspace ? String(value) : "—";

  return (
    <ClaimOperationsPageShell
      workspaceId={workspaceId}
      current="templates"
      eyebrow="Institutional Blueprint Registry"
      title="Claim Templates"
      description="Institutional templates mirror the Claim Builder authoring contract. Each builder-ready blueprint stores the authored claim context, temporal scope and account scope so Use Template can reopen the builder with the saved specification already populated."
      pageState={pageState ?? undefined}
      pageStateContext={pageState?.context}
      onPageStateRetry={pageState?.state === "service_unavailable" ? () => void loadTemplates() : undefined}
    >
      <div className="grid gap-4 md:grid-cols-5">
        <Metric label="Builder-Ready Templates" value={metricValue(completeCount)} />
        <Metric label="System Templates" value={metricValue(systemCount)} />
        <Metric label="Workspace Templates" value={metricValue(Math.max(completeCount - systemCount, 0))} />
        <Metric label="Active Templates" value={metricValue(activeCount)} />
        <Metric label="Reusable Blueprints" value={metricValue(completeCount)} />
      </div>

      <section className="mt-6 rounded-3xl border border-slate-200 bg-white shadow-sm">
        <div className="border-b border-slate-200 px-6 py-5">
          <div className="text-[11px] font-semibold uppercase tracking-[0.2em] text-slate-400">Create Institutional Blueprint</div>
          <h2 className="mt-2 text-2xl font-semibold tracking-tight text-slate-950">Author a reusable claim template</h2>
          <p className="mt-2 max-w-4xl text-sm leading-6 text-slate-600">
            Complete the required claim-authored fields below. Evidence classes, verification, authority,
            sufficiency, materiality and freshness remain governed by the selected claim type.
          </p>
        </div>

        <div className="p-6">
          <div className="space-y-6">
            <div className="grid gap-4 md:grid-cols-2">
              <Field label="Claim / Template Name" required value={name} onChange={setName} placeholder="e.g. Quarterly Identity Verification" />
              <div>
                <label className="text-sm font-semibold text-slate-800">Claim Type</label>
                <select value={claimType} onChange={(event) => changeClaimType(event.target.value as UcsClaimType)} className="mt-2 w-full rounded-2xl border border-slate-300 bg-white px-4 py-3 text-sm outline-none focus:border-slate-500">
                  {CLAIM_PROFILES.map((item) => <option key={item.type} value={item.type}>{item.pillarNumber}. {item.label}</option>)}
                </select>
              </div>
            </div>

            {profile ? (
              <div className="rounded-2xl border border-blue-200 bg-blue-50 p-4 text-sm leading-6 text-blue-900">
                <div className="text-[11px] font-semibold uppercase tracking-[0.16em] text-blue-700">Claim Purpose</div>
                <div className="mt-1 font-medium">{profile.purpose}</div>
              </div>
            ) : null}

            <div className="grid gap-4 md:grid-cols-2">
              <Field label="Institutional Question" required value={institutionalQuestion} onChange={setInstitutionalQuestion} placeholder="What should this claim establish?" />
              <Field label="Decision Supported" required value={decisionSupported} onChange={setDecisionSupported} placeholder="What institutional decision will this claim inform?" />
            </div>

            <TextArea label="Business Context" value={businessContext} onChange={setBusinessContext} placeholder="Optional: one or two sentences describing the operating context." />

            <div className="grid gap-4 md:grid-cols-2">
              <TextArea label="Intended Consumers" value={intendedConsumers} onChange={setIntendedConsumers} placeholder="Optional: allocators, auditors, investment committee" />
              <TextArea label="Reliance Limitations" value={relianceLimitations} onChange={setRelianceLimitations} placeholder="Optional: disclosure conditions or reliance constraints" />
            </div>

            <div>
              <div className="text-sm font-semibold text-slate-900">Evidence Observation Window <span className="text-rose-600">*</span></div>
              <p className="mt-1 text-sm leading-6 text-slate-500">Define the temporal scope that will be reused whenever this template is applied.</p>
              <div className="mt-4 grid gap-3 md:grid-cols-4">
                {[["PERIOD", "Historical period"], ["AS_OF", "Point in time"], ["LOOKBACK", "Lookback window"], ["ONGOING", "Ongoing / event driven"]].map(([value, label]) => (
                  <button key={value} type="button" onClick={() => setTemporalScopeMode(value as TemporalScopeMode)} className={temporalScopeMode === value ? "rounded-2xl bg-slate-950 px-4 py-3 text-left text-sm font-semibold text-white" : "rounded-2xl border border-slate-300 bg-white px-4 py-3 text-left text-sm font-semibold text-slate-700 hover:bg-slate-50"}>{label}</button>
                ))}
              </div>

              {temporalScopeMode === "PERIOD" ? (
                <div className="mt-4 grid gap-4 md:grid-cols-2"><DateField label="Start" value={periodStart} onChange={setPeriodStart} /><DateField label="End" value={periodEnd} onChange={setPeriodEnd} /></div>
              ) : null}
              {temporalScopeMode === "AS_OF" ? <div className="mt-4"><DateField label="As-of Date" value={asOfDate} onChange={setAsOfDate} /></div> : null}
              {temporalScopeMode === "LOOKBACK" ? (
                <div className="mt-4 grid gap-4 md:grid-cols-3">
                  <Field label="Amount" required value={lookbackValue} onChange={setLookbackValue} placeholder="12" />
                  <div>
                    <label className="text-sm font-semibold text-slate-800">Unit</label>
                    <select value={lookbackUnit} onChange={(event) => setLookbackUnit(event.target.value)} className="mt-2 w-full rounded-2xl border border-slate-300 bg-white px-4 py-3 text-sm">
                      <option value="days">Days</option><option value="weeks">Weeks</option><option value="months">Months</option><option value="years">Years</option>
                    </select>
                  </div>
                  <DateField label="As-of Date" value={asOfDate} onChange={setAsOfDate} />
                </div>
              ) : null}
              <div className="mt-4 rounded-2xl border border-slate-200 bg-slate-50 p-4 text-sm text-slate-700"><span className="font-semibold">Selected window:</span> {temporalSummary}</div>
            </div>

            <div className="rounded-3xl border border-slate-300 bg-slate-50 p-5">
              <div className="text-sm font-semibold text-slate-950">Claim Scope · Accounts</div>
              <div className="mt-1 text-xs leading-5 text-slate-600">Reuse the template across all eligible accounts or restrict it to an explicit account allowlist.</div>
              <div className="mt-4 flex gap-2">
                <button type="button" onClick={() => setAccountScopeMode("ALL")} className={`rounded-xl border px-4 py-2 text-sm font-semibold ${accountScopeMode === "ALL" ? "border-blue-300 bg-blue-50 text-blue-900" : "border-slate-300 bg-white text-slate-700"}`}>All eligible accounts</button>
                <button type="button" onClick={() => setAccountScopeMode("SELECTED")} className={`rounded-xl border px-4 py-2 text-sm font-semibold ${accountScopeMode === "SELECTED" ? "border-emerald-300 bg-emerald-50 text-emerald-900" : "border-slate-300 bg-white text-slate-700"}`}>Selected accounts</button>
              </div>
              {accountScopeMode === "SELECTED" ? <div className="mt-4"><TextArea label="Canonical Account IDs" value={selectedAccountIds} onChange={setSelectedAccountIds} placeholder="Enter canonical workspace account IDs separated by commas or new lines." /></div> : null}
            </div>

            <TextArea label="Scope Restrictions / Notes" value={scopeNotes} onChange={setScopeNotes} placeholder="Optional narrative boundaries for symbols, strategies, jurisdictions or other scope conditions." />

            <div className="grid gap-4 md:grid-cols-2">
              <div>
                <label className="text-sm font-semibold text-slate-800">Template Classification</label>
                <select value={templateType} onChange={(event) => setTemplateType(event.target.value as (typeof TEMPLATE_TYPES)[number])} className="mt-2 w-full rounded-2xl border border-slate-300 bg-white px-4 py-3 text-sm">
                  {TEMPLATE_TYPES.map((value) => <option key={value} value={value}>{value}</option>)}
                </select>
              </div>
              <div>
                <label className="text-sm font-semibold text-slate-800">Visibility</label>
                <select value={visibility} onChange={(event) => setVisibility(event.target.value)} className="mt-2 w-full rounded-2xl border border-slate-300 bg-white px-4 py-3 text-sm">
                  <option value="private">Private</option><option value="unlisted">Unlisted</option><option value="public">Public</option>
                </select>
              </div>
            </div>

            <TextArea label="Methodology Notes" required value={methodology} onChange={setMethodology} placeholder="Define methodology, evidence scope, governance expectations and recurring review logic." />

            <div className="rounded-2xl border border-slate-200 bg-slate-50 p-4 text-sm leading-6 text-slate-600"><span className="font-semibold text-slate-900">System-managed contract:</span> Evidence classes, verification, authority, sufficiency, materiality and freshness are derived by the selected claim type.</div>

            <div className="flex flex-wrap items-center justify-between gap-4 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
              <div><div className="text-sm font-semibold text-slate-900">Builder readiness · {templateReadyCount}/5</div><div className="mt-1 text-xs text-slate-500">A complete blueprint can be applied directly to the Claim Builder.</div></div>
              <button type="button" disabled={creating} onClick={() => void createTemplate()} className="rounded-2xl bg-slate-950 px-5 py-3 text-sm font-semibold text-white disabled:opacity-50">{creating ? "Creating…" : "Create Blueprint"}</button>
            </div>
            {error ? (
              <div className={saveOutcomeUncertain ? "rounded-2xl border border-amber-200 bg-amber-50 p-4 text-sm leading-6 text-amber-900" : "rounded-2xl border border-rose-200 bg-rose-50 p-4 text-sm leading-6 text-rose-800"}>
                {error}
              </div>
            ) : null}
          </div>
        </div>
      </section>

      <section className="mt-6 rounded-3xl border border-slate-200 bg-white shadow-sm">
        <div className="border-b border-slate-200 px-6 py-5">
          <div className="flex flex-wrap items-end justify-between gap-4">
            <div>
              <div className="text-[11px] font-semibold uppercase tracking-[0.2em] text-slate-400">Template Registry</div>
              <h2 className="mt-2 text-2xl font-semibold tracking-tight text-slate-950">Reusable institutional blueprints</h2>
              <p className="mt-2 max-w-4xl text-sm leading-6 text-slate-600">Only active, builder-ready templates are listed. Use Template reopens the Claim Builder with the saved blueprint populated.</p>
            </div>
            <Badge value={registryReadyForWorkspace ? `${builderReadyTemplates.length} template${builderReadyTemplates.length === 1 ? "" : "s"}` : "Registry unverified"} tone="info" />
          </div>
        </div>

        <div className="overflow-hidden rounded-b-3xl">
          {registryReadyForWorkspace && (pageState?.state === "service_unavailable" || registryError) ? (
            <div className="border-b border-slate-200 bg-amber-50/70 px-6 py-3 text-xs leading-5 text-slate-700">
              <p>Showing the last successfully retrieved registry data. The latest refresh did not complete.</p>
              {registryError ? <p className="mt-1">{registryError}</p> : null}
            </div>
          ) : null}
          {loading && !registryReadyForWorkspace ? (
            <div className="space-y-3 p-6">{Array.from({ length: 4 }).map((_, index) => <div key={index} className="h-20 animate-pulse rounded-2xl bg-slate-100" />)}</div>
          ) : !registryReadyForWorkspace ? (
            <div className="p-8 text-center">
              <p className="text-sm leading-6 text-slate-600">
                {registryError || "The template registry has not yet been successfully retrieved for this workspace."}
              </p>
              {registryError ? (
                <button type="button" onClick={() => void loadTemplates()} disabled={loading} className="mt-4 rounded-xl border border-slate-300 bg-white px-4 py-2.5 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50">
                  {loading ? "Refreshing…" : "Reload registry"}
                </button>
              ) : null}
            </div>
          ) : builderReadyTemplates.length === 0 ? (
            <div className="p-10 text-center text-sm text-slate-500">No builder-ready institutional templates are registered for this workspace.</div>
          ) : (
            <div className="max-h-[680px] overflow-auto">
              <table className="min-w-[1180px] w-full table-fixed border-separate border-spacing-0 text-left">
                <thead className="sticky top-0 z-20 bg-slate-950 text-white">
                  <tr>
                    <th className="w-[22%] border-b border-slate-800 px-5 py-4 text-[10px] font-semibold uppercase tracking-[0.16em]">Template</th>
                    <th className="w-[11%] border-b border-slate-800 px-4 py-4 text-[10px] font-semibold uppercase tracking-[0.16em]">Claim Type</th>
                    <th className="w-[23%] border-b border-slate-800 px-4 py-4 text-[10px] font-semibold uppercase tracking-[0.16em]">Institutional Question</th>
                    <th className="w-[23%] border-b border-slate-800 px-4 py-4 text-[10px] font-semibold uppercase tracking-[0.16em]">Decision Supported</th>
                    <th className="w-[12%] border-b border-slate-800 px-4 py-4 text-[10px] font-semibold uppercase tracking-[0.16em]">Observation Window</th>
                    <th className="w-[9%] border-b border-slate-800 px-4 py-4 text-[10px] font-semibold uppercase tracking-[0.16em]">Action</th>
                  </tr>
                </thead>
                <tbody>
                  {builderReadyTemplates.map((template, index) => {
                    const blueprint = parseTemplateBlueprint(template);
                    const typeValue = blueprint?.claim_type ?? template.claim_type ?? template.claimType;
                    const profileForTemplate = typeof typeValue === "string" ? CLAIM_PROFILES.find((item) => item.type === typeValue) : null;
                    const templateId = String(template.id ?? index);
                    const isExpanded = expandedTemplateId === templateId;
                    return (
                      <Fragment key={`${templateId}-fragment`}>
                        <tr key={`${templateId}-row`} className="align-top hover:bg-slate-50">
                          <td className="border-b border-slate-200 px-5 py-5">
                            <div className="min-w-0">
                              <div className="truncate text-sm font-semibold text-slate-950">{String(template.name ?? "Unnamed Template")}</div>
                              <div className="mt-1 line-clamp-3 break-words text-xs leading-5 text-slate-500">{String(template.description ?? "Institutional claim blueprint")}</div>
                              <div className="mt-2 flex flex-wrap gap-2"><Badge value="ACTIVE" tone="success" /><Badge value="BUILDER-READY" tone="success" /></div>
                            </div>
                          </td>
                          <td className="border-b border-slate-200 px-4 py-5 text-sm leading-6 text-slate-800 break-words">{profileForTemplate?.label ?? String(typeValue ?? "Not defined")}</td>
                          <td className="border-b border-slate-200 px-4 py-5 text-sm leading-6 text-slate-700 break-words">{String(blueprint?.institutional_question ?? template.institutional_question ?? "Not defined")}</td>
                          <td className="border-b border-slate-200 px-4 py-5 text-sm leading-6 text-slate-700 break-words">{String(blueprint?.decision_supported ?? template.decision_supported ?? "Not defined")}</td>
                          <td className="border-b border-slate-200 px-4 py-5 text-sm leading-6 text-slate-700 break-words">{describeTemporalScope(blueprint)}</td>
                          <td className="border-b border-slate-200 px-4 py-5">
                            <div className="flex flex-col gap-2">
                              <Link href={`/workspace/${workspaceId}/claim-operations/builder?templateId=${encodeURIComponent(templateId)}`} className="inline-flex items-center justify-center rounded-xl bg-slate-950 px-3 py-2.5 text-xs font-semibold text-white">Use Template →</Link>
                              <button type="button" onClick={() => setExpandedTemplateId((current) => current === templateId ? null : templateId)} className="inline-flex items-center justify-center rounded-xl border border-slate-300 bg-white px-3 py-2.5 text-xs font-semibold text-slate-700 hover:bg-slate-50">{isExpanded ? "Hide details" : "View details"}</button>
                            </div>
                          </td>
                        </tr>
                        {isExpanded ? (
                          <tr key={`${templateId}-details`}>
                            <td colSpan={6} className="border-b border-slate-200 bg-slate-50 px-5 py-5">
                              <div className="grid gap-4 md:grid-cols-3">
                                <RegistryCell label="Business Context" value={blueprint?.business_context || "Not supplied"} />
                                <RegistryCell label="Intended Consumers" value={(blueprint?.intended_consumers ?? []).join(", ") || "Not supplied"} />
                                <RegistryCell label="Reliance Limitations" value={(blueprint?.reliance_limitations ?? []).join(", ") || "Not supplied"} />
                                <RegistryCell label="Account Scope" value={blueprint?.account_scope_mode === "SELECTED" ? `${blueprint.account_ids?.length ?? 0} selected account(s)` : "All eligible accounts"} />
                                <RegistryCell label="Scope Restrictions" value={blueprint?.scope_notes || "Not supplied"} />
                                <RegistryCell label="Visibility / Classification" value={`${String(template.visibility ?? "private")} · ${String(template.preset_type ?? template.template_type ?? "custom")}`} />
                              </div>
                            </td>
                          </tr>
                        ) : null}
                      </Fragment>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </section>

      <section className="mt-6 overflow-hidden rounded-3xl border border-slate-900 bg-white shadow-sm">
        <div className="bg-slate-950 px-6 py-6 text-white">
          <div className="text-[11px] font-semibold uppercase tracking-[0.2em] text-slate-400">Institutional Template Lifecycle</div>
          <h2 className="mt-2 text-2xl font-semibold tracking-tight">Complete → Save → Use → Continue in Builder</h2>
          <p className="mt-2 max-w-4xl text-sm leading-6 text-slate-300">Complete the required fields, save the blueprint, select Use Template, and continue from the Claim Builder with the saved specification already populated.</p>
        </div>
        <div className="grid md:grid-cols-4">
          {[["1", "Complete required fields", "Enter the required authored fields and confirm builder readiness."], ["2", "Save blueprint", "Create Blueprint persists the reusable institutional specification."], ["3", "Use Template", "Select Use Template on the registered blueprint you want to reuse."], ["4", "Continue in Builder", "The Claim Builder opens with the selected blueprint already populated."]].map(([number, title, description], index, items) => (
            <div key={number} className={`p-6 ${index < items.length - 1 ? "border-b md:border-b-0 md:border-r border-slate-200" : ""}`}>
              <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-slate-950 text-xs font-semibold text-white">{number}</div>
              <div className="mt-4 text-sm font-semibold text-slate-900">{title}</div>
              <div className="mt-2 text-xs leading-5 text-slate-500">{description}</div>
            </div>
          ))}
        </div>
        <div className="border-t border-slate-200 px-6 py-5">
          <Link href={`/workspace/${workspaceId}/claim-operations/builder`} className="inline-flex rounded-xl bg-slate-950 px-5 py-3 text-sm font-semibold text-white">Open Claim Builder →</Link>
        </div>
      </section>
    </ClaimOperationsPageShell>
  );

}

function Field({ label, value, onChange, placeholder, required = false }: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  placeholder: string;
  required?: boolean;
}) {
  return (
    <label className="block">
      <span className="text-sm font-semibold text-slate-800">{label}{required ? <span className="text-rose-600"> *</span> : null}</span>
      <input value={value} onChange={(event) => onChange(event.target.value)} placeholder={placeholder} className="mt-2 w-full rounded-2xl border border-slate-300 bg-white px-4 py-3 text-sm outline-none focus:border-slate-500" />
    </label>
  );
}

function TextArea({ label, value, onChange, placeholder, required = false }: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  placeholder: string;
  required?: boolean;
}) {
  return (
    <label className="block">
      <span className="text-sm font-semibold text-slate-800">{label}{required ? <span className="text-rose-600"> *</span> : null}</span>
      <textarea value={value} onChange={(event) => onChange(event.target.value)} rows={4} placeholder={placeholder} className="mt-2 w-full rounded-2xl border border-slate-300 bg-white px-4 py-3 text-sm leading-6 outline-none focus:border-slate-500" />
    </label>
  );
}

function DateField({ label, value, onChange }: { label: string; value: string; onChange: (value: string) => void }) {
  return (
    <label className="block">
      <span className="text-sm font-semibold text-slate-800">{label} *</span>
      <input type="date" value={value} onChange={(event) => onChange(event.target.value)} className="mt-2 w-full rounded-2xl border border-slate-300 bg-white px-4 py-3 text-sm outline-none focus:border-slate-500" />
    </label>
  );
}

function RegistryCell({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-2xl border border-slate-200 bg-slate-50 p-4">
      <div className="text-[10px] font-semibold uppercase tracking-[0.15em] text-slate-400">{label}</div>
      <div className="mt-1 text-sm leading-6 text-slate-800">{value}</div>
    </div>
  );
}
