import { strict as assert } from "node:assert";
import { createHash } from "node:crypto";
import { deflateSync } from "node:zlib";
import {
  decodeWorkspaceProjectionTransport,
  expandCompactWorkspaceProjection,
} from "../src/components/trust-intelligence-v2/trustIntelligenceWorkspaceProjectionTransport";

const storageMarker = "__ttl_workspace_projection_storage__";

async function main() {
  const claims = [
    { claim_id: 77, version_number: 1, snapshot_id: "snap-1" },
    { claim_id: 77, version_number: 2, snapshot_id: "snap-2" },
  ];
  const timeline = {
    series: [{ observed_at: "2026-12-18T12:00:00Z" }],
    iec_source_metrics: { source_count: 2 },
  };
  const compactPayload = {
    workspace_id: 1,
    projection_population_complete: true,
    pillar_intelligence: {
      IDENTITY: {
        claims,
        claim_series: [{
          series_id: 77,
          __ttl_version_refs: [0, 1],
          __ttl_current_ref: 1,
        }],
      },
    },
    analytical_monitoring_timeline: {
      series: timeline.series,
    },
    analytical_intelligence: {
      iec_source_metrics: timeline.iec_source_metrics,
    },
    graphs: {},
    [storageMarker]: {
      format: "TTL_TI_WORKSPACE_PROJECTION_COMPACT_V1",
      compacted_pillars: ["IDENTITY"],
      analytical_timeline_alias: true,
      graph_timeline_alias: true,
      timeline_iec_source_metrics_alias: true,
    },
  };

  const raw = Buffer.from(JSON.stringify(compactPayload), "utf8");
  const compressed = deflateSync(raw);
  const sha256 = createHash("sha256").update(raw).digest("hex");
  const decoded = await decodeWorkspaceProjectionTransport({
    encoding: "ZLIB_BASE64",
    storage_format: "TTL_TI_WORKSPACE_PROJECTION_COMPACT_V1",
    data_base64: compressed.toString("base64"),
    payload_sha256: sha256,
    uncompressed_bytes: raw.byteLength,
    compressed_bytes: compressed.byteLength,
  });

  assert.equal(decoded.workspace_id, 1);
  assert.equal(decoded.projection_population_complete, true);
  const profiles = decoded.pillar_intelligence as Record<string, Record<string, unknown>>;
  const identity = profiles.IDENTITY;
  const expandedClaims = identity.claims as Record<string, unknown>[];
  const series = (identity.claim_series as Record<string, unknown>[])[0];
  assert.deepEqual(series.versions, [expandedClaims[0], expandedClaims[1]]);
  assert.deepEqual(series.current, expandedClaims[1]);
  assert.deepEqual(
    (decoded.analytical_intelligence as Record<string, unknown>).monitoring_timeline,
    decoded.analytical_monitoring_timeline,
  );
  assert.deepEqual(
    (decoded.graphs as Record<string, unknown>).institutional_analytical_monitoring_timeline,
    decoded.analytical_monitoring_timeline,
  );
  assert.deepEqual(
    (decoded.analytical_monitoring_timeline as Record<string, unknown>).iec_source_metrics,
    (decoded.analytical_intelligence as Record<string, unknown>).iec_source_metrics,
  );

  await assert.rejects(
    decodeWorkspaceProjectionTransport({
      encoding: "ZLIB_BASE64",
      storage_format: "TTL_TI_WORKSPACE_PROJECTION_COMPACT_V1",
      data_base64: compressed.toString("base64"),
      payload_sha256: "0".repeat(64),
      uncompressed_bytes: raw.byteLength,
      compressed_bytes: compressed.byteLength,
    }),
    /HASH_MISMATCH/,
  );

  await assert.rejects(
    decodeWorkspaceProjectionTransport({
      encoding: "ZLIB_BASE64",
      storage_format: "TTL_TI_WORKSPACE_PROJECTION_COMPACT_V1",
      data_base64: compressed.toString("base64"),
      payload_sha256: sha256,
      uncompressed_bytes: 64 * 1024 * 1024 + 1,
      compressed_bytes: compressed.byteLength,
    }),
    /UNCOMPRESSED_SIZE_INVALID/,
  );

  const legacy = { workspace_id: 4, pillar_intelligence: { IDENTITY: { claims: [] } } };
  assert.equal(expandCompactWorkspaceProjection(legacy), legacy);

  console.log("Trust Intelligence workspace projection transport regression: PASS (6 assertions)");
}

void main().catch((error: unknown) => {
  console.error(error);
  process.exitCode = 1;
});
