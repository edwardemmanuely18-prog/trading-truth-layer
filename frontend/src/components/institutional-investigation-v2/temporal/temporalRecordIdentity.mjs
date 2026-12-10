const IDENTITY_FIELDS = [
  "temporal_record_id",
  "window_id",
  "segment_id",
  "reconstruction_id",
  "replay_id",
  "source_record_id",
  "event_id",
  "evidence_link_id",
  "canonical_evidence_id",
  "id",
];

function stableSerialize(value) {
  if (value === null) return "null";
  if (value === undefined) return "undefined";
  if (Array.isArray(value)) return `[${value.map(stableSerialize).join(",")}]`;
  if (typeof value === "object") {
    return `{${Object.keys(value).sort().map((key) => `${JSON.stringify(key)}:${stableSerialize(value[key])}`).join(",")}}`;
  }
  if (typeof value === "string") return JSON.stringify(value);
  if (typeof value === "number" && !Number.isFinite(value)) return JSON.stringify(String(value));
  return String(value);
}

function stableHash(value) {
  // FNV-1a is used only for compact presentation keys, never for evidence integrity.
  let hash = 0x811c9dc5;
  for (let index = 0; index < value.length; index += 1) {
    hash ^= value.charCodeAt(index);
    hash = Math.imul(hash, 0x01000193);
  }
  return (hash >>> 0).toString(36);
}

function recordIdentity(record, index) {
  for (const field of IDENTITY_FIELDS) {
    const value = record?.[field];
    if (value !== null && value !== undefined && String(value).trim() !== "") {
      return String(value);
    }
  }
  return `row-${index}`;
}

/**
 * Return one unique React key per input row. Repeated canonical source IDs are
 * disambiguated by a stable content fingerprint; exact duplicate projections
 * receive a deterministic occurrence suffix. Input records are not mutated.
 * @param {readonly Record<string, unknown>[]} records
 * @returns {string[]}
 */
export function uniqueRecordKeys(records) {
  const occurrences = new Map();
  return records.map((record, index) => {
    const identity = recordIdentity(record, index);
    const fingerprint = stableHash(stableSerialize(record));
    const base = `${identity}:${fingerprint}`;
    const occurrence = occurrences.get(base) ?? 0;
    occurrences.set(base, occurrence + 1);
    return `temporal-row:${base}:${occurrence}`;
  });
}
