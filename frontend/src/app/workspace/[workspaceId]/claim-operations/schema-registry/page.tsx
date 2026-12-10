"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { useParams } from "next/navigation";

import { api } from "@/lib/api";
import ClaimOperationsPageShell, {
  Badge,
  Metric,
  Panel,
} from "@/components/claim-operations/ClaimOperationsShell";
import {
  resolveClaimOperationsReadFailure,
  type ClaimOperationsReadFailure,
} from "@/components/claim-operations/claimOperationsPageState";
import { CLAIM_PROFILES } from "@/components/claim-operations/ucsV2Model";

export default function SchemaRegistryV2Page() {
  const params = useParams<{ workspaceId: string }>();
  const workspaceId = Number(params.workspaceId);

  const [usage, setUsage] = useState<Record<string, unknown> | null>(
    null
  );
  const [claims, setClaims] = useState<
    Array<Record<string, unknown>>
  >([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [readFailure, setReadFailure] = useState<ClaimOperationsReadFailure | null>(null);
  const [loadAttempt, setLoadAttempt] = useState(0);

  useEffect(() => {
    let active = true;

    async function load() {
      try {
        setLoading(true);
        setError("");

        const [usageResult, claimsResult] =
          await Promise.all([
            api.getWorkspaceUsage(workspaceId),
            api.getWorkspaceClaims(workspaceId),
          ]);

        if (!active) return;

        // Keep an existing service/access banner visible until both reads succeed.
        setReadFailure(null);
        setUsage(
          usageResult as unknown as Record<string, unknown>
        );
        setClaims(
          claimsResult as unknown as Array<
            Record<string, unknown>
          >
        );
      } catch (cause) {
        if (!active) return;

        const pageFailure = resolveClaimOperationsReadFailure(cause, "Schema Registry");
        if (pageFailure) {
          setReadFailure(pageFailure);
          setError("");
        } else {
          setReadFailure(null);
          setError(
            cause instanceof Error
              ? cause.message
              : "Unable to load workspace governance posture."
          );
        }
      } finally {
        if (active) setLoading(false);
      }
    }

    void load();

    return () => {
      active = false;
    };
  }, [workspaceId, loadAttempt]);

  const observedTypes = useMemo(() => {
    const set = new Set<string>();

    for (const claim of claims) {
      const type = String(
        claim.claim_type ?? ""
      ).toUpperCase();

      if (type) set.add(type);
    }

    return set;
  }, [claims]);

  const nestedUsage =
    usage?.usage as
      | Record<string, unknown>
      | undefined;

  const nestedLimits =
    usage?.limits as
      | Record<string, unknown>
      | undefined;

  const governance =
    usage?.governance as
      | Record<string, unknown>
      | undefined;

  const claimsUsed = Number(
    nestedUsage?.claims ??
      usage?.claims_count ??
      claims.length
  );

  const claimLimit =
    nestedLimits?.claims ??
    usage?.claim_limit ??
    "—";

  const effectivePlan = String(
    governance?.effective_plan_code ??
      usage?.effective_plan_code ??
      usage?.plan_code ??
      "—"
  );

  return (
    <ClaimOperationsPageShell
      workspaceId={workspaceId}
      current="schema-registry"
      pageState={
        readFailure
          ? readFailure.state === "service_unavailable"
            ? { state: "service_unavailable" }
            : { state: "authorization_restricted" }
          : null
      }
      pageStateContext={readFailure?.context}
      onPageStateRetry={
        readFailure?.state === "service_unavailable"
          ? () => setLoadAttempt((current) => current + 1)
          : undefined
      }
      eyebrow="Institutional Workspace Governance"
      title="Schema Registry"
      description="The registry is the governance center for claim operations. It determines whether the workspace has the capacity, permissions and operating posture required to create and manage canonical claims; it is not a secondary Claim Builder."
    >
      {readFailure ? null : (
        <>
      {error ? (
        <div className="mb-6 rounded-2xl border border-rose-200 bg-rose-50 p-5 text-sm text-rose-800">
          {error}
        </div>
      ) : null}

      <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-4">
        <Metric
          label="Claims Used"
          value={String(claimsUsed)}
          detail="Workspace claim inventory"
        />
        <Metric
          label="Claim Capacity"
          value={String(claimLimit)}
          detail="Plan-governed capacity"
        />
        <Metric
          label="Canonical Types"
          value="12"
          detail="All twelve trust pillars"
        />
        <Metric
          label="Effective Plan"
          value={effectivePlan}
          detail="Current workspace plan posture"
        />
      </div>

      <div className="mt-6 grid gap-6 xl:grid-cols-[1.2fr_0.8fr]">
        <Panel
          title="Canonical Claim-Type Registry"
          description="The 12 claim types remain the semantic model; they are not twelve navigation domains."
        >
          <div className="space-y-2">
            {CLAIM_PROFILES.map((profile) => {
              const observed =
                observedTypes.has(profile.type);

              return (
                <div
                  key={profile.type}
                  className="grid gap-3 rounded-2xl border border-slate-200 p-4 md:grid-cols-[50px_1fr_auto]"
                >
                  <div className="text-sm font-semibold text-slate-400">
                    {String(
                      profile.pillarNumber
                    ).padStart(2, "0")}
                  </div>

                  <div>
                    <div className="text-sm font-semibold text-slate-900">
                      {profile.label}
                    </div>
                    <div className="mt-1 text-xs text-slate-500">
                      {profile.institutionalQuestion}
                    </div>
                  </div>

                  <div className="flex flex-wrap gap-2">
                    <Badge
                      value={profile.layer}
                      tone="info"
                    />
                    <Badge
                      value={
                        observed
                          ? "Observed in Registry"
                          : "Canonical Definition"
                      }
                      tone={
                        observed
                          ? "success"
                          : "neutral"
                      }
                    />
                  </div>
                </div>
              );
            })}
          </div>
        </Panel>

        <div className="space-y-6">
          <Panel
            title="Governance Posture"
            description="V1 governance signals are retained because the V2 registry still needs to explain operational readiness."
          >
            {loading ? (
              <div className="space-y-3">
                <div className="h-20 animate-pulse rounded-xl bg-slate-100" />
                <div className="h-20 animate-pulse rounded-xl bg-slate-100" />
                <div className="h-20 animate-pulse rounded-xl bg-slate-100" />
              </div>
            ) : (
              <div className="space-y-3">
                <GovernanceRow
                  label="Configured Plan"
                  value={String(
                    governance?.configured_plan_code ??
                      usage?.plan_code ??
                      "—"
                  )}
                />
                <GovernanceRow
                  label="Effective Plan"
                  value={effectivePlan}
                />
                <GovernanceRow
                  label="Billing Status"
                  value={String(
                    usage?.billing_status ??
                      governance?.billing_status ??
                      "—"
                  )}
                />
                <GovernanceRow
                  label="Claims"
                  value={`${claimsUsed} / ${String(
                    claimLimit
                  )}`}
                />
                <GovernanceRow
                  label="Verification Posture"
                  value={String(
                    governance?.verification_posture ??
                      "Canonical V2 governed"
                  )}
                />
              </div>
            )}
          </Panel>

          <Panel
            title="Operational Capabilities"
            description="Permissions belong to workspace governance rather than to the claim schema itself."
          >
            <div className="flex flex-wrap gap-2">
              {[
                "Claim creation",
                "Verification",
                "Publication",
                "Template access",
                "Public verification",
                "Export",
                "PDF generation",
                "API verification",
              ].map((capability) => (
                <Badge
                  key={capability}
                  value={capability}
                  tone="info"
                />
              ))}
            </div>
          </Panel>

          <Link
            href={`/workspace/${workspaceId}/settings?tab=billing`}
            className="block rounded-2xl border border-slate-300 bg-white px-5 py-4 text-center text-sm font-semibold text-slate-800 hover:bg-slate-50"
          >
            Review Workspace Billing & Governance →
          </Link>
        </div>
      </div>
        </>
      )}
    </ClaimOperationsPageShell>
  );
}

function GovernanceRow({
  label,
  value,
}: {
  label: string;
  value: string;
}) {
  return (
    <div className="rounded-xl border border-slate-100 bg-slate-50 p-4">
      <div className="text-xs uppercase tracking-wide text-slate-400">
        {label}
      </div>
      <div className="mt-1 text-sm font-semibold text-slate-800">
        {value}
      </div>
    </div>
  );
}
