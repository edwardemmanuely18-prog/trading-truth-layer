"use client";

import Link from "next/link";
import { useEffect, useMemo, useRef, useState } from "react";
import { useParams, useSearchParams } from "next/navigation";

import { api, type UCSClaimResponse, type UCSClaimType } from "@/lib/api";
import ClaimOperationsPageShell, {
  Badge,
  Metric,
  Panel,
} from "@/components/claim-operations/ClaimOperationsShell";
import {
  resolveClaimOperationsReadFailure,
  type ClaimOperationsReadFailure,
} from "@/components/claim-operations/claimOperationsPageState";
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


function displayPresentationValue(value: unknown): string {
  if (value == null || String(value).trim() === "") return "Not available";
  return String(value)
    .replace(/_/g, " ")
    .replace(/\s+/g, " ")
    .trim();
}

function displayEvidenceState(value: unknown): string {
  return displayPresentationValue(value);
}

function stateTone(value?: string | null) {
  const normalized = displayPresentationValue(value).toUpperCase();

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
  const [hydrating, setHydrating] = useState(false);
  const [error, setError] = useState("");
  const [snapshotError, setSnapshotError] = useState("");
  const [readFailure, setReadFailure] =
    useState<ClaimOperationsReadFailure | null>(null);
  const requestSequence = useRef(0);
  const lastRequest = useRef<{
    claimId: number;
    claimType: UCSClaimType;
    versionNumber: number;
  } | null>(null);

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
    const nextRequest = {
      claimId: requestedClaimId,
      claimType: requestedType,
      versionNumber: requestedVersion,
    };
    const previousRequest = lastRequest.current;
    const isSameRequest = Boolean(
      previousRequest &&
      previousRequest.claimId === nextRequest.claimId &&
      previousRequest.claimType === nextRequest.claimType &&
      previousRequest.versionNumber === nextRequest.versionNumber
    );
    lastRequest.current = nextRequest;

    // Keep an existing service banner visible during a retry of the same
    // claim/version. A new selection clears the previous request's failure.
    if (!isSameRequest) setReadFailure(null);

    const requestId = requestSequence.current + 1;
    requestSequence.current = requestId;

    try {
      setLoading(true);
      setHydrating(false);
      setError("");
      setSnapshotError("");

      // Stage 1: load only the canonical Plane A record. This is deliberately
      // independent of expensive downstream snapshot hydration so the review
      // surface can acknowledge the selected claim immediately.
      const canonical = await api.getUcsV2Claim(
        workspaceId,
        requestedClaimId,
        requestedType,
        requestedVersion,
        false
      );

      if (requestId !== requestSequence.current) return;

      setResult(canonical);
      setLoading(false);

      // Stage 2: hydrate the materialized evidence/TVS state in the background.
      // A slow or unavailable Plane B must not make the claim appear to be
      // endlessly searching or cause a valid Plane A record to disappear.
      setHydrating(true);
      try {
        const materialized = await api.getUcsV2Claim(
          workspaceId,
          requestedClaimId,
          requestedType,
          requestedVersion,
          true
        );

        if (requestId !== requestSequence.current) return;

        setResult(materialized);
        setSnapshotError("");
        setReadFailure(null);
      } catch (cause) {
        if (requestId !== requestSequence.current) return;

        setSnapshotError(
          cause instanceof Error
            ? cause.message
            : "The materialized evidence state could not be hydrated."
        );
        setReadFailure(
          resolveClaimOperationsReadFailure(cause, "Evidence Review")
        );
      } finally {
        if (requestId === requestSequence.current) {
          setHydrating(false);
        }
      }
    } catch (cause) {
      if (requestId !== requestSequence.current) return;

      setResult(null);
      setLoading(false);
      setHydrating(false);
      setSnapshotError("");
      setReadFailure(
        resolveClaimOperationsReadFailure(cause, "Evidence Review")
      );
      setError(
        cause instanceof Error
          ? cause.message
          : "Unable to load the canonical claim for evidence review."
      );
    }
  }

  function retryPageState() {
    const request = lastRequest.current;
    if (!request) return;
    void loadCanonicalReview(
      request.claimId,
      request.claimType,
      request.versionNumber
    );
  }

  const evidence = result?.state?.evidence ?? {};
  const verification = result?.state?.verification;
  const blockers = Array.isArray(result?.state?.blockers)
    ? result.state.blockers
    : [];
  const limitations = Array.isArray(result?.state?.limitations)
    ? result.state.limitations
    : [];

  // Evidence Review intentionally does not display freshness as a metric.
  // Freshness is not computed on this surface and must not be inferred.
  const evidenceState = String(
    evidence?.evidence_quality ?? "NOT EXPOSED"
  );

  const coverage =
    evidence?.coverage_ratio != null
      ? `${(Number(evidence.coverage_ratio) * 100).toFixed(1)}%`
      : "—";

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

  const missingRequiredCount = Array.isArray(evidence?.missing_required)
    ? evidence.missing_required.length
    : null;

  const planeBReady = Boolean(
    result?.metadata?.snapshot_available &&
      result?.state?.materialized !== false
  );

  return (
    <ClaimOperationsPageShell
      workspaceId={workspaceId}
      current="evidence-review"
      eyebrow="Institutional Due Diligence"
      title="Evidence Review"
      description="Institutional review of the canonical evidence context for a single claim version. Evidence Review presents the persisted claim contract and any materialized downstream state without recalculating verification or inventing unavailable evidence."
      pageState={
        readFailure?.state === "authorization_restricted"
          ? { state: "authorization_restricted" }
          : readFailure?.state === "service_unavailable"
            ? { state: "service_unavailable" }
            : null
      }
      pageStateContext={readFailure?.context}
      onPageStateRetry={
        readFailure?.state === "service_unavailable"
          ? retryPageState
          : undefined
      }
    >
      <Panel
        title="Open a canonical claim review"
        description="This surface consumes the bounded canonical claim route. It does not query TPS, TVS or Evidence Registry independently."
      >
        <div className="grid gap-4 lg:grid-cols-[1fr_1fr_1fr_auto]">
          <input
            value={claimId}
            onChange={(event) =>
              setClaimId(event.target.value)
            }
            placeholder="Internal Claim ID"
            inputMode="numeric"
            className="rounded-2xl border border-slate-300 bg-white px-4 py-3 text-sm text-slate-900 shadow-sm outline-none transition placeholder:text-slate-400 focus:border-indigo-400 focus:ring-4 focus:ring-indigo-100"
          />

          <select
            value={claimType}
            onChange={(event) =>
              setClaimType(
                event.target.value as UCSClaimType
              )
            }
            className="rounded-2xl border border-slate-300 bg-white px-4 py-3 text-sm text-slate-900 shadow-sm outline-none transition focus:border-indigo-400 focus:ring-4 focus:ring-indigo-100"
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
            className="rounded-2xl border border-slate-300 bg-white px-4 py-3 text-sm text-slate-900 shadow-sm outline-none transition placeholder:text-slate-400 focus:border-indigo-400 focus:ring-4 focus:ring-indigo-100"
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
                setReadFailure(null);
                setError(
                  "A positive internal claim ID is required."
                );
                return;
              }

              if (
                !Number.isInteger(parsedVersion) ||
                parsedVersion <= 0
              ) {
                setReadFailure(null);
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
            className="rounded-2xl bg-gradient-to-r from-slate-950 via-indigo-950 to-slate-900 px-5 py-3 text-sm font-semibold text-white shadow-lg shadow-indigo-950/10 transition hover:-translate-y-0.5 hover:shadow-xl"
          >
            Review
          </button>
        </div>
      </Panel>

      {loading ? (
        <div className="mt-6 rounded-3xl border border-slate-300 bg-white p-7 shadow-sm">
          <div className="flex items-start gap-4">
            <div className="mt-1 h-3 w-3 animate-pulse rounded-full bg-slate-950" />
            <div>
              <div className="text-sm font-semibold text-slate-950">
                Loading canonical claim record
              </div>
              <p className="mt-2 text-sm leading-6 text-slate-600">
                Reading the persisted claim definition first. Materialized
                evidence state is intentionally loaded separately so a slow
                downstream snapshot does not block the review surface.
              </p>
            </div>
          </div>
        </div>
      ) : error && !readFailure ? (
        <div className="mt-6 rounded-3xl border border-rose-200 bg-gradient-to-br from-rose-50 to-white p-6 shadow-sm">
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
            <Metric label="Evidence State" value={displayPresentationValue(evidenceState)} />
            <Metric label="Required Coverage" value={coverage} />
            <Metric label="Sufficiency" value={sufficiency} />
            <Metric label="TVS State" value={displayPresentationValue(verificationState)} />
          </div>

          <div className="mt-4 rounded-2xl border border-indigo-100 bg-gradient-to-r from-slate-50 via-white to-indigo-50 px-5 py-4 shadow-sm">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <div className="text-[11px] font-semibold uppercase tracking-[0.16em] text-slate-500">
                  Evidence Review Processing
                </div>
                <div className="mt-1 text-sm font-semibold text-slate-950">
                  {planeBReady
                    ? "Canonical evidence state materialized"
                    : hydrating
                      ? "Canonical claim loaded · downstream state hydrating"
                      : "Canonical claim loaded"}
                </div>
              </div>
              <Badge
                value={
                  planeBReady
                    ? "STATE READY"
                    : hydrating
                      ? "HYDRATING"
                      : "PLANE A READY"
                }
                tone={planeBReady ? "success" : hydrating ? "info" : "warning"}
              />
            </div>
            {snapshotError ? (
              <div className="mt-3 rounded-2xl border border-amber-200 bg-gradient-to-r from-amber-50 to-white p-3 text-xs leading-5 text-amber-900">
                The canonical claim is available, but the materialized evidence
                state could not be refreshed. No browser-side inference is used
                to fill the missing state.
              </div>
            ) : null}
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
                    `Claim #${result.claim?.claim_number ?? result.claim?.id ?? claimId}`
                  }
                />
                <ContextRow
                  label="Claim Number"
                  value={
                    result.claim?.claim_number != null
                      ? `#${result.claim.claim_number}`
                      : "Not exposed"
                  }
                />
                <ContextRow
                  label="Internal Claim ID"
                  value={displayPresentationValue(result.claim?.id ?? claimId)}
                />
                <ContextRow
                  label="Version"
                  value={displayPresentationValue(result.claim?.version_number ?? requestedVersionFromQuery(versionNumber))}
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
                  value={displayPresentationValue(verificationState)}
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
              title="Canonical Evidence Readiness"
              description="Only evidence dimensions actually exposed by the canonical claim state are presented here. Missing fields remain unavailable rather than being inferred."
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
                      ? `${(Number(evidence.coverage_ratio) * 100).toFixed(1)}%`
                      : "Not exposed",
                  ],
                  [
                    "Evidence Quality",
                    evidence.evidence_quality ??
                      "Not exposed",
                  ],
                  [
                    "Missing Required",
                    missingRequiredCount != null
                      ? String(missingRequiredCount)
                      : "Not exposed",
                  ],
                ].map(([label, value]) => (
                  <div
                    key={label}
                    className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm transition hover:-translate-y-0.5 hover:border-indigo-200 hover:shadow-md"
                  >
                    <div className="text-xs uppercase tracking-wide text-slate-400">
                      {label}
                    </div>
                    <div className="mt-2 flex items-center justify-between gap-2">
                      <span className="text-sm font-semibold text-slate-800">
                        {displayPresentationValue(value ?? "Not exposed")}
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
                <div className="rounded-2xl border border-emerald-200 bg-gradient-to-r from-emerald-50 to-white p-5 text-sm text-emerald-800 shadow-sm">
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
                      className="rounded-2xl border border-amber-200 bg-gradient-to-r from-amber-50 to-white p-4 shadow-sm"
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

          <div className="mt-6 rounded-3xl border border-slate-200 bg-gradient-to-br from-white to-slate-50 p-6 shadow-sm">
            <div className="text-sm font-semibold text-slate-900">
              Canonical evidence-state vocabulary
            </div>
            <div className="mt-4 flex flex-wrap gap-2">
              {EVIDENCE_STATES.map(
                (state: (typeof EVIDENCE_STATES)[number]) => (
                <Badge
                  key={state}
                  value={displayEvidenceState(state)}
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
                Open Canonical Claim →
              </Link>
            </div>
          ) : null}
        </>
      ) : (
        <div className="mt-6 rounded-3xl border border-slate-200 bg-gradient-to-br from-white via-slate-50 to-indigo-50 p-10 text-center shadow-sm">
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


function requestedVersionFromQuery(value: string): number {
  const parsed = Number(value);
  return Number.isInteger(parsed) && parsed > 0 ? parsed : 1;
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
