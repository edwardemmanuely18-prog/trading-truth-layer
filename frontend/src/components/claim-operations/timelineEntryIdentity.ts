/**
 * Stable render identity for Claim Intelligence Layer timeline rows.
 *
 * event_id remains the canonical domain identifier used to correlate the
 * timeline with the relationship graph. It is not assumed to be unique for
 * every row in a materialized timeline: one evidence identity can have more
 * than one temporal/projection representation. React therefore receives a
 * separate render key built from the event identity plus the row's material
 * facets. Exact duplicate rows receive a deterministic occurrence suffix so
 * they remain visible rather than being silently discarded.
 */
export type TimelineEntryRenderIdentity = {
  eventId: string;
  registryObjectId: string;
  renderKey: string;
};

type PlainRecord = Record<string, unknown>;

function asRecord(value: unknown): PlainRecord {
  return value !== null && typeof value === "object" && !Array.isArray(value)
    ? (value as PlainRecord)
    : {};
}

function stableText(value: unknown): string {
  if (value === null || value === undefined) return "";
  if (typeof value === "string") return value.trim();
  if (typeof value === "number" || typeof value === "boolean") return String(value);
  return "";
}

function stableFingerprint(value: string): string {
  // Two independent 32-bit FNV-style accumulators keep React keys compact
  // without introducing random values or depending on array positions.
  let first = 0x811c9dc5;
  let second = 0x9e3779b9;
  for (let index = 0; index < value.length; index += 1) {
    const code = value.charCodeAt(index);
    first = Math.imul(first ^ code, 0x01000193) >>> 0;
    second = Math.imul(second ^ (code + index), 0x85ebca6b) >>> 0;
  }
  return `${first.toString(36)}-${second.toString(36)}`;
}

function identitySignature(itemValue: unknown): {
  eventId: string;
  registryObjectId: string;
  signature: string;
} {
  const item = asRecord(itemValue);
  const metric = asRecord(item.source_metric);
  const requirements = Array.isArray(item.requirement_ids)
    ? item.requirement_ids.map(stableText).filter(Boolean).sort()
    : [];

  const eventId = stableText(item.event_id) || stableText(item.item_id);
  const registryObjectId = stableText(item.registry_object_id);

  // Include fields that distinguish separate event/projection rows while
  // excluding large payloads and mutable UI-only state.
  const signature = JSON.stringify([
    eventId,
    registryObjectId,
    stableText(item.evidence_type),
    stableText(item.event_kind),
    stableText(item.source_system_id),
    stableText(item.source_schema_version),
    stableText(item.source_event_time),
    stableText(item.source_observed_at),
    stableText(item.evidence_period_start),
    stableText(item.evidence_period_end),
    stableText(metric.key),
    stableText(metric.native_key),
    stableText(item.title),
    stableText(item.display_summary),
    stableText(item.status),
    requirements,
  ]);

  return { eventId, registryObjectId, signature };
}

export function buildTimelineEntryRenderIdentities(
  items: readonly unknown[],
): TimelineEntryRenderIdentity[] {
  const occurrences = new Map<string, number>();

  return items.map((item) => {
    const identity = identitySignature(item);
    const occurrence = occurrences.get(identity.signature) ?? 0;
    occurrences.set(identity.signature, occurrence + 1);

    const eventSegment = identity.eventId
      ? encodeURIComponent(identity.eventId)
      : "NO_EVENT_ID";
    const fingerprint = stableFingerprint(identity.signature);

    return {
      eventId: identity.eventId,
      registryObjectId: identity.registryObjectId,
      renderKey: `CIL-TIMELINE:${eventSegment}:${fingerprint}:${occurrence}`,
    };
  });
}
