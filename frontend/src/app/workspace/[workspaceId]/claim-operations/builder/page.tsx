"use client";

import Link from "next/link";
import { useParams, useRouter, useSearchParams } from "next/navigation";
import { useMemo, useState } from "react";

import { api, type UCSCreateDraftClaimPayload } from "@/lib/api";
import ClaimOperationsPageShell, { Badge, Panel } from "@/components/claim-operations/ClaimOperationsShell";
import { CLAIM_PROFILES, type UcsClaimType } from "../../../../../components/claim-operations/ucsV2Model";

type TemporalScopeMode = "PERIOD" | "AS_OF" | "LOOKBACK" | "ONGOING";

function normalizeType(value: string | null): UcsClaimType {
  if (value && CLAIM_PROFILES.some((item) => item.type === value)) {
    return value as UcsClaimType;
  }
  return "TRADING";
}

export default function ClaimBuilderV2Page() {
  const params = useParams<{ workspaceId: string }>();
  const searchParams = useSearchParams();
  const router = useRouter();
  const workspaceId = Number(params.workspaceId);

  const [claimType, setClaimType] = useState<UcsClaimType>(normalizeType(searchParams.get("claim_type")));
  const profile = CLAIM_PROFILES.find((item) => item.type === claimType) ?? CLAIM_PROFILES[3];

  const [name, setName] = useState("");
  const [institutionalQuestion, setInstitutionalQuestion] = useState(profile.institutionalQuestion);
  const [decisionSupported, setDecisionSupported] = useState("");
  const [businessContext, setBusinessContext] = useState("");
  const [scopeNotes, setScopeNotes] = useState("");
  const [temporalScopeMode, setTemporalScopeMode] = useState<TemporalScopeMode>("PERIOD");
  const [periodStart, setPeriodStart] = useState("");
  const [periodEnd, setPeriodEnd] = useState("");
  const [asOfDate, setAsOfDate] = useState("");
  const [lookbackValue, setLookbackValue] = useState("");
  const [lookbackUnit, setLookbackUnit] = useState("months");
  const [creating, setCreating] = useState(false);
  const [createError, setCreateError] = useState<string | null>(null);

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

  const isTemporalReady =
    temporalScopeMode === "ONGOING" ||
    (temporalScopeMode === "PERIOD" && Boolean(periodStart && periodEnd)) ||
    (temporalScopeMode === "AS_OF" && Boolean(asOfDate)) ||
    (temporalScopeMode === "LOOKBACK" && Boolean(lookbackValue && lookbackUnit && asOfDate));

  const readyCount = [
    Boolean(claimType),
    Boolean(name.trim()),
    Boolean(institutionalQuestion.trim()),
    Boolean(decisionSupported.trim()),
    isTemporalReady,
  ].filter(Boolean).length;

  function changeClaimType(value: UcsClaimType) {
    const next = CLAIM_PROFILES.find((item) => item.type === value) ?? profile;
    setClaimType(value);
    setInstitutionalQuestion(next.institutionalQuestion);
  }

  async function handleCreateDraftClaim() {
    if (creating) return;
    setCreateError(null);

    const missing: string[] = [];
    if (!name.trim()) missing.push("Claim Name");
    if (!institutionalQuestion.trim()) missing.push("Institutional Question");
    if (!decisionSupported.trim()) missing.push("Decision Supported");
    if (!isTemporalReady) missing.push("Evidence Observation Window");

    if (missing.length) {
      setCreateError(`Complete the required fields: ${missing.join(", ")}.`);
      return;
    }

    const payload: UCSCreateDraftClaimPayload = {
      claim_type: claimType,
      name: name.trim(),
      institutional_question: institutionalQuestion.trim(),
      purpose: profile.purpose,
      business_context: businessContext.trim() || null,
      decision_supported: decisionSupported.trim(),
      // The backend owns the claim-type consumer, authority, evidence,
      // verification, sufficiency, materiality and freshness defaults.
      consumers: null,
      reliance_limits: null,
      evidence_classes: null,
      source_classes: null,
      authority_requirements: null,
      independence_requirements: null,
      coverage_requirements: null,
      verification_depth: null,
      evidence_quality_notes: null,
      temporal_scope: {
        mode: temporalScopeMode,
        period_start: periodStart || null,
        period_end: periodEnd || null,
        as_of_date: asOfDate || null,
        lookback_value: lookbackValue ? Number(lookbackValue) : null,
        lookback_unit: lookbackValue ? lookbackUnit : null,
        freshness_requirement: null,
        temporal_notes: null,
      },
      evidence_scope: scopeNotes.trim() || null,
      verification_method: null,
      sufficiency_rules: null,
      materiality_context: null,
      freshness_revalidation: null,
      methodology_notes: `UCS V2 Builder · ${profile.type} · ${formatTemporalMode(temporalScopeMode)}`,
    };

    try {
      setCreating(true);
      const response = await api.createUcsV2DraftClaim(workspaceId, payload);
      const claimId = response.navigation.claim_id;
      if (claimId == null || !Number.isInteger(claimId) || claimId < 1) {
        throw new Error("UCS V2 draft was created, but no valid claim_id was returned.");
      }

      router.push(
        `/workspace/${workspaceId}/ucs/${claimId}?claim_type=${encodeURIComponent(payload.claim_type)}&version_number=${response.navigation.version_number}`,
      );
    } catch (error) {
      setCreateError(error instanceof Error ? error.message : "Unable to create the UCS draft claim.");
    } finally {
      setCreating(false);
    }
  }

  return (
    <ClaimOperationsPageShell
      workspaceId={workspaceId}
      current="builder"
      eyebrow="Institutional Claim Authoring"
      title="Claim Builder"
      description="Answer the few questions that are unique to this claim. TTL derives the formal evidence, authority, verification, sufficiency, materiality and freshness contract from the selected claim type."
    >
      <div className="grid gap-4 md:grid-cols-4">
        <SummaryCard label="Claim Type" value={profile.label} />
        <SummaryCard label="Pillar" value={`${profile.pillarNumber} · ${profile.layer}`} />
        <SummaryCard label="Authoring Progress" value={`${readyCount}/5`} />
        <SummaryCard label="Verification" value="TVS V2 · system managed" />
      </div>

      <div className="mt-6 grid gap-6 xl:grid-cols-[1.4fr_0.8fr]">
        <Panel
          title="Define the claim"
          description="The builder is intentionally short. You are defining what the claim is about; downstream systems determine how it is evidenced and verified."
        >
          <div className="space-y-7">
            <div>
              <label className="text-sm font-semibold text-slate-800">Claim Type</label>
              <select
                value={claimType}
                onChange={(event) => changeClaimType(event.target.value as UcsClaimType)}
                className="mt-2 w-full rounded-2xl border border-slate-300 bg-white px-4 py-3 text-sm outline-none focus:border-slate-500"
              >
                {CLAIM_PROFILES.map((item) => (
                  <option key={item.type} value={item.type}>
                    {item.pillarNumber}. {item.label}
                  </option>
                ))}
              </select>
              <div className="mt-3 rounded-2xl border border-blue-200 bg-blue-50 p-4 text-sm leading-6 text-blue-900">
                {profile.purpose}
              </div>
            </div>

            <div className="grid gap-4 md:grid-cols-2">
              <Field label="Claim Name" required value={name} onChange={setName} placeholder="e.g. August Trading Claim" />
              <Field label="Institutional Question" required value={institutionalQuestion} onChange={setInstitutionalQuestion} placeholder="What should this claim establish?" />
            </div>

            <Field
              label="Decision Supported"
              required
              value={decisionSupported}
              onChange={setDecisionSupported}
              placeholder="What institutional decision will this claim inform?"
            />

            <TextArea
              label="Business Context"
              value={businessContext}
              onChange={setBusinessContext}
              placeholder="Optional: one or two sentences describing the operating context."
            />

            <div>
              <div className="text-sm font-semibold text-slate-900">Evidence Observation Window <span className="text-rose-600">*</span></div>
              <p className="mt-1 text-sm leading-6 text-slate-500">Choose the period of evidence that may establish this claim.</p>
              <div className="mt-4 grid gap-3 md:grid-cols-4">
                {[
                  ["PERIOD", "Historical period"],
                  ["AS_OF", "Point in time"],
                  ["LOOKBACK", "Lookback window"],
                  ["ONGOING", "Ongoing / event driven"],
                ].map(([value, label]) => (
                  <button
                    key={value}
                    type="button"
                    onClick={() => setTemporalScopeMode(value as TemporalScopeMode)}
                    className={
                      temporalScopeMode === value
                        ? "rounded-2xl bg-slate-950 px-4 py-3 text-left text-sm font-semibold text-white"
                        : "rounded-2xl border border-slate-300 bg-white px-4 py-3 text-left text-sm font-semibold text-slate-700 hover:bg-slate-50"
                    }
                  >
                    {label}
                  </button>
                ))}
              </div>

              {temporalScopeMode === "PERIOD" ? (
                <div className="mt-4 grid gap-4 md:grid-cols-2">
                  <DateField label="Start" value={periodStart} onChange={setPeriodStart} />
                  <DateField label="End" value={periodEnd} onChange={setPeriodEnd} />
                </div>
              ) : null}

              {temporalScopeMode === "AS_OF" ? (
                <div className="mt-4">
                  <DateField label="As-of Date" value={asOfDate} onChange={setAsOfDate} />
                </div>
              ) : null}

              {temporalScopeMode === "LOOKBACK" ? (
                <div className="mt-4 grid gap-4 md:grid-cols-3">
                  <Field label="Amount" required value={lookbackValue} onChange={setLookbackValue} placeholder="12" />
                  <div>
                    <label className="text-sm font-semibold text-slate-800">Unit</label>
                    <select value={lookbackUnit} onChange={(event) => setLookbackUnit(event.target.value)} className="mt-2 w-full rounded-2xl border border-slate-300 bg-white px-4 py-3 text-sm">
                      <option value="days">Days</option>
                      <option value="weeks">Weeks</option>
                      <option value="months">Months</option>
                      <option value="years">Years</option>
                    </select>
                  </div>
                  <DateField label="As-of Date" value={asOfDate} onChange={setAsOfDate} />
                </div>
              ) : null}

              <div className="mt-4 rounded-2xl border border-slate-200 bg-slate-50 p-4 text-sm text-slate-700">
                <span className="font-semibold">Selected window:</span> {temporalSummary}
              </div>
            </div>

            <TextArea
              label="Scope Restrictions"
              value={scopeNotes}
              onChange={setScopeNotes}
              placeholder="Optional: narrow the claim to particular accounts, members, symbols, strategies or jurisdictions."
            />

            <div className="rounded-2xl border border-slate-200 bg-slate-50 p-5">
              <div className="text-sm font-semibold text-slate-900">System-managed contract</div>
              <p className="mt-2 text-sm leading-6 text-slate-600">
                You do not need to manually define evidence classes, provider classes, authority rules, verification rules, sufficiency thresholds, materiality or freshness policies here. Those are canonical V2 defaults owned by the selected claim type and are exposed after the draft is created.
              </p>
              <div className="mt-4 flex flex-wrap gap-2">
                <Badge value="Evidence Matrix" tone="info" />
                <Badge value="TPS where applicable" tone="info" />
                <Badge value="TVS V2" tone="info" />
                <Badge value="Claim-specific Sufficiency" tone="neutral" />
                <Badge value="Claim-specific Freshness" tone="neutral" />
              </div>
            </div>

            <div className="rounded-2xl border border-slate-200 bg-white p-5">
              <div className="flex flex-col gap-4 md:flex-row md:items-center md:justify-between">
                <div>
                  <div className="text-sm font-semibold text-slate-900">Create canonical draft</div>
                  <div className="mt-1 text-sm leading-6 text-slate-500">A private, mutable DRAFT will be created and opened in the internal claim view.</div>
                </div>
                <button
                  type="button"
                  onClick={handleCreateDraftClaim}
                  disabled={creating}
                  className="inline-flex min-w-48 items-center justify-center rounded-2xl bg-slate-950 px-5 py-3.5 text-sm font-semibold text-white hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-50"
                >
                  {creating ? "Creating Draft…" : "Create Draft Claim"}
                </button>
              </div>
              {createError ? (
                <div role="alert" className="mt-4 rounded-2xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm leading-6 text-rose-800">
                  {createError}
                </div>
              ) : null}
            </div>
          </div>
        </Panel>

        <div className="space-y-6">
          <Panel title="What TTL will derive" description="These values come from the selected claim-type contract rather than from free-form research questions.">
            <div className="space-y-3 text-sm">
              <SystemRow label="Purpose" value={profile.purpose} />
              <SystemRow label="Evidence selection" value="Canonical claim-type evidence matrix" />
              <SystemRow label="Verification" value="TVS V2" />
              <SystemRow label="Performance" value={
                ["TRADING", "RISK", "FINANCIAL", "TRUST_INTELLIGENCE"].includes(profile.type)
                  ? "TPS-backed where applicable"
                  : "Not consumed by this claim type"
              } />
              <SystemRow label="Authority" value="Claim-type default" />
              <SystemRow label="Sufficiency" value="Claim-specific policy" />
              <SystemRow label="Materiality" value="Claim-specific policy" />
              <SystemRow label="Freshness" value="Claim-specific policy" />
            </div>
          </Panel>

          <Panel title="Expected outputs" description="After materialization, the internal view will show only outputs owned by this claim type.">
            <div className="space-y-2">
              {profile.representativeOutputs.map((output) => (
                <div key={output} className="rounded-xl border border-slate-200 bg-slate-50 px-4 py-3 text-sm font-medium text-slate-700">
                  {output}
                </div>
              ))}
            </div>
          </Panel>

          <Link href={`/workspace/${workspaceId}/claim-operations/templates`} className="block rounded-2xl bg-slate-950 px-5 py-4 text-center text-sm font-semibold text-white hover:bg-slate-800">
            Start from an Institutional Template →
          </Link>
        </div>
      </div>
    </ClaimOperationsPageShell>
  );
}

function SummaryCard({ label, value }: { label: string; value: string }) {
  return (
    <Panel title={label} className="p-5">
      <div className="text-base font-semibold text-slate-900">{value}</div>
    </Panel>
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
      <input value={value} onChange={(event) => onChange(event.target.value)} placeholder={placeholder} className="mt-2 w-full rounded-2xl border border-slate-300 px-4 py-3 text-sm outline-none focus:border-slate-500" />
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

function TextArea({ label, value, onChange, placeholder }: { label: string; value: string; onChange: (value: string) => void; placeholder: string }) {
  return (
    <label className="block">
      <span className="text-sm font-semibold text-slate-800">{label}</span>
      <textarea value={value} onChange={(event) => onChange(event.target.value)} placeholder={placeholder} rows={3} className="mt-2 w-full rounded-2xl border border-slate-300 px-4 py-3 text-sm leading-6 outline-none focus:border-slate-500" />
    </label>
  );
}

function SystemRow({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-xl border border-slate-100 bg-slate-50 p-4">
      <div className="text-[11px] font-semibold uppercase tracking-[0.14em] text-slate-400">{label}</div>
      <div className="mt-1 text-sm font-semibold text-slate-800">{value}</div>
    </div>
  );
}

function formatTemporalMode(mode: TemporalScopeMode): string {
  switch (mode) {
    case "PERIOD": return "Historical Period";
    case "AS_OF": return "Point in Time";
    case "LOOKBACK": return "Lookback Window";
    case "ONGOING": return "Ongoing / Event Driven";
  }
}
