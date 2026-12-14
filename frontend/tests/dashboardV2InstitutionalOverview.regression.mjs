import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const client = readFileSync(
  "src/components/dashboard-v2/InstitutionalOverviewClient.tsx",
  "utf8",
);
const api = readFileSync("src/lib/dashboard-v2-api.ts", "utf8");

assert.match(client, /Source-reported operating signals/);
assert.match(client, /Operational attention and institutional follow-up/);

// All source-status states are represented in the hero's status distribution.
for (const status of [
  "available",
  "partial",
  "stale",
  "unavailable",
  "not_authorized",
  "not_reported",
  "not_applicable",
]) {
  assert.ok(client.includes(`source.status === "${status}"`), `missing status accounting for ${status}`);
}

// The overview's operating signals are bounded to explicit source-owned fields.
for (const field of [
  "marketActivity.failed_runs",
  "marketActivity.pending_runs",
  "acquisition.healthy_connections",
  "governance.unclassified_record_families",
  "governance.assignments_outside_effective_window",
  "claimSampleWithoutMatch",
]) {
  assert.ok(client.includes(field), `missing source signal ${field}`);
}

assert.match(client, /Bounded current-claim sample only/);
assert.match(client, /does not establish that historical or legacy snapshots are absent/);
assert.match(client, /already-applied workspace access purpose/);
assert.match(client, /A workspace-wide Public Trust Layer summary is not connected/);

// Do not render generic null-backed posture/exception/action placeholder cards.
assert.doesNotMatch(client, /function OversightCard/);
assert.doesNotMatch(client, /values=\{projection\.data\.institutional_posture\}/);
assert.doesNotMatch(client, /values=\{projection\.data\.material_exceptions\}/);
assert.doesNotMatch(client, /values=\{projection\.data\.accountable_actions\}/);

// Overview refreshes are cancellable and the API helper forwards AbortSignal.
assert.match(client, /const activeRequest = useRef<AbortController \| null>\(null\)/);
assert.match(client, /activeRequest\.current\?\.abort\(\)/);
assert.match(client, /getDashboardV2InstitutionalOverview\(workspaceId, controller\.signal\)/);
assert.match(api, /signal\?: AbortSignal/);
assert.match(api, /cache: "no-store", signal/);

// All displayed timestamps use workspace time preferences.
assert.match(client, /useWorkspaceTime/);
assert.match(client, /formatWorkspaceDateTime/);
assert.match(client, /dateLabel\(source\.retrieved_at, timezone, locale, dateFormat\)/);

console.log("DASHBOARD_V2_INSTITUTIONAL_OVERVIEW_SOURCE_REGRESSION=PASS");
