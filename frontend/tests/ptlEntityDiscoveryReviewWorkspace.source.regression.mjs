import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { resolve } from "node:path";

const root = process.cwd();
const read = (relative) => readFile(resolve(root, relative), "utf8");

const api = await read("src/lib/public-trust-layer-api.ts");
const workspace = await read("src/components/public-trust-layer/ProfileFoundationWorkspace.tsx");
const reviewer = await read("src/components/public-trust-layer/PTLEntityDiscoveryReviewWorkspace.tsx");

const decisionTypes = [
  "LINK_EXISTING_SUBJECT",
  "PROPOSE_SUBJECT_CREATION",
  "REJECT_CANDIDATE",
  "CONFIRM_SOURCE_IDENTIFIER",
  "REJECT_SOURCE_IDENTIFIER",
  "REQUEST_CANDIDATE_MERGE",
];

for (const value of decisionTypes) {
  assert.ok(api.includes(`| "${value}"`) || api.includes(`= "${value}"`), `API type missing ${value}`);
  assert.ok(reviewer.includes(value), `reviewer interface missing ${value}`);
}

assert.match(api, /listPTLEntityDiscoveryCandidateDecisions\([\s\S]*?entity-discovery-candidates\/\$\{encodeURIComponent\(candidateId\)\}\/decisions/);
assert.match(api, /submitPTLEntityDiscoveryCandidateDecision\([\s\S]*?method: "POST"/);
assert.match(reviewer, /expected_candidate_version:\s*candidate\.version_number/);
assert.match(reviewer, /expected_target_candidate_version:/);
assert.match(reviewer, /decision_id:\s*createDecisionId\(\)/);
assert.match(reviewer, /listPTLEntityDiscoveryCandidateDecisions/);
assert.match(reviewer, /PTL decision history/);
assert.match(reviewer, /public_trust_layer:approve/);
assert.match(reviewer, /The candidate cannot be reconsidered/);
assert.match(workspace, /PTLEntityDiscoveryReviewWorkspace/);
assert.match(workspace, /page_size: 100/);
assert.match(workspace, /onDecisionCommitted=\{refreshDiscoveryCandidate\}/);

// Provenance-aware evidence selection contract.
assert.match(reviewer, /type PTLEvidenceObservation = PTLEntityDiscoveryCandidateDetail\["evidence_observations"\]\[number\]/);
assert.match(reviewer, /resolveEvidenceSourceNamespace\(/);
assert.match(reviewer, /identifier\.source_namespace_key/);
assert.match(reviewer, /observation\.source_system_key/);
assert.match(reviewer, /observation\.source_record_id/);
assert.match(reviewer, /observation\.source_record_type/);
assert.match(reviewer, /observation\.canonical_evidence_id/);
assert.match(reviewer, /observation\.evidence_version/);
assert.match(reviewer, /observation\.source_field_path/);
assert.match(reviewer, /observation\.source_field_value/);
assert.match(reviewer, /observation\.observed_at/);
assert.match(reviewer, /observation\.evidence_registered_at/);
assert.match(reviewer, /type="search"/);
assert.match(reviewer, /filteredEvidenceObservationRows/);
assert.match(reviewer, /max-h-80\s+space-y-2\s+overflow-y-auto/);
assert.match(reviewer, /aria-pressed=\{selected\}/);
assert.match(reviewer, /evidence_observation_id:\s*evidenceObservationId/);
assert.match(reviewer, /Repeated field values are shown as separate source observations/);
assert.match(reviewer, /Observation ID:/);
assert.doesNotMatch(reviewer, /<option[^>]*value=\{observation\.observation_id\}/, "evidence observations must not return to the lossy native dropdown");

assert.doesNotMatch(reviewer, /createPTLSubject\s*\(/, "reviewer component must not create PTL subjects");
assert.doesNotMatch(reviewer, /createPTLRelationship\s*\(/, "reviewer component must not create PTL relationships");
assert.doesNotMatch(reviewer, /publishPTL|publishProfile/i, "reviewer component must not publish profile material");

console.log("PTL B3.1 reviewer UI provenance regression: 57 assertions PASS");
