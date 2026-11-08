"use client";

import React, { useMemo } from "react";
import { SectionCard, MetricCard } from "./TrustIntelligencePrimitives";
import TrustIntelligenceAnalyticalCommandGraphs from "./TrustIntelligenceAnalyticalCommandGraphs";
import { asRecord, isRecord, stringValue, titleCase } from "./TrustIntelligenceUtils";
import type { DomainPayload } from "./TrustIntelligenceDataBoundary";

type RecordValue = Record<string, unknown>;

type SignalRow = {
  pillar: string;
  key: string;
  label: string;
  owner: string;
  value: unknown;
  unit: string;
  state: string;
  methodology: string;
  timeframe: string;
  source: string;
  limitations: string[];
  priorValue?: unknown;
  changeStatus?: string;
  materiality?: string;
  observedAt: string | null;
  observedAtEpoch: number | null;
  claimId: string;
  versionNumber: string;
  snapshotId: string;
  timestampBasis: string;
};

const TVS_COMPONENTS: Record<string, { label: string; canonical: string }> = {
  EVIDENCE: { label: "Evidence Authenticity", canonical: "EVIDENCE_AUTHENTICITY" },
  INTEGRITY: { label: "Integrity", canonical: "INTEGRITY" },
  GOVERNANCE: { label: "Governance", canonical: "GOVERNANCE" },
  TRANSPARENCY: { label: "Transparency", canonical: "TRANSPARENCY" },
  STABILITY: { label: "Stability", canonical: "STABILITY" },
  NETWORK: { label: "Verification Network", canonical: "VERIFICATION_NETWORK" },
  REVIEW: { label: "Independent Review", canonical: "INDEPENDENT_REVIEW" },
  DISPUTE: { label: "Dispute Resolution", canonical: "DISPUTE_RESOLUTION" },
};

function record(value: unknown): RecordValue {
  return value && typeof value === "object" && !Array.isArray(value) ? value as RecordValue : {};
}

function text(value: unknown, fallback = "Not supplied"): string {
  if (typeof value === "string" && value.trim()) return value.trim();
  if (typeof value === "number" || typeof value === "boolean") return String(value);
  return fallback;
}

function valueText(value: unknown): string {
  if (value === null || value === undefined || value === "") return "Not supplied";
  if (typeof value === "number" && Number.isFinite(value)) return value.toLocaleString("en-US", { maximumFractionDigits: 6 });
  if (typeof value === "boolean") return value ? "Yes" : "No";
  if (typeof value === "string") return value;
  return "Structured output";
}

function observationEpoch(value: unknown): number | null {
  if (typeof value === "number" && Number.isFinite(value)) return value < 10_000_000_000 ? value * 1000 : value;
  if (typeof value !== "string" || !value.trim()) return null;
  const parsed = Date.parse(value);
  return Number.isFinite(parsed) ? parsed : null;
}

function formatTimestampForDisplay(value: unknown): string {
  if (value === null || value === undefined || value === "") return "Not supplied";
  const date = typeof value === "number"
    ? new Date(value < 10_000_000_000 ? value * 1000 : value)
    : new Date(String(value));
  if (!Number.isFinite(date.getTime())) return "Timestamp unavailable";

  // Use explicit date/time fields. Combining dateStyle/timeStyle with
  // timeZoneName is rejected by Intl implementations and crashes the page.
  try {
    return new Intl.DateTimeFormat(undefined, {
      year: "numeric",
      month: "short",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      timeZoneName: "short",
    }).format(date);
  } catch {
    // Preserve a readable local timestamp on runtimes with limited ICU support.
    try {
      return new Intl.DateTimeFormat(undefined, {
        year: "numeric",
        month: "short",
        day: "2-digit",
        hour: "2-digit",
        minute: "2-digit",
      }).format(date);
    } catch {
      return date.toISOString();
    }
  }
}

function timeframeText(value: unknown): string {
  const timeframe = record(value);
  const start = timeframe.period_start ?? timeframe.start ?? timeframe.from;
  const end = timeframe.period_end ?? timeframe.end ?? timeframe.to;
  if (start || end) return `${text(start, "?")} → ${text(end, "?")}`;
  return text(timeframe.as_of ?? timeframe.scope_summary, "Claim-defined timeframe");
}

function profileSignals(data: DomainPayload): SignalRow[] {
  const rows: SignalRow[] = [];
  const seen = new Set<string>();

  const addSignal = (pillarValue: unknown, rawSignalValue: unknown, fallbackProfile?: RecordValue) => {
    if (!isRecord(rawSignalValue)) return;
    const pillar = titleCase(String(pillarValue ?? ""));
    const rawSignal = rawSignalValue;
    const timeframe = record(rawSignal.timeframe ?? fallbackProfile?.timeframe);
    const effectiveTimeframe = {
      ...timeframe,
      period_start: timeframe.period_start ?? rawSignal.period_start,
      period_end: timeframe.period_end ?? rawSignal.period_end,
      as_of: timeframe.as_of ?? rawSignal.as_of,
    };
    const state = text(rawSignal.state, "Not established");
    const key = text(rawSignal.key, "Canonical observation");
    const label = text(rawSignal.label ?? rawSignal.key, "Canonical observation");
    const owner = titleCase(rawSignal.owner, "Unspecified owner");
    const sourceObservationTime = rawSignal.observed_at
      ?? rawSignal.timestamp
      ?? rawSignal.period_end
      ?? rawSignal.period_start
      ?? rawSignal.as_of
      ?? effectiveTimeframe.period_end
      ?? effectiveTimeframe.as_of;
    const observedAt = sourceObservationTime ?? rawSignal.generated_at;
    const observedAtEpoch = observationEpoch(observedAt);
    const timestampBasis = sourceObservationTime != null ? "Observation time" : "Producer materialization time";
    const claimId = String(rawSignal.claim_id ?? fallbackProfile?.claim_id ?? "");
    const versionNumber = String(rawSignal.version_number ?? fallbackProfile?.version_number ?? "");
    const snapshotId = String(rawSignal.snapshot_id ?? fallbackProfile?.snapshot_id ?? "");
    // Only collapse duplicate projections when canonical claim and version
    // identity is present. Unscoped records remain visible rather than being
    // merged solely because their labels and timestamps happen to match.
    if (claimId && versionNumber) {
      const dedupeKey = [pillar, key, claimId, versionNumber, String(observedAt ?? "")].join("|");
      if (seen.has(dedupeKey)) return;
      seen.add(dedupeKey);
    }
    rows.push({
      pillar,
      key,
      label,
      owner,
      value: rawSignal.value,
      unit: text(rawSignal.display_unit ?? rawSignal.unit, ""),
      state,
      methodology: stringValue(rawSignal.methodology, "Not supplied"),
      timeframe: timeframeText(effectiveTimeframe),
      source: titleCase(rawSignal.source_system ?? rawSignal.source, "Claim Operations"),
      limitations: Array.isArray(rawSignal.limitations) ? rawSignal.limitations.map(String) : [],
      priorValue: rawSignal.prior_value ?? rawSignal.previous_value,
      changeStatus: rawSignal.change_status ? text(rawSignal.change_status) : undefined,
      materiality: rawSignal.materiality ? text(rawSignal.materiality) : undefined,
      observedAt: observedAt == null ? null : String(observedAt),
      observedAtEpoch,
      claimId,
      versionNumber,
      snapshotId,
      timestampBasis,
    });
  };

  const profiles = isRecord(data.pillar_intelligence) ? data.pillar_intelligence : {};
  for (const [pillar, rawProfileValue] of Object.entries(profiles)) {
    if (!isRecord(rawProfileValue)) continue;
    const analytics = record(rawProfileValue.analytics);
    const analyticalProfile = record(analytics.analytical_profile);
    const directSignals = Array.isArray(analytics.signals) ? analytics.signals : [];
    const profileObservations = Array.isArray(analyticalProfile.observations) ? analyticalProfile.observations : [];
    const claims = Array.isArray(rawProfileValue.claims) ? rawProfileValue.claims : [];

    for (const signal of directSignals) addSignal(pillar, signal, rawProfileValue);
    for (const signal of profileObservations) addSignal(pillar, signal, rawProfileValue);
    for (const claim of claims) {
      if (!isRecord(claim)) continue;
      const claimAnalytics = record(claim.analytics);
      const claimProfile = record(claimAnalytics.analytical_profile);
      const claimSignals = Array.isArray(claimAnalytics.signals)
        ? claimAnalytics.signals
        : Array.isArray(claimProfile.observations)
          ? claimProfile.observations
          : [];
      for (const signal of claimSignals) addSignal(pillar, signal, claim);
    }
  }

  // Always merge the bounded canonical monitoring timeline.  The previous
  // implementation used it only when the profile list was empty, which meant
  // a single high-volume pillar (currently Compliance) could monopolize the
  // Overview even though the timeline contained observations from all pillars.
  const analytical = record(data.analytical_intelligence);
  const timeline = record(
    analytical.monitoring_timeline
      ?? asRecord(data.graphs).institutional_analytical_monitoring_timeline,
  );
  const timelinePillars = Array.isArray(timeline.pillars) ? timeline.pillars : [];
  for (const rawPillar of timelinePillars) {
    if (!isRecord(rawPillar)) continue;
    const points = Array.isArray(rawPillar.points) ? rawPillar.points : [];
    for (const rawPoint of points) addSignal(rawPillar.pillar, rawPoint);
  }

  // Keep the complete returned observation population. The command surface
  // must not select a representative observation by informativeness or
  // truncate before the timestamp-based latest selection runs.
  return rows.sort((a, b) =>
    (b.observedAtEpoch ?? -1) - (a.observedAtEpoch ?? -1)
    || a.pillar.localeCompare(b.pillar)
    || a.label.localeCompare(b.label),
  );
}

type ActivityBucket = {
  key: string;
  label: string;
  tps: number;
  das: number;
  tvs: number;
  iec: number;
  other: number;
  total: number;
};

function activityOwner(value: unknown): "TPS" | "DAS" | "TVS" | "IEC" | "OTHER" {
  const normalized = text(value, "OTHER").toUpperCase();
  if (normalized === "TPS") return "TPS";
  if (normalized === "DAS") return "DAS";
  if (normalized === "TVS") return "TVS";
  if (normalized.startsWith("IEC")) return "IEC";
  return "OTHER";
}

function activityEpoch(value: unknown): number | null {
  if (typeof value === "number" && Number.isFinite(value)) return value < 10_000_000_000 ? value * 1000 : value;
  if (typeof value !== "string" || !value.trim()) return null;
  const parsed = Date.parse(value);
  return Number.isFinite(parsed) ? parsed : null;
}

function analyticalActivity(data: DomainPayload): ActivityBucket[] {
  const analytical = record(data.analytical_intelligence);
  const timeline = record(
    analytical.monitoring_timeline
      ?? asRecord(data.graphs).institutional_analytical_monitoring_timeline,
  );
  const points: Array<{ timestamp: number; owner: "TPS" | "DAS" | "TVS" | "IEC" | "OTHER" }> = [];
  const pillars = Array.isArray(timeline.pillars) ? timeline.pillars : [];

  for (const rawPillar of pillars) {
    if (!isRecord(rawPillar)) continue;
    const rawPoints = Array.isArray(rawPillar.points) ? rawPillar.points : [];
    for (const rawPoint of rawPoints) {
      if (!isRecord(rawPoint)) continue;
      const timestamp = activityEpoch(rawPoint.observed_at ?? rawPoint.timestamp ?? rawPoint.generated_at);
      if (timestamp == null) continue;
      points.push({ timestamp, owner: activityOwner(rawPoint.owner) });
    }
  }

  // IEC source-reported observations are a separate owner lane. They are not
  // folded into TPS/DAS computed coverage or the specialist observation count.
  const iecTimeline = record(timeline.iec_source_metric_timeline);
  for (const rawPillar of Array.isArray(iecTimeline.pillars) ? iecTimeline.pillars : []) {
    if (!isRecord(rawPillar)) continue;
    for (const rawPoint of Array.isArray(rawPillar.points) ? rawPillar.points : []) {
      if (!isRecord(rawPoint)) continue;
      const timestamp = activityEpoch(rawPoint.timestamp ?? rawPoint.reported_at);
      if (timestamp != null) points.push({ timestamp, owner: "IEC" });
    }
  }

  const requestedTimezone = text(timeline.source_timezone ?? timeline.timezone ?? timeline.time_zone, "UTC");
  const byDay = new Map<string, ActivityBucket>();
  for (const point of points) {
    const date = new Date(point.timestamp);
    let key = "";
    let label = "";
    try {
      const parts = new Intl.DateTimeFormat("en-CA", { timeZone: requestedTimezone, year: "numeric", month: "2-digit", day: "2-digit" }).formatToParts(date);
      const part = (type: string) => parts.find((item) => item.type === type)?.value ?? "00";
      key = `${part("year")}-${part("month")}-${part("day")}`;
      label = new Intl.DateTimeFormat(undefined, { timeZone: requestedTimezone, month: "short", day: "numeric" }).format(date);
    } catch {
      key = date.toISOString().slice(0, 10);
      label = new Intl.DateTimeFormat(undefined, { timeZone: "UTC", month: "short", day: "numeric" }).format(date);
    }
    const bucket = byDay.get(key) ?? {
      key,
      label,
      tps: 0,
      das: 0,
      tvs: 0,
      iec: 0,
      other: 0,
      total: 0,
    };
    bucket.total += 1;
    bucket[point.owner === "TPS" ? "tps" : point.owner === "DAS" ? "das" : point.owner === "TVS" ? "tvs" : point.owner === "IEC" ? "iec" : "other"] += 1;
    byDay.set(key, bucket);
  }

  return [...byDay.values()].sort((a, b) => a.key.localeCompare(b.key));
}

function latestConditionSignals(rows: SignalRow[], limit = 6): SignalRow[] {
  // A card is called latest only when its source observation has an explicit
  // timestamp. Untimestamped values remain in the canonical register but are
  // not promoted into a recency claim by the Overview.
  const timestamped = rows.filter((row) => row.observedAtEpoch !== null);
  const ranked = [...timestamped].sort((a, b) =>
    (b.observedAtEpoch ?? 0) - (a.observedAtEpoch ?? 0)
    || a.pillar.localeCompare(b.pillar)
    || a.label.localeCompare(b.label),
  );
  const selected: SignalRow[] = [];
  const seenPillars = new Set<string>();
  for (const row of ranked) {
    if (seenPillars.has(row.pillar)) continue;
    selected.push(row);
    seenPillars.add(row.pillar);
    if (selected.length >= limit) break;
  }
  return selected;
}

function verificationSummary(data: DomainPayload, analytical: RecordValue) {
  const canonical = record(analytical.verification_summary);
  if (Object.keys(canonical).length) {
    const canonicalRows = Array.isArray(canonical.component_classes) ? canonical.component_classes : [];
    const labelByCanonical = Object.fromEntries(Object.values(TVS_COMPONENTS).map((item) => [item.canonical, item.label]));
    const componentRows = Object.entries(TVS_COMPONENTS).map(([key, descriptor]) => {
      const item = canonicalRows.find((candidate) => isRecord(candidate) && String(candidate.component ?? "").toUpperCase() === descriptor.canonical);
      const stateCounts = record(isRecord(item) ? item.assessment_state_counts : undefined) as Record<string, number>;
      const observed = Number(isRecord(item) ? item.observed_count ?? 0 : 0);
      const assessed = Number(isRecord(item) ? item.assessed_count ?? 0 : 0);
      const notAssessed = Number(isRecord(item) ? item.not_assessed_count ?? stateCounts.NOT_ASSESSED ?? 0 : 0);
      return { key, label: labelByCanonical[descriptor.canonical] ?? descriptor.label, observed, available: assessed, assessed, notAssessed, states: stateCounts };
    });
    return {
      contexts: Number(canonical.claim_version_context_count ?? 0),
      certificates: Number(canonical.distinct_certificate_count ?? 0),
      scoreAvailable: Number(canonical.score_available_context_count ?? 0),
      componentObservationCount: Number(canonical.component_observation_count ?? 0),
      unscopedContextRecords: Number(canonical.unscoped_context_record_count ?? 0),
      states: record(canonical.state_distribution),
      componentRows,
      source: text(canonical.source, "Canonical TVS summary"),
      countingBasis: text(canonical.counting_basis, "Canonical count basis not supplied"),
    };
  }
  const states: Record<string, number> = {};
  const components: Record<string, { observed: number; available: number; assessed: number; notAssessed: number; states: Record<string, number> }> = {};
  const contextKeys = new Set<string>();
  let contexts = 0;
  let certificates = 0;
  let scoreAvailable = 0;

  const consume = (verification: RecordValue, identity?: RecordValue) => {
    const hasContext = Boolean(
      verification.state
      || verification.band
      || verification.score !== undefined
      || verification.verification_state
      || verification.verification_band
      || verification.available === true
      || Object.keys(record(verification.component_states)).length
      || Object.keys(record(verification.component_details)).length
      || (Array.isArray(verification.components) && verification.components.length),
    );
    if (hasContext) {
      const contextKey = [
        identity?.pillar ?? "",
        identity?.claim_id ?? "",
        identity?.version_number ?? "",
        verification.certificate_id ?? "",
        verification.verification_state ?? verification.state ?? verification.verification_band ?? verification.band ?? "",
      ].join("|");
      if (!contextKeys.has(contextKey)) {
        contextKeys.add(contextKey);
        contexts += 1;
      }
    }
    if (verification.certificate_id) certificates += 1;
    if (verification.score !== undefined || verification.verification_score !== undefined) scoreAvailable += 1;

    const state = text(
      verification.state
        ?? verification.verification_state
        ?? verification.band
        ?? verification.verification_band,
      "Not observed",
    );
    states[state] = (states[state] ?? 0) + 1;

    const rawComponents = Array.isArray(verification.components)
      ? verification.components
      : Object.entries(record(verification.components)).map(([component, value]) => ({ component, value }));
    const componentStates = record(verification.component_states);
    const componentDetails = record(verification.component_details);
    const componentScores = record(verification.component_scores);

    for (const key of Object.keys(TVS_COMPONENTS)) {
      const canonical = TVS_COMPONENTS[key].canonical;
      let observed = rawComponents.some(
        (item) => isRecord(item) && String(item.component ?? "").toUpperCase() === canonical,
      );
      const possibleKeys = key === "REVIEW"
        ? [canonical, canonical.toLowerCase(), key, key.toLowerCase(), "reviews", "review", "independent_review", "independent_reviews"]
        : key === "DISPUTE"
          ? [canonical, canonical.toLowerCase(), key, key.toLowerCase(), "disputes", "dispute", "dispute_resolution"]
          : [canonical, canonical.toLowerCase(), key, key.toLowerCase()];
      const scoreFallback = key === "REVIEW"
        ? verification.review_score
        : key === "DISPUTE"
          ? verification.dispute_score
          : undefined;
      const maximumFallback = key === "REVIEW"
        ? verification.review_maximum
        : key === "DISPUTE"
          ? verification.dispute_maximum
          : undefined;
      const stateFallback = key === "REVIEW"
        ? verification.review_state ?? verification.review_status
        : key === "DISPUTE"
          ? verification.dispute_state ?? verification.dispute_status
          : undefined;
      const rawState = possibleKeys
        .map((candidate) => componentStates[candidate] ?? componentDetails[candidate] ?? componentScores[candidate])
        .find((value) => value !== undefined);
      observed = observed || rawState !== undefined || scoreFallback !== undefined || maximumFallback !== undefined || stateFallback !== undefined;
      if (!observed) continue;

      const display = TVS_COMPONENTS[key].label;
      components[display] ??= { observed: 0, available: 0, assessed: 0, notAssessed: 0, states: {} };
      components[display].observed += 1;
      const componentRecord = rawComponents.find(
        (item) => isRecord(item) && String(item.component ?? "").toUpperCase() === canonical,
      );
      const componentDetail = record(
        componentDetails[canonical] ?? componentDetails[canonical.toLowerCase()] ?? componentDetails[key] ?? componentDetails[key.toLowerCase()],
      );
      const normalized = text(
        componentRecord?.assessment_state
          ?? componentDetail.assessment_state
          ?? stateFallback
          ?? rawState
          ?? componentRecord?.value
          ?? (scoreFallback !== undefined || maximumFallback !== undefined ? "ASSESSED" : undefined),
        "Not assessed",
      );
      components[display].states[normalized] = (components[display].states[normalized] ?? 0) + 1;
      if (/^(ASSESSED|COMPLETE|COMPLETED|VERIFIED|CERTIFIED|SUPPORTED|STRONG|CLEAR)$/i.test(normalized)) {
        components[display].available += 1;
        components[display].assessed += 1;
      } else if (normalized.trim().toUpperCase().replace(/[ -]+/g, "_") === "NOT_ASSESSED") {
        components[display].notAssessed += 1;
      }
    }
  };

  const consumeProfile = (pillar: string, rawProfile: RecordValue) => {
    const baseIdentity: RecordValue = { pillar };
    const profileVerification = record(rawProfile.verification);
    if (Object.keys(profileVerification).length) consume(profileVerification, baseIdentity);

    const claims = Array.isArray(rawProfile.claims) ? rawProfile.claims : [];
    for (const claim of claims) {
      if (!isRecord(claim)) continue;
      const identity = { pillar, claim_id: claim.claim_id, version_number: claim.version_number };
      const verification = Object.keys(record(claim.verification)).length
        ? record(claim.verification)
        : record(record(record(claim.analytics).analytical_profile).verification);
      if (Object.keys(verification).length) consume(verification, identity);
    }
  };

  const profiles = isRecord(data.pillar_intelligence) ? data.pillar_intelligence : {};
  for (const [pillar, rawProfileValue] of Object.entries(profiles)) {
    if (isRecord(rawProfileValue)) consumeProfile(pillar, rawProfileValue);
  }

  // Lower-pillar state is another canonical bounded verification surface. This
  // is important during the transition where the analytical profile contains
  // the state/band but the nested component map is carried one level higher.
  const crossPillarSubdomain = record(record(data.subdomains)["cross-pillar-state"]);
  const crossPillarPayload = record(
    crossPillarSubdomain.data
      ?? crossPillarSubdomain.subdomain
      ?? crossPillarSubdomain,
  );
  const workspaceMonitoring = record(data.workspace_claim_monitoring);
  const workspacePillarProfiles = record(workspaceMonitoring.pillar_intelligence);

  const canonicalCandidates = [
    record(data.canonical_state).pillar_states,
    record(data.state).pillar_states,
    record(data.canonical_state).pillars,
    record(data.state).pillars,
    crossPillarPayload.pillar_states,
    crossPillarPayload.pillars,
    crossPillarPayload.items,
  ];
  for (const candidate of canonicalCandidates) {
    if (!Array.isArray(candidate)) continue;
    for (const rawPillar of candidate) {
      if (!isRecord(rawPillar)) continue;
      const pillar = text(rawPillar.pillar ?? rawPillar.name, "");
      const verification = record(rawPillar.verification);
      if (Object.keys(verification).length) consume(verification, {
        pillar,
        claim_id: rawPillar.claim_id,
        version_number: rawPillar.version_number,
      });
    }
  }

  // Workspace monitoring carries the exact lower-pillar claim/version rows used
  // by the command hierarchy. Prefer it as an additional bounded canonical
  // source for TVS context and component metadata when the compact pillar profile
  // is intentionally summarized.
  for (const [pillar, rawProfileValue] of Object.entries(workspacePillarProfiles)) {
    if (!isRecord(rawProfileValue)) continue;
    const claims = Array.isArray(rawProfileValue.claims) ? rawProfileValue.claims : [];
    for (const claim of claims) {
      if (!isRecord(claim)) continue;
      const verification = record(claim.verification);
      if (Object.keys(verification).length) {
        consume(verification, {
          pillar,
          claim_id: claim.claim_id,
          version_number: claim.version_number,
        });
      }
    }
  }

  const componentRows = Object.entries(TVS_COMPONENTS).map(([key, descriptor]) => ({
    key,
    label: descriptor.label,
    ...(components[descriptor.label] ?? { observed: 0, available: 0, assessed: 0, notAssessed: 0, states: {} }),
  }));
  return { contexts, certificates, scoreAvailable, states, componentRows, componentObservationCount: componentRows.reduce((sum, row) => sum + row.observed, 0), unscopedContextRecords: 0, source: "FRONTEND_COMPATIBILITY_FALLBACK", countingBasis: "DEDUPLICATED_INPUT_CANDIDATES" };
}

function materializationSummary(data: DomainPayload) {
  const profiles = isRecord(data.pillar_intelligence) ? data.pillar_intelligence : {};
  const workspaceMonitoring = record(data.workspace_claim_monitoring);
  let analytics = 0;
  let verification = 0;
  let latest: string | null = null;

  for (const rawProfile of Object.values(profiles)) {
    if (!isRecord(rawProfile)) continue;
    const claims = Array.isArray(rawProfile.claims) ? rawProfile.claims : [];
    if (claims.length) {
      for (const claim of claims) {
        if (!isRecord(claim)) continue;
        const claimAnalytics = record(claim.analytics);
        const analyticsProfile = record(claimAnalytics.analytical_profile);
        const signalCount = Number(
          claimAnalytics.total_canonical_signals_current
            ?? analyticsProfile.observation_count
            ?? claimAnalytics.signal_count
            ?? 0,
        );
        if (signalCount > 0) analytics += 1;
        const verificationContext = Object.keys(record(claim.verification)).length
          ? record(claim.verification)
          : record(analyticsProfile.verification);
        if (Object.keys(verificationContext).length) verification += 1;
        const timestamp = analyticsProfile.generated_at ?? claimAnalytics.generated_at ?? claim.snapshot_generated_at;
        if (typeof timestamp === "string" && (!latest || Date.parse(timestamp) > Date.parse(latest))) latest = timestamp;
      }
    } else {
      const analyticsProfile = record(record(rawProfile.analytics).analytical_profile);
      const signalCount = Number(
        record(rawProfile.analytics).total_canonical_signals_current
          ?? analyticsProfile.observation_count
          ?? record(rawProfile.analytics).signal_count
          ?? 0,
      );
      if (signalCount > 0) analytics += 1;
      const verificationContext = Object.keys(record(rawProfile.verification)).length
        ? record(rawProfile.verification)
        : record(analyticsProfile.verification);
      if (Object.keys(verificationContext).length) verification += 1;
      const timestamp = analyticsProfile.generated_at ?? record(rawProfile.analytics).generated_at;
      if (typeof timestamp === "string" && (!latest || Date.parse(timestamp) > Date.parse(latest))) latest = timestamp;
    }
  }

  const metadata = {
    ...record(data.metadata),
    ...record(record(data.trust_intelligence).metadata),
    ...record(record(data.elite_analytics).metadata),
  };
  const canonicalVerification = record(record(data.analytical_intelligence).verification_summary);
  const canonicalVerificationCount = canonicalVerification.claim_version_context_count;
  const hasCanonicalVerificationSummary = typeof canonicalVerificationCount === "number"
    && Number.isFinite(canonicalVerificationCount);
  const verificationContextCount = hasCanonicalVerificationSummary ? canonicalVerificationCount : null;
  const currentRaw = workspaceMonitoring.materialized_claim_versions ?? metadata.materialized_claim_versions;
  const unresolvedRaw = workspaceMonitoring.unresolved_claim_versions ?? metadata.unresolved_claim_versions;
  const currentNumber = currentRaw == null || currentRaw === "" ? null : Number(currentRaw);
  const unresolvedNumber = unresolvedRaw == null || unresolvedRaw === "" ? null : Number(unresolvedRaw);
  const current = currentNumber !== null && Number.isFinite(currentNumber) ? currentNumber : "Not supplied";
  const unresolved = unresolvedNumber !== null && Number.isFinite(unresolvedNumber) ? unresolvedNumber : "Not supplied";

  const workspaceLatest =
    typeof workspaceMonitoring.latest_observed_at === "string"
      ? workspaceMonitoring.latest_observed_at
      : typeof workspaceMonitoring.last_observed_at === "string"
        ? workspaceMonitoring.last_observed_at
        : null;

  return {
    current,
    unresolved,
    analytics,
    verification: hasCanonicalVerificationSummary ? verificationContextCount : verification,
    latest:
      workspaceLatest
      ?? latest
      ?? (typeof metadata.generated_at === "string" ? metadata.generated_at : null),
    latestBasis: workspaceLatest
      ? "Workspace monitoring last-observed timestamp"
      : latest
        ? "Producer-generated analytical profile timestamp; not an observation time"
        : typeof metadata.generated_at === "string"
          ? "Overview projection generated-at timestamp"
          : "No source timestamp supplied",
    projectionVersion:
      metadata.projection_version
      ?? data.projection_version
      ?? record(data.trust_intelligence).projection_version
      ?? "Not supplied",
    snapshotId:
      metadata.snapshot_id
      ?? data.snapshot_id
      ?? record(data.trust_intelligence).snapshot_id
      ?? "Not supplied",
  };
}

export default function TrustIntelligenceAnalyticalOverview({
  analytical,
  data,
}: {
  analytical: RecordValue;
  data: DomainPayload;
}) {
  const owners = record(analytical.analytics_owners);
  const ownersComplete = analytical.analytics_owners_population_complete !== false
    && isRecord(analytical.analytics_owners);
  const pillarProfiles = record(analytical.pillar_profiles);
  const pillarCount = Number(analytical.pillar_count ?? Object.keys(pillarProfiles).length);
  const coveredRaw = analytical.pillars_with_analytics;
  const covered = typeof coveredRaw === "number" && Number.isFinite(coveredRaw) ? coveredRaw : null;
  const observationsRaw = analytical.total_observation_count;
  const observations = typeof observationsRaw === "number" && Number.isFinite(observationsRaw) ? observationsRaw : null;
  const computedRaw = analytical.computed_observation_count;
  const computed = typeof computedRaw === "number" && Number.isFinite(computedRaw) ? computedRaw : null;
  const backendVerificationComponents = Number(analytical.verification_component_observation_count ?? 0);
  const signals = useMemo(() => profileSignals(data), [data]);
  const verification = useMemo(() => verificationSummary(data, analytical), [data, analytical]);
  const materialization = useMemo(() => materializationSummary(data), [data]);
  const observedVerificationComponents = verification.componentObservationCount
    ?? verification.componentRows.reduce((sum, row) => sum + Number(row.observed || 0), 0);
  const verificationComponents = verification.componentObservationCount !== undefined
    ? verification.componentObservationCount
    : Math.max(backendVerificationComponents, observedVerificationComponents);
  const iec = record(analytical.iec_source_metrics);
  const iecSummary = record(iec.summary);
  const iecStatus = text(iec.status, "NOT_YET_MATERIALIZED").toUpperCase();
  const iecRecords = Number(iecSummary.source_metric_records ?? 0);
  const iecEligible = Number(iecSummary.eligible_supporting ?? 0);
  const iecDisclosed = Number(iecSummary.eligible_values_disclosed ?? 0);
  const iecGraphable = Number(iecSummary.diagnostic_graphable_source_reported_observations ?? 0);
  const iecItems = Array.isArray(iec.items) ? iec.items.filter(isRecord) : [];
  const computedCoverage = record(analytical.computed_coverage);
  const denominatorRaw = computedCoverage.denominator ?? observations;
  const computedDenominator = typeof denominatorRaw === "number" && Number.isFinite(denominatorRaw) ? denominatorRaw : null;
  const numeratorRaw = computedCoverage.numerator ?? computed;
  const computedNumerator = typeof numeratorRaw === "number" && Number.isFinite(numeratorRaw) ? numeratorRaw : null;
  const computedPercentage = typeof computedCoverage.percentage === "number" && Number.isFinite(computedCoverage.percentage)
    ? computedCoverage.percentage
    : null;
  const computedCoverageDetail = computedNumerator !== null && computedDenominator !== null
    ? `${computedNumerator.toLocaleString("en-US")} / ${computedDenominator.toLocaleString("en-US")} canonical observations${computedPercentage !== null ? ` · ${computedPercentage}%` : " · coverage rate not established"}`
    : "Coverage not established because one or more canonical observation populations or counts were not supplied.";

  return (
    <>
      <SectionCard
        title="Analytical intelligence coverage"
        description="Canonical TPS/DAS outputs, TVS verification context and IEC source-reported metric inventory are presented as separate evidence populations. Institutional Trust does not recalculate specialist metrics or promote IEC values to independently verified outputs."
        className="mt-5"
      >
        <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-7">
          <MetricCard label="Pillars with analytics" value={covered === null ? "Not supplied" : `${covered} / ${pillarCount || 11}`} accent="teal" detail="Count shown only when the canonical claim population is complete" />
          <MetricCard label="Observations" value={observations === null ? "Not supplied" : observations} accent="blue" detail="Canonical observations across the selected claim/version population" />
          <MetricCard
            label="Computed observations"
            value={computed === null ? "Not supplied" : computed}
            accent="cyan"
            detail={computedCoverageDetail}
          />
          <MetricCard label="TPS" value={ownersComplete ? Number(owners.TPS ?? 0) : "Not supplied"} accent="blue" detail="Source-owned observation count; zero is shown only when the owner population is complete" />
          <MetricCard label="DAS" value={ownersComplete ? Number(owners.DAS ?? 0) : "Not supplied"} accent="teal" detail="Source-owned observation count; zero is shown only when the owner population is complete" />
          <MetricCard label="TVS component records" value={`${verificationComponents} observed`} accent="amber" detail="Canonical TVS component observations; not an assessment-quality score" />
          <MetricCard label="IEC source metrics" value={iecStatus === "NOT_YET_MATERIALIZED" ? "Not yet materialized" : iecRecords} accent="slate" detail={`${iecEligible.toLocaleString("en-US")} eligible · ${iecDisclosed.toLocaleString("en-US")} disclosed · separate from computed coverage`} />
        </div>
        <p className="mt-3 text-[11px] leading-5 text-slate-600">TPS and DAS figures are producer-owned observation counts, not pillar rankings. Computed coverage is the computed-observation numerator divided by the canonical observation denominator. IEC source-reported records are a separate population: disclosure, scope eligibility and mapping status do not establish independent verification. These counts are not added to the TPS/DAS computed denominator.</p>

        <TrustIntelligenceAnalyticalCommandGraphs analytical={analytical} />
      </SectionCard>

      <SectionCard
        title="Analytical activity & current condition"
        description="The Overview summarizes source-owned TPS, DAS and TVS activity. Latest-condition cards use the best available source timestamp: observation/period time takes precedence, and producer materialization time is labelled explicitly."
        className="mt-5"
      >
        {(() => {
          const activity = analyticalActivity(data);
          const visibleActivity = activity.slice(-7);
          const timeline = record(analytical.monitoring_timeline ?? record(data.graphs).institutional_analytical_monitoring_timeline);
          const timelineTimezone = text(timeline.source_timezone ?? timeline.timezone ?? timeline.time_zone, "UTC display fallback; source timezone not supplied");
          const latest = latestConditionSignals(signals.filter((signal) => ["TPS", "DAS"].includes(signal.owner.toUpperCase())), 8);
          const latestTvs = latestConditionSignals(signals.filter((signal) => signal.owner.toUpperCase() === "TVS"), 4);
          const maxTotal = Math.max(1, ...visibleActivity.map((bucket) => bucket.total));
          return (
            <>
              <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-4 sm:p-5">
                <div className="flex items-center justify-between gap-3">
                  <div>
                    <div className="text-[9px] font-semibold uppercase tracking-[0.16em] text-slate-500">Recent canonical analytical activity</div>
                    <div className="mt-1 text-xs text-slate-600">Observation activity by owner; this view does not calculate or rank specialist metrics.</div>
                    <div className="mt-1 text-[9px] text-slate-500">{activity.length ? `Retained window: ${activity[0].key} – ${activity[activity.length - 1].key} · ${activity.length} populated event days · showing ${visibleActivity.length} latest` : "No timestamped event days"} · {timelineTimezone}. Unobserved dates are omitted, not zero.</div>
                  </div>
                  <div className="hidden items-center gap-3 text-[9px] font-semibold uppercase tracking-[0.1em] text-slate-500 sm:flex">
                    <span className="inline-flex items-center gap-1.5"><i className="h-2 w-2 rounded-full bg-sky-400" />TPS</span>
                    <span className="inline-flex items-center gap-1.5"><i className="h-2 w-2 rounded-full bg-teal-400" />DAS</span>
                    <span className="inline-flex items-center gap-1.5"><i className="h-2 w-2 rounded-full bg-amber-400" />TVS</span>
                    <span className="inline-flex items-center gap-1.5"><i className="h-2 w-2 rounded-full bg-indigo-500" />IEC source-reported</span>
                  </div>
                </div>
                {visibleActivity.length ? (
                  <div className="mt-5 grid grid-cols-7 items-end gap-2">
                    {visibleActivity.map((bucket) => (
                      <div key={bucket.key} className="min-w-0">
                        <div className="flex h-28 items-end justify-center rounded-md bg-white px-1.5 py-2 ring-1 ring-slate-200">
                          <div className="flex h-full w-full max-w-[40px] flex-col justify-end gap-0.5">
                            {bucket.tps ? <div className="w-full rounded-t bg-sky-400" style={{ height: `${Math.max(4, (bucket.tps / maxTotal) * 100)}%` }} title={`TPS: ${bucket.tps}`} /> : null}
                            {bucket.das ? <div className="w-full rounded-t bg-teal-400" style={{ height: `${Math.max(4, (bucket.das / maxTotal) * 100)}%` }} title={`DAS: ${bucket.das}`} /> : null}
                            {bucket.tvs ? <div className="w-full rounded-t bg-amber-400" style={{ height: `${Math.max(4, (bucket.tvs / maxTotal) * 100)}%` }} title={`TVS: ${bucket.tvs}`} /> : null}
                            {bucket.iec ? <div className="w-full rounded-t bg-indigo-500" style={{ height: `${Math.max(4, (bucket.iec / maxTotal) * 100)}%` }} title={`IEC source-reported: ${bucket.iec}`} /> : null}
                            {bucket.other ? <div className="w-full rounded-t bg-slate-400" style={{ height: `${Math.max(4, (bucket.other / maxTotal) * 100)}%` }} title={`Other: ${bucket.other}`} /> : null}
                          </div>
                        </div>
                        <div className="mt-2 text-center text-[10px] font-semibold text-slate-700">{bucket.label}</div>
                        <div className="mt-0.5 text-center text-[9px] font-medium text-slate-500">{bucket.total} obs.</div>
                      </div>
                    ))}
                  </div>
                ) : (
                  <div className="mt-4 rounded-lg border border-dashed border-slate-300 bg-white px-4 py-6 text-center text-xs text-slate-500">No canonical analytical activity timestamps are currently supplied.</div>
                )}
              </div>

              <div className="mt-4">
                <div className="flex items-center justify-between gap-3">
                  <div>
                    <div className="text-[11px] font-semibold uppercase tracking-[0.14em] text-slate-700">Latest TPS / DAS analytical outputs</div>
                    <div className="mt-1 text-sm text-slate-600">One most recent timestamped specialist output per represented pillar. TVS component records and IEC source-reported metrics are inspected in separate lanes below.</div>
                  </div>
                </div>
                {latest.length ? (
                  <div className="mt-3 grid gap-3 md:grid-cols-2 xl:grid-cols-3">
                    {latest.map((signal) => (
                      <div key={`${signal.pillar}:${signal.key}:${signal.timeframe}`} className="rounded-xl border border-slate-200 bg-white p-3.5">
                        <div className="flex items-start justify-between gap-2">
                          <div className="min-w-0">
                            <div className="text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500">{titleCase(signal.pillar)}</div>
                            <div className="mt-1 truncate text-[11px] font-semibold text-slate-950">{signal.label}</div>
                          </div>
                          <span className="rounded-md border border-slate-200 bg-slate-50 px-2 py-1 text-[9px] font-semibold uppercase tracking-[0.08em] text-slate-600">{signal.owner}</span>
                        </div>
                        <div className="mt-3 flex items-baseline justify-between gap-3">
                          <div className="text-base font-semibold tabular-nums text-slate-950">{valueText(signal.value)}{signal.unit ? <span className="ml-1 text-[10px] font-medium text-slate-500">{signal.unit}</span> : null}</div>
                          <div className="text-right text-[10px] leading-4 text-slate-500">{signal.timeframe}</div>
                        </div>
                        <div className="mt-2 border-t border-slate-100 pt-2 text-[9px] text-slate-500">
                          <div className="flex flex-wrap items-center justify-between gap-2"><span>{titleCase(signal.state)}</span><span>{signal.owner} · {signal.source}</span></div>
                          <div className="mt-1 text-[10px] text-slate-500">Observed at {signal.observedAt ? `${signal.timestampBasis}: ${new Date(signal.observedAtEpoch as number).toLocaleString()}` : "timestamp not supplied"}{signal.claimId ? ` · Claim ${signal.claimId}` : ""}{signal.versionNumber ? ` · Version ${signal.versionNumber}` : ""}{signal.snapshotId ? ` · Snapshot ${signal.snapshotId}` : ""}</div>
                        </div>
                      </div>
                    ))}
                  </div>
                ) : (
                  <div className="mt-3 rounded-lg border border-dashed border-slate-300 bg-slate-50 px-4 py-6 text-center text-xs text-slate-500">No timestamped TPS/DAS observations are available. IEC and TVS records are not substituted for specialist analytical outputs.</div>
                )}
              </div>

              <div className="mt-5 rounded-xl border border-indigo-200 bg-indigo-50/40 p-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <h3 className="text-[12px] font-semibold text-slate-900">IEC source-reported metric observations</h3>
                    <p className="mt-1 text-[11px] leading-5 text-slate-600">Source-native reported values and evidence references. Values are displayed only where disclosure is permitted; records are not independently verified by appearing here.</p>
                  </div>
                  <span className="rounded-md border border-indigo-200 bg-white px-2.5 py-1 text-[10px] font-semibold uppercase tracking-wide text-indigo-800">{titleCase(iecStatus)}</span>
                </div>
                <div className="mt-3 grid gap-2 sm:grid-cols-2 xl:grid-cols-4">
                  {[
                    ["Inventory records", iecSummary.source_metric_records],
                    ["Eligible supporting", iecSummary.eligible_supporting],
                    ["Eligible values disclosed", iecSummary.eligible_values_disclosed],
                    ["Diagnostic graphable", iecSummary.diagnostic_graphable_source_reported_observations],
                  ].map(([label, value]) => <div key={String(label)} className="rounded-lg border border-indigo-100 bg-white px-3 py-2"><div className="text-[10px] font-medium uppercase tracking-wide text-slate-500">{String(label)}</div><div className="mt-1 text-lg font-semibold tabular-nums text-slate-950">{value == null ? "Not supplied" : Number(value).toLocaleString("en-US")}</div></div>)}
                </div>
                {iecItems.length ? <div className="mt-3 grid gap-2 md:grid-cols-2 xl:grid-cols-3">
                  {iecItems.slice(0, 9).map((item, index) => <div key={`${String(item.evidence_id ?? "source")}:${String(item.claim_id ?? "")}:${index}`} className="rounded-lg border border-slate-200 bg-white p-3">
                    <div className="flex items-start justify-between gap-2"><div className="min-w-0"><div className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">{titleCase(item.pillar, "Pillar not supplied")}</div><div className="mt-1 text-[13px] font-semibold text-slate-950">{text(item.label ?? item.native_key ?? item.source_metric_key, "Source metric")}</div></div><span className="rounded border border-indigo-200 bg-indigo-50 px-2 py-1 text-[9px] font-semibold text-indigo-800">IEC</span></div>
                    <div className="mt-2 text-base font-semibold text-slate-950">{item.value_disclosed === true && item.source_reported_value != null ? valueText(item.source_reported_value) : "Value withheld / not disclosed"}<span className="ml-1 text-[11px] font-medium text-slate-500">{text(item.currency ?? item.unit, "")}</span></div>
                    <div className="mt-2 space-y-1 text-[10px] text-slate-600"><div>Evidence: {text(item.evidence_id)}</div><div>Reported: {text(item.reported_at, "Timestamp not supplied")}</div><div>Claim {text(item.claim_id)} · Version {text(item.version_number)}</div><div>Scope: {titleCase(item.scope_status ?? (item.scope_eligible === true ? "ELIGIBLE" : "NOT_ESTABLISHED"))} · Mapping: {titleCase(item.mapping_status ?? "Not supplied")}</div></div>
                  </div>)}
                </div> : <div className="mt-3 rounded-lg border border-dashed border-indigo-200 bg-white px-3 py-4 text-center text-[11px] text-slate-600">{iecStatus === "NOT_YET_MATERIALIZED" ? "Existing claim/version projections do not yet carry the IEC source-metric inventory. Re-materialize the affected claim versions through Claim Operations to populate this lane." : "No IEC source-metric items are available in the selected projection."}</div>}
                {Number(iecItems.length) > 9 ? <div className="mt-2 text-[10px] text-slate-500">Showing 9 of {iecItems.length} recent inventory items; inspect the canonical IEC inventory for the full population.</div> : null}
              </div>

              <div className="mt-5 rounded-xl border border-amber-200 bg-amber-50/40 p-4">
                <h3 className="text-[12px] font-semibold text-slate-900">TVS verification-component activity</h3>
                <p className="mt-1 text-[11px] text-slate-600">This is verification activity, not a latest analytical metric.</p>
                {latestTvs.length ? <div className="mt-3 grid gap-2 md:grid-cols-2 xl:grid-cols-4">{latestTvs.map((signal) => <div key={`${signal.pillar}:${signal.key}:${signal.claimId}:${signal.versionNumber}`} className="rounded-lg border border-amber-100 bg-white p-3"><div className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">{titleCase(signal.pillar)}</div><div className="mt-1 text-[13px] font-semibold text-slate-950">{signal.label}</div><div className="mt-2 text-[12px] font-semibold text-slate-800">{titleCase(signal.state)}</div><div className="mt-1 text-[10px] text-slate-500">{signal.observedAt ? new Date(signal.observedAtEpoch as number).toLocaleString() : "Timestamp not supplied"} · Claim {signal.claimId || "Not supplied"} · v{signal.versionNumber || "?"}</div></div>)}</div> : <div className="mt-3 text-[11px] text-slate-600">No timestamped TVS component activity records are available in this projection.</div>}
              </div>
            </>
          );
        })()}
      </SectionCard>

      <SectionCard
        title="Temporal analytical change context"
        description="Temporal Trust remains authoritative for materiality, affected-scope resolution and revalidation. The Overview only exposes the governed observations already supplied by the temporal layer."
        className="mt-5"
      >
        {(() => {
          const subdomains = isRecord(data.subdomains) ? data.subdomains : {};
          const rawChange = asRecord(
            data.material_change ??
              subdomains["material-change"] ??
              subdomains["TI-06"],
          );
          const temporal = asRecord(data.temporal_context);
          const workspaceTemporal = record(data.workspace_temporal_monitoring);
          const temporalDistribution = record(workspaceTemporal.temporal_state_distribution);
          const stateDistribution = record(temporalDistribution.state_distribution);
          const requestCounts = record(workspaceTemporal.request_status_counts);
          const triggerEvents = Array.isArray(workspaceTemporal.trigger_events) ? workspaceTemporal.trigger_events.filter(isRecord) : [];
          const priorState = temporal.prior_state ?? rawChange.previous_state;
          const statePopulation = temporalDistribution.population_count;
          const materialCount = typeof workspaceTemporal.material_event_count === "number" ? workspaceTemporal.material_event_count : null;
          const workspaceDetermination = record(workspaceTemporal.determination);
          const determinationLabel = titleCase(workspaceDetermination.state ?? workspaceTemporal.determination_state, "Not established");
          return (
            <>
              <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-5">
                <MetricCard label="Prior governed state" value={priorState ?? "Not established"} accent="slate" detail="Prior Institutional Trust determination; not a Temporal Trust claim state" />
                <MetricCard label="Workspace claim states" value={statePopulation == null ? "Not supplied" : Number(statePopulation).toLocaleString("en-US")} accent="blue" detail="Persisted claim/version state rows in the Temporal Trust ledger" />
                <MetricCard label="Formal trigger events" value={workspaceTemporal.trigger_event_count == null ? "Not supplied" : Number(workspaceTemporal.trigger_event_count).toLocaleString("en-US")} accent="slate" detail="Formal Temporal Trust trigger events; observation-only records are excluded" />
                <MetricCard label="Material events" value={materialCount == null ? "Not supplied" : materialCount} accent="amber" />
                <MetricCard label="Workspace revalidation" value={determinationLabel} accent="teal" detail="Formal workspace determination supplied by Temporal Trust" />
              </div>
              <div className="mt-4 rounded-xl border border-slate-200 bg-slate-50 p-3.5">
                <div className="flex flex-wrap items-center justify-between gap-2"><h3 className="text-[12px] font-semibold text-slate-900">Workspace temporal-state catalogue</h3><span className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">Owner: Temporal Trust</span></div>
                <div className="mt-2 grid gap-2 sm:grid-cols-2 xl:grid-cols-4">
                  <div className="rounded-lg border border-slate-200 bg-white px-3 py-2"><div className="text-[10px] uppercase tracking-wide text-slate-500">Claims in state ledger</div><div className="mt-1 text-lg font-semibold">{temporalDistribution.population_count == null ? "Not supplied" : Number(temporalDistribution.population_count).toLocaleString("en-US")}</div></div>
                  <div className="rounded-lg border border-slate-200 bg-white px-3 py-2"><div className="text-[10px] uppercase tracking-wide text-slate-500">Open requests</div><div className="mt-1 text-lg font-semibold">{workspaceTemporal.open_request_count == null ? "Not supplied" : Number(workspaceTemporal.open_request_count).toLocaleString("en-US")}</div></div>
                  <div className="rounded-lg border border-slate-200 bg-white px-3 py-2"><div className="text-[10px] uppercase tracking-wide text-slate-500">Material events</div><div className="mt-1 text-lg font-semibold">{workspaceTemporal.material_event_count == null ? "Not supplied" : Number(workspaceTemporal.material_event_count).toLocaleString("en-US")}</div></div>
                  <div className="rounded-lg border border-slate-200 bg-white px-3 py-2"><div className="text-[10px] uppercase tracking-wide text-slate-500">Formal determination</div><div className="mt-1 text-[13px] font-semibold">{titleCase(record(workspaceTemporal.revalidation_state).state ?? "NOT_ESTABLISHED")}</div></div>
                </div>
                <div className="mt-3"><div className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">Persisted claim temporal-state distribution</div>{Object.keys(stateDistribution).length ? <div className="mt-2 flex flex-wrap gap-2">{Object.entries(stateDistribution).map(([key, count]) => <span key={key} className="rounded-md border border-slate-200 bg-white px-2.5 py-1.5 text-[11px] font-medium text-slate-700">{titleCase(key)} · {Number(count).toLocaleString("en-US")}</span>)}</div> : <div className="mt-2 text-[11px] text-slate-500">No claim temporal-state population is established in the workspace ledger.</div>}</div>
                <div className="mt-3"><div className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">Temporal state reference</div><div className="mt-2 grid gap-2 sm:grid-cols-2 xl:grid-cols-3">{[["CURRENT", "The persisted claim/version temporal state is current; this does not mean the underlying claim is permanently valid."], ["REVALIDATION_REQUIRED", "Temporal Trust has recorded a formal revalidation requirement for the claim/version."], ["NOT_REQUIRED / REVALIDATION_NOT_REQUIRED", "An explicit non-revalidation state. Displayed only when that state is persisted by the source; it is not inferred from missing data."]].map(([state, definition]) => <div key={state} className="rounded-lg border border-slate-200 bg-white p-2.5"><div className="text-[10px] font-semibold uppercase tracking-wide text-slate-800">{state.replaceAll("_", " ")}</div><div className="mt-1 text-[10px] leading-4 text-slate-600">{definition}</div></div>)}</div><div className="mt-2 text-[10px] leading-4 text-slate-500">Not established and unavailable are projection/availability conditions, not additional persisted claim temporal states. Revalidation request statuses are a separate lifecycle.</div></div>
                <div className="mt-3"><div className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">Revalidation request-status distribution</div>{Object.keys(requestCounts).length ? <div className="mt-2 flex flex-wrap gap-2">{Object.entries(requestCounts).map(([key, count]) => <span key={key} className="rounded-md border border-slate-200 bg-white px-2.5 py-1.5 text-[11px] font-medium text-slate-700">{titleCase(key)} · {Number(count).toLocaleString("en-US")}</span>)}</div> : <div className="mt-2 text-[11px] text-slate-500">Request register not supplied.</div>}</div>
              </div>
              {triggerEvents.length ? (
                <div className="mt-4 grid gap-2 md:grid-cols-2 xl:grid-cols-3">
                  {triggerEvents.slice(0, 9).map((item, index) => (
                    <div key={`${String(item.event_type ?? item.type ?? "event")}:${index}`} className="rounded-xl border border-slate-200 bg-slate-50 px-3 py-3">
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-[8px] font-semibold uppercase tracking-[0.12em] text-slate-500">{titleCase(item.event_type ?? item.type, "Temporal event")}</span>
                        <span className="rounded-md border border-slate-200 bg-white px-2 py-1 text-[8px] font-semibold uppercase tracking-[0.08em] text-slate-600">{titleCase(item.materiality, "Unknown")}</span>
                      </div>
                      <div className="mt-2 text-[9px] leading-4 text-slate-700">{titleCase(item.dependency_key ?? item.source, "Governed temporal observation")}</div>
                      <div className="mt-1 text-[8px] text-slate-500">{text(item.effective_at ?? item.observed_at, "No timestamp supplied")}</div>
                    </div>
                  ))}
                </div>
              ) : (
                <div className="mt-4 rounded-xl border border-dashed border-slate-300 bg-slate-50 px-4 py-6 text-center text-[10px] text-slate-500">
                  No formal Temporal Trust trigger events are currently supplied to the Overview projection. Analytical observations are not promoted to temporal events.
                </div>
              )}
              {workspaceTemporal.events_may_be_truncated === true ? <div className="mt-2 text-[10px] text-amber-700">The formal event register is bounded by the workspace read limit; inspect the Temporal Trust domain for the complete ledger.</div> : null}
            </>
          );
        })()}
      </SectionCard>

      <SectionCard
        title="Verification intelligence"
        description="TVS remains the sole verification authority. Institutional Trust only exposes the supplied verification state, score context, certificate context and canonical component coverage."
        className="mt-5"
      >
        <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-5">
          <MetricCard label="Claim/version contexts" value={verification.contexts} accent="amber" detail="Distinct canonical claim/version contexts with TVS fields" />
          <MetricCard label="Score-available contexts" value={verification.scoreAvailable} accent="amber" detail="Unique claim/version contexts with a supplied score" />
          <MetricCard label="Distinct certificates" value={verification.certificates} accent="slate" detail="Unique certificate identifiers; no identifier is inferred" />
          <MetricCard label="Component classes observed" value={`${verification.componentRows.filter((row) => row.observed > 0).length} / 8`} accent="teal" />
          <MetricCard label="Component observations" value={verificationComponents} accent="amber" detail="Deduplicated by canonical claim/version and TVS component" />
        </div>
        <div className="mt-4 grid gap-2 md:grid-cols-2 xl:grid-cols-4">
          {verification.componentRows.map((row) => {
            const observed = row.observed > 0;
            const stateEntries = Object.entries(row.states ?? {});
            return (
              <div key={row.key} className={`min-w-0 rounded-xl border px-3 py-3 ${observed ? "border-emerald-200 bg-emerald-50/60" : "border-slate-200 bg-slate-50"}`}>
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="text-[11px] font-semibold uppercase tracking-[0.08em] text-slate-800">{row.label}</span>
                  <span className={`rounded-md border px-2 py-1 text-[10px] font-semibold uppercase tracking-[0.06em] ${observed ? "border-emerald-200 bg-white text-emerald-700" : "border-slate-200 bg-white text-slate-400"}`}>{observed ? "Observed" : "Not observed"}</span>
                </div>
                <div className="mt-2 text-[12px] font-semibold text-slate-900">{row.observed} observed</div>
                <div className="mt-1 grid grid-cols-2 gap-2 text-[11px]"><span className="rounded-md border border-slate-200 bg-white px-2 py-1 text-slate-700">Assessed <strong>{row.assessed ?? row.available ?? 0}</strong></span><span className="rounded-md border border-slate-200 bg-white px-2 py-1 text-slate-700">Not assessed <strong>{row.notAssessed ?? 0}</strong></span></div>
                <div className="mt-2 border-t border-slate-200/70 pt-2">
                  <div className="text-[10px] font-semibold uppercase tracking-[0.08em] text-slate-600">Assessment-state distribution</div>
                  {stateEntries.length ? <div className="mt-1 flex flex-wrap gap-1">{stateEntries.map(([state, count]) => <span key={state} className="rounded border border-slate-200 bg-white px-2 py-1.5 text-[10px] font-medium text-slate-700">{titleCase(state)} · {count}</span>)}</div> : <div className="mt-1 text-[10px] text-slate-500">No assessment state supplied</div>}
                </div>
              </div>
            );
          })}
        </div>
        <div className="mt-3 text-[10px] leading-5 text-slate-600">TVS source: {verification.source} · Counting basis: {verification.countingBasis}</div>
        <div className="mt-2 text-[11px] leading-5 text-slate-600">Observed is record presence, not assessment. Assessment completion counts come from the canonical TVS assessment-state contract; readiness and missingness labels are not reclassified as completed assessments. {verification.unscopedContextRecords ? `${verification.unscopedContextRecords} unscoped source context records are disclosed separately and excluded from unique claim/version counts.` : "Unscoped records are not included in unique claim/version context counts."}</div>
      </SectionCard>

      <SectionCard
        title="Materialization & data health"
        description="The command surface distinguishes current materialized state from unresolved projections. It never treats a missing analytical output as negative truth."
        className="mt-5"
      >
        <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-6">
          <MetricCard label="Current projections" value={materialization.current} accent="teal" detail="Materialized claim/version population" />
          <MetricCard label="Unresolved" value={materialization.unresolved} accent="amber" detail="Unresolved claim/version population; not an adverse trust state" />
          <MetricCard label="Analytics available" value={materialization.analytics} accent="blue" detail="Claim/version rows with at least one canonical analytical observation in the supplied pillar profiles" />
          <MetricCard label="Verification contexts" value={materialization.verification} accent="amber" detail="Unique TVS claim/version contexts where canonical summary is supplied" />
          <MetricCard label="Projection version" value={materialization.projectionVersion} accent="slate" />
          <MetricCard label="Snapshot" value={materialization.snapshotId} accent="slate" />
        </div>
        <div className="mt-4 grid gap-3 md:grid-cols-2">
          <div className="rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-3 text-[11px] leading-5 text-slate-700">
            <span className="text-[12px] font-semibold text-slate-900">Latest source / projection timestamp</span>
            <div className="mt-1 text-[13px] font-semibold text-slate-900">{formatTimestampForDisplay(materialization.latest)}</div>
            <div className="mt-1 text-[11px] text-slate-600">Basis: {materialization.latestBasis}</div>
            <div className="mt-1 text-[10px] text-slate-500">Exact source timestamp: {materialization.latest ?? "Not supplied"}</div>
          </div>
          <div className="rounded-xl border border-blue-100 bg-blue-50/60 px-3.5 py-3 text-[11px] leading-5 text-blue-950">
            <span className="text-[12px] font-semibold">Read-model invariant</span>
            <div className="mt-1">Normal institutional trust reads remain projection-oriented; the Overview does not hydrate or parse the full canonical snapshot bundle.</div>
          </div>
        </div>
      </SectionCard>
    </>
  );
}
