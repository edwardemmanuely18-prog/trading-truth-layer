export type WorkspaceProjectionTransport = {
  encoding?: unknown;
  storage_format?: unknown;
  data_base64?: unknown;
  payload_sha256?: unknown;
  uncompressed_bytes?: unknown;
  compressed_bytes?: unknown;
};

const STORAGE_FORMAT = "TTL_TI_WORKSPACE_PROJECTION_COMPACT_V1";
const MAX_COMPRESSED_BYTES = 16 * 1024 * 1024;
const MAX_UNCOMPRESSED_BYTES = 64 * 1024 * 1024;
const STORAGE_MARKER = "__ttl_workspace_projection_storage__";
const VERSION_REFS = "__ttl_version_refs";
const CURRENT_REF = "__ttl_current_ref";

function isRecord(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function requireInteger(value: unknown, minimum: number, maximum: number, code: string): number {
  if (typeof value !== "number" || !Number.isSafeInteger(value) || value < minimum || value > maximum) {
    throw new Error(code);
  }
  return value;
}

function decodeBase64(value: unknown, expectedBytes: number): Uint8Array {
  if (typeof value !== "string" || !value || value.length > Math.ceil(MAX_COMPRESSED_BYTES * 4 / 3) + 4) {
    throw new Error("TTL_TI_WORKSPACE_PROJECTION_TRANSPORT_BASE64_INVALID");
  }
  if (!/^(?:[A-Za-z0-9+/]{4})*(?:[A-Za-z0-9+/]{2}==|[A-Za-z0-9+/]{3}=)?$/.test(value)) {
    throw new Error("TTL_TI_WORKSPACE_PROJECTION_TRANSPORT_BASE64_INVALID");
  }
  let binary: string;
  try {
    binary = atob(value);
  } catch {
    throw new Error("TTL_TI_WORKSPACE_PROJECTION_TRANSPORT_BASE64_INVALID");
  }
  if (binary.length !== expectedBytes || binary.length > MAX_COMPRESSED_BYTES) {
    throw new Error("TTL_TI_WORKSPACE_PROJECTION_TRANSPORT_COMPRESSED_SIZE_INVALID");
  }
  const bytes = new Uint8Array(binary.length);
  for (let index = 0; index < binary.length; index += 1) bytes[index] = binary.charCodeAt(index);
  return bytes;
}

async function inflateBounded(compressed: Uint8Array, maximumBytes: number): Promise<Uint8Array> {
  if (typeof DecompressionStream === "undefined") {
    throw new Error("TTL_TI_WORKSPACE_PROJECTION_DECOMPRESSION_UNSUPPORTED");
  }
  const buffer = new ArrayBuffer(compressed.byteLength);
  new Uint8Array(buffer).set(compressed);
  const stream = new Blob([buffer]).stream().pipeThrough(new DecompressionStream("deflate"));
  const reader = stream.getReader();
  const chunks: Uint8Array[] = [];
  let total = 0;
  try {
    while (true) {
      const result = await reader.read();
      if (result.done) break;
      const chunk = result.value;
      total += chunk.byteLength;
      if (total > maximumBytes) {
        await reader.cancel();
        throw new Error("TTL_TI_WORKSPACE_PROJECTION_PAYLOAD_SIZE_INVALID");
      }
      chunks.push(chunk);
    }
  } finally {
    reader.releaseLock();
  }
  const output = new Uint8Array(total);
  let offset = 0;
  for (const chunk of chunks) {
    output.set(chunk, offset);
    offset += chunk.byteLength;
  }
  return output;
}

export function expandCompactWorkspaceProjection(input: Record<string, unknown>): Record<string, unknown> {
  const marker = input[STORAGE_MARKER];
  if (marker === undefined) return input;
  if (!isRecord(marker) || marker.format !== STORAGE_FORMAT) {
    throw new Error("TTL_TI_WORKSPACE_PROJECTION_STORAGE_FORMAT_INVALID");
  }

  const payload: Record<string, unknown> = { ...input };
  delete payload[STORAGE_MARKER];

  const compactedPillars = marker.compacted_pillars;
  if (compactedPillars !== undefined && compactedPillars !== null) {
    if (!Array.isArray(compactedPillars)) throw new Error("TTL_TI_WORKSPACE_PROJECTION_STORAGE_PILLARS_INVALID");
    if (compactedPillars.length) {
      const profiles = payload.pillar_intelligence;
      if (!isRecord(profiles)) throw new Error("TTL_TI_WORKSPACE_PROJECTION_STORAGE_PROFILES_INVALID");
      const expandedProfiles: Record<string, unknown> = { ...profiles };
      for (const rawPillar of compactedPillars) {
        const pillar = String(rawPillar);
        const profile = expandedProfiles[pillar];
        if (!isRecord(profile)) throw new Error("TTL_TI_WORKSPACE_PROJECTION_STORAGE_PILLAR_INVALID");
        const claims = profile.claims;
        const seriesValues = profile.claim_series;
        if (!Array.isArray(claims) || !Array.isArray(seriesValues)) {
          throw new Error("TTL_TI_WORKSPACE_PROJECTION_STORAGE_SERIES_INVALID");
        }
        const expandedSeries: Record<string, unknown>[] = [];
        for (const seriesValue of seriesValues) {
          if (!isRecord(seriesValue)) throw new Error("TTL_TI_WORKSPACE_PROJECTION_STORAGE_SERIES_INVALID");
          const versionRefs = seriesValue[VERSION_REFS];
          const currentRef = seriesValue[CURRENT_REF];
          if (!Array.isArray(versionRefs)) {
            throw new Error("TTL_TI_WORKSPACE_PROJECTION_STORAGE_VERSION_REFS_INVALID");
          }
          const currentIndex = requireInteger(
            currentRef,
            0,
            claims.length - 1,
            "TTL_TI_WORKSPACE_PROJECTION_STORAGE_CURRENT_REF_INVALID",
          );
          const currentRow = claims[currentIndex];
          if (!isRecord(currentRow)) throw new Error("TTL_TI_WORKSPACE_PROJECTION_STORAGE_CURRENT_ROW_INVALID");
          const versions = versionRefs.map((rawIndex) => {
            const index = requireInteger(
              rawIndex,
              0,
              claims.length - 1,
              "TTL_TI_WORKSPACE_PROJECTION_STORAGE_VERSION_REF_INVALID",
            );
            const row = claims[index];
            if (!isRecord(row)) throw new Error("TTL_TI_WORKSPACE_PROJECTION_STORAGE_VERSION_REF_INVALID");
            return row;
          });
          const expandedItem: Record<string, unknown> = { ...seriesValue };
          delete expandedItem[VERSION_REFS];
          delete expandedItem[CURRENT_REF];
          expandedItem.versions = versions;
          expandedItem.current = currentRow;
          expandedSeries.push(expandedItem);
        }
        expandedProfiles[pillar] = { ...profile, claim_series: expandedSeries };
      }
      payload.pillar_intelligence = expandedProfiles;
    }
  }

  const timelineValue = payload.analytical_monitoring_timeline;
  const analyticalValue = payload.analytical_intelligence;
  const graphsValue = payload.graphs;
  if (isRecord(timelineValue)) {
    const timeline: Record<string, unknown> = { ...timelineValue };
    if (marker.timeline_iec_source_metrics_alias === true) {
      if (!isRecord(analyticalValue) || !isRecord(analyticalValue.iec_source_metrics)) {
        throw new Error("TTL_TI_WORKSPACE_PROJECTION_STORAGE_IEC_SUMMARY_MISSING");
      }
      timeline.iec_source_metrics = analyticalValue.iec_source_metrics;
    }
    payload.analytical_monitoring_timeline = timeline;

    if (marker.analytical_timeline_alias === true) {
      if (!isRecord(analyticalValue)) {
        throw new Error("TTL_TI_WORKSPACE_PROJECTION_STORAGE_ANALYTICAL_MISSING");
      }
      payload.analytical_intelligence = { ...analyticalValue, monitoring_timeline: timeline };
    }
    if (marker.graph_timeline_alias === true) {
      if (!isRecord(graphsValue)) {
        throw new Error("TTL_TI_WORKSPACE_PROJECTION_STORAGE_GRAPHS_MISSING");
      }
      payload.graphs = {
        ...graphsValue,
        institutional_analytical_monitoring_timeline: timeline,
      };
    }
  }
  return payload;
}

export async function decodeWorkspaceProjectionTransport(
  transport: WorkspaceProjectionTransport,
): Promise<Record<string, unknown>> {
  if (transport.encoding !== "ZLIB_BASE64" || transport.storage_format !== STORAGE_FORMAT) {
    throw new Error("TTL_TI_WORKSPACE_PROJECTION_TRANSPORT_FORMAT_INVALID");
  }
  const compressedBytes = requireInteger(
    transport.compressed_bytes,
    1,
    MAX_COMPRESSED_BYTES,
    "TTL_TI_WORKSPACE_PROJECTION_TRANSPORT_COMPRESSED_SIZE_INVALID",
  );
  const uncompressedBytes = requireInteger(
    transport.uncompressed_bytes,
    1,
    MAX_UNCOMPRESSED_BYTES,
    "TTL_TI_WORKSPACE_PROJECTION_TRANSPORT_UNCOMPRESSED_SIZE_INVALID",
  );
  const expectedHash = String(transport.payload_sha256 ?? "").toLowerCase();
  if (!/^[0-9a-f]{64}$/.test(expectedHash)) {
    throw new Error("TTL_TI_WORKSPACE_PROJECTION_TRANSPORT_HASH_INVALID");
  }

  const compressed = decodeBase64(transport.data_base64, compressedBytes);
  const raw = await inflateBounded(compressed, uncompressedBytes);
  if (raw.byteLength !== uncompressedBytes) {
    throw new Error("TTL_TI_WORKSPACE_PROJECTION_TRANSPORT_UNCOMPRESSED_SIZE_MISMATCH");
  }

  const digestBuffer = new ArrayBuffer(raw.byteLength);
  new Uint8Array(digestBuffer).set(raw);
  const digest = await crypto.subtle.digest("SHA-256", digestBuffer);
  const actualHash = Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, "0")).join("");
  if (actualHash !== expectedHash) {
    throw new Error("TTL_TI_WORKSPACE_PROJECTION_HASH_MISMATCH");
  }

  let parsed: unknown;
  try {
    parsed = JSON.parse(new TextDecoder("utf-8", { fatal: true }).decode(raw));
  } catch {
    throw new Error("TTL_TI_WORKSPACE_PROJECTION_JSON_INVALID");
  }
  if (!isRecord(parsed)) throw new Error("TTL_TI_WORKSPACE_PROJECTION_PAYLOAD_NOT_OBJECT");
  return expandCompactWorkspaceProjection(parsed);
}
