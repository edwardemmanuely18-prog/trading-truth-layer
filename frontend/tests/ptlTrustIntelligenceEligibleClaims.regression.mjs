import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

const componentPath = path.join(process.cwd(), "src/components/public-trust-layer/TrustIntelligenceDisclosureWorkspace.tsx");
const component = fs.readFileSync(componentPath, "utf8");
const apiPath = path.join(process.cwd(), "src/lib/public-trust-layer-api.ts");
const api = fs.readFileSync(apiPath, "utf8");
const backendPath = path.resolve(process.cwd(), "../backend/app/services/public_trust_layer_v2/services/trust_intelligence_disclosure_service.py");
const backend = fs.readFileSync(backendPath, "utf8");
const routePath = path.resolve(process.cwd(), "../backend/app/api/routes/public_trust_layer_v2.py");
const route = fs.readFileSync(routePath, "utf8");

const checks = [
  [!component.includes('claimType: "TRUST_INTELLIGENCE"'), "The PTL-04 directory must retain all locked/public Claim Operations claim types."],
  [api.includes("claimType?: string"), "The PTL API client must support a typed claim-type filter."],
  [api.includes('query.set("claim_type", options.claimType)'), "The PTL API client must pass the filter to the backend query."],
  [route.includes("claim_type: str | None = Query(default=None"), "The backend PTL directory route must accept the claim-type filter."],
  [route.includes("claim_type=claim_type"), "The backend route must forward the filter to the canonical claim directory service."],
  [component.includes("Locked public claim versions"), "The directory heading must retain all locked/public claim versions."],
  [component.includes("All locked, public Claim Operations versions remain visible"), "The page must explain that the complete eligible directory remains visible."],
  [component.includes("otherwise its availability remains not established"), "The page must explain the fail-closed unavailable assessment state."],
  [component.includes("No locked, public Claim Operations claim versions were found"), "The empty state must describe the complete eligible directory."],
  [component.includes("cursor: cursor ?? null"), "Directory pagination must preserve the page/cursor contract."],
  [component.includes("setClaims((current) => append ? [...current, ...result.items] : result.items)"), "The existing paginated page append behavior must remain."],
  [!backend.includes('getattr(claim, \"claim_type\", None), default=\"\") != \"TRUST_INTELLIGENCE\"'), "The backend must not filter exact locked/public versions by claim type."],
  [backend.includes('"CANONICAL_TI_IDENTITY_NOT_ESTABLISHED"'), "Unmatched identity must return an explicit unavailable projection."],
  [backend.includes('"CANONICAL_TI_IDENTITY_INVALID"'), "Malformed identity must return an explicit unavailable projection."],
  [backend.includes('"availability": "NOT_AVAILABLE"'), "Identity mismatch must never disclose unverified TI assessment state."],
  [backend.includes("load_materialized_trust_intelligence_overview"), "The canonical Claim Operations reader boundary must remain in use."],
  [backend.includes("engine_metadata.get(field)"), "Exact workspace/claim/version identity validation must remain fail-closed."],
];

for (const [passed, message] of checks) assert.ok(passed, message);
console.log(`PTL-04 full locked/public claim directory regression: PASS (${checks.length} assertions)`);
