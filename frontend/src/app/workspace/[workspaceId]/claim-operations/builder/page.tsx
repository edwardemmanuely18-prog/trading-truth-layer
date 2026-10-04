"use client";

import Link from "next/link";
import { useParams, useRouter, useSearchParams } from "next/navigation";
import { useCallback, useEffect, useMemo, useState } from "react";

import { api, type UCSCreateDraftClaimPayload, type UCSUpdateDraftClaimPayload } from "@/lib/api";
import ClaimOperationsPageShell, { Badge, Panel } from "@/components/claim-operations/ClaimOperationsShell";
import { CLAIM_PROFILES, type UcsClaimType } from "../../../../../components/claim-operations/ucsV2Model";

type TemporalScopeMode = "PERIOD" | "AS_OF" | "LOOKBACK" | "ONGOING";


type TemplateBlueprint = {
  version?: number;
  claim_type?: string;
  name?: string;
  institutional_question?: string;
  decision_supported?: string;
  business_context?: string;
  intended_consumers?: string[] | string;
  reliance_limitations?: string[] | string;
  temporal_scope?: {
    mode?: TemporalScopeMode;
    period_start?: string | null;
    period_end?: string | null;
    as_of_date?: string | null;
    lookback_value?: number | string | null;
    lookback_unit?: string | null;
  };
  evidence_scope?: string | null;
  scope_notes?: string | null;
  account_scope_mode?: "ALL" | "SELECTED";
  account_ids?: string[];
};

const TEMPLATE_BLUEPRINT_PREFIX = "UCS_V2_BLUEPRINT:";

function isRecord(value: unknown): value is Record<string, unknown> {
  return Boolean(value) && typeof value === "object" && !Array.isArray(value);
}

function normalizeStringArray(value: unknown): string[] {
  if (Array.isArray(value)) return value.map(String).map((item) => item.trim()).filter(Boolean);
  if (typeof value === "string") return value.split(/[,;\\n]+/).map((item) => item.trim()).filter(Boolean);
  return [];
}

function parseTemplateBlueprint(template: unknown): TemplateBlueprint | null {
  if (!isRecord(template)) return null;

  const direct = template.blueprint ?? template.template_blueprint ?? template.claim_blueprint;
  if (isRecord(direct)) return direct as TemplateBlueprint;

  const notes = typeof template.methodology_notes === "string" ? template.methodology_notes : "";
  if (!notes.startsWith(TEMPLATE_BLUEPRINT_PREFIX)) return null;

  const firstLineEnd = notes.indexOf("\\n");
  const encoded = (firstLineEnd >= 0
    ? notes.slice(TEMPLATE_BLUEPRINT_PREFIX.length, firstLineEnd)
    : notes.slice(TEMPLATE_BLUEPRINT_PREFIX.length)
  ).trim();

  if (!encoded) return null;

  try {
    const parsed = JSON.parse(encoded) as unknown;
    return isRecord(parsed) ? (parsed as TemplateBlueprint) : null;
  } catch {
    return null;
  }
}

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
  const editClaimIdRaw = searchParams.get("edit_claim_id");
  const editClaimId = editClaimIdRaw ? Number(editClaimIdRaw) : null;
  const isEditMode = Number.isInteger(editClaimId) && editClaimId !== null && editClaimId > 0;
  const templateIdRaw = searchParams.get("templateId");
  const templateId = templateIdRaw ? Number(templateIdRaw) : null;
  const hasTemplate = Number.isInteger(templateId) && templateId !== null && templateId > 0;

  const [claimType, setClaimType] = useState<UcsClaimType>(normalizeType(searchParams.get("claim_type")));
  const profile = CLAIM_PROFILES.find((item) => item.type === claimType) ?? CLAIM_PROFILES[3];

  const [name, setName] = useState("");
  const [institutionalQuestion, setInstitutionalQuestion] = useState(profile.institutionalQuestion);
  const [decisionSupported, setDecisionSupported] = useState("");
  const [businessContext, setBusinessContext] = useState("");
  const [scopeNotes, setScopeNotes] = useState("");
  const [accountScopeMode, setAccountScopeMode] = useState<"ALL" | "SELECTED">("ALL");
  const [selectedAccountIds, setSelectedAccountIds] = useState<string[]>([]);
  const [availableAccounts, setAvailableAccounts] = useState<Array<{
    id: string;
    label: string;
    provider: string;
    platform: string;
    currency: string | null;
    identityState: string;
    sourceCount: number;
    canonicalId: string;
  }>>([]);
  const [intendedConsumers, setIntendedConsumers] = useState("");
  const [relianceLimitations, setRelianceLimitations] = useState("");
  const [temporalScopeMode, setTemporalScopeMode] = useState<TemporalScopeMode>("PERIOD");
  const [periodStart, setPeriodStart] = useState("");
  const [periodEnd, setPeriodEnd] = useState("");
  const [asOfDate, setAsOfDate] = useState("");
  const [lookbackValue, setLookbackValue] = useState("");
  const [lookbackUnit, setLookbackUnit] = useState("months");
  const [creating, setCreating] = useState(false);
  const [loadingEdit, setLoadingEdit] = useState(isEditMode);
  const [loadingTemplate, setLoadingTemplate] = useState(hasTemplate && !isEditMode);
  const [templateApplied, setTemplateApplied] = useState(false);
  const [createError, setCreateError] = useState<string | null>(null);
  const [accountLoading, setAccountLoading] = useState(true);
  const [accountRefreshing, setAccountRefreshing] = useState(false);
  const [accountError, setAccountError] = useState<string | null>(null);
  const [accountSearch, setAccountSearch] = useState("");

  function splitList(value: string | null | undefined): string[] {
    if (!value) return [];
    return value.split(/[,;\n]+/).map((item) => item.trim()).filter(Boolean);
  }

  const loadInstitutionalAccounts = useCallback(
    async (reconcile = false) => {
      try {
        setAccountError(null);
        if (reconcile) {
          setAccountRefreshing(true);
          await api.reconcileInstitutionalAccounts(workspaceId);
        } else {
          setAccountLoading(true);
        }

        const response = await api.getInstitutionalAccounts(workspaceId);

        const byLogicalIdentity = new Map<
          string,
          {
            id: string;
            label: string;
            provider: string;
            platform: string;
            currency: string | null;
            identityState: string;
            sourceCount: number;
            canonicalId: string;
          }
        >();

        const identityStrength: Record<string, number> = {
          UNKNOWN: 0,
          DISCOVERED: 1,
          MATCHED: 2,
          VERIFIED: 3,
        };

        for (const account of response.accounts ?? []) {
          const id = String(account.provider_account_id ?? "").trim();
          if (!id) continue;

          const provider = String(
            account.provider_name || account.provider_id || "Unknown provider"
          ).trim();

          // Provider + environment + provider account identity is the
          // presentation-level logical identity. The canonical workspace
          // account id remains the stable React key.
          const logicalIdentity = [
            account.provider_id || account.provider_name || "unknown",
            account.environment || "unknown",
            id,
          ]
            .join("|")
            .toLowerCase();

          const incoming = {
            id,
            label: account.account_name || id,
            provider,
            platform: account.platform || "Unknown platform",
            currency: account.currency || null,
            identityState: account.identity_state || "UNKNOWN",
            sourceCount: Number(account.source_count ?? 0),
            canonicalId: account.workspace_account_id,
          };

          const existing = byLogicalIdentity.get(logicalIdentity);
          if (!existing) {
            byLogicalIdentity.set(logicalIdentity, incoming);
            continue;
          }

          const existingStrength =
            identityStrength[existing.identityState] ?? 0;
          const incomingStrength =
            identityStrength[incoming.identityState] ?? 0;

          byLogicalIdentity.set(logicalIdentity, {
            ...existing,
            label:
              existing.label !== existing.id ? existing.label : incoming.label,
            platform:
              existing.platform !== "Unknown platform"
                ? existing.platform
                : incoming.platform,
            currency: existing.currency || incoming.currency,
            identityState:
              incomingStrength > existingStrength
                ? incoming.identityState
                : existing.identityState,
            sourceCount: Math.max(
              existing.sourceCount,
              incoming.sourceCount,
              existing.sourceCount + incoming.sourceCount
            ),
          });
        }

        const rows = Array.from(byLogicalIdentity.values()).sort((a, b) =>
          a.label.localeCompare(b.label)
        );

        setAvailableAccounts(rows);
      } catch (error) {
        setAvailableAccounts((current) => current);
        setAccountError(
          error instanceof Error
            ? error.message
            : "Unable to load the institutional account registry."
        );
      } finally {
        setAccountLoading(false);
        setAccountRefreshing(false);
      }
    },
    [workspaceId]
  );

  useEffect(() => {
    let cancelled = false;

    const load = async () => {
      if (cancelled) return;
      await loadInstitutionalAccounts(false);
    };

    void load();

    return () => {
      cancelled = true;
    };
  }, [loadInstitutionalAccounts]);

  useEffect(() => {
    if (selectedAccountIds.length === 0) return;

    setSelectedAccountIds((current) => Array.from(new Set(current.map(String))));
  }, [selectedAccountIds.length]);

  useEffect(() => {
    if (!isEditMode || editClaimId == null) return;

    let cancelled = false;
    (async () => {
      try {
        setLoadingEdit(true);
        const response = await api.getUcsV2Claim(
          workspaceId,
          editClaimId,
          undefined,
          undefined,
          false,
        );
        if (cancelled) return;
        if (response.claim.lifecycle !== "DRAFT" || response.claim.mutable === false) {
          setCreateError("Only DRAFT claims can be edited.");
          setLoadingEdit(false);
          return;
        }

        const definition = response.definition;
        const scope = definition.scope;
        const contract = (definition.authoring_contract ?? {}) as Record<string, any>;
        const temporal = (contract.temporal_scope ?? {}) as Record<string, any>;

        setClaimType(response.claim.claim_type as UcsClaimType);
        setName(response.claim.name ?? "");
        setInstitutionalQuestion(response.claim.institutional_question ?? profile.institutionalQuestion);
        setBusinessContext(response.definition.business_context ?? "");
        setDecisionSupported(response.definition.decision_context ?? "");
        setScopeNotes(scope?.scope_notes ?? "");
        const existingAccountIds = Array.from(new Set(Array.isArray(scope?.account_ids) ? scope.account_ids.map(String) : []));
        setSelectedAccountIds(existingAccountIds);
        setAccountScopeMode(existingAccountIds.length ? "SELECTED" : "ALL");
        setIntendedConsumers(
          Array.isArray(contract.intended_consumers)
            ? contract.intended_consumers.join(", ")
            : (definition.consumers?.intended_consumers ?? []).join(", ")
        );
        setRelianceLimitations(
          Array.isArray(contract.reliance_limitations)
            ? contract.reliance_limitations.join(", ")
            : (definition.consumers?.reliance_limitations ?? []).join(", ")
        );

        const mode = temporal.mode as TemporalScopeMode | undefined;
        if (mode) setTemporalScopeMode(mode);
        if (temporal.period_start) setPeriodStart(temporal.period_start);
        else if (scope.period_start) setPeriodStart(scope.period_start);
        if (temporal.period_end) setPeriodEnd(temporal.period_end);
        else if (scope.period_end) setPeriodEnd(scope.period_end);
        if (temporal.as_of_date) setAsOfDate(temporal.as_of_date);
        if (temporal.lookback_value != null) setLookbackValue(String(temporal.lookback_value));
        if (temporal.lookback_unit) setLookbackUnit(String(temporal.lookback_unit));
        setLoadingEdit(false);
      } catch (error) {
        if (!cancelled) {
          setCreateError(error instanceof Error ? error.message : "Unable to load the draft claim for editing.");
          setLoadingEdit(false);
        }
      }
    })();

    return () => { cancelled = true; };
    // Edit state is keyed by the explicit claim id.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [workspaceId, editClaimId, isEditMode]);


  useEffect(() => {
    if (isEditMode || templateId == null || !Number.isInteger(templateId) || templateId < 1) {
      setLoadingTemplate(false);
      return;
    }

    let cancelled = false;

    const applyTemplate = (template: unknown) => {
      if (cancelled || !isRecord(template)) return;

      const blueprint = parseTemplateBlueprint(template);
      const directClaimType = template.claim_type ?? template.claimType;
      const templateClaimType = blueprint?.claim_type ?? (typeof directClaimType === "string" ? directClaimType : null);

      if (templateClaimType && CLAIM_PROFILES.some((item) => item.type === templateClaimType)) {
        setClaimType(templateClaimType as UcsClaimType);
        const nextProfile = CLAIM_PROFILES.find((item) => item.type === templateClaimType);
        if (blueprint?.institutional_question) {
          setInstitutionalQuestion(blueprint.institutional_question);
        } else if (nextProfile) {
          setInstitutionalQuestion(nextProfile.institutionalQuestion);
        }
      }

      const templateName = blueprint?.name ?? template.name;
      const businessContext = blueprint?.business_context ?? template.description;
      if (typeof templateName === "string" && templateName.trim()) setName(templateName);
      if (typeof blueprint?.institutional_question === "string") setInstitutionalQuestion(blueprint.institutional_question);
      if (typeof blueprint?.decision_supported === "string") setDecisionSupported(blueprint.decision_supported);
      if (typeof businessContext === "string") setBusinessContext(businessContext);
      if (typeof blueprint?.scope_notes === "string") setScopeNotes(blueprint.scope_notes);
      else if (typeof blueprint?.evidence_scope === "string") setScopeNotes(blueprint.evidence_scope);

      if (blueprint) {
        setIntendedConsumers(normalizeStringArray(blueprint.intended_consumers).join(", "));
        setRelianceLimitations(normalizeStringArray(blueprint.reliance_limitations).join(", "));

        const temporal = blueprint.temporal_scope;
        if (temporal?.mode) setTemporalScopeMode(temporal.mode);
        if (temporal?.period_start) setPeriodStart(String(temporal.period_start));
        if (temporal?.period_end) setPeriodEnd(String(temporal.period_end));
        if (temporal?.as_of_date) setAsOfDate(String(temporal.as_of_date));
        if (temporal?.lookback_value != null) setLookbackValue(String(temporal.lookback_value));
        if (temporal?.lookback_unit) setLookbackUnit(String(temporal.lookback_unit));

        const ids = Array.isArray(blueprint.account_ids) ? blueprint.account_ids.map(String).filter(Boolean) : [];
        setSelectedAccountIds(ids);
        setAccountScopeMode(blueprint.account_scope_mode === "SELECTED" || ids.length ? "SELECTED" : "ALL");
      }

      setTemplateApplied(true);
      setCreateError(null);
    };

    (async () => {
      try {
        setLoadingTemplate(true);

        try {
          const template = await api.getClaimTemplate(
            templateId,
            workspaceId
          );
          applyTemplate(template);
        } catch (primaryError) {
          const presets = await api.getClaimPresets(workspaceId);
          const match = Array.isArray(presets)
            ? presets.find((item) => isRecord(item) && Number(item.id) === templateId)
            : null;
          if (!match) throw primaryError;
          applyTemplate(match);
        }
      } catch (error) {
        if (!cancelled) {
          setCreateError(error instanceof Error ? error.message : "Unable to load the selected institutional template.");
        }
      } finally {
        if (!cancelled) setLoadingTemplate(false);
      }
    })();

    return () => {
      cancelled = true;
    };
  }, [workspaceId, templateId, isEditMode]);

  const filteredAccounts = useMemo(() => {
    const query = accountSearch.trim().toLowerCase();
    if (!query) return availableAccounts;

    return availableAccounts.filter((account) =>
      [
        account.id,
        account.label,
        account.provider,
        account.platform,
        account.currency ?? "",
        account.identityState,
      ]
        .join(" ")
        .toLowerCase()
        .includes(query)
    );
  }, [availableAccounts, accountSearch]);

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
    accountScopeMode === "ALL" || selectedAccountIds.length > 0,
  ].filter(Boolean).length;

  function changeClaimType(value: UcsClaimType) {
    const next = CLAIM_PROFILES.find((item) => item.type === value) ?? profile;
    setClaimType(value);
    setInstitutionalQuestion(next.institutionalQuestion);
  }

  async function handleSubmitDraftClaim() {
    if (creating) return;
    setCreateError(null);

    const missing: string[] = [];
    if (!name.trim()) missing.push("Claim Name");
    if (!institutionalQuestion.trim()) missing.push("Institutional Question");
    if (!decisionSupported.trim()) missing.push("Decision Supported");
    if (!isTemporalReady) missing.push("Evidence Observation Window");
    if (accountScopeMode === "SELECTED" && selectedAccountIds.length === 0) missing.push("Selected Accounts");

    if (missing.length) {
      setCreateError(`Complete the required fields: ${missing.join(", ")}.`);
      return;
    }

    try {
      setCreating(true);

      if (isEditMode && editClaimId != null) {
        const payload: UCSUpdateDraftClaimPayload = {
          name: name.trim(),
          institutional_question: institutionalQuestion.trim(),
          business_context: businessContext.trim() || null,
          decision_supported: decisionSupported.trim(),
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
          evidence_scope: scopeNotes.trim() || null,
          account_ids: accountScopeMode === "SELECTED" ? selectedAccountIds : [],
        } as UCSUpdateDraftClaimPayload & { account_ids?: string[] };
        const response = await api.updateUcsV2DraftClaim(workspaceId, editClaimId, payload);
        router.push(
          `/workspace/${workspaceId}/ucs/${editClaimId}?claim_type=${encodeURIComponent(response.claim.claim_type)}&version_number=${response.navigation.version_number}`,
        );
        return;
      }

      const payload: UCSCreateDraftClaimPayload = {
        claim_type: claimType,
        name: name.trim(),
        institutional_question: institutionalQuestion.trim(),
        purpose: profile.purpose,
        business_context: businessContext.trim() || null,
        decision_supported: decisionSupported.trim(),
        intended_consumers: splitList(intendedConsumers),
        reliance_limitations: splitList(relianceLimitations),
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
        account_ids: accountScopeMode === "SELECTED" ? selectedAccountIds : [],
        methodology_notes: `UCS Builder · ${profile.type} · ${formatTemporalMode(temporalScopeMode)}`,
      } as UCSCreateDraftClaimPayload & { account_ids?: string[] };

      const response = await api.createUcsV2DraftClaim(workspaceId, payload);
      const claimId = response.navigation.claim_id;
      if (claimId == null || !Number.isInteger(claimId) || claimId < 1) {
        throw new Error("UCS draft was created, but no valid claim_id was returned.");
      }

      router.push(
        `/workspace/${workspaceId}/ucs/${claimId}?claim_type=${encodeURIComponent(payload.claim_type)}&version_number=${response.navigation.version_number}`,
      );
    } catch (error) {
      setCreateError(error instanceof Error ? error.message : "Unable to save the UCS draft claim.");
    } finally {
      setCreating(false);
    }
  }

  return (
    <ClaimOperationsPageShell
      workspaceId={workspaceId}
      current="builder"
      eyebrow="Institutional Claim Authoring"
      title={isEditMode ? "Edit Draft Claim" : "Claim Builder"}
      description={isEditMode ? "Update the user-authored fields of this DRAFT. System-managed evidence, authority, verification, sufficiency, materiality and freshness policies remain canonical." : "Answer the few questions that are unique to this claim. TTL derives the formal evidence, authority, verification, sufficiency, materiality and freshness contract from the selected claim type."}
    >
      {((isEditMode && loadingEdit) || (!isEditMode && loadingTemplate)) ? (
        <div className="mt-6 rounded-3xl border border-slate-200 bg-white p-8 shadow-sm">
          <div className="flex items-center gap-3">
            <div
              className="h-5 w-5 animate-spin rounded-full border-2 border-slate-200 border-t-slate-950"
              aria-hidden="true"
            />
            <div>
              <div className="text-sm font-semibold text-slate-950">
                Loading draft claim
              </div>
              <div className="mt-1 text-sm leading-6 text-slate-500">
                Loading the canonical claim details before displaying the edit form.
              </div>
            </div>
          </div>
        </div>
      ) : (
        <div className="space-y-6">
      {templateApplied ? (
        <div className="rounded-2xl border border-emerald-200 bg-emerald-50 p-4 text-sm leading-6 text-emerald-900">
          <div className="font-semibold">Institutional template applied</div>
          <div className="mt-1">The selected blueprint has populated the authoring fields below. Review the values before creating the canonical draft.</div>
        </div>
      ) : null}

      <div className="grid gap-4 md:grid-cols-4">
        <SummaryCard label="Claim Type" value={profile.label} />
        <SummaryCard label="Pillar" value={`${profile.pillarNumber} · ${profile.layer}`} />
        <SummaryCard label="Authoring Progress" value={`${readyCount}/6`} />
        <SummaryCard label="Verification" value="TVS · system managed" />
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

            <div className="grid gap-4 md:grid-cols-2">
              <TextArea
                label="Intended Consumers"
                value={intendedConsumers}
                onChange={setIntendedConsumers}
                placeholder="Optional: allocators, auditors, investment committee"
              />
              <TextArea
                label="Reliance Limitations"
                value={relianceLimitations}
                onChange={setRelianceLimitations}
                placeholder="Optional: disclose conditions or reliance constraints"
              />
            </div>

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

            <div className="rounded-3xl border border-slate-300 bg-slate-50 p-5">
              <div className="flex flex-wrap items-start justify-between gap-4">
                <div>
                  <div className="text-sm font-semibold text-slate-950">Claim Scope · Accounts</div>
                  <div className="mt-1 text-xs leading-5 text-slate-600">Choose whether this claim covers every currently eligible account or an explicit account allowlist. The selected scope becomes part of the canonical claim version.</div>
                </div>
                <Badge value={accountScopeMode === "ALL" ? "ALL ELIGIBLE" : `${selectedAccountIds.length} SELECTED`} tone={accountScopeMode === "ALL" ? "info" : "success"} />
              </div>
              <div className="mt-4 flex gap-2">
                <button type="button" onClick={() => setAccountScopeMode("ALL")} className={`rounded-xl border px-4 py-2 text-sm font-semibold ${accountScopeMode === "ALL" ? "border-blue-300 bg-blue-50 text-blue-900" : "border-slate-300 bg-white text-slate-700"}`}>All eligible accounts</button>
                <button type="button" onClick={() => setAccountScopeMode("SELECTED")} className={`rounded-xl border px-4 py-2 text-sm font-semibold ${accountScopeMode === "SELECTED" ? "border-emerald-300 bg-emerald-50 text-emerald-900" : "border-slate-300 bg-white text-slate-700"}`}>Selected accounts</button>
              </div>
              {accountScopeMode === "SELECTED" ? (
                <div className="mt-4">
                  <div className="flex flex-col gap-3 rounded-2xl border border-slate-200 bg-white p-3 sm:flex-row sm:items-center">
                    <div className="relative min-w-0 flex-1">
                      <input
                        value={accountSearch}
                        onChange={(event) => setAccountSearch(event.target.value)}
                        placeholder="Search by account, provider, platform, or currency…"
                        className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2.5 pr-10 text-sm outline-none focus:border-slate-500"
                        aria-label="Search institutional accounts"
                      />
                      {accountSearch ? (
                        <button
                          type="button"
                          onClick={() => setAccountSearch("")}
                          className="absolute right-2 top-1/2 -translate-y-1/2 rounded-lg px-2 py-1 text-xs font-semibold text-slate-400 hover:bg-slate-100 hover:text-slate-700"
                          aria-label="Clear account search"
                        >
                          Clear
                        </button>
                      ) : null}
                    </div>
                    <button
                      type="button"
                      onClick={() => void loadInstitutionalAccounts(true)}
                      disabled={accountLoading || accountRefreshing}
                      className="inline-flex shrink-0 items-center justify-center rounded-xl border border-slate-300 bg-white px-3 py-2.5 text-sm font-semibold text-slate-700 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50"
                    >
                      {accountRefreshing ? "Refreshing…" : "Refresh registry"}
                    </button>
                  </div>

                  <div className="mt-3 flex flex-wrap items-center justify-between gap-2 text-xs text-slate-500">
                    <span>
                      {accountLoading
                        ? "Loading canonical accounts…"
                        : `${filteredAccounts.length} shown · ${availableAccounts.length} registered`}
                    </span>
                    <span className="uppercase tracking-[0.12em] text-slate-400">
                      Canonical workspace registry
                    </span>
                  </div>

                  {accountError ? (
                    <div className="mt-3 rounded-2xl border border-rose-200 bg-rose-50 p-4 text-sm leading-6 text-rose-800">
                      {accountError}
                    </div>
                  ) : null}

                  <div className="mt-3 max-h-[28rem] overflow-y-auto overscroll-contain rounded-2xl border border-slate-200 bg-slate-50 p-2 shadow-inner">
                    {accountLoading ? (
                      <div className="flex items-center justify-center px-4 py-12 text-sm text-slate-500">
                        <span className="mr-2 inline-block h-4 w-4 animate-spin rounded-full border-2 border-slate-300 border-t-slate-700" />
                        Loading institutional account registry…
                      </div>
                    ) : filteredAccounts.length ? (
                      <div className="space-y-2">
                        {filteredAccounts.map((account) => {
                          const checked = selectedAccountIds.includes(account.id);
                          return (
                            <label
                              key={account.canonicalId || `${account.provider}:${account.id}`}
                              className="flex cursor-pointer items-start gap-3 rounded-2xl border border-slate-200 bg-white p-3 hover:bg-slate-50"
                            >
                              <input
                                type="checkbox"
                                checked={checked}
                                onChange={() =>
                                  setSelectedAccountIds((current) =>
                                    checked
                                      ? current.filter((id) => id !== account.id)
                                      : Array.from(new Set([...current, account.id]))
                                  )
                                }
                                className="mt-1 h-4 w-4"
                              />
                              <span className="min-w-0">
                                <span className="block text-sm font-semibold text-slate-900">
                                  {account.label}
                                </span>
                                <span className="block text-xs text-slate-500">
                                  {account.id} · {account.provider} · {account.platform}
                                  {account.currency ? ` · ${account.currency}` : ""}
                                </span>
                                <span className="mt-1 block text-[11px] uppercase tracking-[0.12em] text-slate-400">
                                  Identity {account.identityState} · {account.sourceCount} source{account.sourceCount === 1 ? "" : "s"}
                                </span>
                              </span>
                            </label>
                          );
                        })}
                      </div>
                    ) : availableAccounts.length ? (
                      <div className="px-4 py-12 text-center text-sm text-slate-500">
                        No accounts match “{accountSearch}”.
                      </div>
                    ) : (
                      <div className="rounded-2xl border border-amber-200 bg-amber-50 p-4 text-sm leading-6 text-amber-900">
                        No canonical institutional account identities are currently registered.
                        Use <span className="font-semibold">Refresh registry</span> after the relevant
                        provider/source has been synchronized.
                      </div>
                    )}
                  </div>
                </div>
              ) : null}
            </div>

            <TextArea
              label="Scope Restrictions / Notes"
              value={scopeNotes}
              onChange={setScopeNotes}
              placeholder="Optional narrative boundaries for symbols, strategies, jurisdictions or other scope conditions."
            />

            <div className="rounded-2xl border border-slate-200 bg-slate-50 p-5">
              <div className="text-sm font-semibold text-slate-900">System-managed contract</div>
              <p className="mt-2 text-sm leading-6 text-slate-600">
                You do not need to manually define evidence classes, provider classes, authority rules, verification rules, sufficiency thresholds, materiality or freshness policies here. Those are canonical UCS defaults owned by the selected claim type and are exposed after the draft is created.
              </p>
              <div className="mt-4 flex flex-wrap gap-2">
                <Badge value="Evidence Matrix" tone="info" />
                <Badge value="TPS where applicable" tone="info" />
                <Badge value="TVS" tone="info" />
                <Badge value="Claim-specific Sufficiency" tone="neutral" />
                <Badge value="Claim-specific Freshness" tone="neutral" />
              </div>
            </div>

            <div className="rounded-2xl border border-slate-200 bg-white p-5">
              <div className="flex flex-col gap-4 md:flex-row md:items-center md:justify-between">
                <div>
                  <div className="text-sm font-semibold text-slate-900">{isEditMode ? "Save canonical draft" : "Create canonical draft"}</div>
                  <div className="mt-1 text-sm leading-6 text-slate-500">{isEditMode ? "Only DRAFT claims can be edited. The existing claim identity, version and lifecycle are preserved." : "A private, mutable DRAFT will be created and opened in the internal claim view."}</div>
                </div>
                <button
                  type="button"
                  onClick={handleSubmitDraftClaim}
                  disabled={creating || loadingEdit || loadingTemplate}
                  className="inline-flex min-w-48 items-center justify-center rounded-2xl bg-slate-950 px-5 py-3.5 text-sm font-semibold text-white hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-50"
                >
                  {creating ? (isEditMode ? "Saving Draft…" : "Creating Draft…") : (isEditMode ? "Save Draft Changes" : "Create Draft Claim")}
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
              <SystemRow label="Verification" value="TVS" />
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
        </div>
      )}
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
