import assert from "node:assert/strict";
import { uniqueRecordKeys } from "../src/components/institutional-investigation-v2/temporal/temporalRecordIdentity.mjs";

const duplicateEvidenceLink = "c2456357-d180-4c66-bcac-8076981ab67f";
const rows = [
  { evidence_link_id: duplicateEvidenceLink, lifecycle: "LINKED", available_at: "2026-12-01T10:00:00Z" },
  { evidence_link_id: duplicateEvidenceLink, lifecycle: "SUPERSEDED", available_at: "2026-12-02T10:00:00Z" },
  { evidence_link_id: duplicateEvidenceLink, lifecycle: "LINKED", available_at: "2026-12-01T10:00:00Z" },
  { source_record_id: "source-9", title: "Event A" },
  { source_record_id: "source-9", title: "Event B" },
  { title: "No canonical ID" },
  { title: "No canonical ID" },
];

const original = structuredClone(rows);
const keys = uniqueRecordKeys(rows);
assert.equal(keys.length, rows.length, "one key must be returned per row");
assert.equal(new Set(keys).size, keys.length, "all keys must be unique, including exact duplicate rows");
assert.deepEqual(rows, original, "key generation must not mutate source records");
assert.deepEqual(uniqueRecordKeys(rows), keys, "key generation must be deterministic for unchanged row order");
assert.notEqual(keys[0], keys[1], "same evidence link ID with different projection data must be disambiguated");
assert.notEqual(keys[0], keys[2], "exact duplicate projections must receive separate occurrence keys");

console.log("IIS-05 duplicate temporal record identity regression: PASS (6 assertions)");
