import assert from "node:assert/strict";
import fs from "node:fs";

const componentPath = "src/components/public-trust-layer/TrustIntelligenceDisclosureWorkspace.tsx";
const source = fs.readFileSync(componentPath, "utf8");
let checks = 0;
function has(value, message) {
  assert.ok(source.includes(value), message);
  checks += 1;
}
function count(value) {
  return source.split(value).length - 1;
}

has("bodyClassName?: string", "Panel must support a bounded scrollable body");
has("${bodyClassName ?? \"\"}", "Panel must retain its fixed heading outside the scroll body");
has('aria-label="Locked public claim versions"', "Claim versions region must be accessible by name");
has('max-h-[65vh] min-h-48 overflow-y-auto overscroll-contain', "Claim versions list must scroll independently with a viewport bound");
has('aria-label="Historical assessment records"', "History region must be accessible by name");
has('max-h-[42vh] overflow-y-auto overscroll-contain', "Historical records must be bounded and independently scrollable");
has('bodyClassName="max-h-[65vh] overflow-y-auto overscroll-contain rounded-xl pr-2', "Canonical pillar states must use a bounded internal scroll region");
has('title="Canonical pillar states"', "Pillar states section must retain its visible section heading");
has('title="Locked public claim versions"', "Claim list must retain its visible section heading");
has('focus-visible:outline', "Scrollable regions must be keyboard-focusable with visible focus treatment");
has('focus-within:outline', "Pillar scroll region must expose a visible focus affordance when navigated");
has('aria-label="Historical assessment records" tabIndex={0}', "History scroll region must be keyboard-focusable");
assert.equal(count("overflow-y-auto overscroll-contain"), 3, "Exactly three bounded content regions should be introduced");
checks += 1;

// Data/ownership contract remains unchanged by this layout-only batch.
has("getPTLClaimTrustIntelligenceDisclosure", "Canonical PTL reader call must remain present");
has("projection.pillar_states.map", "Canonical pillar-state records must remain data-driven");
has("projection.history.items.map", "Canonical history records must remain data-driven");
has("INTERNAL PREVIEW ONLY", "Internal preview boundary must remain visible");
has("No approval or audience authorization is inferred", "No publication/authorization inference must be introduced");

console.log(`PTL-04 scrollable sections regression: PASS (${checks} assertions)`);
