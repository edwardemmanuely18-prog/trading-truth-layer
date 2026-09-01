"use client";

import Link from "next/link";
import { useParams, useRouter, useSearchParams } from "next/navigation";
import { useCallback, useEffect, useMemo, useState, type ReactNode } from "react";

import {
  api,
  isApiError,
  type UCSClaimDefinition,
  type UCSClaimResponse,
  type UCSClaimType,
} from "@/lib/api";

import ClaimOperationsPageShell, {
  Badge,
  ChapterAvailability,
  Metric,
  Panel,
} from "@/components/claim-operations/ClaimOperationsShell";

import { CLAIM_PROFILES } from "@/components/claim-operations/ucsV2Model";
import ClaimTypeRenderer from "@/components/claim-operations/claim-types/ClaimTypeRenderer";

type LoadState =
  | "loading"
  | "ready"
  | "not_found"
  | "error";

type Profile = (typeof CLAIM_PROFILES)[number];

export default function InternalClaimViewPage() {
  const params = useParams<{
    workspaceId: string;
    id: string;
  }>();
  const searchParams = useSearchParams();

  const workspaceId = Number(params.workspaceId);
  const claimId = Number(params.id);

  const requestedType = normalizeClaimType(searchParams.get("claim_type"));
  const requestedVersion = parseOptionalPositiveInt(
    searchParams.get("version_number"),
  );

  const [response, setResponse] = useState<UCSClaimResponse | null>(null);
  const [loadState, setLoadState] = useState<LoadState>("loading");
  const [errorMessage, setErrorMessage] = useState("");
  const [materializing, setMaterializing] = useState(false);
  const [materializationError, setMaterializationError] = useState("");
  const [lifecycleBusy, setLifecycleBusy] = useState<string | null>(null);
  const [lifecycleError, setLifecycleError] = useState("");
  const router = useRouter();

  const loadClaim = useCallback(async () => {
    if (
      !Number.isInteger(workspaceId) ||
      workspaceId < 1 ||
      !Number.isInteger(claimId) ||
      claimId < 1
    ) {
      setLoadState("error");
      setErrorMessage("Invalid workspace or claim identifier.");
      return;
    }

    setLoadState("loading");
    setErrorMessage("");

    try {
      const result = await api.getUcsV2Claim(
        workspaceId,
        claimId,
        requestedType ?? undefined,
        requestedVersion,
      );

      setResponse(result);
      setLoadState("ready");
    } catch (error) {
      const message =
        error instanceof Error ? error.message : String(error);

      if (
        isApiError(error) &&
        error.status === 404 &&
        (message.includes("Claim not found") ||
          message.includes("Canonical claim is unavailable"))
      ) {
        setResponse(null);
        setLoadState("not_found");
        setErrorMessage(message);
        return;
      }

      setResponse(null);
      setLoadState("error");
      setErrorMessage(message);
    }
  }, [workspaceId, claimId, requestedType, requestedVersion]);

  const materializeClaim = useCallback(async () => {
    if (
      !Number.isInteger(workspaceId) ||
      workspaceId < 1 ||
      !Number.isInteger(claimId) ||
      claimId < 1
    ) {
      setMaterializationError(
        "The canonical claim identifiers are required before materialization.",
      );
      return;
    }

    setMaterializing(true);
    setMaterializationError("");

    try {
      const canonicalClaimType =
        response?.claim?.claim_type ??
        response?.definition?.claim_type ??
        requestedType;

      if (!canonicalClaimType) {
        throw new Error(
          "The canonical persisted claim type is unavailable.",
        );
      }

      await api.materializeUcsV2Claim(
        workspaceId,
        claimId,
        canonicalClaimType,
        response?.claim?.version_number ??
          requestedVersion,
      );

      await loadClaim();
    } catch (error) {
      setMaterializationError(
        error instanceof Error
          ? error.message
          : String(error),
      );
    } finally {
      setMaterializing(false);
    }
  }, [
    workspaceId,
    claimId,
    requestedType,
    requestedVersion,
    response,
    loadClaim,
  ]);

  const runLifecycleAction = useCallback(
    async (action: "verify" | "publish" | "lock") => {
      if (!response?.claim?.id) return;

      setLifecycleBusy(action);
      setLifecycleError("");

      try {
        const canonicalClaimType =
          response.claim.claim_type ??
          response.definition.claim_type ??
          requestedType;

        if (!canonicalClaimType) {
          throw new Error(
            "The canonical persisted claim type is unavailable.",
          );
        }

        const canonicalVersion =
          response.claim.version_number ??
          requestedVersion;

        if (!canonicalVersion) {
          throw new Error(
            "The canonical claim version is unavailable.",
          );
        }

        if (action === "verify") {
          await api.verifyUcsV2Claim(
            workspaceId,
            response.claim.id,
            canonicalClaimType,
            canonicalVersion,
          );
        } else if (action === "publish") {
          await api.publishUcsV2Claim(
            workspaceId,
            response.claim.id,
            canonicalClaimType,
            canonicalVersion,
          );
        } else {
          await api.lockUcsV2Claim(
            workspaceId,
            response.claim.id,
            canonicalClaimType,
            canonicalVersion,
          );
        }

        await loadClaim();
      } catch (error) {
        setLifecycleError(
          error instanceof Error ? error.message : String(error),
        );
      } finally {
        setLifecycleBusy(null);
      }
    },
    [
      loadClaim,
      requestedType,
      requestedVersion,
      response?.claim?.claim_type,
      response?.claim?.id,
      response?.claim?.version_number,
      response?.definition?.claim_type,
      workspaceId,
    ],
  );

  useEffect(() => {
    void loadClaim();
  }, [loadClaim]);

  const claim = response?.claim ?? null;
  const definition = response?.definition ?? null;
  const state = response?.state ?? null;
  const composition = response?.composition ?? null;

  const profile = useMemo<Profile | undefined>(() => {
    const claimType = definition?.claim_type ?? claim?.claim_type ?? requestedType;
    return claimType
      ? CLAIM_PROFILES.find((item) => item.type === claimType)
      : undefined;
  }, [definition?.claim_type, claim?.claim_type, requestedType]);

  const materialized = Boolean(
    response?.metadata.snapshot_available && response?.state.materialized !== false,
  );

  const evidence = state?.evidence;
  const performance = state?.performance;
  const analytics = state?.analytics;
  const verification = state?.verification;
  const evidenceCapabilities = readCapabilityRecords(evidence);

  const definitionReadiness = useMemo(() => {
    if (!definition) {
      return {
        identity: "PENDING",
        requirements: "PENDING",
        authority: "PENDING",
        scope: "PENDING",
        verification: "PENDING",
        reliance: "PENDING",
      };
    }

    return {
      identity: definition.identity.claim_id ? "DEFINED" : "PENDING",
      requirements:
        definition.evidence_requirements?.requirements?.length
          ? `${definition.evidence_requirements.requirements.length} REQUIREMENTS`
          : "DEFINED",
      authority: definition.authority_model ? "DEFINED" : "NOT DEFINED",
      scope:
        definition.scope?.resolution_status &&
        definition.scope.resolution_status !== "UNSET"
          ? displayValue(definition.scope.resolution_status)
          : "DEFINED",
      verification: definition.verification_method?.engine
        ? displayValue(definition.verification_method.engine)
        : "DEFINED",
      reliance: displayValue(
        definition.consumers?.reliance_class ?? "DEFINED",
      ),
    };
  }, [definition]);

  return (
    <ClaimOperationsPageShell
      workspaceId={workspaceId}
      current="library"
      eyebrow="Institutional Claim Governance"
      title={definition?.name ?? claim?.name ?? `Claim #${claimId}`}
      description="Internal Claim View is split into two information planes. Plane A is the persisted Universal Claim Specification and exists immediately after draft creation. Plane B is the materialized institutional state from Evidence Registry, TPS, TVS, Trust Intelligence and governed downstream systems."
    >
      {loadState === "loading" ? (
        <LoadingState />
      ) : null}

      {loadState === "not_found" ? (
        <ErrorState
          title="Claim Not Found"
          message={
            errorMessage ||
            "The requested canonical claim does not exist in this workspace."
          }
          workspaceId={workspaceId}
        />
      ) : null}

      {loadState === "error" ? (
        <ErrorState
          title="Unable to Load Claim"
          message={
            errorMessage || "The canonical claim could not be loaded."
          }
          workspaceId={workspaceId}
          onRetry={() => void loadClaim()}
        />
      ) : null}

      {loadState === "ready" && definition && claim && response ? (
        <div className="space-y-8">
          <ClaimHero
            definition={definition}
            claim={claim}
            profile={profile}
            workspaceId={workspaceId}
            materialized={materialized}
            materializing={materializing}
            materializationError={materializationError}
            lifecycleBusy={lifecycleBusy}
            lifecycleError={lifecycleError}
            onMaterialize={() => void materializeClaim()}
            onEdit={() => router.push(`/workspace/${workspaceId}/claim-operations/builder?edit_claim_id=${claim.id}`)}
            onLifecycleAction={(action) => void runLifecycleAction(action)}
          />

          <PlaneSummary
            definitionReadiness={definitionReadiness}
            state={state}
            materialized={materialized}
            evidence={evidence}
            verification={verification}
            performance={performance}
            analytics={analytics}
          />

          <PlaneASection
            definition={definition}
            claim={claim}
            profile={profile}
            evidence={evidence}
            evidenceCapabilities={evidenceCapabilities}
            state={state}
            performance={performance}
          />

          {claim.claim_type === "TRADING" ? (
            evidenceCapabilities.length ? (
              <ProcessedOutputValueCards
                capabilities={evidenceCapabilities}
                performance={performance}
              />
            ) : null
          ) : (
            <ClaimTypeRenderer
              claimType={claim.claim_type}
              response={response}
            />
          )}

          <PlaneBSection
            state={state}
            materialized={materialized}
            evidence={evidence}
            performance={performance}
            verification={verification}
            composition={composition}
            definition={definition}
            workspaceId={workspaceId}
            claimId={claim.id}
            claimType={claim.claim_type}
            versionNumber={claim.version_number}
          />
        </div>
      ) : null}
    </ClaimOperationsPageShell>
  );
}

function ClaimHero({
  definition,
  claim,
  profile,
  workspaceId,
  materialized,
  materializing,
  materializationError,
  lifecycleBusy,
  lifecycleError,
  onMaterialize,
  onEdit,
  onLifecycleAction,
}: {
  definition: UCSClaimDefinition;
  claim: UCSClaimResponse["claim"];
  profile?: Profile;
  workspaceId: number;
  materialized: boolean;
  materializing: boolean;
  materializationError: string;
  lifecycleBusy: string | null;
  lifecycleError: string;
  onMaterialize: () => void;
  onEdit: () => void;
  onLifecycleAction: (action: "verify" | "publish" | "lock") => void;
}) {
  return (
    <section className="rounded-3xl border border-slate-200 bg-white p-7 shadow-sm">
      <div className="flex flex-wrap items-start justify-between gap-6">
        <div className="max-w-4xl">
          <div className="text-xs font-semibold uppercase tracking-[0.2em] text-slate-400">
            Canonical Internal Claim Record
          </div>
          <h2 className="mt-3 text-3xl font-semibold tracking-tight text-slate-950">
            {definition.name}
          </h2>
          <p className="mt-3 text-sm leading-7 text-slate-600">
            {definition.institutional_question}
          </p>

          <div className="mt-4 flex flex-wrap gap-2">
            <Badge value={displayValue(definition.claim_type)} tone="info" />
            <Badge
              value={displayValue(claim.lifecycle)}
              tone={lifecycleTone(claim.lifecycle)}
            />
            <Badge
              value={displayValue(claim.visibility)}
              tone={claim.visibility === "PUBLIC" ? "success" : "neutral"}
            />
            <Badge
              value={materialized ? "STATE MATERIALIZED" : "DEFINITION AVAILABLE"}
              tone={materialized ? "success" : "warning"}
            />
          </div>
        </div>

        <div className="min-w-[180px] text-right">
          <div className="text-xs uppercase tracking-[0.16em] text-slate-400">
            Claim ID
          </div>
          <div className="mt-1 text-3xl font-semibold text-slate-950">
            {definition.identity.claim_id ?? "Not available"}
          </div>
          <div className="mt-1 text-xs text-slate-500">
            Workspace #{workspaceId} · Version {definition.identity.version_number}
          </div>
        </div>
      </div>

      <div className="mt-6 grid gap-4 md:grid-cols-4">
        <HeroFact
          label="Trust Pillar"
          value={
            profile
              ? `${profile.pillarNumber} · ${profile.label}`
              : String(definition.pillar_number)
          }
        />
        <HeroFact
          label="Trust Layer"
          value={definition.layer}
        />
        <HeroFact
          label="Verification Method"
          value={displayValue(definition.verification_method?.engine ?? "Not defined")}
        />
        <HeroFact
          label="Evidence Universe"
          value={scopePeriod(definition.scope)}
        />
      </div>

      <div className="mt-6 rounded-2xl border border-slate-200 bg-slate-50 p-4">
        <div className="text-[11px] font-semibold uppercase tracking-[0.16em] text-slate-400">Lifecycle control</div>
        <div className="mt-3 grid gap-2 md:grid-cols-4">
          <LifecycleStageButton
            label="Edit Draft"
            enabled={claim.lifecycle === "DRAFT" && claim.mutable}
            onClick={onEdit}
            status={claim.lifecycle === "DRAFT" ? "CURRENT" : claim.lifecycle === "LOCKED" ? "LOCKED" : "COMPLETED"}
          />
          <LifecycleButton
            label="Verify"
            action="verify"
            busy={lifecycleBusy}
            onAction={onLifecycleAction}
            tone="info"
            enabled={claim.lifecycle === "DRAFT"}
            disabledReason={claim.lifecycle === "DRAFT" ? undefined : "Requires DRAFT"}
          />
          <LifecycleButton
            label="Publish"
            action="publish"
            busy={lifecycleBusy}
            onAction={onLifecycleAction}
            tone="success"
            enabled={claim.lifecycle === "VERIFIED"}
            disabledReason={claim.lifecycle === "VERIFIED" ? undefined : "Requires VERIFIED"}
          />
          <LifecycleButton
            label="Lock"
            action="lock"
            busy={lifecycleBusy}
            onAction={onLifecycleAction}
            tone="danger"
            enabled={claim.lifecycle === "PUBLISHED"}
            disabledReason={claim.lifecycle === "PUBLISHED" ? undefined : "Requires PUBLISHED"}
          />
        </div>
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <Link href={`/workspace/${workspaceId}/claim-operations/evidence-review?claim_id=${claim.id}&claim_type=${encodeURIComponent(claim.claim_type)}&version_number=${claim.version_number}`} className="rounded-xl bg-slate-950 px-4 py-2.5 text-sm font-semibold text-white hover:bg-slate-800">Open Evidence Review</Link>
          <button type="button" onClick={onMaterialize} disabled={materializing || lifecycleBusy !== null} className="rounded-xl border border-slate-950 bg-white px-4 py-2.5 text-sm font-semibold text-slate-950 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50">
            {materializing ? "Materializing…" : materialized ? "Refresh Evidence" : "Materialize Evidence"}
          </button>
          <Link href={`/workspace/${workspaceId}/claim-operations/library`} className="rounded-xl border border-slate-300 bg-white px-4 py-2.5 text-sm font-semibold text-slate-700 hover:bg-slate-50">Claim Library</Link>
        </div>
        {claim.lifecycle === "LOCKED" ? (
          <div className="mt-3 rounded-xl border border-emerald-200 bg-emerald-50 p-3 text-sm font-semibold text-emerald-900">LOCKED · TERMINAL</div>
        ) : null}
        {lifecycleError ? <div className="mt-3 rounded-xl border border-rose-200 bg-rose-50 p-3 text-sm text-rose-900">{lifecycleError}</div> : null}
      </div>

      {materializationError ? (
        <div className="mt-4 rounded-2xl border border-rose-200 bg-rose-50 p-4 text-sm leading-6 text-rose-900">
          <div className="font-semibold">Materialization failed</div>
          <div className="mt-1">{materializationError}</div>
        </div>
      ) : null}
    </section>
  );
}

function LifecycleButton({
  label,
  action,
  busy,
  onAction,
  tone,
  enabled,
  disabledReason,
}: {
  label: string;
  action: "verify" | "publish" | "lock";
  busy: string | null;
  onAction: (action: "verify" | "publish" | "lock") => void;
  tone: "info" | "success" | "danger";
  enabled: boolean;
  disabledReason?: string;
}) {
  const toneClasses = {
    info: "border-blue-200 bg-blue-50 text-blue-800 hover:bg-blue-100",
    success: "border-emerald-200 bg-emerald-50 text-emerald-800 hover:bg-emerald-100",
    danger: "border-rose-200 bg-rose-50 text-rose-800 hover:bg-rose-100",
  } as const;
  return (
    <button
      type="button"
      onClick={() => onAction(action)}
      disabled={!enabled || busy !== null}
      title={enabled ? label : disabledReason}
      className={`w-full rounded-xl border px-4 py-3 text-left text-sm font-semibold transition disabled:cursor-not-allowed disabled:border-slate-200 disabled:bg-white disabled:text-slate-400 disabled:opacity-100 ${enabled ? toneClasses[tone] : ""}`}
    >
      <div>{busy === action ? `${label}…` : label}</div>
      <div className="mt-1 text-[11px] font-medium uppercase tracking-[0.12em] opacity-70">
        {enabled ? "AVAILABLE" : disabledReason ?? "COMPLETED"}
      </div>
    </button>
  );
}

function LifecycleStageButton({
  label,
  enabled,
  onClick,
  status,
}: {
  label: string;
  enabled: boolean;
  onClick: () => void;
  status: "CURRENT" | "COMPLETED" | "LOCKED";
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={!enabled}
      className={`w-full rounded-xl border px-4 py-3 text-left text-sm font-semibold disabled:cursor-not-allowed ${
        enabled
          ? "border-slate-300 bg-white text-slate-800 hover:bg-slate-100"
          : status === "CURRENT"
            ? "border-blue-200 bg-blue-50 text-blue-800"
            : "border-slate-200 bg-white text-slate-400"
      }`}
    >
      <div>{label}</div>
      <div className="mt-1 text-[11px] font-medium uppercase tracking-[0.12em] opacity-70">
        {status}
      </div>
    </button>
  );
}

function HeroFact({
  label,
  value,
}: {
  label: string;
  value: string;
}) {
  return (
    <div className="rounded-2xl border border-slate-200 bg-slate-50 p-4">
      <div className="text-[11px] font-semibold uppercase tracking-[0.14em] text-slate-400">
        {label}
      </div>
      <div className="mt-2 text-sm font-semibold leading-6 text-slate-900">
        {displayValue(value)}
      </div>
    </div>
  );
}

function PlaneSummary({
  definitionReadiness,
  state,
  materialized,
  evidence,
  verification,
  performance,
  analytics,
}: {
  definitionReadiness: Record<string, string>;
  state: UCSClaimResponse["state"] | null;
  materialized: boolean;
  evidence: UCSClaimResponse["state"]["evidence"] | undefined;
  verification: UCSClaimResponse["state"]["verification"] | undefined;
  performance: UCSClaimResponse["state"]["performance"] | undefined;
  analytics: UCSClaimResponse["state"]["analytics"] | undefined;
}) {
  const capabilities = readCapabilityRecords(evidence);
  const inventory = readEvidenceInventory(evidence, capabilities);
  const observedTypes = inventory.filter((item) => item.observed);
  const requiredCount = definitionReadiness.requirements || "Not available";

  return (
    <div className="space-y-5">
      <div className="grid gap-5 lg:grid-cols-2">
        <section className="overflow-hidden rounded-3xl border border-slate-200 bg-white shadow-sm">
          <div className="border-b border-slate-200 bg-slate-950 px-6 py-5 text-white">
            <div className="flex flex-wrap items-start justify-between gap-4">
              <div>
                <div className="text-[11px] font-semibold uppercase tracking-[0.2em] text-slate-400">
                  Plane A · Canonical Definition
                </div>
                <h2 className="mt-2 text-xl font-semibold tracking-tight">
                  What this claim means
                </h2>
                <p className="mt-2 max-w-xl text-sm leading-6 text-slate-300">
                  The persisted UCS contract defines the institutional question,
                  evidence obligations, authority, scope and verification method.
                </p>
              </div>
              <Badge value="CANONICAL" tone="info" />
            </div>
          </div>

          <div className="p-6">
            <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
              <SummaryMetric
                label="Definition"
                value={definitionReadiness.identity}
                detail="Canonical identity and lineage."
              />
              <SummaryMetric
                label="Evidence Contract"
                value={requiredCount}
                detail="Required evidence profile."
              />
              <SummaryMetric
                label="Authority"
                value={definitionReadiness.authority}
                detail="Authority model and source basis."
              />
              <SummaryMetric
                label="Scope"
                value={definitionReadiness.scope}
                detail="Evidence universe and resolution."
              />
              <SummaryMetric
                label="Verification"
                value={definitionReadiness.verification}
                detail="Canonical verification method."
              />
              <SummaryMetric
                label="Reliance"
                value={definitionReadiness.reliance}
                detail="Consumer and reliance posture."
              />
            </div>

            <div className="mt-5 rounded-2xl border border-blue-100 bg-blue-50 p-4">
              <div className="text-[11px] font-semibold uppercase tracking-[0.15em] text-blue-700">
                Definition posture
              </div>
              <div className="mt-2 text-sm leading-6 text-blue-950">
                Plane A is authoritative for the claim definition. It remains
                reviewable even when downstream evidence or analytical state has
                not yet been materialized.
              </div>
            </div>
          </div>
        </section>

        <section className="overflow-hidden rounded-3xl border border-slate-200 bg-white shadow-sm">
          <div className="border-b border-slate-200 bg-slate-50 px-6 py-5">
            <div className="flex flex-wrap items-start justify-between gap-4">
              <div>
                <div className="text-[11px] font-semibold uppercase tracking-[0.2em] text-slate-400">
                  Plane B · Materialized State
                </div>
                <h2 className="mt-2 text-xl font-semibold tracking-tight text-slate-950">
                  What the current evidence supports
                </h2>
                <p className="mt-2 max-w-xl text-sm leading-6 text-slate-600">
                  Materialized outputs from Evidence Registry, TPS and TVS are
                  shown as downstream institutional state. Nothing here is
                  reconstructed in the browser.
                </p>
              </div>
              <Badge
                value={materialized ? "MATERIALIZED" : "PENDING"}
                tone={materialized ? "success" : "warning"}
              />
            </div>
          </div>

          <div className="p-6">
            <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
              <SummaryMetric
                label="Snapshot"
                value={materialized ? "MATERIALIZED" : "PENDING"}
                detail={
                  state?.snapshot_id
                    ? `Snapshot ${displayValue(state.snapshot_id)}.`
                    : "Canonical snapshot state."
                }
              />
              <SummaryMetric
                label="Evidence Objects"
                value={formatValue(evidence?.evidence_count)}
                detail="Claim-scoped registry objects."
              />
              <SummaryMetric
                label="Evidence Classes"
                value={formatValue(evidence?.evidence_type_count)}
                detail={
                  observedTypes.length
                    ? `${observedTypes.length} classes with observed state.`
                    : "Distinct canonical evidence classes."
                }
              />
              <SummaryMetric
                label="Coverage"
                value={formatRatio(evidence?.coverage_ratio)}
                detail="Materialized claim coverage."
              />
              <SummaryMetric
                label="TVS Verdict"
                value={displayValue(verification?.verification_band ?? "Not available")}
                detail="Verification state owned by TVS."
              />
              <SummaryMetric
                label="TPS State"
                value={performance?.available ? "AVAILABLE" : "PENDING"}
                detail="Performance state owned by TPS."
              />
              <SummaryMetric
                label="DAS State"
                value={
                  analytics?.available
                    ? `${analytics.domain_output_count ?? 0} COMPUTED`
                    : "PENDING"
                }
                detail={
                  analytics?.available
                    ? `${analytics.domain_unavailable_count ?? 0} domain outputs unavailable.`
                    : "Domain analytics state not materialized."
                }
              />
            </div>

            <div className="mt-5 grid gap-3 md:grid-cols-2">
              <div className="rounded-2xl border border-slate-200 bg-white p-4">
                <div className="text-[11px] font-semibold uppercase tracking-[0.15em] text-slate-400">
                  Materialization Control
                </div>
                <div className="mt-2 text-sm font-semibold text-slate-950">
                  {materialized
                    ? "Snapshot attached and readable"
                    : "Awaiting downstream snapshot"}
                </div>
                <div className="mt-1 text-xs leading-5 text-slate-500">
                  {state?.stale
                    ? "The current state is flagged stale and requires revalidation."
                    : state?.revalidation_required
                      ? "Revalidation is required before the state should be relied upon."
                      : "No additional browser-side state reconstruction is performed."}
                </div>
              </div>

              <div className="rounded-2xl border border-slate-200 bg-white p-4">
                <div className="text-[11px] font-semibold uppercase tracking-[0.15em] text-slate-400">
                  Evidence Inventory
                </div>
                <div className="mt-2 text-sm font-semibold text-slate-950">
                  {observedTypes.length || inventory.length
                    ? `${observedTypes.length || inventory.length} evidence classes exposed`
                    : "No class inventory exposed"}
                </div>
                <div className="mt-1 text-xs leading-5 text-slate-500">
                  The detailed evidence matrix below resolves availability,
                  contribution and downstream processing.
                </div>
              </div>
            </div>

            {!materialized ? (
              <div className="mt-5 rounded-2xl border border-amber-200 bg-amber-50 p-4 text-sm leading-6 text-amber-900">
                The canonical claim is available in Plane A, but downstream
                institutional state is not yet attached to this claim version.
                {state?.limitations?.length ? (
                  <div className="mt-2 text-xs text-amber-800">
                    {state.limitations.map(displayValue).join(" ")}
                  </div>
                ) : null}
              </div>
            ) : null}
          </div>
        </section>
      </div>
    </div>
  );
}

function SummaryMetric({
  label,
  value,
  detail,
}: {
  label: string;
  value: string;
  detail: string;
}) {
  return (
    <div className="rounded-2xl border border-slate-200 bg-slate-50 p-4">
      <div className="text-[11px] font-semibold uppercase tracking-[0.14em] text-slate-400">
        {label}
      </div>
      <div className="mt-2 break-words text-base font-semibold leading-6 text-slate-950">
        {displayValue(value)}
      </div>
      <div className="mt-1 text-xs leading-5 text-slate-500">
        {detail}
      </div>
    </div>
  );
}

function PlaneASection({
  definition,
  claim,
  profile,
  evidence,
  evidenceCapabilities,
  state,
  performance,
}: {
  definition: UCSClaimDefinition;
  claim: UCSClaimResponse["claim"];
  profile?: Profile;
  evidence: UCSClaimResponse["state"]["evidence"] | undefined;
  evidenceCapabilities: EvidenceCapabilityRecord[];
  state: UCSClaimResponse["state"] | null;
  performance: UCSClaimResponse["state"]["performance"] | undefined;
}) {
  return (
    <>
      <Chapter number="1" title="Claim Identity">
        <Panel
          title="Canonical Claim Identity"
          description="The institutional identity of the claim, including lineage and issuer/audit identity where present."
        >
          <DefinitionGrid
            entries={[
              ["Claim ID", formatValue(definition.identity.claim_id)],
              ["Name", definition.name],
              ["Type", displayValue(definition.claim_type)],
              ["Domain", displayValue(definition.claim_type)],
              ["Classification / Layer", displayValue(definition.layer)],
              ["Primary Pillar", String(definition.pillar_number)],
              ["Workspace", String(definition.identity.workspace_id)],
              ["Version", String(definition.identity.version_number)],
              [
                "Version Relationship",
                displayValue(definition.identity.version_relationship),
              ],
              [
                "Root Claim",
                formatValue(definition.identity.root_claim_id),
              ],
              [
                "Parent Claim",
                formatValue(definition.identity.parent_claim_id),
              ],
              ["Lifecycle", displayValue(definition.lifecycle.lifecycle)],
              ["Visibility", displayValue(definition.lifecycle.visibility)],
              ["Mutable", definition.lifecycle.mutable ? "Yes" : "No"],
              ["Terminal", definition.lifecycle.terminal ? "Yes" : "No"],
              ["Claim Hash", displayValue(definition.lineage.claim_hash ?? "Not exposed")],
              [
                "Recomputed Claim Hash",
                recomputedClaimHash(claim, definition),
              ],
              ["Issuer / Created By", definition.created_by ?? "Not exposed"],
              ["Created At", formatDateTime(definition.created_at)],
            ]}
          />
        </Panel>
      </Chapter>

      <Chapter number="2" title="Institutional Purpose">
        <Panel
          title="Institutional Purpose and Decision Context"
          description="The claim is an institutional question with an explicit decision context and intended consumers. TTL does not own the downstream decision."
        >
          <div className="grid gap-5 lg:grid-cols-2">
            <DefinitionBlock
              label="Institutional Question"
              value={definition.institutional_question}
            />
            <DefinitionBlock
              label="Purpose"
              value={definition.purpose}
            />
            <DefinitionBlock
              label="Business Context"
              value={definition.business_context ?? "Not defined"}
            />
            <DefinitionBlock
              label="Decision Supported"
              value={definition.decision_context ?? "Not defined"}
            />
            <DefinitionBlock
              label="Methodology Notes"
              value={definition.methodology_notes ?? "Not defined"}
            />
            <DefinitionBlock
              label="Intended Consumers"
              value={joinValues(definition.consumers?.intended_consumers)}
            />
          </div>
        </Panel>
      </Chapter>

      <Chapter number="3" title="Pillar / Layer Mapping">
        <Panel
          title="Trust Pillar and Composition"
          description="The canonical pillar definition, trust layer, representative outcomes, evidence ownership and downstream consumers."
        >
          <div className="grid gap-6 lg:grid-cols-2">
            <div className="space-y-5">
              <DefinitionGrid
                entries={[
                  [
                    "Pillar",
                    profile
                      ? `${profile.pillarNumber} · ${profile.label}`
                      : String(definition.pillar_number),
                  ],
                  [
                    "Trust Layer",
                    definition.layer,
                  ],
                  [
                    "Pillar Question",
                    profile?.institutionalQuestion ??
                      definition.institutional_question,
                  ],
                  [
                    "Pillar Purpose",
                    profile?.purpose ?? definition.purpose,
                  ],
                  [
                    "Primary Evidence Owners",
                    joinValues(profile?.primaryEvidenceOwners),
                  ],
                ]}
              />
            </div>

            <div className="space-y-5">
              <TagList
                title="Representative Outputs"
                values={profile?.representativeOutputs ?? []}
              />
              <TagList
                title="Downstream Consumers"
                values={
                  definition.consumers?.intended_consumers ??
                  profile?.downstreamConsumers ??
                  []
                }
              />
              <TagList
                title="Source Domains"
                values={definition.output_profile?.source_domains ?? []}
              />
            </div>
          </div>
        </Panel>
      </Chapter>

      <Chapter number="4" title="Evidence Requirement Profile">
        <Panel
          title="Claim Evidence Contract, Observation & Analytical Coverage"
          description="The claim definition specifies the evidence contract. The materialized state records what has actually been observed, what remains unavailable, what each evidence class establishes, which analytics it supports, and which downstream domains consume the resulting outputs."
        >
          <EvidenceRequirementTable
            requirements={definition.evidence_requirements?.requirements ?? []}
            inventory={readEvidenceInventory(evidence, evidenceCapabilities)}
          />

          <EvidenceContractSummary
            requirements={definition.evidence_requirements?.requirements ?? []}
            inventory={readEvidenceInventory(evidence, evidenceCapabilities)}
            capabilities={evidenceCapabilities}
          />

          <div className="mt-5 grid gap-4 md:grid-cols-2 xl:grid-cols-4">
            <Metric
              label="Minimum Sufficiency"
              value={displayValue(
                definition.evidence_requirements?.minimum_sufficiency ?? "Not available",
              )}
            />
            <Metric
              label="Verification Depth"
              value={displayValue(
                definition.evidence_requirements?.verification_depth ?? "Not available",
              )}
            />
            <Metric
              label="Methodology Version"
              value={displayValue(
                definition.evidence_requirements?.methodology_version ?? "Not available",
              )}
            />
            <Metric
              label="Revalidation Required"
              value={
                definition.evidence_requirements?.revalidation_required
                  ? "YES"
                  : "NO"
              }
            />
          </div>

          <div className="mt-7">
            <div className="mb-3 flex flex-wrap items-end justify-between gap-3">
              <div>
                <h3 className="text-sm font-semibold text-slate-950">
                  Evidence Processing & Analytical Contribution
                </h3>
                <p className="mt-1 text-xs leading-5 text-slate-500">
                  A claim may remain sufficient even when some supporting evidence
                  is unavailable. Missing evidence limits the specific analytics
                  that depend on it; it is not silently converted into zero.
                </p>
              </div>
              <Badge
                value={`${evidenceCapabilities.length} CAPABILITY RECORDS`}
                tone={evidenceCapabilities.length ? "info" : "warning"}
              />
            </div>

            {evidenceCapabilities.length ? (
              <EvidenceCapabilityTable capabilities={evidenceCapabilities} />
            ) : (
              <UnavailableNotice
                title="Evidence processing map not materialized"
                detail="The claim definition is available, but the current canonical snapshot does not yet expose the evidence processing projection."
              />
            )}

            <div className="mt-6">
              <div className="mb-3 flex flex-wrap items-end justify-between gap-3">
                <div>
                  <h3 className="text-sm font-semibold text-slate-950">
                    Observed Evidence Inventory
                  </h3>
                  <p className="mt-1 text-xs leading-5 text-slate-500">
                    Registry-backed evidence classes currently exposed to this claim.
                    Per-class counts are shown only when supplied by the materialized
                    snapshot or capability projection.
                  </p>
                </div>
                <Badge
                  value={`${readEvidenceInventory(evidence, evidenceCapabilities).filter((item) => item.observed).length} OBSERVED CLASSES`}
                  tone="success"
                />
              </div>
              <EvidenceInventoryTable
                rows={readEvidenceInventory(evidence, evidenceCapabilities)}
              />
            </div>
          </div>
        </Panel>
      </Chapter>

      <Chapter number="5" title="Authority Model">
        <Panel
          title="Authority and Source Basis"
          description="Authority is claim-specific. The model distinguishes required and preferred classes, source basis, independence, effective period and limitations."
        >
          <div className="grid gap-5 lg:grid-cols-2">
            <DefinitionGrid
              entries={[
                [
                  "Required Authority Classes",
                  joinValues(
                    definition.authority_model?.required_authority_classes,
                  ),
                ],
                [
                  "Preferred Authority Classes",
                  joinValues(
                    definition.authority_model?.preferred_authority_classes,
                  ),
                ],
                [
                  "Required Authority Types",
                  joinValues(
                    definition.authority_model?.required_authority_types,
                  ),
                ],
                [
                  "Preferred Authority Types",
                  joinValues(
                    definition.authority_model?.preferred_authority_types,
                  ),
                ],
                [
                  "Independent Authority Required",
                  definition.authority_model?.independent_authority_required
                    ? "Yes"
                    : "No",
                ],
                [
                  "Effective Period",
                  `${formatDateTime(definition.authority_model?.effective_period_start)} → ${formatDateTime(definition.authority_model?.effective_period_end)}`,
                ],
                ["Jurisdiction", definition.authority_model?.jurisdiction ?? "Not available"],
                ["Contract", definition.authority_model?.contract_id ?? "Not available"],
                ["Scope", definition.authority_model?.scope ?? "Not available"],
                ["Status", definition.authority_model?.status ?? "Not available"],
              ]}
            />

            <div>
              <h3 className="text-sm font-semibold text-slate-900">
                Authority Bases
              </h3>
              <div className="mt-3 space-y-3">
                {(definition.authority_model?.authority_bases ?? []).length ? (
                  definition.authority_model?.authority_bases.map(
                    (basis, index) => (
                      <div
                        key={`${basis.source_id ?? basis.source_name ?? "authority"}-${index}`}
                        className="rounded-2xl border border-slate-200 bg-slate-50 p-4"
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <div className="font-semibold text-slate-900">
                            {basis.authority_type}
                          </div>
                          <Badge
                            value={
                              basis.independent
                                ? "INDEPENDENT"
                                : "NOT INDEPENDENT"
                            }
                            tone={basis.independent ? "success" : "neutral"}
                          />
                        </div>
                        <div className="mt-3 grid gap-3 md:grid-cols-2">
                          <DefinitionItem label="Source" value={basis.source_name ?? basis.source_id ?? "Not available"} />
                          <DefinitionItem label="Basis" value={basis.basis ?? "Not available"} />
                          <DefinitionItem label="Contract" value={basis.contract_id ?? "Not available"} />
                          <DefinitionItem label="Jurisdiction" value={basis.jurisdiction ?? "Not available"} />
                          <DefinitionItem
                            label="Effective"
                            value={`${formatDateTime(basis.effective_from)} → ${formatDateTime(basis.effective_to)}`}
                          />
                          <DefinitionItem
                            label="Weight"
                            value={String(basis.authority_weight)}
                          />
                        </div>
                        <DefinitionBlock
                          label="Scope"
                          value={basis.scope_description ?? "Not available"}
                        />
                        <DefinitionBlock
                          label="Limitations"
                          value={joinValues(basis.limitations)}
                        />
                      </div>
                    ),
                  )
                ) : (
                  <UnavailableNotice
                    title="No authority basis recorded"
                    detail="The canonical authority model exists, but no source-specific authority basis has been attached."
                  />
                )}
              </div>
            </div>
          </div>

          <DefinitionBlock
            label="Authority Limitations"
            value={joinValues(definition.authority_model?.limitations)}
          />
          <DefinitionBlock
            label="Authority Notes"
            value={definition.authority_model?.authority_notes ?? "Not available"}
          />
        </Panel>
      </Chapter>

      <Chapter number="6" title="Evidence Scope">
        <Panel
          title="Evidence Universe and Temporal Boundary"
          description="The scope defines the universe from which evidence may establish the claim. The temporal boundary is part of the evidence contract, not merely a page filter."
        >
          {state?.observed_scope ? (
            <ObservedScopeSummary
              observed={state.observed_scope}
              declared={definition.scope}
            />
          ) : null}

          <div className="mt-5 grid gap-5 lg:grid-cols-2">
            <div className="rounded-2xl border border-slate-200 bg-white p-4">
              <div className="flex items-end justify-between gap-3">
                <div>
                  <h3 className="text-sm font-semibold text-slate-900">
                    Declared Scope
                  </h3>
                  <p className="mt-1 text-xs leading-5 text-slate-500">
                    Canonical evidence contract and declared universe.
                  </p>
                </div>
                <Badge value="CANONICAL" tone="info" />
              </div>

              <div className="mt-3 max-h-[520px] overflow-y-auto pr-2">
                <DefinitionGrid
                  entries={[
                    ["Observation Start", formatDateTime(definition.scope?.period_start)],
                    ["Observation End", formatDateTime(definition.scope?.period_end)],
                    ["Resolution Status", definition.scope?.resolution_status ?? "Not available"],
                    [
                      "Aggregation Level",
                      definition.scope?.aggregation_level ?? "Not available",
                    ],
                    ["Temporal Window", scopePeriod(definition.scope)],
                    ["Entity IDs", joinValues(definition.scope?.entity_ids)],
                    ["Account IDs", joinValues(definition.scope?.account_ids)],
                    ["Members", joinValues(definition.scope?.member_ids)],
                    ["Asset Classes", joinValues(definition.scope?.asset_classes)],
                    ["Symbols", joinValues(definition.scope?.symbols)],
                    ["Strategies", joinValues(definition.scope?.strategies)],
                    ["Currencies", joinValues(definition.scope?.currencies)],
                    ["Jurisdictions", joinValues(definition.scope?.jurisdictions)],
                    ["Source IDs", joinValues(definition.scope?.source_ids)],
                  ]}
                />
              </div>
            </div>

            <div className="rounded-2xl border border-slate-200 bg-white p-4">
              <div className="flex items-end justify-between gap-3">
                <div>
                  <h3 className="text-sm font-semibold text-slate-900">
                    Declared Scope Boundaries
                  </h3>
                  <p className="mt-1 text-xs leading-5 text-slate-500">
                    Additional inclusion and exclusion constraints.
                  </p>
                </div>
                <Badge
                  value={
                    definition.scope?.boundaries?.length
                      ? `${definition.scope.boundaries.length} BOUNDARIES`
                      : "NONE"
                  }
                  tone={definition.scope?.boundaries?.length ? "info" : "warning"}
                />
              </div>

              <div className="mt-3 max-h-[520px] space-y-3 overflow-y-auto pr-2">
                {definition.scope?.boundaries?.length ? (
                  definition.scope.boundaries.map((boundary, index) => (
                    <div
                      key={`${boundary.boundary_type}-${index}`}
                      className="rounded-2xl border border-slate-200 bg-slate-50 p-4"
                    >
                      <div className="flex flex-wrap justify-between gap-2">
                        <div className="font-semibold text-slate-900">
                          {displayValue(boundary.boundary_type)}
                        </div>

                        <Badge
                          value={`${displayValue(boundary.mode)}${
                            boundary.required ? " · REQUIRED" : ""
                          }`}
                          tone={boundary.mode === "EXCLUDE" ? "warning" : "info"}
                        />
                      </div>

                      <div className="mt-2 text-sm text-slate-700">
                        {joinValues(boundary.values)}
                      </div>

                      <div className="mt-2 text-xs text-slate-500">
                        Source: {boundary.source ?? "Not specified"}
                      </div>

                      {boundary.notes ? (
                        <div className="mt-2 text-xs leading-5 text-slate-600">
                          {boundary.notes}
                        </div>
                      ) : null}
                    </div>
                  ))
                ) : (
                  <UnavailableNotice
                    title="No explicit boundary records"
                    detail="The canonical scope object does not currently carry additional boundary rows."
                  />
                )}
              </div>
            </div>
          </div>

          <DefinitionBlock
            label="Scope Notes"
            value={definition.scope?.scope_notes ?? "Not available"}
          />
        </Panel>
      </Chapter>

      <Chapter number="7" title="Verification Method">
        <Panel
          title="Canonical Verification Method"
          description="The verification method is part of the claim definition. The default method is TVS; claim-specific rules and reconciliations remain explicit."
        >
          <DefinitionGrid
            entries={[
              ["Engine", displayValue(definition.verification_method?.engine ?? "Not available")],
              ["Version", displayValue(definition.verification_method?.version ?? "Not available")],
              [
                "Representation / Reality Test",
                definition.verification_method?.representation_reality_test
                  ? "Required"
                  : "Not required",
              ],
              [
                "Required Reconciliations",
                joinValues(
                  definition.verification_method?.required_reconciliations,
                ),
              ],
            ]}
          />
          <TagList
            title="Verification Rules"
            values={definition.verification_method?.rules ?? []}
          />
          <DefinitionBlock
            label="Verification Notes"
            value={definition.verification_method?.notes ?? "Not available"}
          />
        </Panel>
      </Chapter>

      <Chapter number="8" title="Sufficiency Rules">
        <Panel
          title="Establishment Contract"
          description="The claim becomes responsibly established only under the conditions defined here."
        >
          <DefinitionGrid
            entries={[
              [
                "Minimum Required Evidence Items",
                String(
                  definition.sufficiency_rules?.minimum_required_items ?? "Not available",
                ),
              ],
              [
                "Minimum Coverage Ratio",
                formatRatio(
                  definition.sufficiency_rules?.minimum_required_coverage_ratio,
                ),
              ],
              [
                "Minimum Independent Sources",
                String(
                  definition.sufficiency_rules?.minimum_independent_sources ?? "Not available",
                ),
              ],
              [
                "Authority Required",
                definition.sufficiency_rules?.require_authority ? "Yes" : "No",
              ],
              [
                "Reconciliation Required",
                definition.sufficiency_rules?.require_reconciliation ? "Yes" : "No",
              ],
              [
                "Partial Allowed",
                definition.sufficiency_rules?.allow_partial ? "Yes" : "No",
              ],
              [
                "Conditional Allowed",
                definition.sufficiency_rules?.allow_conditional ? "Yes" : "No",
              ],
              [
                "Block on Conflict",
                definition.sufficiency_rules?.block_on_conflict ? "Yes" : "No",
              ],
              [
                "Block on Unknown",
                definition.sufficiency_rules?.block_on_unknown ? "Yes" : "No",
              ],
              [
                "Block on Unobservable Required",
                definition.sufficiency_rules?.block_on_unobservable_required
                  ? "Yes"
                  : "No",
              ],
              [
                "Block on Stale Required",
                definition.sufficiency_rules?.block_on_stale_required ? "Yes" : "No",
              ],
              [
                "Required Outcome",
                definition.sufficiency_rules?.required_outcome ?? "Not available",
              ],
            ]}
          />
        </Panel>
      </Chapter>

      <Chapter number="9" title="Materiality Context">
        <Panel
          title="Claim-Specific Materiality"
          description="Materiality is contextual. The canonical policy avoids a universal hard-coded threshold and instead describes what would change decision posture."
        >
          <div className="grid gap-5 lg:grid-cols-2">
            <DefinitionGrid
              entries={[
                [
                  "Default Materiality Level",
                  definition.materiality_context?.default_level ?? "Not available",
                ],
                [
                  "Threshold Policy",
                  definition.materiality_context?.threshold_policy ?? "Not available",
                ],
              ]}
            />
            <TagList
              title="Materiality Basis"
              values={definition.materiality_context?.materiality_basis ?? []}
            />
          </div>
          <TagList
            title="Decision Impact Dimensions"
            values={
              definition.materiality_context?.decision_impact_dimensions ?? []
            }
          />
          <TagList
            title="Material Findings"
            values={definition.materiality_context?.material_findings ?? []}
          />
          <DefinitionBlock
            label="Materiality Notes"
            value={definition.materiality_context?.notes ?? "Not available"}
          />
        </Panel>
      </Chapter>

      <Chapter number="10" title="Freshness / Revalidation">
        <Panel
          title="Freshness and Revalidation Policy"
          description="The freshness contract defines how quickly evidence can become stale, what changes trigger review, and what must be revalidated."
        >
          <DefinitionGrid
            entries={[
              [
                "Expected Freshness",
                formatDuration(
                  definition.freshness_revalidation?.expected_freshness_seconds,
                ),
              ],
              [
                "Evidence Age Limit",
                formatDuration(
                  definition.freshness_revalidation?.evidence_age_limit_seconds,
                ),
              ],
              [
                "Change Sensitive",
                definition.freshness_revalidation?.change_sensitive
                  ? "Yes"
                  : "No",
              ],
              [
                "Adaptive Monitoring",
                definition.freshness_revalidation?.adaptive_monitoring
                  ? "Yes"
                  : "No",
              ],
              [
                "Stale Outcome",
                definition.freshness_revalidation?.stale_outcome ?? "Not available",
              ],
            ]}
          />
          <TagList
            title="Event Triggers"
            values={definition.freshness_revalidation?.event_triggers ?? []}
          />
          <TagList
            title="Review Conditions"
            values={definition.freshness_revalidation?.review_conditions ?? []}
          />
          <TagList
            title="Revalidation Scope"
            values={
              definition.freshness_revalidation?.revalidation_scope ?? []
            }
          />
        </Panel>
      </Chapter>

      <Chapter number="11" title="Decision Context">
        <Panel
          title="Institutional Decision Context"
          description="TTL defines the evidence and verification context that supports a decision. The actual decision remains with the authorized decision authority."
        >
          <DefinitionBlock
            label="Decision Supported"
            value={definition.decision_context ?? "Not defined"}
          />
          <div className="mt-5 rounded-2xl border border-blue-200 bg-blue-50 p-4 text-sm leading-6 text-blue-900">
            Decision ownership remains outside TTL. This field specifies the institutional decision that this claim is designed to inform; it does not imply that TTL makes the decision.
          </div>
        </Panel>
      </Chapter>

      <Chapter number="12" title="Consumers / Reliance">
        <Panel
          title="Authorized Consumers and Reliance"
          description="Portability and reliance are constrained by the claim's disclosure and reliance context."
        >
          <DefinitionGrid
            entries={[
              [
                "Disclosure Class",
                definition.consumers?.disclosure_class ?? "Not available",
              ],
              [
                "Reliance Class",
                definition.consumers?.reliance_class ?? "Not available",
              ],
              [
                "Portability",
                definition.consumers?.portability ?? "Not available",
              ],
            ]}
          />
          <TagList
            title="Intended Consumers"
            values={definition.consumers?.intended_consumers ?? []}
          />
          <TagList
            title="Reliance Limitations"
            values={definition.consumers?.reliance_limitations ?? []}
          />
        </Panel>
      </Chapter>
    </>
  );
}

function PlaneBSection({
  state,
  materialized,
  evidence,
  performance,
  verification,
  composition,
  definition,
  workspaceId,
  claimId,
  claimType,
  versionNumber,
}: {
  state: UCSClaimResponse["state"] | null;
  materialized: boolean;
  evidence: UCSClaimResponse["state"]["evidence"] | undefined;
  performance: UCSClaimResponse["state"]["performance"] | undefined;
  verification: UCSClaimResponse["state"]["verification"] | undefined;
  composition: UCSClaimResponse["composition"] | null;
  definition: UCSClaimDefinition;
  workspaceId: number;
  claimId: number | null;
  claimType: UCSClaimType;
  versionNumber: number;
}) {
  const evidenceCapabilities = readCapabilityRecords(evidence);
  const findings = readRecord(state?.findings);
  const governance = readRecord(state?.governance_state);
  const trustIntelligence = readRecord(state?.trust_intelligence);
  const relationships = readRecord(state?.relationships);
  const publicTrust = readRecord(state?.public_trust);
  const history = readRecord(state?.governance_history);

  const planeBNotice = !materialized ? (
    <UnavailableNotice
      title="Plane B not yet materialized"
      detail="No downstream state is shown as fact until the canonical snapshot exists. This section is intentionally gated rather than inferred."
    />
  ) : null;

  return (
    <>
      <section className="rounded-3xl border border-slate-300 bg-slate-950 p-7 text-white shadow-sm">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div>
            <div className="text-xs font-semibold uppercase tracking-[0.2em] text-slate-400">
              Plane B · Materialized Institutional State
            </div>
            <h2 className="mt-2 text-2xl font-semibold">
              Downstream evidence and governance state
            </h2>
          </div>
          <Badge
            value={materialized ? "SNAPSHOT ATTACHED" : "SNAPSHOT PENDING"}
            tone={materialized ? "success" : "warning"}
          />
        </div>
        <p className="mt-3 max-w-4xl text-sm leading-7 text-slate-300">
          The sections below consume already-materialized state from the canonical snapshot. The browser does not calculate Evidence Registry, TPS, TVS, Trust Intelligence or governance truth.
        </p>
      </section>

      <Chapter number="A" title="Evidence Provenance · Evidence Registry">
        <Panel
          title="Actual Evidence Provenance"
          description="Evidence Registry-owned source records, synchronization context, coverage, quality, missing evidence and confidence."
        >
          {planeBNotice}
          {materialized && evidence ? (
            <>
              <DefinitionGrid
                entries={[
                  ["Source Count", formatValue(evidence.source_count)],
                  ["Evidence Count", formatValue(evidence.evidence_count)],
                  [
                    "Evidence Type Count",
                    formatValue(evidence.evidence_type_count),
                  ],
                  ["Coverage", formatRatio(evidence.coverage_ratio)],
                  ["Evidence Quality", evidence.evidence_quality ?? "Not available"],
                  ["Primary Tier", evidence.primary_tier ?? "Not available"],
                  ["Freshness", evidence.freshness_status ?? "Not available"],
                  [
                    "Reconciliation",
                    evidence.reconciliation_status ?? "Not available",
                  ],
                  [
                    "Registry Snapshot",
                    evidence.registry_snapshot_id ?? "Not available",
                  ],
                  ["Generated At", formatDateTime(evidence.generated_at)],
                ]}
              />
              <TagList
                title="Missing Required Evidence"
                values={evidence.missing_required ?? []}
              />
              <TagList
                title="Conflicts"
                values={evidence.conflicts ?? []}
              />
            </>
          ) : null}
        </Panel>
      </Chapter>

      <Chapter number="B" title="Evidence State · Materialization">
        <Panel
          title="Observed Evidence State"
          description="The actual evidence state is separate from the definition of what evidence is required."
        >
          {planeBNotice}
          {materialized && evidence ? (
            <EvidenceStateMatrix evidence={evidence} />
          ) : null}
        </Panel>
      </Chapter>

      <Chapter number="C" title="Verification · TVS">
        <Panel
          title="Actual Verification State"
          description="TVS-owned claim-specific verification output. The Internal Claim View consumes the result without recalculating it."
        >
          {planeBNotice}
          {materialized && verification ? (
            <>
              <DefinitionGrid
                entries={[
                  ["Available", verification.available ? "Yes" : "No"],
                  ["Version", verification.version ?? "Not available"],
                  [
                    "Verification State",
                    verification.verification_state ??
                      (verification as typeof verification & { state?: string | null }).state ??
                      "Not available",
                  ],
                  [
                    "Verification Band",
                    verification.verification_band ??
                      (verification as typeof verification & { band?: string | null }).band ??
                      "Not available",
                  ],
                  [
                    "Verification Score",
                    formatValue(
                      verification.verification_score ??
                        (verification as typeof verification & { score?: number | null }).score,
                    ),
                  ],
                  ["Certificate", verification.certificate_id ?? "Not available"],
                  ["Generated At", formatDateTime(verification.generated_at)],
                ]}
              />
              <MetricGrid
                values={[
                  ["Evidence", verification.evidence_score],
                  ["Integrity", verification.integrity_score],
                  ["Governance", verification.governance_score],
                  ["Transparency", verification.transparency_score],
                  ["Stability", verification.stability_score],
                  ["Network", verification.network_score],
                  ["Review", verification.review_score],
                  ["Dispute", verification.dispute_score],
                ]}
              />
            </>
          ) : null}
        </Panel>
      </Chapter>

      <Chapter number="D" title="Claim Findings">
        <Panel
          title="Institutional Findings"
          description="Findings are only shown when they have been materialized by the canonical claim-state pipeline."
        >
          {planeBNotice}
          {materialized ? (
            <MaterializedRecordSection
              title="Claim Findings"
              value={
                findings
              }
            />
          ) : null}
        </Panel>
      </Chapter>

      <Chapter number="E" title="Trust Intelligence">
        <Panel
          title="Trust Contribution State"
          description="Trust Intelligence remains a downstream owned domain and is never reconstructed from claim-page fields."
        >
          {planeBNotice}
          {materialized ? (
            <MaterializedRecordSection
              title="Trust Intelligence"
              value={trustIntelligence}
            />
          ) : null}
        </Panel>
      </Chapter>

      <Chapter number="F" title="Analytics">
        <Panel
          title="TPS-Backed Analytics"
          description="Analytics are rendered only when the claim's canonical composition consumes TPS and the corresponding state is materialized."
        >
          {planeBNotice}
          {materialized ? (
            <>
              <DefinitionGrid
                entries={[
                  ["Available", performance?.available ? "Yes" : "No"],
                  ["Version", performance?.version ?? "Not available"],
                  ["Trade Count", formatValue(performance?.trade_count)],
                  ["Net Profit", formatValue(performance?.net_profit)],
                  ["Gross Profit", formatValue(performance?.gross_profit)],
                  ["Gross Loss", formatValue(performance?.gross_loss)],
                  ["Profit Factor", formatValue(performance?.profit_factor)],
                  ["Expectancy", formatValue(performance?.expectancy)],
                  [
                    "Max Drawdown",
                    performance?.max_drawdown != null
                      ? `${formatValue(performance.max_drawdown)} · absolute`
                      : "Not available",
                  ],
                  ["Volatility", formatRiskMetric(performance?.volatility)],
                  ["Sharpe", formatRiskMetric(performance?.sharpe)],
                  ["Sortino", formatRiskMetric(performance?.sortino)],
                  [
                    "Max Drawdown Basis",
                    performance?.max_drawdown != null
                      ? "Absolute peak-to-trough"
                      : "Not available",
                  ],
                  ["Performance Band", performance?.performance_band ?? "Not available"],
                ]}
              />
              {!performance?.available ? (
                <UnavailableNotice
                  title="TPS not available for this claim"
                  detail="The canonical composition may still describe TPS-backed analytics, but no materialized performance state is present for this version."
                />
              ) : null}
              <div className="mt-5 rounded-2xl border border-slate-200 bg-slate-50 p-4">
                <div className="text-xs font-semibold uppercase tracking-[0.14em] text-slate-400">
                  Analytical basis
                </div>
                <div className="mt-2 text-sm leading-6 text-slate-700">
                  TPS-owned analytics are displayed as materialized state. Risk-adjusted
                  statistics remain unavailable when the claim does not provide a
                  sufficiently ordered return series.
                </div>
              </div>
            </>
          ) : null}
          <div className="mt-5 rounded-2xl border border-slate-200 bg-slate-50 p-4 text-sm text-slate-700">
            Canonical chapters:{' '}
            {composition?.chapters?.length
              ? composition.chapters.map(displayValue).join(" · ")
              : "Not available"}
          </div>
        </Panel>
      </Chapter>

      <Chapter number="G" title="Governance">
        <Panel
          title="Lifecycle, Version, Lineage and Publication"
          description="Governance facts are claim-owned; additional governance state is shown only when materialized."
        >
          <DefinitionGrid
            entries={[
              ["Lifecycle", displayValue(definition.lifecycle.lifecycle)],
              ["Visibility", displayValue(definition.lifecycle.visibility)],
              ["Mutable", definition.lifecycle.mutable ? "Yes" : "No"],
              ["Terminal", definition.lifecycle.terminal ? "Yes" : "No"],
              ["Version", String(definition.identity.version_number)],
              ["Root Claim", formatValue(definition.identity.root_claim_id)],
              ["Parent Claim", formatValue(definition.identity.parent_claim_id)],
              ["Created By", definition.created_by ?? "Not available"],
              ["Verified By", definition.verified_by ?? "Not available"],
              ["Published By", definition.published_by ?? "Not available"],
              ["Locked By", definition.locked_by ?? "Not available"],
              ["Verified At", formatDateTime(definition.verified_at)],
              ["Published At", formatDateTime(definition.published_at)],
              ["Locked At", formatDateTime(definition.locked_at)],
            ]}
          />

          {!materialized ? planeBNotice : null}
          {materialized ? (
            <MaterializedRecordSection
              title="Materialized Governance Metadata"
              value={governance}
            />
          ) : null}
        </Panel>
      </Chapter>

      <Chapter number="H" title="Relationships">
        <Panel
          title="Claim Relationships and Downstream Dependencies"
          description="Relationships connect this claim to consumers, supporting claims, verification, capital assessment and other governed surfaces when such relationships are materialized."
        >
          <TagList
            title="Declared Consumers"
            values={definition.consumers?.intended_consumers ?? []}
          />
          <TagList
            title="Primary Outputs"
            values={definition.output_profile?.primary_outputs ?? []}
          />
          <TagList
            title="Source Domains"
            values={definition.output_profile?.source_domains ?? []}
          />
          {!materialized ? planeBNotice : null}
          {materialized ? (
            <MaterializedRecordSection
              title="Materialized Relationships"
              value={relationships}
            />
          ) : null}
        </Panel>
      </Chapter>

      <Chapter number="I" title="Public Trust">
        <Panel
          title="Public Trust Posture"
          description="Public exposure remains governed by lifecycle, visibility, disclosure class, reliance class and materialized public-trust state."
        >
          <DefinitionGrid
            entries={[
              ["Visibility", displayValue(definition.lifecycle.visibility)],
              [
                "Disclosure Class",
                definition.consumers?.disclosure_class ?? "Not available",
              ],
              [
                "Reliance Class",
                definition.consumers?.reliance_class ?? "Not available",
              ],
              [
                "Portability",
                definition.consumers?.portability ?? "Not available",
              ],
            ]}
          />
          {!materialized ? planeBNotice : null}
          {materialized ? (
            <MaterializedRecordSection
              title="Materialized Public Trust"
              value={publicTrust}
            />
          ) : null}
        </Panel>
      </Chapter>

      <Chapter number="J" title="Governance History">
        <Panel
          title="Audit Timeline, Reviews, Challenges and Approvals"
          description="This chapter never fabricates history. Only materialized governance-history records are rendered."
        >
          {!materialized ? planeBNotice : null}
          {materialized ? (
            <MaterializedRecordSection
              title="Governance History"
              value={history}
            />
          ) : null}
        </Panel>
      </Chapter>

      <Panel
        title="Canonical UCS Composition"
        description="The page/report composition is defined by UCS and identifies which domain owns each information field."
      >
        <ChapterAvailability
          chapterNames={(composition?.chapters ?? []).map(displayValue)}
        />
        <div className="mt-5 grid gap-4 lg:grid-cols-2">
          <DefinitionGrid
            entries={[
              ["Composition Title", composition?.title ?? "Not available"],
              ["Composition Purpose", composition?.purpose ?? "Not available"],
              [
                "Primary Outputs",
                joinValues(composition?.primary_outputs),
              ],
              [
                "Primary Consumers",
                joinValues(composition?.primary_consumers),
              ],
              [
                "Source Domains",
                joinValues(composition?.source_domains),
              ],
            ]}
          />
          <MaterializationMetadata
            state={state}
            workspaceId={workspaceId}
            claimId={claimId}
            claimType={claimType}
            versionNumber={versionNumber}
          />
        </div>
      </Panel>

      <InternalNavigation
        workspaceId={workspaceId}
        claimId={claimId}
        claimType={claimType}
        versionNumber={versionNumber}
      />
    </>
  );
}

function EvidenceRequirementTable({
  requirements,
  inventory,
}: {
  requirements: NonNullable<
    UCSClaimDefinition["evidence_requirements"]
  >["requirements"];
  inventory: EvidenceInventoryRow[];
}) {
  if (!requirements.length) {
    return (
      <UnavailableNotice
        title="No evidence requirements exposed"
        detail="The claim definition does not currently expose a populated evidence requirement profile."
      />
    );
  }

  const inventoryByType = new Map(
    inventory.map((item) => [
      canonicalEvidenceType(item.evidence_type),
      item,
    ]),
  );

  return (
    <div className="overflow-x-auto rounded-2xl border border-slate-200">
      <table className="min-w-[1560px] w-full text-left text-sm">
        <thead className="bg-slate-50">
          <tr className="border-b border-slate-200">
            {[
              "Evidence Type",
              "Required Level",
              "Observed State",
              "Role",
              "Origin",
              "Source Engines",
              "Authority",
              "Independent Sources",
              "Coverage",
              "Freshness",
              "Reconciliation",
              "Notes",
            ].map((heading) => (
              <th
                key={heading}
                className="px-4 py-3 text-[11px] font-semibold uppercase tracking-[0.12em] text-slate-500"
              >
                {heading}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {requirements.map((item) => {
            const observed = inventoryByType.get(
              canonicalEvidenceType(item.evidence_type),
            );

            return (
              <tr
                key={`${item.evidence_type}-${item.level}-${item.role}`}
                className="border-b border-slate-100 last:border-b-0 align-top"
              >
                <td className="px-4 py-4 font-semibold text-slate-950">
                  {displayValue(item.evidence_type)}
                </td>
                <td className="px-4 py-4">
                  <Badge
                    value={displayValue(item.level)}
                    tone={item.level === "REQUIRED" ? "danger" : "neutral"}
                  />
                </td>
                <td className="px-4 py-4">
                  {observed ? (
                    <div className="space-y-1">
                      <CapabilityStateBadge
                        value={observed.observed ? "OBSERVED" : observed.state}
                      />
                      <div className="text-xs text-slate-500">
                        {observed.count === null
                          ? "Count not supplied"
                          : `${observed.count.toLocaleString()} objects`}
                      </div>
                    </div>
                  ) : (
                    <Badge value="NOT OBSERVED" tone="neutral" />
                  )}
                </td>
                <td className="px-4 py-4 text-slate-700">
                  {displayValue(item.role)}
                </td>
                <td className="px-4 py-4 text-slate-700">
                  {displayValue(item.origin)}
                </td>
                <td className="px-4 py-4 text-slate-700">
                  {joinValues(item.source_engines)}
                </td>
                <td className="px-4 py-4 text-slate-700">
                  {displayValue(item.authority)}
                </td>
                <td className="px-4 py-4 text-slate-700">
                  {String(item.min_independent_sources)}
                </td>
                <td className="px-4 py-4 text-slate-700">
                  {item.coverage_required ? "Required" : "Not required"}
                </td>
                <td className="px-4 py-4 text-slate-700">
                  {item.freshness_required ? "Required" : "Not required"}
                </td>
                <td className="px-4 py-4 text-slate-700">
                  {item.reconciliation_required ? "Required" : "Not required"}
                </td>
                <td className="px-4 py-4 text-slate-600">
                  {displayValue(item.notes ?? "Not available")}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function EvidenceStateMatrix({
  evidence,
}: {
  evidence: NonNullable<UCSClaimResponse["state"]["evidence"]>;
}) {
  const capabilities = readCapabilityRecords(evidence);

  return (
    <div className="space-y-6">
      <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-4">
        <Metric
          label="Objects"
          value={formatValue(evidence.evidence_count)}
          detail="Canonical evidence objects."
        />
        <Metric
          label="Types"
          value={formatValue(evidence.evidence_type_count)}
          detail="Distinct evidence types."
        />
        <Metric
          label="Coverage"
          value={formatRatio(evidence.coverage_ratio)}
          detail="Materialized coverage ratio."
        />
        <Metric
          label="Quality"
          value={displayValue(evidence.evidence_quality ?? "Not available")}
          detail="Evidence quality state."
        />
        <Metric
          label="Primary Tier"
          value={displayValue(evidence.primary_tier ?? "Not available")}
          detail="Observed primary evidence tier."
        />
        <Metric
          label="Freshness"
          value={displayValue(evidence.freshness_status ?? "Not available")}
          detail="Materialized freshness state."
        />
        <Metric
          label="Reconciliation"
          value={displayValue(evidence.reconciliation_status ?? "Not available")}
          detail="Observed reconciliation state."
        />
        <Metric
          label="Sources"
          value={formatValue(evidence.source_count)}
          detail="Distinct source count."
        />
      </div>
      <div className="mt-6">
        <div className="mb-3">
          <div className="text-xs font-semibold uppercase tracking-[0.14em] text-slate-400">
            Materialized Evidence Inventory
          </div>
          <div className="mt-1 text-sm text-slate-600">
            Evidence classes actually exposed by the current claim snapshot.
          </div>
        </div>
        <EvidenceInventoryTable
          rows={readEvidenceInventory(evidence, capabilities)}
        />
      </div>
    </div>
  );
}

type EvidenceInventoryRow = {
  evidence_type: string;
  observed: boolean;
  count: number | null;
  state: string;
};

function canonicalEvidenceType(value: unknown): string {
  const normalized = String(value ?? "")
    .trim()
    .toUpperCase()
    .replace(/\s+/g, "_");

  const aliases: Record<string, string> = {
    EXECUTIONS: "EXECUTION",
    ORDERS: "ORDER",
    POSITIONS: "POSITION",
    TRADES: "TRADE",
    MARKET_DATAS: "MARKET_DATA",
    PERFORMANCE_METRIC: "PERFORMANCE_METRICS",
    PERFORMANCE: "PERFORMANCE_METRICS",
  };

  return aliases[normalized] ?? normalized;
}

function readEvidenceInventory(
  evidence: UCSClaimResponse["state"]["evidence"] | undefined,
  capabilities: EvidenceCapabilityRecord[] = [],
): EvidenceInventoryRow[] {
  const source = evidence as unknown as Record<string, unknown> | undefined;
  const rows = new Map<string, EvidenceInventoryRow>();

  const add = (
    type: unknown,
    count: unknown,
    state: unknown = "OBSERVED",
  ) => {
    const key = canonicalEvidenceType(type);

    if (!key) {
      return;
    }

    const numericCount =
      typeof count === "number" && Number.isFinite(count)
        ? count
        : typeof count === "string" && Number.isFinite(Number(count))
          ? Number(count)
          : null;

    const normalizedState =
      typeof state === "string" && state.trim()
        ? state.trim().toUpperCase()
        : numericCount !== null && numericCount > 0
          ? "OBSERVED"
          : "UNKNOWN";

    const previous = rows.get(key);

    rows.set(key, {
      evidence_type: key,
      observed:
        (previous?.observed ?? false) ||
        (numericCount !== null && numericCount > 0) ||
        ["OBSERVED", "COMPUTABLE", "PARTIAL"].includes(normalizedState),
      count:
        numericCount !== null
          ? numericCount
          : previous?.count ?? null,
      state:
        previous?.state && previous.state !== "UNKNOWN"
          ? previous.state
          : normalizedState,
    });
  };

  if (source) {
    for (const key of [
      "evidence_type_counts",
      "evidence_by_type_counts",
      "type_counts",
      "counts_by_type",
    ]) {
      const value = source[key];

      if (isRecord(value)) {
        Object.entries(value).forEach(([type, count]) =>
          add(type, count, "OBSERVED"),
        );
      }
    }

    const evidenceTypes = source["evidence_types"];

    if (Array.isArray(evidenceTypes)) {
      evidenceTypes.forEach((type) => add(type, null, "OBSERVED"));
    } else if (isRecord(evidenceTypes)) {
      Object.entries(evidenceTypes).forEach(([type, count]) =>
        add(type, count, "OBSERVED"),
      );
    }
  }

  for (const capability of capabilities) {
    add(
      capability.evidence_type,
      capability.observed_count > 0
        ? capability.observed_count
        : null,
      capability.state,
    );
  }

  return Array.from(rows.values()).sort((left, right) =>
    left.evidence_type.localeCompare(right.evidence_type),
  );
}

function EvidenceInventoryTable({
  rows,
}: {
  rows: EvidenceInventoryRow[];
}) {
  if (!rows.length) {
    return (
      <UnavailableNotice
        title="Evidence inventory not exposed"
        detail="The current materialized snapshot does not expose enough information to enumerate observed evidence classes."
      />
    );
  }

  return (
    <div className="overflow-x-auto rounded-2xl border border-slate-200">
      <table className="min-w-[720px] w-full text-left text-sm">
        <thead className="bg-slate-50">
          <tr className="border-b border-slate-200">
            {["Evidence Class", "Observed State", "Available Objects"].map(
              (heading) => (
                <th
                  key={heading}
                  className="px-4 py-3 text-[11px] font-semibold uppercase tracking-[0.12em] text-slate-500"
                >
                  {heading}
                </th>
              ),
            )}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr
              key={row.evidence_type}
              className="border-b border-slate-100 last:border-b-0"
            >
              <td className="px-4 py-4 font-semibold text-slate-950">
                {labelize(row.evidence_type)}
              </td>
              <td className="px-4 py-4">
                <CapabilityStateBadge value={row.observed ? "OBSERVED" : row.state} />
              </td>
              <td className="px-4 py-4 text-slate-700">
                {row.count === null
                  ? "Count not supplied"
                  : row.count.toLocaleString()}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function EvidenceCapabilityTable({
  capabilities,
}: {
  capabilities: EvidenceCapabilityRecord[];
}) {
  return (
    <div className="overflow-x-auto rounded-2xl border border-slate-200">
      <table className="min-w-[1180px] w-full text-left text-sm">
        <thead className="bg-slate-50">
          <tr className="border-b border-slate-200">
            {[
              "Evidence",
              "What It Establishes",
              "Derived / Processed Outputs",
              "Processing Domain",
              "Downstream Consumers",
            ].map((heading) => (
              <th
                key={heading}
                className="px-5 py-3 text-[11px] font-semibold uppercase tracking-[0.12em] text-slate-500"
              >
                {heading}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {capabilities.map((item) => (
            <tr
              key={item.evidence_type}
              className="border-b border-slate-100 last:border-b-0 align-top"
            >
              <td className="px-5 py-4 font-semibold text-slate-950">
                {displayValue(item.evidence_type)}
              </td>
              <td className="px-5 py-4 text-slate-700">
                <InlineTagList values={item.establishes} empty="Not specified" />
              </td>
              <td className="px-5 py-4 text-slate-700">
                <InlineTagList
                  values={item.derived_outputs}
                  empty="No derived outputs declared"
                />
              </td>
              <td className="px-5 py-4 text-slate-700">
                {displayValue(item.processing_domain || "Not specified")}
                {item.notes ? (
                  <div className="mt-2 text-xs leading-5 text-slate-500">
                    {item.notes}
                  </div>
                ) : null}
              </td>
              <td className="px-5 py-4 text-slate-700">
                <InlineTagList
                  values={item.downstream_domains}
                  empty="No downstream consumers declared"
                />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function ProcessedOutputValueCards({
  capabilities,
  performance,
}: {
  capabilities: EvidenceCapabilityRecord[];
  performance: UCSClaimResponse["state"]["performance"] | undefined;
}) {
  const groups = useMemo(() => {
    const seen = new Set<string>();

    const grouped = capabilities
      .map((capability) => {
        const outputs = capability.derived_outputs.filter((output) => {
          const key = output.trim();
          if (!key || seen.has(key)) {
            return false;
          }

          seen.add(key);
          return true;
        });

        return {
          evidenceType: capability.evidence_type,
          outputs,
        };
      })
      .filter((group) => group.outputs.length > 0);

    /*
     * Volatility, Sharpe and Sortino are TPS risk statistics.
     * They are displayed with the TRADE output family because they
     * describe the risk characteristics of the trading claim.
     *
     * Their values are NOT calculated in the browser. They are read
     * from the materialized TPS performance/risk state.
     */
    const tradeGroup = grouped.find(
      (group) => canonicalEvidenceType(group.evidenceType) === "TRADE",
    );

    if (tradeGroup) {
      for (const output of ["Volatility", "Sharpe", "Sortino"]) {
        if (!tradeGroup.outputs.some(
          (existing) =>
            normalizeOutputKey(existing) === normalizeOutputKey(output),
        )) {
          tradeGroup.outputs.push(output);
        }
      }
    }

    return grouped.sort((a, b) => {
      const aTrade =
        canonicalEvidenceType(a.evidenceType) === "TRADE" ? 0 : 1;
      const bTrade =
        canonicalEvidenceType(b.evidenceType) === "TRADE" ? 0 : 1;

      return aTrade - bTrade;
    });
  }, [capabilities]);

  const outputs = useMemo(
    () => groups.flatMap((group) => group.outputs),
    [groups],
  );

  const computedValues = useMemo(
    () => readProcessedOutputValues(performance),
    [performance],
  );

  if (!outputs.length) {
    return null;
  }

  const computedCount = outputs.filter((output) =>
    hasProcessedOutputValue(
      readOutputValue(computedValues, output),
    ),
  ).length;

  return (
    <section className="rounded-3xl border border-slate-200 bg-white p-6 shadow-sm">
      <div className="mb-5 flex flex-wrap items-end justify-between gap-3">
        <div>
          <div className="text-[11px] font-semibold uppercase tracking-[0.18em] text-slate-400">
            TPS / Derived Output State
          </div>
          <h3 className="mt-2 text-xl font-semibold tracking-tight text-slate-950">
            Derived / Processed Trading Outputs
          </h3>
          <p className="mt-1 max-w-3xl text-xs leading-5 text-slate-500">
            Canonical analytical outputs are grouped by their source evidence.
            Trade outputs reuse the TPS performance values already materialized
            for this claim; outputs without a computed value remain explicitly
            pending.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <Badge
            value={`${computedCount} COMPUTED`}
            tone={computedCount ? "success" : "warning"}
          />
          <Badge value={`${outputs.length} OUTPUTS`} tone="info" />
        </div>
      </div>

      <div className="space-y-7">
        {groups.map((group) => (
          <div key={group.evidenceType}>
            <div className="mb-3 flex items-center gap-3">
              <div className="h-px flex-1 bg-slate-200" />
              <Badge value={displayValue(group.evidenceType)} tone="neutral" />
              <div className="h-px flex-1 bg-slate-200" />
            </div>

            <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-4">
              {group.outputs.map((output) => {
                const rawValue = readOutputValue(computedValues, output);
                const computed = hasProcessedOutputValue(rawValue);

                return (
                  <div
                    key={output}
                    className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm"
                  >
                    <div className="text-[11px] font-semibold uppercase tracking-[0.16em] text-slate-400">
                      {displayValue(output)}
                    </div>
                    <div className="mt-3 break-words text-2xl font-semibold tracking-tight text-slate-950">
                      {computed ? renderUnknown(rawValue) : "—"}
                    </div>
                  </div>
                );
              })}
            </div>
          </div>
        ))}
      </div>
    </section>
  );
}

function readProcessedOutputValues(
  performance: UCSClaimResponse["state"]["performance"] | undefined,
): Record<string, unknown> {
  if (!performance) {
    return {};
  }

  const source = performance as unknown as Record<string, unknown>;
  const values: Record<string, unknown> = {};

  const copyRecord = (record: Record<string, unknown>) => {
    Object.entries(record).forEach(([key, value]) => {
      if (!hasProcessedOutputValue(values[key])) {
        values[key] = value;
      }

      const normalized = normalizeOutputKey(key);
      if (normalized && !hasProcessedOutputValue(values[normalized])) {
        values[normalized] = value;
      }
    });
  };

  const candidates = [
    source["processed_outputs"],
    source["computed_outputs"],
    source["derived_outputs"],
    source["outputs"],
  ];

  for (const candidate of candidates) {
    if (isRecord(candidate)) {
      copyRecord(candidate);
    }
  }

  copyRecord(source);

  for (const key of ["metrics", "claim_metrics"]) {
    const candidate = source[key];
    if (isRecord(candidate)) {
      copyRecord(candidate);

      for (const nestedKey of [
        "profitability",
        "win_loss",
        "risk",
        "performance",
      ]) {
        const nested = candidate[nestedKey];
        if (isRecord(nested)) {
          copyRecord(nested);
        }
      }

      for (const outputKey of [
        "processed_outputs",
        "computed_outputs",
        "derived_outputs",
        "outputs",
      ]) {
        const nested = candidate[outputKey];
        if (isRecord(nested)) {
          copyRecord(nested);
        }
      }
    }
  }

  for (const key of [
    "profitability",
    "win_loss",
    "risk",
    "performance",
  ]) {
    const candidate = source[key];
    if (isRecord(candidate)) {
      copyRecord(candidate);
    }
  }

  return values;
}

function readOutputValue(
  values: Record<string, unknown>,
  output: string,
): unknown {
  if (hasProcessedOutputValue(values[output])) {
    return values[output];
  }

  const normalized = normalizeOutputKey(output);
  return normalized ? values[normalized] : undefined;
}

function normalizeOutputKey(value: string): string {
  return value
    .trim()
    .toLowerCase()
    .replace(/&/g, "and")
    .replace(/[^a-z0-9]+/g, "_")
    .replace(/^_+|_+$/g, "");
}

function hasProcessedOutputValue(value: unknown): boolean {
  return (
    value !== null &&
    value !== undefined &&
    !(typeof value === "string" && value.trim() === "")
  );
}

function InlineTagList({
  values,
  empty,
}: {
  values: readonly string[];
  empty: string;
}) {
  if (!values.length) {
    return <span className="text-xs text-slate-500">{empty}</span>;
  }

  return (
    <div className="flex flex-wrap gap-1.5">
      {values.map((value) => (
        <span
          key={value}
          className="rounded-lg border border-slate-200 bg-white px-2 py-1 text-[11px] font-medium text-slate-700"
        >
          {labelize(value)}
        </span>
      ))}
    </div>
  );
}

function CapabilityStateBadge({ value }: { value: string }) {
  const normalized = value.toUpperCase();

  let tone: "neutral" | "success" | "warning" | "danger" | "info" = "neutral";

  if (normalized === "OBSERVED" || normalized === "COMPUTABLE") {
    tone = "success";
  } else if (normalized === "PARTIAL" || normalized === "UNKNOWN") {
    tone = "warning";
  } else if (normalized === "INSUFFICIENT") {
    tone = "danger";
  } else if (normalized === "UNAVAILABLE") {
    tone = "neutral";
  }

  return <Badge value={displayValue(normalized)} tone={tone} />;
}

type EvidenceCapabilityRecord = {
  evidence_type: string;
  state: string;
  observed_count: number;
  establishes: string[];
  derived_outputs: string[];
  processing_domain?: string | null;
  downstream_domains: string[];
  minimum_inputs?: string[];
  notes?: string | null;
};

function readCapabilityRecords(
  evidence: UCSClaimResponse["state"]["evidence"] | undefined,
): EvidenceCapabilityRecord[] {
  if (!evidence) {
    return [];
  }

  const source = evidence as unknown as Record<string, unknown>;
  const raw = source["evidence_capabilities"] ?? source["capabilities"];

  if (!Array.isArray(raw)) {
    return [];
  }

  return raw.filter(isEvidenceCapabilityRecord).map((item) => ({
    ...item,
    observed_count: Number.isFinite(Number(item.observed_count))
      ? Number(item.observed_count)
      : 0,
    establishes: Array.isArray(item.establishes) ? item.establishes : [],
    derived_outputs: Array.isArray(item.derived_outputs)
      ? item.derived_outputs
      : [],
    downstream_domains: Array.isArray(item.downstream_domains)
      ? item.downstream_domains
      : [],
  }));
}

function isEvidenceCapabilityRecord(
  value: unknown,
): value is EvidenceCapabilityRecord {
  if (!isRecord(value)) {
    return false;
  }

  return (
    typeof value.evidence_type === "string" &&
    typeof value.state === "string"
  );
}

function MetricGrid({
  values,
}: {
  values: Array<[string, number | null | undefined]>;
}) {
  return (
    <div className="mt-5 grid gap-4 md:grid-cols-2 xl:grid-cols-4">
      {values.map(([label, value]) => (
        <Metric
          key={label}
          label={label}
          value={formatValue(value)}
        />
      ))}
    </div>
  );
}

function MaterializedRecordSection({
  title,
  value,
}: {
  title: string;
  value: Record<string, unknown> | null;
}) {
  if (!value) {
    return (
      <UnavailableNotice
        title={`${title} unavailable`}
        detail="The current canonical snapshot does not expose this downstream domain."
      />
    );
  }

  const entries = Object.entries(value);
  if (entries.length === 0) {
    return (
      <div className="mt-4 rounded-2xl border border-slate-200 bg-slate-50 p-5">
        <div className="flex items-center justify-between gap-3">
          <div>
            <div className="text-sm font-semibold text-slate-950">{title}</div>
            <div className="mt-1 text-xs leading-5 text-slate-500">
              The downstream domain is materialized, but it contains no records in this claim snapshot.
            </div>
          </div>
          <Badge value="MATERIALIZED · NO RECORDS" tone="neutral" />
        </div>
      </div>
    );
  }

  return (
    <div className="mt-4 overflow-hidden rounded-2xl border border-slate-200">
      <div className="flex items-center justify-between gap-3 border-b border-slate-200 bg-slate-50 px-4 py-3">
        <div className="text-sm font-semibold text-slate-900">{title}</div>
        <Badge value="MATERIALIZED" tone="success" />
      </div>
      <div className="divide-y divide-slate-100">
        {entries.map(([key, item]) => (
          <div
            key={key}
            className="grid gap-2 px-4 py-3 md:grid-cols-[220px_1fr]"
          >
            <div className="text-xs font-semibold uppercase tracking-[0.12em] text-slate-400">
              {labelize(key)}
            </div>
            <div className="whitespace-pre-wrap break-words text-sm text-slate-700">
              {renderUnknown(item)}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

function MaterializationMetadata({
  state,
  workspaceId,
  claimId,
  claimType,
  versionNumber,
}: {
  state: UCSClaimResponse["state"] | null;
  workspaceId: number;
  claimId: number | null;
  claimType: UCSClaimType;
  versionNumber: number;
}) {
  return (
    <div className="rounded-2xl border border-slate-200 bg-slate-50 p-4">
      <div className="text-sm font-semibold text-slate-900">
        Read Contract Metadata
      </div>
      <div className="mt-3 grid gap-3 md:grid-cols-2">
        <DefinitionItem
          label="Workspace"
          value={`#${workspaceId}`}
        />
        <DefinitionItem
          label="Claim"
          value={formatValue(claimId)}
        />
        <DefinitionItem
          label="Type"
          value={claimType}
        />
        <DefinitionItem
          label="Version"
          value={String(versionNumber)}
        />
        <DefinitionItem
          label="State Status"
          value={state?.status ?? "DEFINED"}
        />
        <DefinitionItem
          label="Snapshot"
          value={state?.snapshot_id ?? "Not materialized"}
        />
        <DefinitionItem
          label="Stale"
          value={state?.stale ? "Yes" : "No"}
        />
        <DefinitionItem
          label="Revalidation Required"
          value={state?.revalidation_required ? "Yes" : "No"}
        />
      </div>
    </div>
  );
}

function InternalNavigation({
  workspaceId,
  claimId,
  claimType,
  versionNumber,
}: {
  workspaceId: number;
  claimId: number | null;
  claimType: UCSClaimType;
  versionNumber: number;
}) {
  if (!claimId) {
    return null;
  }

  return (
    <Panel
      title="Governed Navigation"
      description="Continue from the canonical claim record without falling back to the historical trade view."
    >
      <div className="flex flex-wrap gap-3">
        <Link
          href={`/workspace/${workspaceId}/claim-operations/evidence-review?claim_id=${claimId}&claim_type=${encodeURIComponent(
            claimType,
          )}&version_number=${versionNumber}`}
          className="rounded-xl bg-slate-950 px-4 py-2.5 text-sm font-semibold text-white hover:bg-slate-800"
        >
          Evidence Review
        </Link>
        <Link
          href={`/workspace/${workspaceId}/claim-operations/library`}
          className="rounded-xl border border-slate-300 bg-white px-4 py-2.5 text-sm font-semibold text-slate-700 hover:bg-slate-50"
        >
          Claim Library
        </Link>
        <Link
          href={`/workspace/${workspaceId}/ucs/${claimId}?claim_type=${encodeURIComponent(
            claimType,
          )}&version_number=${versionNumber}`}
          className="rounded-xl border border-slate-300 bg-white px-4 py-2.5 text-sm font-semibold text-slate-700 hover:bg-slate-50"
        >
          Refresh UCS View
        </Link>
      </div>
    </Panel>
  );
}

function Chapter({
  number,
  title,
  children,
}: {
  number: string;
  title: string;
  children: ReactNode;
}) {
  return (
    <section className="scroll-mt-6">
      <div className="mb-3 flex items-center gap-3">
        <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-slate-950 text-xs font-semibold text-white">
          {number}
        </span>
        <h2 className="text-xl font-semibold tracking-tight text-slate-950">
          {title}
        </h2>
      </div>
      {children}
    </section>
  );
}

function DefinitionGrid({
  entries,
}: {
  entries: Array<[string, string]>;
}) {
  return (
    <div className="grid gap-3 md:grid-cols-2">
      {entries.map(([label, value]) => (
        <DefinitionItem
          key={label}
          label={label}
          value={value}
        />
      ))}
    </div>
  );
}

function DefinitionItem({
  label,
  value,
}: {
  label: string;
  value: string;
}) {
  return (
    <div className="rounded-2xl border border-slate-100 bg-slate-50 p-4">
      <div className="text-[11px] font-semibold uppercase tracking-[0.14em] text-slate-400">
        {label}
      </div>
      <div className="mt-2 break-words text-sm font-semibold text-slate-900">
        {displayValue(value) || "Not available"}
      </div>
    </div>
  );
}

function DefinitionBlock({
  label,
  value,
}: {
  label: string;
  value: string;
}) {
  return (
    <div className="mt-4">
      <div className="text-xs font-semibold uppercase tracking-[0.14em] text-slate-400">
        {label}
      </div>
      <div className="mt-2 whitespace-pre-wrap rounded-2xl border border-slate-200 bg-white p-4 text-sm leading-7 text-slate-700">
        {displayValue(value) || "Not available"}
      </div>
    </div>
  );
}

function TagList({
  title,
  values,
}: {
  title: string;
  values: readonly string[];
}) {
  return (
    <div className="mt-5">
      <div className="text-xs font-semibold uppercase tracking-[0.14em] text-slate-400">
        {title}
      </div>
      <div className="mt-3 flex flex-wrap gap-2">
        {values.length ? (
          values.map((value, index) => (
            <Badge
              key={`${value}-${index}`}
              value={displayValue(value)}
              tone="info"
            />
          ))
        ) : (
          <span className="text-sm text-slate-500">None recorded.</span>
        )}
      </div>
    </div>
  );
}

function UnavailableNotice({
  title,
  detail,
}: {
  title: string;
  detail: string;
}) {
  return (
    <div className="rounded-2xl border border-amber-200 bg-amber-50 p-5">
      <div className="font-semibold text-amber-950">{title}</div>
      <div className="mt-2 text-sm leading-6 text-amber-900">{detail}</div>
    </div>
  );
}

function LoadingState() {
  return (
    <Panel
      title="Loading canonical claim"
      description="Fetching the canonical claim record."
    >
      <div className="rounded-2xl bg-slate-50 p-6 text-sm text-slate-600">
        Loading claim definition and materialized state...
      </div>
    </Panel>
  );
}

function ErrorState({
  title,
  message,
  workspaceId,
  onRetry,
}: {
  title: string;
  message: string;
  workspaceId: number;
  onRetry?: () => void;
}) {
  return (
    <Panel title={title}>
      <div className="rounded-2xl border border-rose-200 bg-rose-50 p-5">
        <div className="text-sm leading-6 text-rose-900">{message}</div>
        <div className="mt-4 flex flex-wrap gap-3">
          {onRetry ? (
            <button
              type="button"
              onClick={onRetry}
              className="rounded-xl bg-slate-950 px-4 py-2.5 text-sm font-semibold text-white"
            >
              Retry
            </button>
          ) : null}
          <Link
            href={`/workspace/${workspaceId}/claim-operations/library`}
            className="rounded-xl border border-slate-300 bg-white px-4 py-2.5 text-sm font-semibold text-slate-700"
          >
            Claim Library
          </Link>
        </div>
      </div>
    </Panel>
  );
}

function normalizeClaimType(value: string | null): UCSClaimType | null {
  if (!value) {
    return null;
  }

  return CLAIM_PROFILES.some((item) => item.type === value)
    ? (value as UCSClaimType)
    : null;
}

function parseOptionalPositiveInt(value: string | null): number | undefined {
  if (!value) {
    return undefined;
  }

  const parsed = Number(value);
  return Number.isInteger(parsed) && parsed > 0 ? parsed : undefined;
}

function recomputedClaimHash(
  claim: UCSClaimResponse["claim"],
  definition: UCSClaimDefinition,
): string {
  const lifecycle = String(claim.lifecycle ?? "").toUpperCase();

  if (lifecycle === "DRAFT") {
    return "Pending verification";
  }

  return (
    claim.claim_hash ??
    definition.lineage.claim_hash ??
    "Not available"
  );
}

function formatValue(value: number | string | null | undefined): string {
  if (value === null || value === undefined || value === "") {
    return "Not available";
  }

  if (typeof value === "number" && !Number.isFinite(value)) {
    return "Not available";
  }

  return typeof value === "string" ? displayValue(value) : String(value);
}

function formatDateTime(value: string | null | undefined): string {
  if (!value) {
    return "Not available";
  }

  const trimmed = value.trim();
  if (!trimmed) {
    return "Not available";
  }

  if (/^\d{4}-\d{2}-\d{2}$/.test(trimmed)) {
    const [year, month, day] = trimmed.split("-");
    return `${day}/${month}/${year}`;
  }

  const parsed = new Date(trimmed);
  if (Number.isNaN(parsed.getTime())) {
    return displayValue(trimmed);
  }

  const formatter = new Intl.DateTimeFormat("en-GB", {
    timeZone: "Africa/Nairobi",
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: false,
  });

  return `${formatter.format(parsed)} GMT+3`;
}

function formatRiskMetric(
  value: number | null | undefined,
): string {
  if (value === null || value === undefined || !Number.isFinite(value)) {
    return "Not computable";
  }

  return value.toFixed(4);
}

function formatRatio(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) {
    return "Not available";
  }
  return `${(value * 100).toFixed(1)}%`;
}

function formatDuration(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) {
    return "Not defined";
  }

  if (value < 60) {
    return `${value}s`;
  }

  const hours = Math.round(value / 3600);
  if (hours < 24) {
    return `${hours}h`;
  }

  const days = Math.round(hours / 24);
  return `${days}d`;
}

type ObservedScopeValue = {
  period_start?: string | null;
  period_end?: string | null;
  entity_ids?: string[];
  account_ids?: string[];
  member_ids?: string[];
  asset_classes?: string[];
  symbols?: string[];
  strategies?: string[];
  currencies?: string[];
  jurisdictions?: string[];
  source_ids?: string[];
  provider_names?: string[];
  provider_platforms?: string[];
  broker_servers?: string[];
  evidence_types?: string[];
  evidence_count?: number;
  source_count?: number;
  resolution_status?: string | null;
  scope_notes?: string | null;
};

function EvidenceContractSummary({
  requirements,
  inventory,
  capabilities,
}: {
  requirements: NonNullable<
    UCSClaimDefinition["evidence_requirements"]
  >["requirements"];
  inventory: EvidenceInventoryRow[];
  capabilities: EvidenceCapabilityRecord[];
}) {
  const required = requirements.filter(
    (item) => String(item.level).toUpperCase() === "REQUIRED",
  ).length;

  const observedRequired = requirements.filter((item) => {
    if (String(item.level).toUpperCase() !== "REQUIRED") {
      return false;
    }

    const observed = inventory.find(
      (row) =>
        canonicalEvidenceType(row.evidence_type) ===
        canonicalEvidenceType(item.evidence_type),
    );

    return Boolean(observed?.observed);
  }).length;

  const observedClasses = inventory.filter((item) => item.observed).length;

  const availableCapabilities = capabilities.filter((item) =>
    inventory.some(
      (row) =>
        row.observed &&
        canonicalEvidenceType(row.evidence_type) ===
          canonicalEvidenceType(item.evidence_type),
    ),
  ).length;

  const percentage =
    required > 0
      ? Math.round((observedRequired / required) * 100)
      : 0;

  return (
    <div className="mt-5 rounded-2xl border border-slate-200 bg-slate-50 p-5">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <div className="text-[11px] font-semibold uppercase tracking-[0.15em] text-slate-400">
            Evidence Contract Reconciliation
          </div>
          <div className="mt-2 text-sm leading-6 text-slate-700">
            Required evidence is reconciled against claim-scoped observed
            registry state. Observation is not equivalent to verification
            sufficiency.
          </div>
        </div>
        <Badge
          value={`${observedRequired}/${required} REQUIRED OBSERVED`}
          tone={
            required > 0 && observedRequired === required
              ? "success"
              : "warning"
          }
        />
      </div>

      <div className="mt-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <SummaryMetric
          label="Required Classes"
          value={String(required)}
          detail="Mandatory evidence classes in the claim contract."
        />
        <SummaryMetric
          label="Required Observed"
          value={`${observedRequired} / ${required}`}
          detail={`${percentage}% of mandatory classes are observed.`}
        />
        <SummaryMetric
          label="Observed Classes"
          value={String(observedClasses)}
          detail="Evidence classes with materialized observations."
        />
        <SummaryMetric
          label="Available Capabilities"
          value={String(availableCapabilities)}
          detail="Analytical capabilities supported by the observed state."
        />
      </div>
    </div>
  );
}

function ObservedScopeSummary({
  observed,
  declared,
}: {
  observed: ObservedScopeValue;
  declared: UCSClaimDefinition["scope"];
}) {
  const observedSourceCount =
    observed.source_count ??
    (observed.source_ids?.length
      ? new Set(observed.source_ids).size
      : null);

  const entries: Array<[string, string]> = [
    [
      "Observed Window Start",
      formatDateTime(observed.period_start ?? declared?.period_start),
    ],
    [
      "Observed Window End",
      formatDateTime(observed.period_end ?? declared?.period_end),
    ],
    ["Observed Evidence Objects", formatValue(observed.evidence_count)],
    ["Observed Sources", formatValue(observedSourceCount)],
    ["Observed Resolution", observed.resolution_status ?? "Not available"],
    ["Observed Evidence Types", joinValues(observed.evidence_types)],
    ["Observed Entities", joinValues(observed.entity_ids)],
    ["Observed Accounts", joinValues(observed.account_ids)],
    ["Observed Members", joinValues(observed.member_ids)],
    ["Observed Asset Classes", joinValues(observed.asset_classes)],
    ["Observed Symbols", joinValues(observed.symbols)],
    ["Observed Strategies", joinValues(observed.strategies)],
    ["Observed Currencies", joinValues(observed.currencies)],
    ["Observed Jurisdictions", joinValues(observed.jurisdictions)],
    ["Observed Source IDs", joinValues(observed.source_ids)],
  ];

  return (
    <div className="rounded-2xl border border-blue-200 bg-blue-50 p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <div className="text-[11px] font-semibold uppercase tracking-[0.15em] text-blue-700">
            Materialized Observed Scope
          </div>
          <div className="mt-1 text-sm leading-6 text-blue-950">
            Registry objects actually eligible within the materialized claim snapshot.
            This is observed state, not a mutation of the declared claim scope.
          </div>
        </div>
        <Badge value="OBSERVED STATE" tone="info" />
      </div>

      <div className="mt-4 max-h-[520px] overflow-y-auto pr-2">
        <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
          {entries.map(([label, value]) => (
            <DefinitionItem key={label} label={label} value={value} />
          ))}
        </div>

        {observed.scope_notes ? (
          <div className="mt-4 rounded-xl border border-blue-200 bg-white p-4 text-xs leading-6 text-blue-900">
            {observed.scope_notes}
          </div>
        ) : null}
      </div>
    </div>
  );
}

function scopePeriod(
  scope: UCSClaimDefinition["scope"],
): string {
  if (!scope.period_start && !scope.period_end) return "Not defined";
  return `${scope.period_start ? formatDateTime(scope.period_start) : "Open"} → ${
    scope.period_end ? formatDateTime(scope.period_end) : "Open"
  }`;
}

function joinValues(values: readonly string[] | undefined): string {
  if (!values || values.length === 0) {
    return "None recorded";
  }
  return values.map(displayValue).join(" · ");
}

function lifecycleTone(
  value: string,
): "neutral" | "success" | "warning" | "danger" | "info" {
  const normalized = value.toUpperCase();
  if (normalized === "LOCKED" || normalized === "PUBLISHED") {
    return "success";
  }
  if (normalized === "VERIFIED") {
    return "info";
  }
  if (normalized === "DRAFT") {
    return "warning";
  }
  return "neutral";
}

function displayValue(value: string): string {
  return value
    .replace(/_/g, " ")
    .replace(/\s+/g, " ")
    .trim();
}

function labelize(value: string): string {
  return displayValue(value)
    .replace(/\b\w/g, (match) => match.toUpperCase());
}

function readRecord(value: unknown): Record<string, unknown> | null {
  return isRecord(value) ? value : null;
}

function isRecord(
  value: unknown,
): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function isDateTimeLikeString(value: string): boolean {
  const trimmed = value.trim();

  return (
    /^\\d{4}-\\d{2}-\\d{2}$/.test(trimmed) ||
    /^\\d{4}-\\d{2}-\\d{2}T\\d{2}:\\d{2}:\\d{2}(?:\\.\\d+)?(?:Z|[+-]\\d{2}:\\d{2})$/.test(
      trimmed,
    )
  );
}

function renderUnknown(value: unknown): string {
  if (value === null || value === undefined || value === "") {
    return "Not available";
  }

  if (typeof value === "string") {
    if (isDateTimeLikeString(value)) {
      return formatDateTime(value);
    }
    return displayValue(value);
  }

  if (
    typeof value === "number" ||
    typeof value === "boolean"
  ) {
    return String(value);
  }

  if (Array.isArray(value)) {
    return value.map(renderUnknown).join(" · ");
  }

  if (isRecord(value)) {
    return Object.entries(value)
      .map(([key, item]) => `${labelize(key)}: ${renderUnknown(item)}`)
      .join("\n");
  }

  return String(value);
}
