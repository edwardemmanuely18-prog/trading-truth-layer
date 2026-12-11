import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const frontendRoot = path.resolve(here, "..");
const read = (relative) => fs.readFileSync(path.join(frontendRoot, relative), "utf8");
const backendRoot = path.resolve(frontendRoot, "..", "backend");
const readBackend = (relative) => fs.readFileSync(path.join(backendRoot, relative), "utf8");

const component = read("src/components/public-trust-layer/ProfileFoundationWorkspace.tsx");
const api = read("src/lib/public-trust-layer-api.ts");
const sharedApi = read("src/lib/api.ts");
const presentation = read("src/lib/public-trust-layer-presentation.ts");
const profilePage = read("src/app/workspace/[workspaceId]/public-trust-layer/fund-institution-strategy-profile/page.tsx");
const landing = read("src/app/workspace/[workspaceId]/public-trust-layer/page.tsx");
const landingContent = read("src/components/public-trust-layer/PublicTrustLayerHomeContent.tsx");
const routes = readBackend("app/api/routes/public_trust_layer_v2.py");
const service = readBackend("app/services/public_trust_layer_v2/services/profile_service.py");
const snapshot = readBackend("app/services/public_trust_layer_v2/domain/snapshot.py");

let assertions = 0;
function check(condition, message) {
  assert.equal(Boolean(condition), true, message);
  assertions += 1;
}

for (const subjectType of ["INSTITUTION", "FUND", "STRATEGY"]) {
  check(component.includes(subjectType), `UI includes ${subjectType} subject choice`);
  check(readBackend("app/services/public_trust_layer_v2/domain/subject_rules.py").includes(subjectType), `backend rules include ${subjectType}`);
}

check(component.includes("Workspace-internal preparation only"), "UI identifies workspace-internal boundary");
check(component.includes("not TVS verification"), "UI distinguishes profile preparation from verification");
check(component.includes("not a public publication") || component.includes("public publication. External audience selection"), "UI copy prevents inference of external publication");
check(component.includes("effective-dated"), "UI communicates effective-dated relationships");
check(component.includes("Existing draft snapshots remain unchanged"), "UI communicates snapshot history preservation");
check(component.includes("expected_version"), "UI uses optimistic concurrency versions");
check(component.includes("draft preview"), "UI identifies draft preview snapshots");

check(api.includes("/public-trust-layer"), "frontend API uses PTL domain route");
check(api.includes("cache: \"no-store\""), "workspace subject reads are not cached");
check(!api.includes("/public/"), "frontend API adds no anonymous public entrypoint");
check(sharedApi.includes("async listProfiles("), "PTL reuses the existing IEC institutional-profile list API");
check(component.includes("institutionalEvidenceConnectivityApi.listProfiles"), "profile foundation loads existing workspace IEC identities");
check(component.includes("createPTLLinkedInstitutionSubject"), "linked institutions use the dedicated dual-authorized PTL create operation");
check(component.includes("Existing IEC institutional identity"), "institution creation exposes an optional IEC identity selector");
check(component.includes("Already linked"), "already-linked IEC identities are not selectable again");
check(component.includes("formatPtlDisplayLabel(profile.institution_type)"), "IEC institution type is displayed with a human-readable label");
check(component.includes("formatPtlDisplayLabel(subject.profile_status)"), "PTL subject status is displayed with a human-readable label");
check(component.includes("formatPtlDisplayLabel(draft.lifecycle_state)"), "publication lifecycle state is displayed with a human-readable label");
check(component.includes("SECTION_LABELS[section] ?? formatPtlDisplayLabel(section)"), "unknown profile sections are humanized instead of exposing raw keys");
check(presentation.includes('aifmd: "AIFMD"') && presentation.includes('nav: "NAV"') && presentation.includes('kyc: "KYC"'), "PTL display formatter preserves domain acronyms");
check(presentation.includes('replace(/[_-]+/g, " ")'), "PTL display formatter converts enum separators for presentation");
check(component.includes("Three distinct subjects. Shared governed infrastructure."), "profile page presents three distinct subjects over shared governed infrastructure");
check(component.includes("Shared governed evidence and claim infrastructure"), "profile page preserves canonical domain ownership in the architecture presentation");
check(component.includes("Profile review depth"), "profile page includes the three-depth review framework");
check(component.includes("Name shown in the profile workspace"), "subject name is not described as public-facing during internal preparation");
check(component.includes("They are not completion states, scores or verification outcomes"), "review-depth presentation cannot be mistaken for a completed assessment");
check(component.includes("iec_institutional_profile_id: selectedIecInstitutionalProfileId"), "display formatting does not replace the canonical IEC association payload");
check(component.includes("IEC continues to own institutional source topology, provider connections, internal systems, authorization grants and connectivity events"), "UI preserves IEC ownership of connections and grants");
check(api.includes("/subjects/linked-institution"), "linked institution creation uses a dedicated PTL endpoint");
check(api.includes("iec_institutional_profile_id: string | null"), "PTL subjects expose the internal IEC identity reference");
check(routes.includes('Depends(require_route_policy("ptl.subjects.create_linked_institution"))'), "linked institution creation has its own PTL Operating route policy");
check(routes.includes("_PTL_IEC_PROFILE_READ"), "linked institution creation requires the existing IEC read capability/feature gate");
check(service.includes("IECInstitutionalProfileModel.workspace_id == workspace_id"), "backend validates the IEC identity in the requested workspace");
check(service.includes("already linked to a PTL institution subject"), "backend rejects duplicate workspace associations");
check(snapshot.includes('"subject_projection"'), "draft snapshot uses an explicit public subject projection");
check(!snapshot.includes("iec_institutional_profile_id"), "internal IEC identity references are not copied into draft/public snapshots");

check(routes.includes('Depends(require_route_policy("ptl.subjects.list"))'), "read routes bind to explicit PTL route policies");
check(routes.includes('Depends(require_route_policy("ptl.subjects.create"))'), "mutations bind to explicit PTL Operating route policies");
check(!routes.includes("PUBLISHED"), "PTL-01 API does not expose a publish transition");
check(!routes.includes("/public/"), "PTL-01 API exposes no public recipient route");
check(service.includes('"lifecycle_state": "DRAFT"'), "publication candidate begins in DRAFT");
check(service.includes('snapshot_kind="DRAFT_PREVIEW"'), "snapshot creation is draft-preview only");
check(snapshot.includes('"external_access_enabled": False'), "snapshot explicitly disables external access");
check(snapshot.includes('"audience_class": None'), "draft snapshot has no recipient audience");
check(snapshot.includes('"publication_eligibility": "NOT_EVALUATED"'), "draft snapshot does not imply eligibility");

check(profilePage.includes("ProfileFoundationWorkspace"), "profile page uses the new functional workspace");
check(profilePage.includes("<Navbar workspaceId={workspaceId} />"), "profile page preserves the shared workspace navigation shell");
check(!profilePage.includes("WorkspaceV2Placeholder"), "profile page no longer renders placeholder");
check(
  landing.includes('import PublicTrustLayerHomeContent from "@/components/public-trust-layer/PublicTrustLayerHomeContent"'),
  "PTL landing delegates section presentation to the current home content component"
);
check(landing.includes("<Navbar workspaceId={Number(workspaceId)} />"), "PTL landing preserves the shared workspace navigation shell");
check(
  landing.includes("<PublicTrustLayerHomeContent workspaceId={Number(workspaceId)} />"),
  "PTL landing renders the current workspace-scoped home content"
);
check(
  /<h1\b[^>]*>\s*Public Trust Layer\s*<\/h1>/.test(landingContent),
  "PTL home content identifies the Public Trust Layer"
);
const expectedLandingSections = [
  ["profile", "Fund / Institution & Strategy Profile", "Profile workspace"],
  ["claims", "Public Claims & Verification Records", "Canonical claim records"],
  ["evidence", "Evidence Transparency & Provenance", "Permitted provenance"],
  ["trust", "Trust Intelligence Disclosure", "Approved TI disclosure"],
  ["history", "Historical Profile Intelligence", "Profile history"],
  ["handoffs", "Investigation Disclosure Handoffs", "IIS handoff review"],
  ["reports", "Institutional Reports, Certificates & Evidence Packages", "Reports and artifacts"],
  ["governance", "Publication, Sharing & Disclosure Governance", "Publication governance"],
];
const landingSectionKeys = [...landingContent.matchAll(/\{\s*gate:\s*\w+,\s*key:\s*"([^"]+)"/g)].map((match) => match[1]);
check(
  landingSectionKeys.length === 8 && new Set(landingSectionKeys).size === 8,
  "PTL home content defines eight uniquely identified section cards"
);
for (const [key, title, status] of expectedLandingSections) {
  check(
    landingSectionKeys.includes(key) && landingContent.includes(`title: "${title}"`) && landingContent.includes(`status: "${status}"`),
    `PTL landing represents ${key} with its current section title and status`
  );
}
check(
  landingContent.includes('const visible = items.filter((item) => item.gate.state === "disabled" || isPageAccessGranted(item.gate.decision))'),
  "PTL section visibility continues to enforce each item's page-access decision"
);
check(
  landingContent.includes('if (states.some((item) => item.state === "loading"))') &&
    landingContent.includes('if (states.some((item) => item.state === "error"))'),
  "PTL landing handles loading and failed access verification states"
);

console.log(`Public Trust Layer PTL-01 profile foundation regression: PASS (${assertions} assertions)`);
