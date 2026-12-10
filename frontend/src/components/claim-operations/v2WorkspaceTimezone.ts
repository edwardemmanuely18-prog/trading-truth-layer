/**
 * Resolve the display timezone from the V2 materialized claim-intelligence
 * snapshot only. Legacy V1 workspace preferences are intentionally excluded.
 */
export const DEFAULT_V2_WORKSPACE_TIMEZONE = "Africa/Dar_es_Salaam";

function asRecord(value: unknown): Record<string, unknown> | null {
  return value !== null && typeof value === "object" && !Array.isArray(value)
    ? value as Record<string, unknown>
    : null;
}

function supportedTimeZone(value: unknown): string | null {
  if (typeof value !== "string" || !value.trim()) return null;
  const candidate = value.trim();
  try {
    new Intl.DateTimeFormat("en-GB", { timeZone: candidate }).format(0);
    return candidate;
  } catch {
    return null;
  }
}

export function readV2SnapshotDisplayTimezone(claimEvidenceIntelligence: unknown): string | null {
  const intelligence = asRecord(claimEvidenceIntelligence);
  if (!intelligence) return null;

  const sections = asRecord(intelligence.sections);
  const timelineSection = asRecord(sections?.evidence_timeline);
  const timeline = asRecord(intelligence.evidence_timeline);
  const observedPeriod = asRecord(intelligence.observed_evidence_period);

  // Read only timezone metadata that was actually captured in this snapshot.
  // Absence remains absence; no default is misrepresented as historical fact.
  const candidates = [
    timelineSection?.display_timezone,
    timeline?.display_timezone,
    observedPeriod?.display_timezone,
  ];
  for (const candidate of candidates) {
    const zone = supportedTimeZone(candidate);
    if (zone) return zone;
  }
  return null;
}

export function resolveV2WorkspaceTimezone(claimEvidenceIntelligence: unknown): string {
  return readV2SnapshotDisplayTimezone(claimEvidenceIntelligence) ?? DEFAULT_V2_WORKSPACE_TIMEZONE;
}
