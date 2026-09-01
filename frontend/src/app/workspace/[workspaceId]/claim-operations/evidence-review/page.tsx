"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { useParams, useSearchParams } from "next/navigation";

import { api, type UCSClaimResponse, type UCSClaimType } from "@/lib/api";
import ClaimOperationsPageShell, {
  Badge,
  Metric,
  Panel,
} from "@/components/claim-operations/ClaimOperationsShell";
import {
  CLAIM_PROFILES,
  EVIDENCE_STATES,
  type UcsClaimType,
} from "../../../../../components/claim-operations/ucsV2Model";

const VALID_TYPES = new Set(
  CLAIM_PROFILES.map((profile) => profile.type)
);

function isClaimType(value: string): value is UcsClaimType {
  return VALID_TYPES.has(value as UcsClaimType);
}

function stateTone(value?: string | null) {
  const normalized = String(value ?? "").toUpperCase();

  if (
    normalized.includes("VERIFIED") ||
    normalized.includes("READY") ||
    normalized.includes("FRESH") ||
    normalized.includes("RECONCILED")
  ) {
    return "success" as const;
  }

  if (
    normalized.includes("INSUFFICIENT") ||
    normalized.includes("INCOMPLETE") ||
    normalized.includes("NOT PROVIDED") ||
    normalized.includes("NOT_OBSERVED") ||
    normalized.includes("UNAVAILABLE")
  ) {
    return "warning" as const;
  }

  if (
    normalized.includes("CONFLICT") ||
    normalized.includes("UNRECONCILED") ||
    normalized.includes("BLOCK")
  ) {
    return "danger" as const;
  }

  return "neutral" as const;
}

export default function EvidenceReviewV2Page() {
  const params = useParams<{ workspaceId: string }>();
  const searchParams = useSearchParams();

  const workspaceId = Number(params.workspaceId);
  const initialClaimId = Number(
    searchParams.get("claim_id") ?? ""
  );
  const initialType =
    searchParams.get("claim_type") ?? "TRADING";
  const initialVersion = Number(
    searchParams.get("version_number") ?? "1"
  );

  const [claimId, setClaimId] = useState(
    Number.isInteger(initialClaimId) &&
      initialClaimId > 0
      ? String(initialClaimId)
      : ""
  );
  const [claimType, setClaimType] =
    useState<UCSClaimType>(
      isClaimType(initialType)
        ? initialType
        : "TRADING"
    );
  const [versionNumber, setVersionNumber] =
    useState(String(
      Number.isInteger(initialVersion) &&
        initialVersion > 0
        ? initialVersion
        : 1
    ));

  const [result, setResult] =
    useState<UCSClaimResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (
      !initialClaimId ||
      !Number.isInteger(initialClaimId) ||
      initialClaimId <= 0
    ) {
      return;
    }

    void loadCanonicalReview(
      initialClaimId,
      isClaimType(initialType)
        ? initialType
        : "TRADING",
      initialVersion > 0
        ? initialVersion
        : 1
    );
    // Intentionally execute from URL state only on mount.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function loadCanonicalReview(
    requestedClaimId: number,
    requestedType: UCSClaimType,
    requestedVersion: number
  ) {
    try {
      setLoading(true);
      setError("");

      const response =
        await api.getUcsV2Claim(
          workspaceId,
          requestedClaimId,
          requestedType,
          requestedVersion
        );

      setResult(response);
    } catch (cause) {
      setResult(null);
      setError(
        cause instanceof Error
          ? cause.message
          : "Unable to load the canonical UCS evidence review."
      );
    } finally {
      setLoading(false);
    }
  }

  const evidence = result?.state?.evidence ?? {};
  const verification =
    result?.state?.verification;
  const blockers =
    Array.isArray(result?.state?.blockers)
      ? result?.state?.blockers
      : [];
  const limitations =
    Array.isArray(result?.state?.limitations)
      ? result?.state?.limitations
      : [];

  const evidenceState = String(
  evidence?.reconciliation_status ??
      evidence?.freshness_status ??
      evidence?.evidence_quality ??
      "NOT EXPOSED"
  );

  const coverage =
  evidence?.coverage_ratio != null
      ? `${(Number(evidence.coverage_ratio) * 100).toFixed(1)}%`
      : "—";

  const freshness = String(
  evidence?.freshness_status ?? "—"
  );

  const sufficiency =
  evidence?.missing_required?.length
      ? "REQUIRED EVIDENCE MISSING"
      : evidence?.conflicts?.length
      ? "CONFLICTS PRESENT"
      : evidence?.coverage_ratio != null &&
          Number(evidence.coverage_ratio) >= 1
          ? "COVERAGE COMPLETE"
          : "NOT DETERMINED";

  const verificationState =
    verification?.verification_state ??
    verification?.verification_band ??
    "NOT EXPOSED";

  const normalizedClaimType =
    result?.claim?.claim_type ?? claimType;

  const profile = useMemo(
    () =>
      CLAIM_PROFILES.find(
        (item) => item.type === normalizedClaimType
      ),
    [normalizedClaimType]
  );

  return (
    <ClaimOperationsPageShell
      workspaceId={workspaceId}
      current="evidence-review"
      eyebrow="Institutional Due Diligence"
      title="Evidence Review"
      description="Review claim-specific evidence context through the canonical UCS read model. V2 distinguishes source evidence, canonical evidence, reconciliation, authority, independence, coverage, sufficiency and freshness rather than treating evidence existence as proof."
    >
      <Panel
        title="Open a canonical claim review"
        description="This surface consumes the bounded UCS V2 route. It does not query TPS, TVS or Evidence Registry independently."
      >
        <div className="grid gap-4 lg:grid-cols-[1fr_1fr_1fr_auto]">
          <input
            value={claimId}
            onChange={(event) =>
              setClaimId(event.target.value)
            }
            placeholder="Claim ID"
            inputMode="numeric"
            className="rounded-2xl border border-slate-300 px-4 py-3 text-sm"
          />

          <select
            value={claimType}
            onChange={(event) =>
              setClaimType(
                event.target.value as UCSClaimType
              )
            }
            className="rounded-2xl border border-slate-300 bg-white px-4 py-3 text-sm"
          >
            {CLAIM_PROFILES.map((profile) => (
              <option
                key={profile.type}
                value={profile.type}
              >
                {profile.pillarNumber}. {profile.label}
              </option>
            ))}
          </select>

          <input
            value={versionNumber}
            onChange={(event) =>
              setVersionNumber(event.target.value)
            }
            placeholder="Version"
            inputMode="numeric"
            className="rounded-2xl border border-slate-300 px-4 py-3 text-sm"
          />

          <button
            type="button"
            onClick={() => {
              const parsedClaimId =
                Number(claimId);
              const parsedVersion =
                Number(versionNumber);

              if (
                !Number.isInteger(parsedClaimId) ||
                parsedClaimId <= 0
              ) {
                setError(
                  "A positive claim ID is required."
                );
                return;
              }

              if (
                !Number.isInteger(parsedVersion) ||
                parsedVersion <= 0
              ) {
                setError(
                  "A positive version number is required."
                );
                return;
              }

              void loadCanonicalReview(
                parsedClaimId,
                claimType,
                parsedVersion
              );
            }}
            className="rounded-2xl bg-slate-950 px-5 py-3 text-sm font-semibold text-white"
          >
            Review
          </button>
        </div>
      </Panel>

      {loading ? (
        <div className="mt-6 grid gap-4 md:grid-cols-4">
          {Array.from({ length: 4 }).map((_, index) => (
            <div
              key={index}
              className="h-28 animate-pulse rounded-2xl bg-white"
            />
          ))}
        </div>
      ) : error ? (
        <div className="mt-6 rounded-2xl border border-rose-200 bg-rose-50 p-6">
          <div className="text-sm font-semibold text-rose-900">
            Canonical evidence review unavailable
          </div>
          <p className="mt-2 text-sm leading-6 text-rose-800/80">
            {error}
          </p>
          <p className="mt-3 text-xs text-rose-700/70">
            A missing materialized snapshot should remain visible as an
            unavailable state; the browser must not fabricate TPS, TVS or
            evidence results.
          </p>
        </div>
      ) : result ? (
        <>
          <div className="mt-6 grid gap-4 md:grid-cols-4">
            <Metric
              label="Evidence State"
              value={evidenceState}
            />
            <Metric
              label="Coverage"
              value={coverage}
            />
            <Metric
              label="Freshness"
              value={freshness}
            />
            <Metric
              label="Sufficiency"
              value={sufficiency}
            />
          </div>

          <div className="mt-6 grid gap-6 lg:grid-cols-[1fr_1fr]">
            <Panel
              title="Claim-Specific Evidence Context"
              description="Evidence is evaluated against the defined claim and scope."
            >
              <div className="space-y-4">
                <ContextRow
                  label="Claim"
                  value={
                    result.claim?.name ??
                    `Claim #${result.claim?.id ?? claimId}`
                  }
                />
                <ContextRow
                  label="Pillar / Layer"
                  value={
                    profile
                      ? `${profile.pillarNumber} · ${profile.label} · ${profile.layer}`
                      : "—"
                  }
                />
                <ContextRow
                  label="Snapshot"
                  value={String(
                    result.state?.snapshot_id ?? "—"
                  )}
                />
                <ContextRow
                label="Staleness"
                value={
                  result.state?.stale === true
                    ? "STALE"
                    : "CURRENT / NOT FLAGGED"
                }
              />

              <ContextRow
                label="Revalidation"
                value={
                  result.state?.revalidation_required === true
                    ? "REVALIDATION REQUIRED"
                    : "NOT REQUIRED"
                }
              />

              </div>
            </Panel>

            <Panel
              title="TVS Verification Context"
              description="Verification is owned by TVS; Evidence Review only presents its canonical output."
            >
              <div className="space-y-4">
                <ContextRow
                  label="Verification State"
                  value={verificationState}
                />

                <ContextRow
                  label="Verification Band"
                  value={
                    verification?.verification_band ??
                    "—"
                  }
                />

                <ContextRow
                  label="Verification Score"
                  value={
                    verification?.verification_score != null
                      ? String(verification.verification_score)
                      : "—"
                  }
                />

                <ContextRow
                  label="Certificate"
                  value={
                    verification?.certificate_id ??
                    "—"
                  }
                />

                <ContextRow
                  label="Limitations"
                  value={
                    limitations.length
                      ? `${limitations.length} recorded`
                      : "—"
                  }
                />
              </div>
            </Panel>
          </div>

          <div className="mt-6 grid gap-6 lg:grid-cols-2">
            <Panel
              title="Evidence Readiness Components"
              description="V2 evidence confidence is a synthesis of visible dimensions, not an arbitrary collection of percentages."
            >
              <div className="grid gap-3 md:grid-cols-2">
                {[
                  [
                    "Source Count",
                    evidence.source_count != null
                      ? String(evidence.source_count)
                      : "Not exposed",
                  ],
                  [
                    "Evidence Objects",
                    evidence.evidence_count != null
                      ? String(evidence.evidence_count)
                      : "Not exposed",
                  ],
                  [
                    "Evidence Types",
                    evidence.evidence_type_count != null
                      ? String(evidence.evidence_type_count)
                      : "Not exposed",
                  ],
                  [
                    "Coverage Ratio",
                    evidence.coverage_ratio != null
                      ? `${(
                          Number(evidence.coverage_ratio) * 100
                        ).toFixed(1)}%`
                      : "Not exposed",
                  ],
                  [
                    "Evidence Quality",
                    evidence.evidence_quality ??
                      "Not exposed",
                  ],
                  [
                    "Primary Tier",
                    evidence.primary_tier ??
                      "Not exposed",
                  ],
                  [
                    "Freshness",
                    evidence.freshness_status ??
                      "Not exposed",
                  ],
                  [
                    "Reconciliation",
                    evidence.reconciliation_status ??
                      "Not exposed",
                  ],

                ].map(([label, value]) => (
                  <div
                    key={label}
                    className="rounded-xl border border-slate-200 p-4"
                  >
                    <div className="text-xs uppercase tracking-wide text-slate-400">
                      {label}
                    </div>
                    <div className="mt-2 flex items-center justify-between gap-2">
                      <span className="text-sm font-semibold text-slate-800">
                        {String(value ?? "Not exposed")}
                      </span>
                      <Badge
                        value={
                          String(
                            value ?? "NOT EXPOSED"
                          )
                        }
                        tone={stateTone(
                          String(
                            value ?? "NOT EXPOSED"
                          )
                        )}
                      />
                    </div>
                  </div>
                ))}
              </div>
            </Panel>

            <Panel
              title="Blockers / Limitations"
              description="A claim must not be forced into verification when evidence is incomplete, unknown or unresolved."
            >
              {blockers.length === 0 &&
              limitations.length === 0 ? (
                <div className="rounded-xl border border-emerald-200 bg-emerald-50 p-5 text-sm text-emerald-800">
                  No blocker or limitation was exposed by the canonical UCS
                  state.
                </div>
              ) : (
                <div className="space-y-3">
                  {[
                    ...blockers.map((item) => ({
                      kind: "Blocker",
                      value: item,
                    })),
                    ...limitations.map((item) => ({
                      kind: "Limitation",
                      value: item,
                    })),
                  ].map((item, index) => (
                    <div
                      key={`${item.kind}-${index}`}
                      className="rounded-xl border border-amber-200 bg-amber-50 p-4"
                    >
                      <div className="text-xs font-semibold uppercase tracking-wide text-amber-700">
                        {item.kind}
                      </div>
                      <div className="mt-1 text-sm leading-6 text-amber-900/80">
                        {String(item.value)}
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </Panel>
          </div>

          <div className="mt-6 rounded-3xl border border-slate-200 bg-white p-6 shadow-sm">
            <div className="text-sm font-semibold text-slate-900">
              Canonical evidence-state vocabulary
            </div>
            <div className="mt-4 flex flex-wrap gap-2">
              {EVIDENCE_STATES.map(
                (state: (typeof EVIDENCE_STATES)[number]) => (
                <Badge
                  key={state}
                  value={state}
                  tone={
                    state.includes("VERIFIED")
                      ? "success"
                      : state.includes("INSUFFICIENT") ||
                          state.includes("NOT")
                        ? "warning"
                        : state.includes("UNRECONCILED")
                          ? "danger"
                          : "neutral"
                  }
                />
              ))}
            </div>
          </div>

          {result.claim?.id ? (
            <div className="mt-6">
              <Link
                href={`/workspace/${workspaceId}/ucs/${result.claim.id}?claim_type=${encodeURIComponent(
                  normalizedClaimType
                )}&version_number=${
                  result.claim?.version_number ?? 1
                }`}
                className="inline-flex rounded-xl bg-slate-950 px-5 py-3 text-sm font-semibold text-white"
              >
                Open Canonical UCS V2 Claim →
              </Link>
            </div>
          ) : null}
        </>
      ) : (
        <div className="mt-6 rounded-3xl border border-slate-200 bg-white p-10 text-center shadow-sm">
          <div className="text-lg font-semibold text-slate-900">
            Select a claim to review canonical evidence state.
          </div>
          <p className="mx-auto mt-2 max-w-3xl text-sm leading-7 text-slate-500">
            Evidence Review is claim-specific due diligence. It is not a
            second evidence registry and it does not recalculate verification.
          </p>
        </div>
      )}
    </ClaimOperationsPageShell>
  );
}

function ContextRow({
  label,
  value,
}: {
  label: string;
  value: string;
}) {
  return (
    <div>
      <div className="text-xs font-semibold uppercase tracking-[0.14em] text-slate-400">
        {label}
      </div>
      <div className="mt-1 text-sm leading-6 text-slate-700">
        {value}
      </div>
    </div>
  );
}
