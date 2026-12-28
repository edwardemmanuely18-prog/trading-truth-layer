import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const managerPath = path.resolve(here, "../src/components/public-trust-layer/RecipientRegistryManager.tsx");
const governancePath = path.resolve(here, "../src/components/public-trust-layer/PublicationGovernanceWorkspace.tsx");
const manager = fs.readFileSync(managerPath, "utf8");
const governance = fs.readFileSync(governancePath, "utf8");
const checks = [];
function check(name, condition) {
  assert.equal(Boolean(condition), true, name);
  checks.push(name);
}

check("Recipient verification searches the current workspace Evidence Registry by registered legal name", manager.includes("api.searchV2EvidenceRegistry(workspaceId, registration.legal_name)"));
check("Evidence selection retrieves canonical detail through the existing Evidence Registry API", manager.includes("api.getV2EvidenceRecord(workspaceId, reference)"));
check("Evidence detail is bound to the exact active workspace and canonical evidence ID", manager.includes("detail.workspace_id !== workspaceId || detail.canonical_evidence_id !== reference"));
check("Only registered institutional source records with valid version and SHA-256 are offered", manager.includes("INSTITUTIONAL_SOURCE_RECORD") && manager.includes("REGISTERED") && manager.includes("/^[0-9a-f]{64}$/i"));
check("Search response is workspace-scoped and detail response is independently checked against the exact workspace", manager.includes("response.workspace_id !== workspaceId") && manager.includes("detail.workspace_id !== workspaceId || detail.canonical_evidence_id !== reference"));
check("Legal entity projection and recipient legal name are matched before selection", manager.includes("institutional_source_record_type") && manager.includes("normalizedIdentity(sourceFields.legal_name) !== normalizedIdentity(registration.legal_name)"));
check("Provider Source Context linkage is required before evidence can be selected", manager.includes("metadata.provider_source_context_id"));
check("Evidence reference, version and hash are populated from selected canonical details", manager.includes("setEvidenceReference(reference)") && manager.includes("setEvidenceVersion(String(version))") && manager.includes("setEvidenceSha256(digest)"));
check("Verification form leaves the reason as its only manually entered text field", manager.includes("Verification reason") && !manager.includes("Evidence SHA-256\n") && !manager.includes("Evidence version\n") && !manager.includes("Evidence reference\n"));
check("Verification submission uses the selected canonical reference, version and hash", manager.includes("selectedEvidence.canonicalEvidenceId") && manager.includes("selectedEvidence.evidenceVersion") && manager.includes("selectedEvidence.evidenceSha256"));
check("Existing independent verification endpoint and assurance payload remain in use", manager.includes("verifyPTLRecipientRegistration(workspaceId, registration.registration_id") && manager.includes("identity_assurance_level: assurance"));
check("Registration table has search, audience and lifecycle filters", manager.includes("registryQuery") && manager.includes("registryAudienceFilter") && manager.includes("registryLifecycleFilter"));
check("Registration rows are rendered in a bounded scroll container with sticky table header", manager.includes("filteredRegistrations.map") && manager.includes("max-h-[460px] overflow-y-auto overflow-x-hidden") && manager.includes("sticky top-0 z-20 bg-slate-950"));
check("All registration identifiers and per-row actions remain available", manager.includes("registration.recipient_reference") && manager.includes("runTransition(registration, \"revoke\")") && manager.includes("openVerification(registration)"));
check("Governance history retains the publication chain integrity indicator", governance.includes("Publication event chain {detail.event_chain_integrity}"));
check("Governance events retain descending display order without changing source records", governance.includes("detail.events.slice().reverse().map((event) => ("));
check("Governance event history uses a bounded scrollable table with sticky header", governance.includes("max-h-[460px] overflow-auto") && governance.includes("sticky top-0 z-20 bg-slate-950") && governance.includes("<table className=\"min-w-[980px]"));
check("Every event sequence, type, actor, timestamp and full hash remains visible", governance.includes("event.event_sequence") && governance.includes("event.event_type") && governance.includes("event.actor_user_id") && governance.includes("event.created_at") && governance.includes("event.event_sha256"));

console.log(`PTL Recipient Registry UI enhancement regression: PASS (${checks.length} assertions)`);
for (const item of checks) console.log(`PASS | ${item}`);